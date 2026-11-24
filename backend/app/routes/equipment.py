"""Photo-based equipment recognition (#50, vision model #77).

    GET  /api/equipment/recognition  — is it configured, which providers and models, threshold
    POST /api/equipment/recognize    — multipart `photo` → detections + mapped suggestions

The POST needs the signed-in cookie (it spends the owner's provider credits and sends a user's
photo to a third party), is rate-limited per client address, and never writes to the database:
the Locations sheet saves whatever the user confirms through the ordinary location endpoints.
Which recogniser answers is decided by `AWP_RECOGNITION_PROVIDER` and the keys present
(`resolve_recognition_mode`): the vision model (the configured AI provider, constrained to the
app's equipment vocabulary), the Roboflow detector, or both merged.
"""

from __future__ import annotations

import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from pydantic import BaseModel

from app.auth import require_user
from app.catalog.schema import Equipment
from app.config import RecognitionMode, Settings, get_settings, resolve_recognition_mode
from app.recognition.client import ProviderError, ProviderErrorKind, RoboflowClient
from app.recognition.mapping import (
    Ambiguity,
    Detection,
    LabelMap,
    Suggestion,
    UnknownLabel,
    Unsupported,
    load_label_map,
)
from app.recognition.service import ImageProblem, Recognised, recognise
from app.recognition.vision import (
    PROMPT_VERSION,
    ClaudeVisionClient,
    OpenAIVisionClient,
    VisionClient,
)
from app.recognition.vocabulary import VOCABULARY

router = APIRouter(prefix="/api/equipment", tags=["equipment"])

VISION_VENDOR = {"claude": "Anthropic", "openai": "OpenAI"}

PRIVACY_NOTE = (
    "The photo is sent to {parties} to recognise gym equipment. "
    'It is resized and stripped of metadata first. If you leave "Keep this photo" ticked it '
    "is saved in this location's gallery on this server when you save the location (#62); "
    "untick to keep nothing. It is not shown to anyone else, and nothing changes on your "
    "location until you confirm."
)

_CALLS: dict[str, list[float]] = defaultdict(list)
_WINDOW_S = 60.0


def reset_rate_limit() -> None:
    _CALLS.clear()


def _rate_limited(ip: str, per_minute: int, now: float) -> bool:
    recent = [t for t in _CALLS[ip] if now - t < _WINDOW_S]
    _CALLS[ip] = recent
    if len(recent) >= per_minute:
        return True
    recent.append(now)
    return False


def get_roboflow_client(settings: Settings = Depends(get_settings)) -> RoboflowClient | None:
    """None when no key is configured. Tests override this dependency with a mocked transport."""
    if not settings.roboflow_api_key:
        return None
    return RoboflowClient(
        api_url=settings.roboflow_api_url,
        api_key=settings.roboflow_api_key,
        model_id=settings.roboflow_model_id,
        timeout_seconds=settings.roboflow_timeout_seconds,
    )


def get_vision_client(settings: Settings = Depends(get_settings)) -> VisionClient | None:
    """The configured AI provider as a vision client (#77); None without a key. Tests override
    this dependency with a mock that never reaches the network."""
    if not settings.vision_configured:
        return None
    cls = {"claude": ClaudeVisionClient, "openai": OpenAIVisionClient}[settings.ai_provider]
    return cls(
        api_key=settings.ai_api_key or "",
        model=settings.recognition_vision_model_id,
        timeout_seconds=settings.recognition_vision_timeout_seconds,
    )


def _mode(
    settings: Settings, roboflow: RoboflowClient | None, vision: VisionClient | None
) -> RecognitionMode:
    return resolve_recognition_mode(
        settings.recognition_provider, vision is not None, roboflow is not None
    )


def privacy_note(mode: RecognitionMode, vision: VisionClient | None, settings: Settings) -> str:
    parties: list[str] = []
    if mode in ("vision", "both") and vision is not None:
        vendor = VISION_VENDOR.get(vision.name, vision.name)
        parties.append(f"{vendor} (vision model {vision.model})")
    if mode in ("roboflow", "both"):
        parties.append(f"Roboflow (hosted inference, model {settings.roboflow_model_id})")
    if not parties:
        parties.append("the configured provider (OpenAI or Anthropic and, if configured, Roboflow)")
    return PRIVACY_NOTE.format(parties=" and ".join(parties))


class LabelInfo(BaseModel):
    label: str
    kind: str
    equipment: list[Equipment] = []
    candidates: list[Equipment] = []
    reason: str | None = None


class VisionProviderInfo(BaseModel):
    provider: str  # claude | openai
    vendor: str  # Anthropic | OpenAI
    model_id: str
    prompt_version: str
    vocabulary_size: int


