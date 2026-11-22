"""Thin client for Roboflow hosted object detection (serverless API).

Wire format, from the endpoint's OpenAPI description (https://serverless.roboflow.com/openapi.json,
checked 2026-11-21) and the Universe code snippet (`inference_sdk` with
`api_key_transport="header"`):

    POST {api_url}/{project}/{version}?confidence=<0..1>
    Authorization: Bearer <api key>            (header transport; nothing in the URL)
    Content-Type: application/x-www-form-urlencoded
    <body: the image as a base64 string>

    200 → {"predictions": [{"x", "y", "width", "height", "confidence", "class", "class_id",
           "detection_id"?}], "image": {"width", "height"}, "time"?, "inference_id"?}

The official `inference-sdk` speaks exactly this; it is not a dependency because it pulls OpenCV,
NumPy and supervision for one HTTP call. Credentials and image bytes are never logged.
"""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.recognition.mapping import Box, RawDetection

ProviderErrorKind = Literal[
    "auth", "rate_limited", "timeout", "unavailable", "malformed", "network"
]


class ProviderError(Exception):
    def __init__(self, kind: ProviderErrorKind, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status


class _Prediction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    x: float
    y: float
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    confidence: float = Field(ge=0.0, le=1.0)
    label: str = Field(alias="class", min_length=1)


class _Image(BaseModel):
    model_config = ConfigDict(extra="ignore")
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore")
    predictions: list[_Prediction]
    image: _Image | list[_Image]
    time: float | None = None
    inference_id: str | None = None


@dataclass
class ProviderResult:
    detections: list[RawDetection]
    image_width: int
    image_height: int
    latency_ms: int
    inference_id: str | None
    provider_time_s: float | None
    raw: dict  # the validated provider body, for the live evaluation's record


class RoboflowClient:
    def __init__(
        self,
        api_url: str,
        api_key: str,
        model_id: str,
        timeout_seconds: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self.model_id = model_id.strip("/")
        self._key = api_key
        self._timeout = timeout_seconds
        self._transport = transport

    def detect(self, jpeg: bytes, confidence: float) -> ProviderResult:
        url = f"{self.api_url}/{self.model_id}"
        headers = {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as http:
                res = http.post(
                    url,
                    params={"confidence": f"{confidence:.3f}", "format": "json"},
                    headers=headers,
                    content=base64.b64encode(jpeg),
                )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "timeout", "The recognition service did not answer in time"
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError("network", "The recognition service could not be reached") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        if res.status_code in (401, 403):
            raise ProviderError(
                "auth", "The recognition service rejected the server's credentials", res.status_code
            )
        if res.status_code == 429:
            raise ProviderError(
                "rate_limited", "The recognition service is busy; try again shortly", 429
            )
        if res.status_code >= 500:
            raise ProviderError(
                "unavailable", "The recognition service is unavailable", res.status_code
            )
        if res.status_code != 200:
            raise ProviderError(
                "malformed",
                f"The recognition service answered unexpectedly (HTTP {res.status_code})",
                res.status_code,
            )
        try:
            body = _Response.model_validate_json(res.content)
        except ValidationError as exc:
            raise ProviderError(
                "malformed", "The recognition service sent an unreadable answer"
            ) from exc
        image = body.image[0] if isinstance(body.image, list) else body.image
        detections = [
            RawDetection(
                label=p.label,
                confidence=p.confidence,
                box=Box(x=p.x, y=p.y, width=p.width, height=p.height),
            )
            for p in body.predictions
        ]
        return ProviderResult(
            detections=detections,
            image_width=image.width,
            image_height=image.height,
            latency_ms=latency_ms,
            inference_id=body.inference_id,
            provider_time_s=body.time,
            raw=body.model_dump(by_alias=True),
        )
