"""Image checks and the recognise step: prepare the photo, call the provider(s), map the labels.

Preparation (Pillow): decode only JPEG, PNG and WebP; refuse tiny or absurdly large images before
decoding the pixels; apply the EXIF orientation so boxes line up with what the browser displays;
downsize the long side to MAX_SIDE; re-encode as JPEG without metadata (no GPS or device data
leaves the server). Nothing is written to disk and the bytes are not logged.

Recognition (#50, #77): the prepared JPEG goes to the vision model, the Roboflow detector or
both (`mode`, see `app.config.resolve_recognition_mode`); each provider's result is mapped to
the catalog's equipment and, for `both`, merged by `combine.py`. When one of two providers
fails the other's answer is still returned, with the failure recorded; when every provider
fails the first error is raised so the route can answer 502/503/504.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import RecognitionMode
from app.recognition.client import ProviderError, RoboflowClient
from app.recognition.combine import combine
from app.recognition.mapping import LabelMap, Mapped, map_detections
from app.recognition.vision import VisionClient, recognise_vision

ALLOWED_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
MIN_SIDE = 64  # px: smaller than this is not a usable photo of a machine
MAX_PIXELS = 50_000_000  # decompression guard, checked from the header before decoding
MAX_SIDE = 1024  # px sent to the provider; RF-DETR runs at 560 px, so nothing is lost


class ImageProblem(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code  # unsupported_type | too_small | too_large | undecodable
        self.message = message


@dataclass
class PreparedImage:
    jpeg: bytes
    width: int
    height: int
    original_width: int
    original_height: int
    original_format: str


def prepare_image(data: bytes) -> PreparedImage:
    try:
        img = Image.open(io.BytesIO(data))
        fmt = img.format or ""
        if fmt not in ALLOWED_FORMATS:
            raise ImageProblem(
                "unsupported_type", "Use a JPEG, PNG or WebP photo (HEIC is not supported)"
            )
        ow, oh = img.size
        if ow < MIN_SIDE or oh < MIN_SIDE:
            raise ImageProblem("too_small", f"The photo must be at least {MIN_SIDE}×{MIN_SIDE} px")
        if ow * oh > MAX_PIXELS:
            raise ImageProblem("too_large", "The photo has too many pixels; take a smaller one")
        img = ImageOps.exif_transpose(img) or img
        img = img.convert("RGB")
        img.thumbnail((MAX_SIDE, MAX_SIDE))  # keeps the aspect ratio; never upsizes
    except Image.DecompressionBombError as exc:
        raise ImageProblem(
            "too_large", "The photo has too many pixels; take a smaller one"
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageProblem("undecodable", "The file is not a readable image") from exc
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85, optimize=True)  # no EXIF: metadata stays here
    return PreparedImage(
        jpeg=out.getvalue(),
        width=img.width,
        height=img.height,
        original_width=ow,
        original_height=oh,
        original_format=fmt,
    )


@dataclass
class ProviderRun:
    """One provider call: what the response reports and the evaluation records. Never the key,
    never the image."""

    name: str  # claude | openai | roboflow (| mock-vision in tests)
    model_id: str
    latency_ms: int
    inference_id: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    error: ProviderError | None = None
    raw: dict | None = None  # Roboflow: the validated provider body
    text: str | None = None  # vision: the raw JSON answer


@dataclass
class Recognised:
    prepared: PreparedImage
    mode: RecognitionMode
    mapped: Mapped
    runs: list[ProviderRun]

    def failed(self, name: str) -> ProviderError | None:
        for run in self.runs:
            if run.name == name and run.error is not None:
                return run.error
        return None

    @property
    def vision_run(self) -> ProviderRun | None:
        return next((r for r in self.runs if r.name != "roboflow"), None)

    @property
    def roboflow_run(self) -> ProviderRun | None:
        return next((r for r in self.runs if r.name == "roboflow"), None)


def run_providers(
    prepared: PreparedImage,
    *,
    mode: RecognitionMode,
    roboflow: RoboflowClient | None,
    vision: VisionClient | None,
    threshold: float,
    label_map: LabelMap,
    roboflow_confidence: float | None = None,
) -> Recognised:
    """Call the provider(s) the mode names and map their answers.

    `roboflow_confidence` lets the evaluation ask the detector for (almost) everything and apply
    the threshold offline; the API leaves it at `threshold`."""
    if mode == "none":
        raise ValueError("no recogniser configured")
    runs: list[ProviderRun] = []
    vision_mapped: Mapped | None = None
    roboflow_mapped: Mapped | None = None
    if mode in ("vision", "both"):
        assert vision is not None
        try:
            vision_mapped, vrun = recognise_vision(
                prepared.jpeg, prepared.width, prepared.height, vision, threshold
            )
        except ProviderError as exc:
            runs.append(
                ProviderRun(name=vision.name, model_id=vision.model, latency_ms=0, error=exc)
            )
        else:
            runs.append(
                ProviderRun(
                    name=vrun.name,
                    model_id=vrun.model,
                    latency_ms=vrun.latency_ms,
                    inference_id=vrun.response_id,
                    input_tokens=vrun.usage.input_tokens,
                    output_tokens=vrun.usage.output_tokens,
                    text=vrun.text,
                )
            )
    if mode in ("roboflow", "both"):
        assert roboflow is not None
        try:
            result = roboflow.detect(
                prepared.jpeg,
                confidence=threshold if roboflow_confidence is None else roboflow_confidence,
            )
        except ProviderError as exc:
            runs.append(
                ProviderRun(name="roboflow", model_id=roboflow.model_id, latency_ms=0, error=exc)
            )
        else:
            roboflow_mapped = map_detections(result.detections, threshold, label_map)
            runs.append(
                ProviderRun(
                    name="roboflow",
                    model_id=roboflow.model_id,
                    latency_ms=result.latency_ms,
                    inference_id=result.inference_id,
                    raw=result.raw,
                )
            )
    if vision_mapped is None and roboflow_mapped is None:
        first = next(r.error for r in runs if r.error is not None)
        raise first
    return Recognised(
        prepared=prepared,
        mode=mode,
        mapped=combine(vision_mapped, roboflow_mapped),
        runs=runs,
    )


def recognise(
    data: bytes,
    *,
    mode: RecognitionMode,
    roboflow: RoboflowClient | None,
    vision: VisionClient | None,
    threshold: float,
    label_map: LabelMap,
) -> Recognised:
    """Prepare → recognise → map. Raises ImageProblem or client.ProviderError."""
    prepared = prepare_image(data)
    return run_providers(
        prepared,
        mode=mode,
        roboflow=roboflow,
        vision=vision,
        threshold=threshold,
        label_map=label_map,
    )
