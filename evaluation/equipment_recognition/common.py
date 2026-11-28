"""Shared pieces of the equipment-recognition evaluation (#50): paths, manifest schema, hashing.

Both scripts (run_live.py, score.py) are run from `backend/` with `uv run python ../evaluation/...`
so the app package comes from the backend's locked environment; this module puts `backend/` and
this directory on sys.path exactly like evaluation/run_evaluation.py does.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Literal

HARNESS_DIR = Path(__file__).resolve().parent
EVAL_DIR = HARNESS_DIR.parent
ROOT = EVAL_DIR.parent
for p in (str(ROOT / "backend"), str(HARNESS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from app.catalog.schema import Equipment  # noqa: E402

MANIFEST_VERSION = 1
HARNESS_VERSION = 2  # v2 (#77): per-provider records (`providers`) next to the v1 detector keys
Split = Literal["tune", "eval"]
STATUS_LIVE = "live"
STATUS_REPLAY = "replay-synthetic"
PRICING_FILE = HARNESS_DIR / "pricing.json"
MODES = ("roboflow", "vision", "both")


def load_pricing(path: Path = PRICING_FILE) -> dict[str, dict | None]:
    """Model id → {input, output} in USD per 1M tokens, or None when the price is not recorded."""
    return json.loads(path.read_text())["models"]


def cost_usd(
    pricing: dict[str, dict | None], model: str, input_tokens: int | None, output_tokens: int | None
) -> float | None:
    """None when the model has no recorded price or the usage was not recorded; never a guess."""
    price = pricing.get(model)
    if price is None or input_tokens is None or output_tokens is None:
        return None
    return round(
        input_tokens / 1_000_000 * price["input"] + output_tokens / 1_000_000 * price["output"], 6
    )


class ManifestImage(BaseModel):
    """One labelled photo. `file` is relative to the manifest's directory and is the image's key."""

    model_config = ConfigDict(extra="forbid")
    file: str = Field(min_length=1)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    group: str = Field(min_length=1, description="Same physical machine ⇒ same group id.")
    split: Split
    equipment: list[Equipment] = Field(
        default_factory=list, description="Canonical ids of the supported equipment in the photo."
    )
    unsupported_present: list[str] = Field(
        default_factory=list,
        description="Free text: equipment in the photo that the catalog does not model.",
    )
    notes: str | None = None

    @model_validator(mode="after")
    def _no_bodyweight_no_duplicates(self) -> ManifestImage:
        if Equipment.bodyweight in self.equipment:
            raise ValueError(f"{self.file}: bodyweight is implicit and never labelled")
        if len(set(self.equipment)) != len(self.equipment):
            raise ValueError(f"{self.file}: equipment listed twice")
        return self

    @property
    def is_pure_negative(self) -> bool:
        return not self.equipment


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    version: int
    comment: str | None = Field(default=None, alias="$comment")
    images: list[ManifestImage] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_files_and_clean_split(self) -> Manifest:
        if self.version != MANIFEST_VERSION:
            raise ValueError(
                f"manifest version {self.version}; this harness reads {MANIFEST_VERSION}"
            )
        files = [i.file for i in self.images]
        dupes = sorted({f for f in files if files.count(f) > 1})
        if dupes:
            raise ValueError(f"file listed more than once: {dupes}")
        splits: dict[str, set[str]] = {}
        for i in self.images:
            splits.setdefault(i.group, set()).add(i.split)
        leaking = sorted(g for g, s in splits.items() if len(s) > 1)
        if leaking:
            raise ValueError(
                f"group on both sides of the tune/eval split (same machine would be tuned on and "
                f"evaluated): {leaking}"
            )
        return self

    def by_file(self) -> dict[str, ManifestImage]:
        return {i.file: i for i in self.images}


def load_manifest(path: Path) -> Manifest:
    return Manifest.model_validate(json.loads(path.read_text()))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dump_json(obj: object) -> str:
    """The one JSON encoding every file of this harness uses: sorted keys, indent 2, newline."""
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def git_commit() -> str | None:
    """The repository's HEAD commit, for run provenance; None when git is unavailable."""
    import subprocess

    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            cwd=HARNESS_DIR,
            check=True,
        ).stdout.strip()
    except Exception:  # noqa: BLE001 — provenance only
        return None
