"""Body areas a user can rest (#87): the one place that maps an area to the catalog's
`primary_muscles` strings.

The plan form and the profile offer twelve plain-words areas; the planner excludes every exercise
whose **primary** muscles touch an excluded area (secondary muscles would empty most locations:
nearly everything works the core or the shoulders a little). The frontend reads this list from
`GET /api/exercises`, so no muscle string is ever hard-coded outside this module. The independent
evaluation validator transcribes the same table by hand; a test cross-checks the two.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from pydantic import BaseModel


class BodyArea(StrEnum):
    neck = "neck"
    shoulders = "shoulders"
    chest = "chest"
    upper_back = "upper_back"
    lower_back = "lower_back"
    core = "core"
    arms = "arms"
    hips = "hips"
    quads = "quads"
    hamstrings = "hamstrings"
    glutes = "glutes"
    calves = "calves"


BODY_AREA_LABELS: dict[BodyArea, str] = {
    BodyArea.neck: "Neck",
    BodyArea.shoulders: "Shoulders",
    BodyArea.chest: "Chest",
    BodyArea.upper_back: "Upper back",
    BodyArea.lower_back: "Lower back",
    BodyArea.core: "Core",
    BodyArea.arms: "Arms",
    BodyArea.hips: "Hips",
    BodyArea.quads: "Quads",
    BodyArea.hamstrings: "Hamstrings",
    BodyArea.glutes: "Glutes",
    BodyArea.calves: "Calves",
}

# Every `primary_muscles` string the catalog uses appears in exactly one area (tested).
BODY_AREA_MUSCLES: dict[BodyArea, frozenset[str]] = {
    BodyArea.neck: frozenset({"neck"}),
    BodyArea.shoulders: frozenset({"shoulders"}),
    BodyArea.chest: frozenset({"chest"}),
    BodyArea.upper_back: frozenset({"middle back", "lats", "traps"}),
    BodyArea.lower_back: frozenset({"lower back"}),
    BodyArea.core: frozenset({"abdominals"}),
    BodyArea.arms: frozenset({"biceps", "triceps", "forearms"}),
    BodyArea.hips: frozenset({"adductors", "abductors"}),
    BodyArea.quads: frozenset({"quadriceps"}),
    BodyArea.hamstrings: frozenset({"hamstrings"}),
    BodyArea.glutes: frozenset({"glutes"}),
    BodyArea.calves: frozenset({"calves"}),
}


class BodyAreaOut(BaseModel):
    """One entry of the list the API serves: id, label and the muscles it stands for."""

    id: BodyArea
    label: str
    muscles: list[str]


def body_area_options() -> list[BodyAreaOut]:
    return [
        BodyAreaOut(id=area, label=BODY_AREA_LABELS[area], muscles=sorted(BODY_AREA_MUSCLES[area]))
        for area in BodyArea
    ]


def muscles_for(areas: Iterable[BodyArea]) -> frozenset[str]:
    """The primary-muscle strings the given areas cover (empty for no areas)."""
    out: set[str] = set()
    for area in areas:
        out |= BODY_AREA_MUSCLES[BodyArea(area)]
    return frozenset(out)


def areas_hit(primary_muscles: Iterable[str], areas: Iterable[BodyArea]) -> list[BodyArea]:
    """Which of `areas` an exercise with these primary muscles works, in enum order."""
    muscles = set(primary_muscles)
    wanted = {BodyArea(a) for a in areas}
    return [a for a in BodyArea if a in wanted and muscles & BODY_AREA_MUSCLES[a]]
