"""Pydantic schema for the curated catalog. Every planner input must pass through these types."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# brief §3 suggested 30-60 and #44 raised the cap to 100; #46 removed the upper bound: every
# suitable source exercise is imported. The minimum only guards against a truncated file.
CATALOG_MIN = 30


class Equipment(StrEnum):
    bodyweight = "bodyweight"  # always available; never listed as a requirement
    dumbbells = "dumbbells"
    bench = "bench"
    mat = "mat"
    kettlebells = "kettlebells"  # #44: one or two kettlebells
    barbell = (
        "barbell"  # #44: a bar with plates (and a rack where the source starts at the shoulders)
    )
    bands = "bands"  # #44: resistance bands (some entries anchor them to a post or bench)
    pull_up_bar = "pull_up_bar"  # #46: a bar to hang from (doorway bar, rack, playground)
    medicine_ball = "medicine_ball"  # #46
    exercise_ball = "exercise_ball"  # #46: stability / swiss ball
    ez_curl_bar = "ez_curl_bar"  # #46: an E-Z curl bar with plates
    foam_roller = "foam_roller"  # #46: self-myofascial release (mobility entries only)


class Level(StrEnum):
    beginner = "beginner"
    intermediate = "intermediate"
    expert = "expert"  # catalog-only; users are beginner or intermediate


class Pattern(StrEnum):
    squat = "squat"
    lunge = "lunge"
    hinge = "hinge"
    push_horizontal = "push_horizontal"
    push_vertical = "push_vertical"
    pull_horizontal = "pull_horizontal"
    pull_vertical = "pull_vertical"  # #46: pull-ups, chin-ups (needs a pull-up bar)
    core = "core"
    arms = "arms"
    shoulders = "shoulders"
    calves = "calves"
    conditioning = "conditioning"
    mobility = "mobility"


class Tag(StrEnum):
    overhead = "overhead"
    jump = "jump"
    floor = "floor"
    spinal_flexion = "spinal_flexion"
    rotation = "rotation"
    single_leg = "single_leg"
    inverted = "inverted"
    bent_over = "bent_over"


def _unique(values: list) -> list:
    if len(set(values)) != len(values):
        raise ValueError("duplicate entries")
    return values


class CatalogExercise(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,79}$")
    name: str = Field(min_length=1, max_length=120)
    level: Level
    equipment: list[Equipment] = Field(description="Required items; bodyweight is implicit")
    pattern: Pattern
    tags: list[Tag]
    primary_muscles: list[str]
    secondary_muscles: list[str]
    category: str = Field(min_length=1, max_length=40)
    mechanic: str | None = None
    force: str | None = None
    instructions: list[str] = Field(min_length=1)
    source_id: str = Field(min_length=1)

    @field_validator("equipment")
    @classmethod
    def _equipment_rules(cls, v: list[Equipment]) -> list[Equipment]:
        if Equipment.bodyweight in v:
            raise ValueError("bodyweight is implicit and must not be listed as required")
        return _unique(v)

    @field_validator("tags")
    @classmethod
    def _tags_unique(cls, v: list[Tag]) -> list[Tag]:
        return _unique(v)

    @field_validator("instructions")
    @classmethod
    def _instructions_nonblank(cls, v: list[str]) -> list[str]:
        if any(not s.strip() for s in v):
            raise ValueError("blank instruction step")
        return v


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository: str
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    file: str
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    license: str
    imported_at: str
    selection_file: str
    count: int


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provenance: Provenance
    exercises: list[CatalogExercise]

    @model_validator(mode="after")
    def _integrity(self) -> "Catalog":
        ids = [e.id for e in self.exercises]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate exercise ids")
        if ids != sorted(ids):
            raise ValueError("exercises must be sorted by id for reproducible diffs")
        if len(ids) < CATALOG_MIN:
            raise ValueError(f"catalog must contain at least {CATALOG_MIN} exercises")
        if self.provenance.count != len(ids):
            raise ValueError("provenance.count does not match")
        return self

    def by_id(self) -> dict[str, CatalogExercise]:
        return {e.id: e for e in self.exercises}
