"""Vision-model recogniser (#77): one photo, the closed equipment vocabulary, strict JSON back.

The prepared JPEG (EXIF-oriented, long side 1024 px, no metadata) goes to Claude or OpenAI
together with the vocabulary (`vocabulary.py`) and a JSON schema. The model answers with a list
of `{equipment_id, confidence, box, note}` plus `none_visible`. Parsing is strict: anything that
is not the documented shape is a `malformed` provider error, ids outside the vocabulary are
dropped and counted, confidence is clamped to 0..1 and filtered by the app's threshold, boxes
(fractions of the image, top-left origin) are converted to the centre-based pixel frame the
Roboflow path uses so the sheet draws them the same way. One call per photo, no retries, bounded
timeout. Image bytes and the key are never logged, stored or echoed.
"""

from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

from app.ai.provider import OPENAI_REASONING_HEADROOM, strict_schema
from app.catalog.schema import Equipment
from app.recognition.client import ProviderError
from app.recognition.mapping import Box, Detection, Mapped, Suggestion
from app.recognition.vocabulary import BY_ID, VOCABULARY, vocabulary_text

log = logging.getLogger("awp.recognition")

PROMPT_VERSION = "v1"
MAX_ITEMS = 20  # more than any sensible photo; the rest is ignored
NOTE_MAX_CHARS = 120
MAX_OUTPUT_TOKENS = 1500

# Plain JSON schema: no numeric bounds or array limits, which not every provider's structured
# output accepts; the bounds are stated in the prompt and enforced when parsing.
OUTPUT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "equipment_id": {"type": "string"},
                    "confidence": {"type": "number"},
                    "box": {
                        "type": ["object", "null"],
                        "properties": {
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                            "width": {"type": "number"},
                            "height": {"type": "number"},
                        },
                        "required": ["x", "y", "width", "height"],
                        "additionalProperties": False,
                    },
                    "note": {"type": "string"},
                },
                "required": ["equipment_id", "confidence", "box", "note"],
                "additionalProperties": False,
            },
        },
        "none_visible": {"type": "boolean"},
    },
    "required": ["items", "none_visible"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = (
    "You identify gym equipment in one photo for a workout-planning app. Answer only with ids "
    "from the closed vocabulary in the message; never invent an id and never use brand or model "
    "names. Name every distinct kind of equipment that is clearly visible and usable, one entry "
    "per kind (a bench next to a press, dumbbells in a rack, a machine in the background that "
    "you can identify with confidence). Prefer the most specific id that fits; if two ids could "
    "fit one machine, list both with your probability for each. confidence is your probability "
    "from 0 to 1 that the item is present; below 0.2 do not list it. box is the main instance's "
    "position as fractions of the image from 0 to 1 (x, y = top-left corner; width, height), "
    "or null when you cannot place it. note is the visual cue you used, at most twelve words. "
    "If nothing from the vocabulary is visible, return an empty items list and none_visible "
    "true. Do not describe people."
)


def user_prompt() -> str:
    return (
        f"Vocabulary ({len(VOCABULARY)} ids; format `id: label — description`):\n"
        f"{vocabulary_text()}\n\nReturn JSON matching the schema."
    )


# --- the SDK boundary --------------------------------------------------------------------------


@dataclass
class VisionUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass
class VisionReply:
    text: str
    latency_ms: int
    response_id: str | None
    usage: VisionUsage


class VisionClient(Protocol):
    name: str
    model: str

    def describe(self, jpeg: bytes, system: str, user: str, schema: dict) -> VisionReply: ...


def _status_error(status: int) -> ProviderError:
    if status in (401, 403):
        return ProviderError("auth", "The vision model rejected the server's credentials", status)
    if status == 429:
        return ProviderError("rate_limited", "The vision model is busy; try again shortly", status)
    if status >= 500:
        return ProviderError("unavailable", "The vision model is unavailable", status)
    return ProviderError(
        "malformed", f"The vision model answered unexpectedly (HTTP {status})", status
    )


class ClaudeVisionClient:
    """Claude Messages API: image content block + JSON-schema output, bounded timeout.

    The key is handed to the SDK client once and never logged, stored on a response or echoed.
    """

    name = "claude"

    def __init__(
        self, api_key: str, model: str, timeout_seconds: float, client: object | None = None
    ) -> None:
        import anthropic

        self.model = model
        self._client = client or anthropic.Anthropic(
            api_key=api_key, timeout=timeout_seconds, max_retries=0
        )

    def describe(self, jpeg: bytes, system: str, user: str, schema: dict) -> VisionReply:
        import anthropic

        started = time.perf_counter()
        try:
            response = self._client.messages.create(  # type: ignore[attr-defined]
                model=self.model,
                max_tokens=MAX_OUTPUT_TOKENS,
                system=system,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/jpeg",
                                    "data": base64.b64encode(jpeg).decode("ascii"),
                                },
                            },
                            {"type": "text", "text": user},
                        ],
                    }
                ],
                output_config={
                    "effort": "low",  # a short listing task; keeps latency and cost small
                    "format": {"type": "json_schema", "schema": schema},
                },
            )
        except anthropic.APITimeoutError as exc:
            log.warning("vision provider timeout")
            raise ProviderError("timeout", "The vision model did not answer in time") from exc
        except anthropic.APIStatusError as exc:
            log.warning("vision provider http error status=%s", exc.status_code)
            raise _status_error(exc.status_code) from exc
        except anthropic.APIConnectionError as exc:
            log.warning("vision provider connection error")
            raise ProviderError("network", "The vision model could not be reached") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        if getattr(response, "stop_reason", None) == "refusal":
            raise ProviderError("malformed", "The vision model declined to describe this photo")
        text = "".join(
            b.text for b in getattr(response, "content", []) if getattr(b, "type", "") == "text"
        )
        if not text:
            raise ProviderError("malformed", "The vision model sent an empty answer")
        usage = getattr(response, "usage", None)
        return VisionReply(
            text=text,
            latency_ms=latency_ms,
            response_id=getattr(response, "id", None),
            usage=VisionUsage(
                input_tokens=getattr(usage, "input_tokens", None),
                output_tokens=getattr(usage, "output_tokens", None),
            ),
        )


