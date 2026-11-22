"""Issue #46: the rule-based annotation layer behind data/sample/annotations.v1.json."""

import json

from app.catalog.annotate import (
    ANNOTATIONS_FILE,
    MACHINE_ITEMS,
    build_annotations,
    needs_bench,
    needs_mat,
    propose,
    propose_equipment,
    propose_pattern,
    propose_tags,
    stats,
)
from app.catalog.importer import CATALOG_FILE
from app.catalog.schema import Equipment, Pattern, Tag


def _ex(name: str, steps: list[str], **kw) -> dict:
    base = {
        "id": name.replace(" ", "_"),
        "name": name,
        "equipment": "body only",
        "category": "strength",
        "force": "push",
        "mechanic": "compound",
        "level": "beginner",
        "primaryMuscles": ["chest"],
        "secondaryMuscles": [],
        "instructions": steps,
        "images": [f"{name}/0.jpg", f"{name}/1.jpg"],
    }
    base.update(kw)
    return base


# ---- the mat and bench rules (docs/dataset-and-scope.md) ----


def test_mat_rule_lying_and_kneeling_floor_work_but_not_hands_and_feet() -> None:
    assert needs_mat(_ex("Crunch", ["Lie flat on your back on the floor with knees bent."]))
    assert needs_mat(_ex("Quad Stretch", ["Kneel on the floor and hold one foot."]))
    assert needs_mat(_ex("Hip Thrust", ["Begin seated on the ground with a bench behind you."]))
    assert not needs_mat(_ex("Pushups", ["Lie on the floor face down and place your hands."]))
    assert not needs_mat(_ex("Plank", ["Get into a prone position on the floor on your elbows."]))
    # lying on a bench or a ball is not floor work; what the feet rest on does not count
    assert not needs_mat(_ex("Bench Press", ["Lie back on a flat bench holding two dumbbells."]))
    assert needs_mat(_ex("Leg Curl", ["Lay on your back on the floor with your feet on the ball."]))
    # the bar "lying on your chest" is not the athlete lying down
    assert not needs_mat(_ex("Press", ["Lift the barbell keeping it lying on your chest."]))


def test_bench_rule_title_or_starting_position_but_not_an_optional_alternative() -> None:
    assert needs_bench(_ex("Incline Curl", ["Sit on an incline bench."]))
    assert needs_bench(_ex("Dips", ["Place your hands on the edge of a bench behind you."]))
    assert not needs_bench(
        _ex("Crunch", ["Lie on the floor with your feet on the ground, or resting on a bench."])
    )
    assert not needs_bench(
        _ex("Press", ["Sit on a bench or stand up straight holding a dumbbell."])
    )
    assert not needs_bench(_ex("Row", ["Pull up.", "Tip: this should resemble a bench press."]))


# ---- equipment ----


def test_equipment_source_value_text_items_and_unsupported_implements() -> None:
    eq, rules, flags = propose_equipment(_ex("Pullups", ["Grab the pull-up bar."]))
    assert eq == [Equipment.pull_up_bar] and "text:pull_up_bar" in rules and not flags
    eq, _, flags = propose_equipment(
        _ex(
            "Dumbbell Bench Press",
            ["Lie on a flat bench with a dumbbell in each hand."],
            equipment="dumbbell",
        )
    )
    assert eq == [Equipment.dumbbells, Equipment.bench] and not flags
    _, _, flags = propose_equipment(
        _ex("Squat with Chains", ["Hang chains from the bar."], equipment="barbell")
    )
    assert any("Chains" in f and "reviewed" in f for f in flags)
    # #53: a known implement that only a reviewed entry may require is flagged, not proposed
    eq, _, flags = propose_equipment(
        _ex("Push", ["Push the sled across the turf."], equipment="other")
    )
    assert eq == [] and "implement needs a reviewed annotation: sled" in flags
    # … but a box that a bench already serves is not a plyo box
    eq, _, flags = propose_equipment(_ex("Box Step-Up", ["Step up onto the box, then down."]))
    assert eq == [Equipment.bench] and not flags
    _, _, flags = propose_equipment(
        _ex("Cable Row", ["Sit at the cable station."], equipment="cable")
    )
    assert flags == ["source equipment 'cable' is not in the model"]
    _, _, flags = propose_equipment(
        _ex("Parallel Bar Dip", ["Hold the parallel bars."], equipment="other")
    )
    assert any("dip station" in f for f in flags)
    _, _, flags = propose_equipment(
        _ex("Lying Hamstring", ["Have a partner push your leg."], equipment="other")
    )
    assert "needs a partner" in flags
    eq, _, flags = propose_equipment(
        _ex("Deadlift with Bands", ["Loop bands over the bar."], equipment="barbell")
    )
    assert eq == [Equipment.barbell, Equipment.bands] and not flags
    eq, rules, flags = propose_equipment(
        _ex("Chair Stretch", ["Sit in a chair and lean."], equipment="other")
    )
    assert eq == [Equipment.bench] and "chair_as_bench" in rules and not flags
    eq, rules, _ = propose_equipment(
        _ex("Arm Circles", ["Stand and circle your arms."], equipment=None)
    )
    assert eq == [] and "null_equipment_as_bodyweight" in rules


