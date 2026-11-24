"""Merging the vision model's answer with the Roboflow detector's (#77, mode `both`).

Rules, in order:
- vision suggestions come first and keep their detection ids;
- a Roboflow label that maps to an item the vision model also named merges into that suggestion
  (source `both`, every box referenced, best confidence);
- a Roboflow label that maps to an item the vision model did NOT name becomes a conflict when its
  box covers a vision box (IoU ≥ 0.5) of a different item: one ambiguity question with both
  candidates, the vision suggestion for that box withdrawn; otherwise it is appended as a
  detector-only suggestion, listed after the vision ones and marked as such;
- a Roboflow ambiguous label (lying or seated leg curl) is resolved when the vision model named
  one of its candidates; otherwise the question stays;
- Roboflow unsupported or unknown labels under a vision box are dropped and counted (the vision
  model explained that spot — this is the owner's "lateral raises machine" case); elsewhere they
  are listed as before.
Everything here is pure; boxes are compared in the prepared image's pixel frame both providers use.
"""

from __future__ import annotations

from copy import deepcopy

from app.catalog.schema import Equipment
from app.recognition.mapping import (
    Ambiguity,
    Box,
    Detection,
    Mapped,
    Suggestion,
    UnknownLabel,
    Unsupported,
)

SAME_BOX_IOU = 0.5
DETECTOR_ONLY_NOTE = "Seen by the detector only; the vision model did not name it."


def iou(a: Box | None, b: Box | None) -> float:
    if a is None or b is None:
        return 0.0
    ax0, ay0 = a.x - a.width / 2, a.y - a.height / 2
    bx0, by0 = b.x - b.width / 2, b.y - b.height / 2
    iw = max(0.0, min(ax0 + a.width, bx0 + b.width) - max(ax0, bx0))
    ih = max(0.0, min(ay0 + a.height, by0 + b.height) - max(ay0, by0))
    inter = iw * ih
    union = a.width * a.height + b.width * b.height - inter
    return inter / union if union > 0 else 0.0


def _source_rank(s: Suggestion) -> int:
    return 1 if s.source == "roboflow" else 0


def _sorted(suggestions: list[Suggestion]) -> list[Suggestion]:
    order = list(Equipment)
    return sorted(
        suggestions, key=lambda s: (_source_rank(s), -s.confidence, order.index(s.equipment))
    )


def combine(vision: Mapped | None, roboflow: Mapped | None) -> Mapped:
    if vision is None and roboflow is None:
        raise ValueError("nothing to combine")
    if vision is None:
        return deepcopy(roboflow)  # type: ignore[arg-type]
    if roboflow is None:
        return deepcopy(vision)
    vision, roboflow = deepcopy(vision), deepcopy(roboflow)

    v_dets = {d.id: d for d in vision.detections}
    v_item: dict[int, Equipment] = {}
    suggestions: dict[Equipment, Suggestion] = {}
    for s in vision.suggestions:
        suggestions[s.equipment] = s
        for i in s.detection_ids:
            v_item[i] = s.equipment

    def overlapping(det: Detection) -> Detection | None:
        best, best_iou = None, 0.0
        for v in vision.detections:
            score = iou(det.box, v.box)
            if score >= SAME_BOX_IOU and score > best_iou:
                best, best_iou = v, score
        return best

    r_dets = {d.id: d for d in roboflow.detections}
    # 1. drop unsupported/unknown detector labels that the vision model explained
    superseded = 0
    dropped_ids: set[int] = set()
    for u in [*roboflow.unsupported, *roboflow.unknown]:
        if overlapping(r_dets[u.detection_id]) is not None:
            dropped_ids.add(u.detection_id)
            superseded += 1
    # 2. renumber what is left after the vision detections
    shift: dict[int, int] = {}
    next_id = len(vision.detections) + 1
    for d in roboflow.detections:
        if d.id in dropped_ids:
            continue
        shift[d.id] = next_id
        next_id += 1
    detections: list[Detection] = list(vision.detections)
    for d in roboflow.detections:
        if d.id in shift:
            d.id = shift[d.id]
            detections.append(d)
    kinds = {d.id: d for d in detections}

    ambiguous: list[Ambiguity] = list(vision.ambiguous)
    # 3. detector suggestions: merge, conflict, or append as detector-only
    for s in roboflow.suggestions:
        ids = [shift[i] for i in s.detection_ids if i in shift]
        if not ids:
            continue
        mine = suggestions.get(s.equipment)
        if mine is not None:
            mine.confidence = max(mine.confidence, s.confidence)
            mine.detection_ids.extend(ids)
            mine.labels.extend(x for x in s.labels if x not in mine.labels)
            mine.source = "both"
            continue
        conflict: tuple[Detection, Detection] | None = None
        for rid in ids:
            rdet = kinds[rid]
            vdet = overlapping(rdet)
            if vdet is not None and v_item.get(vdet.id) not in (None, s.equipment):
                conflict = (vdet, rdet)
                break
        if conflict is None:
            suggestions[s.equipment] = Suggestion(
                equipment=s.equipment,
                confidence=s.confidence,
                detection_ids=ids,
                labels=list(s.labels),
                note=DETECTOR_ONLY_NOTE,
                source="roboflow",
            )
            continue
        vdet, rdet = conflict
        item = v_item[vdet.id]
        ambiguous.append(
            Ambiguity(
                detection_id=vdet.id,
                label=f"{vdet.label} / {rdet.label}",
                confidence=max(vdet.confidence, rdet.confidence),
                candidates=[item, s.equipment],
                question=(
                    f"The vision model sees a {vdet.label.lower()} here and the detector a "
                    f"{rdet.label.lower()}. Which is it?"
                ),
                note="Two models disagree about the same spot; nothing is added until you choose.",
            )
        )
        v_dets[vdet.id].kind = "ambiguous"
        for rid in ids:
            kinds[rid].kind = "ambiguous"
        withdrawn = suggestions[item]
        withdrawn.detection_ids = [i for i in withdrawn.detection_ids if i != vdet.id]
        if not withdrawn.detection_ids:
            del suggestions[item]
    # 4. detector ambiguities: resolved by the vision model, or kept
    for a in roboflow.ambiguous:
        if a.detection_id not in shift:
            continue
        new_id = shift[a.detection_id]
        named = [c for c in a.candidates if c in suggestions]
        if named:
            mine = suggestions[named[0]]
            mine.detection_ids.append(new_id)
            if a.label not in mine.labels:
                mine.labels.append(a.label)
            mine.source = "both"
            kinds[new_id].kind = "equipment"
            continue
        a.detection_id = new_id
        ambiguous.append(a)
    unsupported: list[Unsupported] = list(vision.unsupported)
    unknown: list[UnknownLabel] = list(vision.unknown)
    for u in roboflow.unsupported:
        if u.detection_id in shift:
            u.detection_id = shift[u.detection_id]
            unsupported.append(u)
    for u in roboflow.unknown:
        if u.detection_id in shift:
            u.detection_id = shift[u.detection_id]
            unknown.append(u)
    return Mapped(
        detections=detections,
        suggestions=_sorted(list(suggestions.values())),
        ambiguous=ambiguous,
        unsupported=unsupported,
        unknown=unknown,
        below_threshold=vision.below_threshold + roboflow.below_threshold,
        dropped_unknown_ids=vision.dropped_unknown_ids + roboflow.dropped_unknown_ids,
        superseded=superseded,
    )