class OpenAIVisionClient:
    """OpenAI Responses API: `input_image` + strict JSON-schema text format, bounded timeout.

    Same contract as `ClaudeVisionClient`; the same error kinds reach the route.
    """

    name = "openai"

    def __init__(
        self, api_key: str, model: str, timeout_seconds: float, client: object | None = None
    ) -> None:
        import openai

        self.model = model
        self._client = client or openai.OpenAI(
            api_key=api_key, timeout=timeout_seconds, max_retries=0
        )

    def describe(self, jpeg: bytes, system: str, user: str, schema: dict) -> VisionReply:
        import openai

        started = time.perf_counter()
        data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
        try:
            response = self._client.responses.create(  # type: ignore[attr-defined]
                model=self.model,
                instructions=system,
                input=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_image", "image_url": data_url, "detail": "auto"},
                            {"type": "input_text", "text": user},
                        ],
                    }
                ],
                max_output_tokens=MAX_OUTPUT_TOKENS + OPENAI_REASONING_HEADROOM,
                reasoning={"effort": "low"},
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "equipment_recognition",
                        "schema": strict_schema(schema),
                        "strict": True,
                    }
                },
                store=False,
            )
        except openai.APITimeoutError as exc:
            log.warning("vision provider timeout")
            raise ProviderError("timeout", "The vision model did not answer in time") from exc
        except openai.APIStatusError as exc:
            log.warning("vision provider http error status=%s", exc.status_code)
            raise _status_error(exc.status_code) from exc
        except openai.APIConnectionError as exc:
            log.warning("vision provider connection error")
            raise ProviderError("network", "The vision model could not be reached") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        text = ""
        for item in getattr(response, "output", None) or []:
            if getattr(item, "type", "") != "message":
                continue
            for part in getattr(item, "content", None) or []:
                kind = getattr(part, "type", "")
                if kind == "refusal":
                    raise ProviderError(
                        "malformed", "The vision model declined to describe this photo"
                    )
                if kind == "output_text":
                    text += part.text
        if not text:
            raise ProviderError("malformed", "The vision model sent an empty answer")
        usage = getattr(response, "usage", None)
        return VisionReply(
            text=text,
            latency_ms=latency_ms,
            response_id=getattr(response, "id", None),
            usage=VisionUsage(
                input_tokens=getattr(usage, "input_tokens", None),
                output_tokens=getattr(usage, "output_tokens", None),
            ),
        )


@dataclass
class MockVisionClient:
    """Tests and the evaluation replay: a fixed answer or an exception; records every call."""

    reply: str | Exception
    name: str = "mock-vision"
    model: str = "mock-vision-model"
    calls: list[dict] = field(default_factory=list)

    def describe(self, jpeg: bytes, system: str, user: str, schema: dict) -> VisionReply:
        self.calls.append({"jpeg_bytes": len(jpeg), "system": system, "user": user})
        if isinstance(self.reply, Exception):
            raise self.reply
        return VisionReply(text=self.reply, latency_ms=1, response_id="mock", usage=VisionUsage())


