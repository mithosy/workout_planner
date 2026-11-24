from fastapi.testclient import TestClient


def _loc(client: TestClient, equipment: list[str]) -> int:
    return client.post(
        "/api/locations", json={"name": f"L-{'-'.join(equipment) or 'bw'}", "equipment": equipment}
    ).json()["id"]


def test_generate_returns_rule_compliant_plan(client: TestClient) -> None:
    loc = _loc(client, ["dumbbells", "mat"])
    res = client.post(
        "/api/workouts/generate", json={"location_id": loc, "minutes": 30, "level": "beginner"}
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "plan" and body["validator"]["passed"] is True
    assert body["requested_mode"] == "rules" and body["actual_mode"] == "rules"
    assert all(set(e["equipment"]) <= {"dumbbells", "mat"} for e in body["plan"]["exercises"])
    assert body["plan"]["time"]["total_seconds"] <= 30 * 60
    assert body["explanation"]


def test_generate_uses_the_imported_equipment(client: TestClient) -> None:
    """#44: a location with kettlebells (or a barbell, or bands) gets those exercises planned."""
    for item in ("kettlebells", "barbell", "bands"):
        loc = _loc(client, [item, "bench", "mat"])
        res = client.post(
            "/api/workouts/generate",
            json={"location_id": loc, "minutes": 45, "level": "intermediate", "seed": 3},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["status"] == "plan" and body["validator"]["passed"] is True
        chosen = body["plan"]["exercises"]
        assert all(set(e["equipment"]) <= {item, "bench", "mat"} for e in chosen)
        assert any(item in e["equipment"] for e in chosen), f"no {item} exercise was picked"


def test_generate_no_plan_is_explicit(client: TestClient) -> None:
    loc = _loc(client, [])
    res = client.post(
        "/api/workouts/generate", json={"location_id": loc, "minutes": 10, "level": "beginner"}
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "no_plan" and body["plan"] is None
    assert body["no_plan"]["reason_code"] == "time_budget_too_small"


def test_generate_validation_errors(client: TestClient) -> None:
    loc = _loc(client, [])
    base = {"location_id": loc, "minutes": 30, "level": "beginner"}
    assert (
        client.post("/api/workouts/generate", json={**base, "location_id": 999}).status_code == 404
    )
    assert client.post("/api/workouts/generate", json={**base, "minutes": 5}).status_code == 422
    assert (
        client.post("/api/workouts/generate", json={**base, "level": "expert"}).status_code == 422
    )
    assert (
        client.post(
            "/api/workouts/generate", json={**base, "excluded_tags": ["cardio"]}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/workouts/generate", json={**base, "excluded_exercise_ids": ["Nope"]}
        ).status_code
        == 422
    )
    assert client.post("/api/workouts/generate", json={**base, "extra": 1}).status_code == 422


def test_hybrid_mode_without_a_key_falls_back_to_rules(client: TestClient) -> None:
    loc = _loc(client, ["dumbbells"])
    body = client.post(
        "/api/workouts/generate",
        json={"location_id": loc, "minutes": 30, "level": "intermediate", "mode": "hybrid"},
    ).json()
    assert body["requested_mode"] == "hybrid" and body["actual_mode"] == "rules_fallback"
    assert body["ai"]["status"] == "fallback" and body["ai"]["fallback_reason"] == "no_key"
    assert body["status"] == "plan" and body["validator"]["passed"]


def test_generate_is_gated_since_locations_are_owned(gated_client: TestClient) -> None:
    # #72: the location belongs to a user, so generation needs the signed-in cookie
    res = gated_client.post(
        "/api/workouts/generate", json={"location_id": 1, "minutes": 30, "level": "beginner"}
    )
    assert res.status_code == 401
