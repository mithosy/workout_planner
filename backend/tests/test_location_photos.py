"""Location photos (#62): upload, thumbnail, cover rules, limits, gate and cascade."""

from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.routes import location_photos
from tests.conftest import TEST_ADMIN, sign_in


def _photo(fmt: str = "JPEG", size: tuple[int, int] = (320, 240), color=(90, 120, 90)) -> bytes:
    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    img.save(out, format=fmt)
    return out.getvalue()


def _location(client: TestClient, name: str = "Home") -> int:
    res = client.post("/api/locations", json={"name": name, "equipment": ["mat"]})
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _upload(client: TestClient, location_id: int, data: bytes | None = None, **fields):
    return client.post(
        f"/api/locations/{location_id}/photos",
        files={"photo": ("room.jpg", _photo() if data is None else data, "image/jpeg")},
        data=fields,
    )


# ---- upload, listing, thumbnail -----------------------------------------------------------


def test_upload_lists_and_serves_both_sizes(client: TestClient) -> None:
    loc = _location(client)
    assert client.get("/api/locations").json()[0]["photo_count"] == 0

    res = _upload(client, loc, _photo(size=(1600, 1200)))
    assert res.status_code == 201, res.text
    photo = res.json()
    assert photo["source"] == "upload" and photo["caption_items"] == []
    assert photo["is_cover"] is True  # the first photo becomes the cover
    assert (photo["width"], photo["height"]) == (1024, 768)  # long side downsized to 1024

    listed = client.get(f"/api/locations/{loc}/photos").json()
    assert [p["id"] for p in listed] == [photo["id"]]

    full = client.get(f"/api/locations/{loc}/photos/{photo['id']}/image")
    assert full.status_code == 200 and full.headers["content-type"] == "image/jpeg"
    assert "private" in full.headers["cache-control"]
    assert Image.open(io.BytesIO(full.content)).size == (1024, 768)
    thumb = client.get(f"/api/locations/{loc}/photos/{photo['id']}/image?size=thumb")
    assert Image.open(io.BytesIO(thumb.content)).size == (256, 256)  # square, centre-cropped
    assert full.headers["etag"] != thumb.headers["etag"]

    loc_out = client.get("/api/locations").json()[0]
    assert loc_out["cover_photo_id"] == photo["id"] and loc_out["photo_count"] == 1


def test_exif_is_stripped_and_orientation_applied(client: TestClient) -> None:
    img = Image.new("RGB", (400, 200), (10, 20, 30))
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90° clockwise on display
    exif[0x8825] = {1: "N"}  # a GPS block that must not survive
    out = io.BytesIO()
    img.save(out, format="JPEG", exif=exif.tobytes())
    loc = _location(client)
    photo = _upload(client, loc, out.getvalue()).json()
    assert (photo["width"], photo["height"]) == (200, 400)  # orientation baked in
    stored = client.get(f"/api/locations/{loc}/photos/{photo['id']}/image").content
    assert Image.open(io.BytesIO(stored)).getexif() == {}


def test_recognition_photo_keeps_caption_and_boxes(client: TestClient) -> None:
    loc = _location(client)
    boxes = [
        {
            "id": 1,
            "label": "Lat Pull Down",
            "kind": "equipment",
            "confidence": 0.91,
            "x": 160,
            "y": 120,
            "width": 100,
            "height": 160,
        }
    ]
    res = _upload(
        client,
        loc,
        source="recognition",
        caption_items="lat_pulldown_machine,bodyweight,lat_pulldown_machine",
        detections=json.dumps(boxes),
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["source"] == "recognition"
    assert body["caption_items"] == ["lat_pulldown_machine"]  # bodyweight dropped, deduplicated
    assert body["detections"] == boxes


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"caption_items": "cable"}, 422),  # not an equipment code
        ({"detections": "not json"}, 422),
        ({"detections": json.dumps([{"id": 1}])}, 422),  # incomplete box
        ({"source": "camera"}, 422),  # unknown source
    ],
)
def test_bad_metadata_is_refused(client: TestClient, fields: dict, status: int) -> None:
    loc = _location(client)
    assert _upload(client, loc, **fields).status_code == status
    assert client.get(f"/api/locations/{loc}/photos").json() == []


# ---- invalid images and limits ------------------------------------------------------------


def test_invalid_images_are_refused(client: TestClient) -> None:
    loc = _location(client)
    gif = io.BytesIO()
    Image.new("RGB", (100, 100)).save(gif, format="GIF")
    assert _upload(client, loc, gif.getvalue()).status_code == 415
    assert _upload(client, loc, b"not an image at all").status_code == 422
    assert _upload(client, loc, _photo(size=(20, 20))).status_code == 422
    assert _upload(client, loc, b"").status_code == 422
    assert client.get(f"/api/locations/{loc}/photos").json() == []


def test_upload_size_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "recognition_max_upload_mb", 1)
    loc = _location(client)
    big = _photo(size=(64, 64)) + b"\0" * (1024 * 1024)  # declared and real size over 1 MB
    assert _upload(client, loc, big).status_code == 413