# --- parsing and mapping -----------------------------------------------------------------------


class _NormBox(BaseModel):
    model_config = ConfigDict(extra="ignore")
    x: float
    y: float
    width: float
    height: float


class _Item(BaseModel):
    model_config = ConfigDict(extra="ignore")
    equipment_id: str
    confidence: float
    box: _NormBox | None = None
    note: str | None = None


class VisionOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    items: list[_Item]
    none_visible: bool = False


def parse_output(text: str) -> VisionOutput:
    try:
        return VisionOutput.model_validate_json(text)
    except ValidationError as exc:
        raise ProviderError("malformed", "The vision model sent an unreadable answer") from exc


def _pixel_box(norm: _NormBox | None, width: int, height: int) -> Box | None:
    """Fractions (top-left origin) → centre-based pixels; clamped to the image, None if empty."""
    if norm is None:
        return None
    x0 = min(max(norm.x, 0.0), 1.0)
    y0 = min(max(norm.y, 0.0), 1.0)
    x1 = min(max(norm.x + norm.width, 0.0), 1.0)
    y1 = min(max(norm.y + norm.height, 0.0), 1.0)
    if x1 - x0 < 0.01 or y1 - y0 < 0.01:
        return None
    return Box(
        x=round((x0 + x1) / 2 * width, 1),
        y=round((y0 + y1) / 2 * height, 1),
        width=round((x1 - x0) * width, 1),
        height=round((y1 - y0) * height, 1),
    )


def _clean_note(note: str | None) -> str | None:
    note = " ".join((note or "").split())
    return note[:NOTE_MAX_CHARS] or None


def map_output(output: VisionOutput, width: int, height: int, threshold: float) -> Mapped:
    """Vocabulary lookup, threshold, duplicate merge — the vision counterpart of map_detections.

    `width`/`height` are the prepared image's, the frame every box is returned in."""
    kept: list[tuple[str, float, _Item]] = []
    dropped = 0
    for item in output.items[:MAX_ITEMS]:
        key = item.equipment_id.strip().lower()
        if key not in BY_ID:
            dropped += 1
            continue
        kept.append((key, min(max(item.confidence, 0.0), 1.0), item))
    below = sum(1 for _, c, _ in kept if c < threshold)
    kept = [k for k in kept if k[1] >= threshold]
    order = list(Equipment)
    kept.sort(key=lambda k: (-k[1], order.index(BY_ID[k[0]].id)))
    detections: list[Detection] = []
    merged: dict[Equipment, Suggestion] = {}
    for i, (key, conf, item) in enumerate(kept, start=1):
        vocab = BY_ID[key]
        detections.append(
            Detection(
                id=i,
                label=vocab.label,
                confidence=conf,
                box=_pixel_box(item.box, width, height),
                kind="equipment",
            )
        )
        s = merged.get(vocab.id)
        if s is None:
            merged[vocab.id] = Suggestion(
                equipment=vocab.id,
                confidence=conf,
                detection_ids=[i],
                labels=[vocab.label],
                note=_clean_note(item.note),
                source="vision",
            )
        else:  # the same id twice (two instances): one suggestion, best confidence
            s.confidence = max(s.confidence, conf)
            s.detection_ids.append(i)
    suggestions = sorted(merged.values(), key=lambda s: (-s.confidence, order.index(s.equipment)))
    return Mapped(
        detections=detections,
        suggestions=suggestions,
        ambiguous=[],
        unsupported=[],
        unknown=[],
        below_threshold=below,
        dropped_unknown_ids=dropped,
    )


def map_text(text: str, width: int, height: int, threshold: float) -> Mapped:
    """Parse the raw answer and map it: what the route and the offline scorer both call."""
    return map_output(parse_output(text), width, height, threshold)


@dataclass
class VisionRun:
    name: str
    model: str
    latency_ms: int
    response_id: str | None
    usage: VisionUsage
    text: str  # the raw answer (no image data), kept for the evaluation's record
    prompt_version: str = PROMPT_VERSION


def recognise_vision(
    jpeg: bytes, width: int, height: int, client: VisionClient, threshold: float
) -> tuple[Mapped, VisionRun]:
    """One call, strict parse, map. Raises client.ProviderError on any failure."""
    reply = client.describe(jpeg, SYSTEM_PROMPT, user_prompt(), OUTPUT_SCHEMA)
    mapped = map_text(reply.text, width, height, threshold)
    run = VisionRun(
        name=client.name,
        model=client.model,
        latency_ms=reply.latency_ms,
        response_id=reply.response_id,
        usage=reply.usage,
        text=reply.text,
    )
    return mapped, run