class RoboflowProviderInfo(BaseModel):
    model_id: str
    model_url: str
    model_license: str
    mapping_version: int
    classes: int


class RecognitionInfo(BaseModel):
    configured: bool
    mode: RecognitionMode
    provider: str  # the primary provider of the mode (vision provider, roboflow, or none)
    model_id: str
    model_url: str
    model_license: str
    mapping_version: int
    confidence_threshold: float
    threshold_note: str
    max_upload_bytes: int
    accepted_types: list[str]
    privacy_note: str
    labels: list[LabelInfo]
    vision: VisionProviderInfo | None
    roboflow: RoboflowProviderInfo | None


def _label_infos(label_map: LabelMap) -> list[LabelInfo]:
    out: list[LabelInfo] = []
    for label in label_map.model.classes:
        rule = label_map.labels[label]
        if rule.kind == "equipment":
            out.append(LabelInfo(label=label, kind=rule.kind, equipment=rule.equipment))
        elif rule.kind == "ambiguous":
            out.append(LabelInfo(label=label, kind=rule.kind, candidates=rule.candidates))
        else:
            out.append(LabelInfo(label=label, kind=rule.kind, reason=rule.reason))
    return out


@router.get("/recognition", response_model=RecognitionInfo)
def recognition_info(
    settings: Settings = Depends(get_settings),
    roboflow: RoboflowClient | None = Depends(get_roboflow_client),
    vision: VisionClient | None = Depends(get_vision_client),
) -> RecognitionInfo:
    label_map = load_label_map()
    mode = _mode(settings, roboflow, vision)
    uses_vision = mode in ("vision", "both") and vision is not None
    return RecognitionInfo(
        configured=mode != "none",
        mode=mode,
        provider=vision.name if uses_vision and vision else label_map.model.provider,
        model_id=vision.model if uses_vision and vision else settings.roboflow_model_id,
        model_url=label_map.model.project_url,
        model_license=label_map.model.license,
        mapping_version=label_map.version,
        confidence_threshold=settings.recognition_confidence,
        threshold_note=(
            "Provisional: the provider's default threshold, not tuned on this app's photos yet "
            "(see evaluation/equipment_recognition)."
        ),
        max_upload_bytes=settings.recognition_max_upload_mb * 1024 * 1024,
        accepted_types=["image/jpeg", "image/png", "image/webp"],
        privacy_note=privacy_note(mode, vision, settings),
        labels=_label_infos(label_map),
        vision=(
            VisionProviderInfo(
                provider=vision.name,
                vendor=VISION_VENDOR.get(vision.name, vision.name),
                model_id=vision.model,
                prompt_version=PROMPT_VERSION,
                vocabulary_size=len(VOCABULARY),
            )
            if vision is not None
            else None
        ),
        roboflow=(
            RoboflowProviderInfo(
                model_id=settings.roboflow_model_id,
                model_url=label_map.model.project_url,
                model_license=label_map.model.license,
                mapping_version=label_map.version,
                classes=len(label_map.model.classes),
            )
            if roboflow is not None
            else None
        ),
    )


class ImageSize(BaseModel):
    width: int
    height: int


class ProviderInfo(BaseModel):
    name: str
    model_id: str
    inference_id: str | None
    latency_ms: int


class ProviderRunInfo(BaseModel):
    """One provider call of this request (#77): tokens for the vision model, or the failure."""

    name: str
    model_id: str
    latency_ms: int
    inference_id: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    failed: ProviderErrorKind | None = None


class RecognizeResponse(BaseModel):
    provider: ProviderInfo  # the primary provider that answered (vision when it ran)
    providers: list[ProviderRunInfo]
    mode: RecognitionMode
    mapping_version: int
    confidence_threshold: float
    image: ImageSize  # the frame the boxes refer to (the downsized, oriented photo)
    detections: list[Detection]
    suggestions: list[Suggestion]
    ambiguous: list[Ambiguity]
    unsupported: list[Unsupported]
    unknown: list[UnknownLabel]
    below_threshold: int
    dropped_unknown_ids: int
    notes: list[str]


def _http_error(exc: ProviderError) -> HTTPException:
    code = {
        "timeout": status.HTTP_504_GATEWAY_TIMEOUT,
        "rate_limited": status.HTTP_503_SERVICE_UNAVAILABLE,
        "unavailable": status.HTTP_502_BAD_GATEWAY,
        "network": status.HTTP_502_BAD_GATEWAY,
        "auth": status.HTTP_502_BAD_GATEWAY,
        "malformed": status.HTTP_502_BAD_GATEWAY,
    }[exc.kind]
    return HTTPException(code, f"{exc.message}. You can still pick the equipment by hand.")