def test_twenty_photos_at_most(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(location_photos, "MAX_PHOTOS", 3)
    loc = _location(client)
    for _ in range(3):
        assert _upload(client, loc).status_code == 201
    res = _upload(client, loc)
    assert res.status_code == 409
    assert "3 photos" in res.json()["detail"]
    assert client.get("/api/locations").json()[0]["photo_count"] == 3


def test_unknown_location_or_photo(client: TestClient) -> None:
    assert _upload(client, 999).status_code == 404
    loc = _location(client)
    assert client.get(f"/api/locations/{loc}/photos/123/image").status_code == 404
    assert client.delete(f"/api/locations/{loc}/photos/123").status_code == 404
    other = _location(client, "Gym")
    mine = _upload(client, loc).json()["id"]
    # a photo is reachable only under its own location
    assert client.get(f"/api/locations/{other}/photos/{mine}/image").status_code == 404
    assert client.put(f"/api/locations/{other}/cover", json={"photo_id": mine}).status_code == 404


# ---- cover rules and deletion -------------------------------------------------------------


def test_cover_moves_on_when_deleted_and_can_be_chosen(client: TestClient) -> None:
    loc = _location(client)
    first = _upload(client, loc).json()["id"]
    second = _upload(client, loc, _photo(color=(200, 50, 50))).json()["id"]
    third = _upload(client, loc, _photo(color=(50, 50, 200))).json()["id"]
    assert client.get("/api/locations").json()[0]["cover_photo_id"] == first

    res = client.put(f"/api/locations/{loc}/cover", json={"photo_id": third})
    assert res.status_code == 200 and res.json()["cover_photo_id"] == third
    flags = {p["id"]: p["is_cover"] for p in client.get(f"/api/locations/{loc}/photos").json()}
    assert flags == {first: False, second: False, third: True}

    # deleting the cover hands the role to the oldest remaining photo
    assert client.delete(f"/api/locations/{loc}/photos/{third}").status_code == 204
    assert client.get("/api/locations").json()[0]["cover_photo_id"] == first
    # deleting a non-cover photo leaves the cover alone
    assert client.delete(f"/api/locations/{loc}/photos/{second}").status_code == 204
    out = client.get("/api/locations").json()[0]
    assert out["cover_photo_id"] == first and out["photo_count"] == 1
    # the last one gone → no cover
    assert client.delete(f"/api/locations/{loc}/photos/{first}").status_code == 204
    out = client.get("/api/locations").json()[0]
    assert out["cover_photo_id"] is None and out["photo_count"] == 0

    # clearing the cover explicitly is allowed too
    pid = _upload(client, loc).json()["id"]
    assert client.put(f"/api/locations/{loc}/cover", json={"photo_id": None}).status_code == 200
    assert client.get("/api/locations").json()[0]["cover_photo_id"] is None
    assert client.get(f"/api/locations/{loc}/photos/{pid}/image").status_code == 200


def test_deleting_a_photo_never_changes_equipment(client: TestClient) -> None:
    loc = _location(client)
    pid = _upload(client, loc, source="recognition", caption_items="lat_pulldown_machine").json()[
        "id"
    ]
    client.put(
        f"/api/locations/{loc}", json={"name": "Home", "equipment": ["lat_pulldown_machine"]}
    )
    assert client.delete(f"/api/locations/{loc}/photos/{pid}").status_code == 204
    assert client.get("/api/locations").json()[0]["equipment"] == ["lat_pulldown_machine"]


def test_deleting_a_location_removes_its_photos(client: TestClient) -> None:
    loc = _location(client)
    pid = _upload(client, loc).json()["id"]
    assert client.delete(f"/api/locations/{loc}").status_code == 204
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db import get_engine
    from app.models import LocationPhoto

    with Session(get_engine()) as session:
        assert session.scalar(select(LocationPhoto).where(LocationPhoto.id == pid)) is None


# ---- the gate -----------------------------------------------------------------------------


def test_photos_are_behind_the_gate(gated_client: TestClient, authed_client: TestClient) -> None:
    # authed_client is the same TestClient as gated_client, now signed in
    loc = _location(authed_client)
    pid = _upload(authed_client, loc).json()["id"]
    assert authed_client.get(f"/api/locations/{loc}/photos/{pid}/image").status_code == 200

    authed_client.cookies.clear()
    assert gated_client.get(f"/api/locations/{loc}/photos").status_code == 401
    assert gated_client.get(f"/api/locations/{loc}/photos/{pid}/image").status_code == 401
    assert _upload(gated_client, loc).status_code == 401
    assert gated_client.delete(f"/api/locations/{loc}/photos/{pid}").status_code == 401
    assert (
        gated_client.put(f"/api/locations/{loc}/cover", json={"photo_id": None}).status_code == 401
    )
    # #72: the location list is personal too; signed in again, the cover id is still there
    assert gated_client.get("/api/locations").status_code == 401
    sign_in(gated_client, **TEST_ADMIN)
    out = gated_client.get("/api/locations").json()[0]
    assert out["cover_photo_id"] == pid and out["photo_count"] == 1
