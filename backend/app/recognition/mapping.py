"""The versioned label map (label_map.v1.json) and how raw detections become suggestions.

Resolution is a table lookup, never text matching: a label the file does not list is reported
as `unknown`. Detections of the same equipment are merged into one suggestion (the highest
confidence wins, every contributing detection is referenced), so a photo showing two leg press
machines yields one "leg press machine" suggestion. Everything here is pure and offline.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.catalog.schema import Equipment

LABEL_MAP_FILE = Path(__file__).with_name("label_map.v1.json")


class EquipmentLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["equipment"]
    equipment: list[Equipment] = Field(min_length=1)
    note: str | None = None


class AmbiguousLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["ambiguous"]
    candidates: list[Equipment] = Field(min_length=2)
    question: str
    note: str | None = None


class UnsupportedLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["unsupported"]
    reason: str
    note: str | None = None


LabelRule = EquipmentLabel | AmbiguousLabel | UnsupportedLabel


class ModelInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str
    model_id: str
    project_url: str
    task: str
    architecture: str
    license: str
    author: str
    classes_recorded_on: str
    classes: list[str] = Field(min_length=1)


class LabelMap(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    version: int
    comment: str = Field(alias="$comment")
    model: ModelInfo
    labels: dict[str, LabelRule]

    @model_validator(mode="after")
    def _every_class_mapped(self) -> LabelMap:
        missing = set(self.model.classes) - set(self.labels)
        extra = set(self.labels) - set(self.model.classes)
        if missing or extra:
            raise ValueError(f"label map and model classes differ: missing={missing} extra={extra}")
        for rule in self.labels.values():
            items = rule.equipment if rule.kind == "equipment" else []
            items = rule.candidates if rule.kind == "ambiguous" else items
            if Equipment.bodyweight in items:
                raise ValueError("bodyweight is implicit and never a suggestion")
        return self

    def resolve(self, label: str) -> LabelRule | None:
        """Exact label first, then the same label ignoring case and surrounding spaces."""
        rule = self.labels.get(label)
        if rule is not None:
            return rule
        key = label.strip().casefold()
        for name, rule in self.labels.items():
            if name.casefold() == key:
                return rule
        return None


@lru_cache
def load_label_map(path: Path = LABEL_MAP_FILE) -> LabelMap:
    return LabelMap.model_validate(json.loads(path.read_text()))


# --- detections → suggestions -----------------------------------------------------------------


class Box(BaseModel):
    """Centre-based box in the coordinate frame of the image that was sent to the provider."""

    x: float
    y: float
    width: float
    height: float


class Detection(BaseModel):
    id: int
    label: str
    confidence: float = Field(ge=0.0, le=1.0)
    box: Box | None = None  # the vision model may name an item without placing it (#77)
    kind: Literal["equipment", "ambiguous", "unsupported", "unknown"]


class Suggestion(BaseModel):
    """One piece of equipment the photo suggests; the user ticks or removes it."""

    equipment: Equipment
    confidence: float
    detection_ids: list[int]
    labels: list[str]
    note: str | None = None
    # which provider named it (#77): the detector's label map, the vision model, or both
    source: Literal["roboflow", "vision", "both"] = "roboflow"


class Ambiguity(BaseModel):
    detection_id: int
    label: str
    confidence: float
    candidates: list[Equipment]
    question: str
    note: str | None = None


class Unsupported(BaseModel):
    detection_id: int
    label: str
    confidence: float
    reason: str


class UnknownLabel(BaseModel):
    detection_id: int
    label: str
    confidence: float


class Mapped(BaseModel):
    detections: list[Detection]
    suggestions: list[Suggestion]
    ambiguous: list[Ambiguity]
    unsupported: list[Unsupported]
    unknown: list[UnknownLabel]
    below_threshold: int
    # #77: answers of the vision model that named an id outside the vocabulary (dropped), and
    # detector labels dropped because the vision model explained the same box (mode `both`)
    dropped_unknown_ids: int = 0
    superseded: int = 0


class RawDetection(BaseModel):
    """What the provider returns per prediction, after validation (see client.py)."""

    label: str
    confidence: float
    box: Box


def map_detections(raw: list[RawDetection], threshold: float, label_map: LabelMap) -> Mapped:
    """Apply the threshold, resolve every label through the map and merge duplicates."""
    kept = [d for d in raw if d.confidence >= threshold]
    kept.sort(key=lambda d: (-d.confidence, d.label))
    detections: list[Detection] = []
    merged: dict[Equipment, Suggestion] = {}
    ambiguous: list[Ambiguity] = []
    unsupported: list[Unsupported] = []
    unknown: list[UnknownLabel] = []
    for i, d in enumerate(kept, start=1):
        rule = label_map.resolve(d.label)
        kind = rule.kind if rule else "unknown"
        detections.append(
            Detection(id=i, label=d.label, confidence=d.confidence, box=d.box, kind=kind)
        )
        if rule is None:
            unknown.append(UnknownLabel(detection_id=i, label=d.label, confidence=d.confidence))
        elif rule.kind == "equipment":
            for item in rule.equipment:
                s = merged.get(item)
                if s is None:
                    merged[item] = Suggestion(
                        equipment=item,
                        confidence=d.confidence,
                        detection_ids=[i],
                        labels=[d.label],
                        note=rule.note,
                    )
                else:  # several detections of the same thing: one suggestion, best confidence
                    s.confidence = max(s.confidence, d.confidence)
                    s.detection_ids.append(i)
                    if d.label not in s.labels:
                        s.labels.append(d.label)
        elif rule.kind == "ambiguous":
            ambiguous.append(
                Ambiguity(
                    detection_id=i,
                    label=d.label,
                    confidence=d.confidence,
                    candidates=rule.candidates,
                    question=rule.question,
                    note=rule.note,
                )
            )
        else:
            unsupported.append(
                Unsupported(
                    detection_id=i, label=d.label, confidence=d.confidence, reason=rule.reason
                )
            )
    order = list(Equipment)
    suggestions = sorted(merged.values(), key=lambda s: (-s.confidence, order.index(s.equipment)))
    return Mapped(
        detections=detections,
        suggestions=suggestions,
        ambiguous=ambiguous,
        unsupported=unsupported,
        unknown=unknown,
        below_threshold=len(raw) - len(kept),
    )
