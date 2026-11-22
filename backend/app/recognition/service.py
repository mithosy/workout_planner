"""Image checks and the recognise step: prepare the photo, call the provider, map the labels.

Preparation (Pillow): decode only JPEG, PNG and WebP; refuse tiny or absurdly large images before
decoding the pixels; apply the EXIF orientation so boxes line up with what the browser displays;
downsize the long side to MAX_SIDE; re-encode as JPEG without metadata (no GPS or device data
leaves the server). Nothing is written to disk and the bytes are not logged.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from app.recognition.client import ProviderResult, RoboflowClient
from app.recognition.mapping import LabelMap, Mapped, map_detections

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
class Recognised:
    prepared: PreparedImage
    provider: ProviderResult
    mapped: Mapped


def recognise(
    data: bytes, client: RoboflowClient, threshold: float, label_map: LabelMap
) -> Recognised:
    """Prepare → detect → map. Raises ImageProblem or client.ProviderError."""
    prepared = prepare_image(data)
    result = client.detect(prepared.jpeg, confidence=threshold)
    mapped = map_detections(result.detections, threshold, label_map)
    return Recognised(prepared=prepared, provider=result, mapped=mapped)
