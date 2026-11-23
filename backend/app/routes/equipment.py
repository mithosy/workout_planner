"""Photo-based equipment recognition (#50).

    GET  /api/equipment/recognition  — is it configured, which model, mapping version, threshold
    POST /api/equipment/recognize    — multipart `photo` → detections + mapped suggestions

The POST needs the signed-in cookie (it spends the owner's provider credits and sends a user's
photo to a third party), is rate-limited per client address, and never writes to the database:
the Locations sheet saves whatever the user confirms through the ordinary location endpoints.
"""

from __future__ import annotations

import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from pydantic import BaseModel

from app.auth import require_access
from app.catalog.schema import Equipment
from app.config import Settings, get_settings
from app.recognition.client import ProviderError, RoboflowClient
from app.recognition.mapping import (
    Ambiguity,
    Detection,
    LabelMap,
    Suggestion,
    UnknownLabel,
    Unsupported,
    load_label_map,
)
from app.recognition.service import ImageProblem, recognise

router = APIRouter(prefix="/api/equipment", tags=["equipment"])

PRIVACY_NOTE = (
    "The photo is sent to Roboflow (hosted inference, model {model}) to detect gym machines. "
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
    if not settings.recognition_configured:
        return None
    return RoboflowClient(
        api_url=settings.roboflow_api_url,
        api_key=settings.roboflow_api_key or "",
        model_id=settings.roboflow_model_id,
        timeout_seconds=settings.roboflow_timeout_seconds,
    )


class LabelInfo(BaseModel):
    label: str
    kind: str
    equipment: list[Equipment] = []
    candidates: list[Equipment] = []
    reason: str | None = None


class RecognitionInfo(BaseModel):
    configured: bool
    provider: str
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
def recognition_info(settings: Settings = Depends(get_settings)) -> RecognitionInfo:
    label_map = load_label_map()
    return RecognitionInfo(
        configured=settings.recognition_configured,
        provider=label_map.model.provider,
        model_id=settings.roboflow_model_id,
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
        privacy_note=PRIVACY_NOTE.format(model=settings.roboflow_model_id),
        labels=_label_infos(label_map),
    )


class ImageSize(BaseModel):
    width: int
    height: int


class ProviderInfo(BaseModel):
    name: str
    model_id: str
    inference_id: str | None
    latency_ms: int


class RecognizeResponse(BaseModel):
    provider: ProviderInfo
    mapping_version: int
    confidence_threshold: float
    image: ImageSize  # the frame the boxes refer to (the downsized, oriented photo)
    detections: list[Detection]
    suggestions: list[Suggestion]
    ambiguous: list[Ambiguity]
    unsupported: list[Unsupported]
    unknown: list[UnknownLabel]
    below_threshold: int
    notes: list[str]


@router.post("/recognize", response_model=RecognizeResponse, dependencies=[Depends(require_access)])
async def recognize(
    request: Request,
    photo: UploadFile,
    settings: Settings = Depends(get_settings),
    client: RoboflowClient | None = Depends(get_roboflow_client),
) -> RecognizeResponse:
    if client is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Photo recognition is not set up on this server (no Roboflow key); "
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
        result = recognise(data, client, settings.recognition_confidence, load_label_map())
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
        code = {
            "timeout": status.HTTP_504_GATEWAY_TIMEOUT,
            "rate_limited": status.HTTP_503_SERVICE_UNAVAILABLE,
            "unavailable": status.HTTP_502_BAD_GATEWAY,
            "network": status.HTTP_502_BAD_GATEWAY,
            "auth": status.HTTP_502_BAD_GATEWAY,
            "malformed": status.HTTP_502_BAD_GATEWAY,
        }[exc.kind]
        raise HTTPException(
            code, f"{exc.message}. You can still pick the equipment by hand."
        ) from exc
    m = result.mapped
    notes = [
        "Suggestions only: nothing is added until you confirm.",
        "The model recognises 13 kinds of gym machine. Free weights, mats, bands and balls are "
        "never detected, so a missing detection does not mean the item is absent.",
    ]
    if not m.detections:
        notes.append(
            "No machine was recognised in this photo. Try a closer, well-lit shot or add "
            "the equipment by hand."
        )
    if m.below_threshold:
        notes.append(
            f"{m.below_threshold} low-confidence detection(s) below "
            f"{settings.recognition_confidence:.0%} are not shown."
        )
    return RecognizeResponse(
        provider=ProviderInfo(
            name="roboflow",
            model_id=client.model_id,
            inference_id=result.provider.inference_id,
            latency_ms=result.provider.latency_ms,
        ),
        mapping_version=load_label_map().version,
        confidence_threshold=settings.recognition_confidence,
        image=ImageSize(width=result.prepared.width, height=result.prepared.height),
        detections=m.detections,
        suggestions=m.suggestions,
        ambiguous=m.ambiguous,
        unsupported=m.unsupported,
        unknown=m.unknown,
        below_threshold=m.below_threshold,
        notes=notes,
    )