# ---- pattern ----


def test_pattern_rules_resolve_or_flag() -> None:
    assert (
        propose_pattern(_ex("Goblet Squat", [], primaryMuscles=["quadriceps"]))[0] == Pattern.squat
    )
    assert (
        propose_pattern(_ex("Split Squat", [], primaryMuscles=["quadriceps"]))[0] == Pattern.lunge
    )
    assert (
        propose_pattern(_ex("Romanian Deadlift", [], primaryMuscles=["hamstrings"]))[0]
        == Pattern.hinge
    )
    assert propose_pattern(_ex("Chin-Up", [], primaryMuscles=["lats"]))[0] == Pattern.pull_vertical
    assert (
        propose_pattern(_ex("Bent Over Row", [], primaryMuscles=["middle back"]))[0]
        == Pattern.pull_horizontal
    )
    assert (
        propose_pattern(_ex("Upright Barbell Row", [], primaryMuscles=["traps"]))[0]
        == Pattern.shoulders
    )
    assert (
        propose_pattern(_ex("Hamstring Stretch", [], category="stretching"))[0] == Pattern.mobility
    )
    assert propose_pattern(_ex("Box Jump", [], category="plyometrics"))[0] == Pattern.conditioning
    assert (
        propose_pattern(_ex("Close-Grip Bench Press", [], primaryMuscles=["triceps"]))[0]
        == Pattern.push_horizontal
    )
    pattern, _, flags = propose_pattern(_ex("Squat to Press", [], primaryMuscles=["shoulders"]))
    assert pattern is None and flags and flags[0].startswith("several patterns match")
    pattern, _, flags = propose_pattern(_ex("Mystery Move", [], primaryMuscles=["glutes"]))
    assert pattern is None and flags == ["no pattern rule matched"]
    # #53: neck strength work is its own accessory pattern; a neck stretch stays mobility
    assert propose_pattern(_ex("Neck Curl", [], primaryMuscles=["neck"]))[0] == Pattern.neck
    stretch = _ex("Side Neck Stretch", [], primaryMuscles=["neck"], category="stretching")
    assert propose_pattern(stretch)[0] == Pattern.mobility


# ---- tags ----


def test_tag_rules() -> None:
    tags, _ = propose_tags(_ex("Shoulder Press", ["Press up."]), Pattern.push_vertical, [])
    assert tags == [Tag.overhead]
    tags, _ = propose_tags(_ex("Crunch", ["Lie on the floor."]), Pattern.core, [Equipment.mat])
    assert tags == [Tag.floor, Tag.spinal_flexion]
    tags, _ = propose_tags(_ex("Russian Twist", ["Sit."]), Pattern.core, [])
    assert Tag.rotation in tags
    tags, _ = propose_tags(_ex("Walking Lunge", ["Step forward."]), Pattern.lunge, [])
    assert tags == [Tag.single_leg]
    tags, _ = propose_tags(_ex("Handstand Push-Ups", ["Kick up."]), Pattern.push_vertical, [])
    assert set(tags) == {Tag.overhead, Tag.inverted}
    tags, _ = propose_tags(_ex("Stiff-Legged Deadlift", ["Bend at the hips."]), Pattern.hinge, [])
    assert tags == [Tag.bent_over]
    tags, _ = propose_tags(
        _ex("Box Jump", ["Jump onto the box."], category="plyometrics"), Pattern.conditioning, []
    )
    assert tags == [Tag.jump]
    # a shoulder "external rotation" is not trunk rotation; "do not jump" text is not a jump
    tags, _ = propose_tags(_ex("External Rotation", ["Rotate the arm."]), Pattern.shoulders, [])
    assert Tag.rotation not in tags
    tags, _ = propose_tags(
        _ex("Dumbbell Clean", ["Violently jump upward to accelerate."]), Pattern.hinge, []
    )
    assert Tag.jump not in tags


# ---- whole entries and the file ----


