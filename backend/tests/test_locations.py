from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_client


def test_create_list_update_delete(client: TestClient) -> None:
    res = client.post("/api/locations", json={"name": "  Home  ", "equipment": ["mat"]})
    assert res.status_code == 201, res.text
    home = res.json()
    assert home["name"] == "Home" and home["equipment"] == ["mat"]

    assert [loc["name"] for loc in client.get("/api/locations").json()] == ["Home"]

    res = client.put(
        f"/api/locations/{home['id']}",
        json={"name": "Home", "equipment": ["bench", "dumbbells", "bodyweight", "dumbbells"]},
    )
    assert res.status_code == 200
    assert res.json()["equipment"] == ["dumbbells", "bench"]  # bodyweight implicit; enum order

    assert client.delete(f"/api/locations/{home['id']}").status_code == 204
    assert client.get("/api/locations").json() == []


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Gym", "equipment": ["barbell"]},
        {"name": "   ", "equipment": []},
        {"name": "x" * 81, "equipment": []},
        {"name": "Gym", "equipment": "dumbbells"},
        {"name": "Gym", "equipment": [], "photo": "cat.jpg"},
        {"equipment": []},
    ],
)
def test_invalid_payloads_rejected(client: TestClient, payload: dict) -> None:
    res = client.post("/api/locations", json=payload)
    assert res.status_code == 422
    assert "detail" in res.json()


def test_duplicate_name_conflict_and_not_found(client: TestClient) -> None:
    assert client.post("/api/locations", json={"name": "Gym"}).status_code == 201
    other = client.post("/api/locations", json={"name": "Park"}).json()
    assert client.post("/api/locations", json={"name": "Gym"}).status_code == 409
    assert client.put(f"/api/locations/{other['id']}", json={"name": "Gym"}).status_code == 409
    assert client.put("/api/locations/999", json={"name": "Nope"}).status_code == 404
    assert client.delete("/api/locations/999").status_code == 404


def test_locations_persist_across_backend_restart(tmp_path: Path, monkeypatch) -> None:
    db = tmp_path / "persist.db"
    with make_client(db, monkeypatch) as first:
        first.post("/api/locations", json={"name": "Home", "equipment": ["dumbbells", "mat"]})
    with make_client(db, monkeypatch) as second:  # fresh app process, same file
        locs = second.get("/api/locations").json()
    assert [(loc["name"], loc["equipment"]) for loc in locs] == [("Home", ["dumbbells", "mat"])]