def _notes(result: Recognised, settings: Settings) -> list[str]:
    m = result.mapped
    mode = result.mode
    notes = ["Suggestions only: nothing is added until you confirm."]
    vision_failed = next((r for r in result.runs if r.name != "roboflow" and r.error), None)
    roboflow_failed = next((r for r in result.runs if r.name == "roboflow" and r.error), None)
    uses_vision = mode in ("vision", "both") and vision_failed is None
    uses_roboflow = mode in ("roboflow", "both") and roboflow_failed is None
    if uses_vision:
        notes.append(
            f"The vision model names items from the app's list of {len(VOCABULARY)} equipment "
            "kinds. It sees a photo, not a brand catalogue, and can confuse similar machines, so "
            "check each suggestion. A missing item does not mean it is absent."
        )
    if uses_roboflow:
        notes.append(
            "The detector recognises 13 kinds of gym machine. Free weights, mats, bands and balls "
            "are never detected by it, so a missing detection does not mean the item is absent."
        )
    if vision_failed is not None:
        notes.append(
            f"The vision model did not answer ({vision_failed.error.message.lower()}); only the "
            "detector's results are shown."
        )
    if roboflow_failed is not None:
        notes.append(
            f"The detector did not answer ({roboflow_failed.error.message.lower()}); only the "
            "vision model's results are shown."
        )
    if not m.detections:
        notes.append(
            "No equipment was recognised in this photo. Try a closer, well-lit shot or add "
            "the equipment by hand."
        )
    if m.below_threshold:
        notes.append(
            f"{m.below_threshold} low-confidence answer(s) below "
            f"{settings.recognition_confidence:.0%} are not shown."
        )
    if m.dropped_unknown_ids:
        notes.append(
            f"{m.dropped_unknown_ids} answer(s) outside the app's equipment list were ignored."
        )
    if m.superseded:
        notes.append(
            f"{m.superseded} detector label(s) under an item the vision model named were dropped."
        )
    return notes


@router.post("/recognize", response_model=RecognizeResponse, dependencies=[Depends(require_user)])
async def recognize(
    request: Request,
    photo: UploadFile,
    settings: Settings = Depends(get_settings),
    roboflow: RoboflowClient | None = Depends(get_roboflow_client),
    vision: VisionClient | None = Depends(get_vision_client),
) -> RecognizeResponse:
    mode = _mode(settings, roboflow, vision)
    if mode == "none":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Photo recognition is not set up on this server (no AI or Roboflow key); "
            "pick the equipment by hand.",
        )
    ip = request.client.host if request.client else "unknown"
    if _rate_limited(ip, settings.recognition_rate_limit_per_minute, time.time()):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many photos in a minute; wait a little"
        )
    limit = settings.recognition_max_upload_mb * 1024 * 1024
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit + 4096:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"The photo is larger than {settings.recognition_max_upload_mb} MB",
        )
    data = await photo.read(limit + 1)
    await photo.close()
    if len(data) > limit:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"The photo is larger than {settings.recognition_max_upload_mb} MB",
        )
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The upload is empty")
    try:
        result = recognise(
            data,
            mode=mode,
            roboflow=roboflow,
            vision=vision,
            threshold=settings.recognition_confidence,
            label_map=load_label_map(),
        )
    except ImageProblem as exc:
        code = (
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
            if exc.code == "unsupported_type"
            else status.HTTP_413_CONTENT_TOO_LARGE
            if exc.code == "too_large"
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(code, exc.message) from exc
    except ProviderError as exc:
        raise _http_error(exc) from exc
    m = result.mapped
    ok_runs = [r for r in result.runs if r.error is None]
    primary = next((r for r in ok_runs if r.name != "roboflow"), ok_runs[0])
    return RecognizeResponse(
        provider=ProviderInfo(
            name=primary.name,
            model_id=primary.model_id,
            inference_id=primary.inference_id,
            latency_ms=primary.latency_ms,
        ),
        providers=[
            ProviderRunInfo(
                name=r.name,
                model_id=r.model_id,
                latency_ms=r.latency_ms,
                inference_id=r.inference_id,
                input_tokens=r.input_tokens,
                output_tokens=r.output_tokens,
                failed=r.error.kind if r.error is not None else None,
            )
            for r in result.runs
        ],
        mode=mode,
        mapping_version=load_label_map().version,
        confidence_threshold=settings.recognition_confidence,
        image=ImageSize(width=result.prepared.width, height=result.prepared.height),
        detections=m.detections,
        suggestions=m.suggestions,
        ambiguous=m.ambiguous,
        unsupported=m.unsupported,
        unknown=m.unknown,
        below_threshold=m.below_threshold,
        dropped_unknown_ids=m.dropped_unknown_ids,
        notes=_notes(result, settings),
    )