def test_propose_flags_missing_data_and_out_of_scope_modalities() -> None:
    assert (
        propose(
            _ex("Snatch", ["Pull."], category="olympic weightlifting", equipment="barbell"), True
        )["status"]
        == "flagged"
    )
    assert propose(_ex("Bicycling", ["Ride."], category="cardio"), True)["status"] == "flagged"
    no_steps = propose(_ex("Side Bridge", []), True)
    assert no_steps["status"] == "flagged" and "no instructions" in no_steps["reasons"][0]
    assert (
        "photos" in propose(_ex("Halo", ["Circle."], equipment="kettlebells"), False)["reasons"][0]
    )
    ok = propose(
        _ex(
            "Goblet Squat",
            ["Hold a kettlebell at your chest and squat."],
            equipment="kettlebells",
            primaryMuscles=["quadriceps"],
        ),
        True,
    )
    assert (
        ok["status"] == "auto" and ok["equipment"] == ["kettlebells"] and ok["pattern"] == "squat"
    )


def test_build_annotations_keeps_reviewed_entries_verbatim() -> None:
    source = [
        _ex("Kept", ["Lie on the floor."], primaryMuscles=["abdominals"]),
        _ex("New Crunch", ["Lie on the floor."], primaryMuscles=["abdominals"]),
    ]
    previous = {
        "entries": {
            "Kept": {
                "equipment": [],
                "pattern": "arms",
                "tags": ["jump"],
                "source": "reviewed",
                "status": "reviewed",
            },
            "New_Crunch": {
                "equipment": [],
                "pattern": "arms",
                "tags": [],
                "source": "x",
                "status": "auto",
            },
        }
    }
    doc = build_annotations(source, {"Kept", "New_Crunch"}, previous)
    assert doc["version"] == 1 and doc["entries"]["Kept"]["pattern"] == "arms"  # untouched
    assert doc["entries"]["New_Crunch"]["status"] == "auto"  # recomputed, not copied
    assert doc["entries"]["New_Crunch"]["pattern"] == "core"
    assert doc["counts"] == {"auto": 1, "reviewed": 1}


def test_committed_annotations_are_consistent_with_catalog_and_reproduce_reviewed() -> None:
    doc = json.loads(ANNOTATIONS_FILE.read_text())
    assert doc["version"] == 1 and doc["rules_version"]
    assert set(doc["counts"]) == {"auto", "flagged", "reviewed"}
    assert (
        sum(doc["counts"].values()) == len(doc["entries"]) == 876
    )  # one entry per source exercise
    catalog_ids = {e["id"] for e in json.loads(CATALOG_FILE.read_text())["exercises"]}
    importable = {sid for sid, e in doc["entries"].items() if e["status"] in ("reviewed", "auto")}
    assert importable == catalog_ids
    for sid, e in doc["entries"].items():
        assert e["status"] in ("reviewed", "auto", "flagged"), sid
        assert (e["status"] == "flagged") == bool(e.get("reasons")), sid
        assert e["source"], sid


def test_rules_reproduce_most_reviewed_entries_on_the_real_source(tmp_path) -> None:
    """Rebuild the source entries of the 95 reviewed exercises from the committed catalog
    (name, muscles, instructions, category, force are copied verbatim) and score the rules."""
    catalog = json.loads(CATALOG_FILE.read_text())["exercises"]
    doc = json.loads(ANNOTATIONS_FILE.read_text())
    # #50: the machine entries are reviewed *because* the rules cannot propose a machine (cable
    # and machine sources are always flagged), so they are left out of this agreement measure;
    # so are the #53 entries (source "reviewed:#53"), which the rules flagged by design
    reviewed = {
        sid
        for sid, e in doc["entries"].items()
        if e["status"] == "reviewed"
        and e["source"] == "reviewed"
        and not set(e["equipment"]) & {m.value for m in MACHINE_ITEMS}
    }
    assert sum(1 for e in doc["entries"].values() if e["source"] == "reviewed:#53") == 195
    source_equipment = {
        "dumbbells": "dumbbell",
        "kettlebells": "kettlebells",
        "barbell": "barbell",
        "bands": "bands",
    }
    source = []
    for ex in catalog:
        if ex["id"] not in reviewed:
            continue
        implied = next(
            (source_equipment[i] for i in ex["equipment"] if i in source_equipment), "body only"
        )
        source.append(
            {
                "id": ex["id"],
                "name": ex["name"],
                "equipment": implied,
                "category": ex["category"],
                "force": ex["force"],
                "mechanic": ex["mechanic"],
                "level": ex["level"],
                "primaryMuscles": ex["primary_muscles"],
                "secondaryMuscles": ex["secondary_muscles"],
                "instructions": ex["instructions"],
                "images": ["a", "b"],
            }
        )
    result = stats(source, doc)
    assert result["reviewed"] == 95
    assert result["agree"]["all"] >= 85
    assert result["agree"]["would_flag"] <= 8
