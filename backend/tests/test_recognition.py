"""Issue #50: photo-based equipment recognition with the Roboflow boundary mocked.

No test here needs a key or the network: the provider is an httpx.MockTransport and the route's
client dependency is overridden. The live model is evaluated separately
(evaluation/equipment_recognition, marked NOT RUN until photos and a key exist).
"""

from __future__ import annotations

import base64
import io
import json
import struct
import zlib
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment
from app.recognition.client import ProviderError, RoboflowClient
from app.recognition.mapping import Box, RawDetection, load_label_map, map_detections
from app.recognition.service import MAX_SIDE, ImageProblem, prepare_image
from app.routes import equipment as equipment_route
from app.routes.equipment import get_roboflow_client
from tests.conftest import TEST_SECRET, make_client

MODEL = "gym-equipment-ersfc-ae34r/1"


# ---- fixtures -------------------------------------------------------------------------------


def _photo(fmt: str = "JPEG", size: tuple[int, int] = (320, 240), **save_kw) -> bytes:
    img = Image.new("RGB", size, (90, 120, 90))
    out = io.BytesIO()
    img.save(out, format=fmt, **save_kw)
    return out.getvalue()


def _pred(label: str, confidence: float, x: float = 300, y: float = 200, **extra) -> dict:
    return {
        "x": x,
        "y": y,
        "width": 200.0,
        "height": 300.0,
        "confidence": confidence,
        "class": label,
        "class_id": 0,
        "detection_id": f"d-{label}-{x}",
        **extra,
    }


def _provider(predictions: list[dict], width: int = 640, height: int = 480) -> dict:
    return {
        "predictions": predictions,
        "image": {"width": width, "height": height},
        "time": 0.08,
        "inference_id": "inf-123",
    }


def _mock_client(handler, model_id: str = MODEL, timeout: float = 5.0) -> RoboflowClient:
    return RoboflowClient(
        api_url="https://serverless.roboflow.com",
        api_key="test-roboflow-key",  # test-only value, never a real credential
        model_id=model_id,
        timeout_seconds=timeout,
        transport=httpx.MockTransport(handler),
    )


def _respond(body: dict | str, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    return handler


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Gated app, signed in, rate limit reset; the provider is injected per test."""
    equipment_route.reset_rate_limit()
    with make_client(tmp_path / "rec.db", monkeypatch, secret=TEST_SECRET) as c:
        assert c.post("/api/auth/login", json={"secret": TEST_SECRET}).status_code == 200
        yield c
    c.app.dependency_overrides.clear()
    from app import db

    db.reset_engine_for_tests()


def _inject(api: TestClient, client: RoboflowClient | None) -> None:
    api.app.dependency_overrides[get_roboflow_client] = lambda: client


def _upload(api: TestClient, data: bytes, filename: str = "gym.jpg", mime: str = "image/jpeg"):
    return api.post("/api/equipment/recognize", files={"photo": (filename, data, mime)})


# ---- label map ------------------------------------------------------------------------------


def test_label_map_covers_every_model_class_explicitly() -> None:
    m = load_label_map()
    assert m.version == 1 and m.model.model_id == MODEL
    assert len(m.model.classes) == 13 and set(m.labels) == set(m.model.classes)
    kinds = {label: rule.kind for label, rule in m.labels.items()}
    assert kinds["reg curl machine"] == "ambiguous"
    assert kinds["lateral raises machine"] == "unsupported"
    assert sum(k == "equipment" for k in kinds.values()) == 11
    # every mapped item exists in the catalog, except the ambiguity's candidates are also real
    catalog_items = {e for ex in load_catalog().exercises for e in ex.equipment}
    for rule in m.labels.values():
        items = getattr(rule, "equipment", None) or getattr(rule, "candidates", None) or []
        for item in items:
            assert item in catalog_items, f"{item} unlocks nothing in the catalog"
    # lookup is exact, then case-insensitive; never fuzzy
    assert m.resolve("Lat Pull Down") is m.labels["Lat Pull Down"]
    assert m.resolve("lat pull down ") is m.labels["Lat Pull Down"]
    assert m.resolve("pulldown") is None and m.resolve("cable") is None


def _raw(label: str, confidence: float) -> RawDetection:
    return RawDetection(label=label, confidence=confidence, box=Box(x=1, y=1, width=2, height=2))


def test_map_detections_merges_duplicates_and_sorts_out_each_kind() -> None:
    raw = [
        _raw("Lat Pull Down", 0.91),
        _raw("Lat Pull Down", 0.72),
        _raw("chinning dipping", 0.8),
        _raw("reg curl machine", 0.66),
        _raw("lateral raises machine", 0.5),
        _raw("treadmill", 0.9),
        _raw("leg press", 0.2),
    ]
    m = map_detections(raw, threshold=0.4, label_map=load_label_map())
    assert m.below_threshold == 1 and len(m.detections) == 6
    by_item = {s.equipment: s for s in m.suggestions}
    assert set(by_item) == {
        Equipment.lat_pulldown_machine,
        Equipment.dip_station,
        Equipment.pull_up_bar,
    }
    lat = by_item[Equipment.lat_pulldown_machine]
    assert lat.confidence == 0.91 and len(lat.detection_ids) == 2  # one suggestion, two boxes
    assert [a.label for a in m.ambiguous] == ["reg curl machine"]
    assert m.ambiguous[0].candidates == [
        Equipment.leg_curl_machine,
        Equipment.seated_leg_curl_machine,
    ]
    assert [u.label for u in m.unsupported] == ["lateral raises machine"]
    assert [u.label for u in m.unknown] == ["treadmill"]  # reported, never guessed
    assert {d.kind for d in m.detections} == {"equipment", "ambiguous", "unsupported", "unknown"}
    assert map_detections([], 0.4, load_label_map()).suggestions == []


# ---- provider client: wire format and errors ------------------------------------------------


def test_client_sends_the_documented_request_and_parses_the_response() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = request.content
        return httpx.Response(200, json=_provider([_pred("leg press", 0.87)]))

    jpeg = _photo()
    result = _mock_client(handler).detect(jpeg, confidence=0.4)
    assert seen["url"].startswith(f"https://serverless.roboflow.com/{MODEL}?")
    assert "confidence=0.400" in seen["url"] and "api_key" not in seen["url"]
    assert seen["headers"]["authorization"] == "Bearer test-roboflow-key"
    assert seen["headers"]["content-type"] == "application/x-www-form-urlencoded"
    assert base64.b64decode(seen["body"]) == jpeg
    assert [d.label for d in result.detections] == ["leg press"]
    assert result.detections[0].box.width == 200.0 and result.image_width == 640
    assert result.inference_id == "inf-123" and result.latency_ms >= 0
    assert result.raw["predictions"][0]["class"] == "leg press"


@pytest.mark.parametrize(
    "status, kind",
    [(401, "auth"), (403, "auth"), (429, "rate_limited"), (500, "unavailable"), (418, "malformed")],
)
def test_client_maps_provider_statuses(status: int, kind: str) -> None:
    with pytest.raises(ProviderError) as exc:
        _mock_client(_respond({"message": "nope"}, status)).detect(_photo(), 0.4)
    assert exc.value.kind == kind and exc.value.status == status


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        {"predictions": "many"},
        {"predictions": [{"x": 1}], "image": {"width": 10, "height": 10}},
        {"predictions": [], "image": {"width": 0, "height": 10}},
        {"predictions": [_pred("leg press", 1.7)], "image": {"width": 10, "height": 10}},
    ],
)
def test_client_rejects_malformed_responses(body) -> None:
    with pytest.raises(ProviderError) as exc:
        _mock_client(_respond(body)).detect(_photo(), 0.4)
    assert exc.value.kind == "malformed"


def test_client_timeout_and_network_errors() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ProviderError) as exc:
        _mock_client(slow).detect(_photo(), 0.4)
    assert exc.value.kind == "timeout"
    with pytest.raises(ProviderError) as exc:
        _mock_client(down).detect(_photo(), 0.4)
    assert exc.value.kind == "network"


# ---- image preparation ----------------------------------------------------------------------


def test_prepare_image_downsizes_reorients_and_strips_metadata() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # orientation: rotate 90° → the browser shows it portrait
    exif[0x9286] = "user comment that must not leave the server"
    big = _photo("JPEG", (3000, 1500), exif=exif.tobytes())
    prepared = prepare_image(big)
    assert (prepared.original_width, prepared.original_height) == (3000, 1500)
    assert prepared.original_format == "JPEG"
    assert prepared.width == 512 and prepared.height == MAX_SIDE  # portrait after transpose
    sent = Image.open(io.BytesIO(prepared.jpeg))
    assert sent.format == "JPEG" and sent.size == (512, 1024)
    assert not sent.getexif()
    small = prepare_image(_photo("PNG", (300, 200)))
    assert (small.width, small.height) == (300, 200)  # never upsized
    webp = prepare_image(_photo("WEBP", (200, 300)))
    assert webp.original_format == "WEBP"


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _png_header_only(width: int, height: int) -> bytes:
    """A tiny PNG whose header declares a huge size; Pillow reads the size without decoding."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(b"\x00" * 16))
        + _chunk(b"IEND", b"")
    )


@pytest.mark.parametrize(
    "data, code",
    [
        (_photo("GIF"), "unsupported_type"),
        (_photo("BMP"), "unsupported_type"),
        (_photo("JPEG", (40, 400)), "too_small"),
        (_png_header_only(9000, 9000), "too_large"),
        (b"\xff\xd8\xff" + b"garbage" * 50, "undecodable"),
        (b"plain text, not an image", "undecodable"),
    ],
)
def test_prepare_image_refuses_bad_input(data: bytes, code: str) -> None:
    with pytest.raises(ImageProblem) as exc:
        prepare_image(data)
    assert exc.value.code == code


# ---- the API --------------------------------------------------------------------------------


def test_recognition_info_reports_configuration_and_labels(client: TestClient) -> None:
    body = client.get("/api/equipment/recognition").json()
    assert body["configured"] is False and body["model_id"] == MODEL
    assert body["mapping_version"] == 1 and body["confidence_threshold"] == 0.4
    assert "Roboflow" in body["privacy_note"] and "Provisional" in body["threshold_note"]
    labels = {x["label"]: x for x in body["labels"]}
    assert len(labels) == 13
    assert labels["Lat Pull Down"]["equipment"] == ["lat_pulldown_machine"]
    assert labels["reg curl machine"]["candidates"] == [
        "leg_curl_machine",
        "seated_leg_curl_machine",
    ]
    assert labels["lateral raises machine"]["kind"] == "unsupported"


def test_recognize_without_a_key_is_a_clear_503_and_never_calls_out(client: TestClient) -> None:
    res = _upload(client, _photo())
    assert res.status_code == 503 and "not set up" in res.json()["detail"]


def test_recognize_requires_sign_in(tmp_path: Path, monkeypatch) -> None:
    with make_client(tmp_path / "g.db", monkeypatch, secret=TEST_SECRET) as c:
        _inject(c, _mock_client(_respond(_provider([_pred("leg press", 0.9)]))))
        assert _upload(c, _photo()).status_code == 401
    c.app.dependency_overrides.clear()


def test_recognize_happy_path_returns_boxes_suggestions_and_notes(api: TestClient) -> None:
    _inject(
        api,
        _mock_client(
            _respond(
                _provider(
                    [
                        _pred("Lat Pull Down", 0.93, x=200),
                        _pred("Lat Pull Down", 0.61, x=500),
                        _pred("reg curl machine", 0.7),
                        _pred("lateral raises machine", 0.55),
                        _pred("smith machine", 0.1),
                    ]
                )
            )
        ),
    )
    res = _upload(api, _photo("JPEG", (1600, 1200)))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["provider"] == {
        "name": "roboflow",
        "model_id": MODEL,
        "inference_id": "inf-123",
        "latency_ms": body["provider"]["latency_ms"],
    }
    assert body["mapping_version"] == 1 and body["confidence_threshold"] == 0.4
    assert body["image"] == {"width": 1024, "height": 768}  # the frame the boxes refer to
    assert [d["label"] for d in body["detections"]] == [
        "Lat Pull Down",
        "reg curl machine",
        "Lat Pull Down",
        "lateral raises machine",
    ]
    assert body["detections"][0]["box"] == {"x": 200, "y": 200, "width": 200, "height": 300}
    assert [s["equipment"] for s in body["suggestions"]] == ["lat_pulldown_machine"]
    assert body["suggestions"][0]["detection_ids"] == [1, 3]
    assert body["ambiguous"][0]["candidates"] == ["leg_curl_machine", "seated_leg_curl_machine"]
    assert body["unsupported"][0]["label"] == "lateral raises machine"
    assert body["unknown"] == [] and body["below_threshold"] == 1
    assert any("nothing is added until you confirm" in n for n in body["notes"])
    assert any("does not mean the item is absent" in n for n in body["notes"])
    # recognition is read-only: no location was created or changed
    assert api.get("/api/locations").json() == []


def test_recognize_with_no_detections_says_so(api: TestClient) -> None:
    _inject(api, _mock_client(_respond(_provider([]))))
    body = _upload(api, _photo()).json()
    assert body["detections"] == [] and body["suggestions"] == []
    assert any("No machine was recognised" in n for n in body["notes"])


@pytest.mark.parametrize(
    "data, filename, mime, status",
    [
        (_photo("GIF"), "a.gif", "image/gif", 415),
        (_photo("JPEG", (30, 30)), "tiny.jpg", "image/jpeg", 422),
        (b"not an image", "x.jpg", "image/jpeg", 422),
        (b"", "empty.jpg", "image/jpeg", 422),
        (_png_header_only(9000, 9000), "huge.png", "image/png", 413),
    ],
)
def test_recognize_rejects_bad_uploads_before_calling_the_provider(
    api: TestClient, data: bytes, filename: str, mime: str, status: int
) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=_provider([]))

    _inject(api, _mock_client(handler))
    res = _upload(api, data, filename, mime)
    assert res.status_code == status, res.text
    assert "detail" in res.json() and calls == []


def test_recognize_refuses_oversized_uploads(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AWP_RECOGNITION_MAX_UPLOAD_MB", "1")
    equipment_route.reset_rate_limit()
    with make_client(tmp_path / "big.db", monkeypatch, secret=TEST_SECRET) as c:
        c.post("/api/auth/login", json={"secret": TEST_SECRET})
        _inject(c, _mock_client(_respond(_provider([]))))
        res = _upload(c, b"\xff\xd8" + b"\x00" * (1024 * 1024 + 10))
        assert res.status_code == 413 and "1 MB" in res.json()["detail"]
    c.app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "handler, status, words",
    [
        (_respond({"message": "bad key"}, 401), 502, "credentials"),
        (_respond({"message": "slow down"}, 429), 503, "busy"),
        (_respond({"message": "boom"}, 500), 502, "unavailable"),
        (_respond("<html>gateway</html>"), 502, "unreadable"),
    ],
)
def test_recognize_turns_provider_failures_into_helpful_errors(
    api: TestClient, handler, status: int, words: str
) -> None:
    _inject(api, _mock_client(handler))
    res = _upload(api, _photo())
    assert res.status_code == status
    detail = res.json()["detail"]
    assert words in detail and "by hand" in detail
    assert "test-roboflow-key" not in res.text  # the key never reaches a response


def test_recognize_provider_timeout_is_a_504(api: TestClient) -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    _inject(api, _mock_client(slow))
    res = _upload(api, _photo())
    assert res.status_code == 504 and "did not answer in time" in res.json()["detail"]


def test_recognize_rate_limit_per_client(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AWP_RECOGNITION_RATE_LIMIT_PER_MINUTE", "2")
    equipment_route.reset_rate_limit()
    with make_client(tmp_path / "rl.db", monkeypatch, secret=TEST_SECRET) as c:
        c.post("/api/auth/login", json={"secret": TEST_SECRET})
        _inject(c, _mock_client(_respond(_provider([]))))
        assert _upload(c, _photo()).status_code == 200
        assert _upload(c, _photo()).status_code == 200
        res = _upload(c, _photo())
        assert res.status_code == 429 and "wait" in res.json()["detail"]
    c.app.dependency_overrides.clear()


def test_settings_accept_both_key_spellings(monkeypatch) -> None:
    from app.config import Settings

    monkeypatch.delenv("AWP_ROBOFLOW_API_KEY", raising=False)
    monkeypatch.setenv("ROBOFLOW_API_KEY", "k1")  # test-only value
    assert Settings(_env_file=None).recognition_configured is True
    monkeypatch.delenv("ROBOFLOW_API_KEY")
    monkeypatch.setenv("AWP_ROBOFLOW_API_KEY", "k2")  # test-only value
    s = Settings(_env_file=None)
    assert s.roboflow_api_key == "k2" and s.roboflow_model_id == MODEL
    monkeypatch.setenv("ROBOFLOW_MODEL_ID", "other/2")
    assert Settings(_env_file=None).roboflow_model_id == "other/2"


# ---- confirmation → location → planner: what a confirmed machine unlocks --------------------


MACHINES = {
    "lat_pulldown_machine",
    "seated_row_machine",
    "leg_press_machine",
    "leg_extension_machine",
    "leg_curl_machine",
    "seated_leg_curl_machine",
    "chest_press_machine",
    "chest_fly_machine",
    "shoulder_press_machine",
    "arm_curl_machine",
    "seated_dip_machine",
    "dip_station",
    "smith_machine",
}


def _feasible(level: str, equipment: set[str]) -> set[str]:
    allowed = {"beginner": {"beginner"}, "intermediate": {"beginner", "intermediate"}}[level]
    return {
        ex.id
        for ex in load_catalog().exercises
        if ex.level.value in allowed and {e.value for e in ex.equipment} <= equipment
    }


def test_every_machine_exercise_needs_exactly_one_machine_and_each_machine_unlocks_some() -> None:
    catalog = load_catalog()
    machine_exercises = [
        ex for ex in catalog.exercises if {e.value for e in ex.equipment} & MACHINES
    ]
    assert len(machine_exercises) == 41 + 8  # #53 added eight more entries on the #50 machines
    for ex in machine_exercises:
        items = {e.value for e in ex.equipment}
        assert len(items & MACHINES) == 1, ex.id
        # support items only, plus the plate the Smith calf raise stands on (#53)
        assert items - MACHINES <= {"bench", "mat", "weight_plate"}, ex.id
    for item in MACHINES:
        assert any(item in {e.value for e in ex.equipment} for ex in catalog.exercises), item


def test_confirming_one_machine_unlocks_only_its_reviewed_exercises() -> None:
    """Regression (#50): a lat pulldown station must not unlock any other machine or cable
    exercise, nor a barbell lift; a Smith machine is not a barbell."""
    bodyweight = _feasible("intermediate", set())
    lat = _feasible("intermediate", {"lat_pulldown_machine"}) - bodyweight
    assert lat == {
        "Close-Grip_Front_Lat_Pulldown",
        "One_Arm_Lat_Pulldown",
        "Underhand_Cable_Pulldowns",
        "V-Bar_Pulldown",
        "Wide-Grip_Lat_Pulldown",
        "Straight-Arm_Pulldown",  # #53: performed at the pulldown machine's top pulley
        "Wide-Grip_Pulldown_Behind_The_Neck",  # #53
    }
    pulldowns = [ex for ex in load_catalog().exercises if ex.id in lat]
    assert all({e.value for e in ex.equipment} == {"lat_pulldown_machine"} for ex in pulldowns)
    smith = _feasible("intermediate", {"smith_machine", "bench"}) - _feasible(
        "intermediate", {"bench"}
    )
    assert "Smith_Machine_Squat" in smith and "Barbell_Full_Squat" not in smith
    assert all(ex.startswith(("Smith", "Decline_Smith", "Lunge_Sprint")) for ex in smith)
    # the ambiguity is real: the two leg curl machines unlock different exercises
    lying = _feasible("beginner", {"leg_curl_machine"}) - _feasible("beginner", set())
    seated = _feasible("beginner", {"seated_leg_curl_machine"}) - _feasible("beginner", set())
    assert lying == {"Lying_Leg_Curls"} and seated == {"Seated_Leg_Curl"}


def test_confirmed_equipment_is_merged_into_the_location_and_planned(api: TestClient) -> None:
    """The sheet saves existing + confirmed items through the ordinary location endpoint;
    the planner then prescribes the pulldowns (and the validator accepts them)."""
    loc = api.post(
        "/api/locations", json={"name": "Gym", "equipment": ["dumbbells", "bench"]}
    ).json()
    merged = loc["equipment"] + ["lat_pulldown_machine", "dumbbells", "seated_row_machine"]
    res = api.put(f"/api/locations/{loc['id']}", json={"name": "Gym", "equipment": merged})
    assert res.status_code == 200
    assert res.json()["equipment"] == [
        "dumbbells",
        "bench",
        "lat_pulldown_machine",
        "seated_row_machine",
    ]  # existing kept, duplicates dropped, enum order
    body = api.post(
        "/api/workouts/generate",
        json={"location_id": loc["id"], "minutes": 45, "level": "intermediate", "seed": 7},
    ).json()
    assert body["status"] == "plan" and body["validator"]["passed"] is True
    planned = {e["exercise_id"] for e in body["plan"]["exercises"]}
    needs_machine = {
        e["exercise_id"]
        for e in body["plan"]["exercises"]
        if set(e["equipment"]) & {"lat_pulldown_machine", "seated_row_machine"}
    }
    assert needs_machine, planned  # the confirmed machines are used
    assert all(
        set(e["equipment"]) <= {"dumbbells", "bench", "lat_pulldown_machine", "seated_row_machine"}
        for e in body["plan"]["exercises"]
    )
    # cancelling the sheet means no PUT at all: the location is exactly as saved
    assert api.get("/api/locations").json()[0]["equipment"] == res.json()["equipment"]


def test_location_rejects_unknown_machine_words(client: TestClient) -> None:
    for bad in ("cable", "machine", "Lat Pull Down", "lat pulldown machine"):
        res = client.post("/api/locations", json={"name": f"x{bad}", "equipment": [bad]})
        assert res.status_code == 422, bad


def test_label_map_file_is_valid_json_with_the_recorded_classes() -> None:
    doc = json.loads(
        (Path(__file__).resolve().parents[1] / "app/recognition/label_map.v1.json").read_text()
    )
    assert doc["model"]["license"] == "CC BY 4.0" and doc["model"]["architecture"] == "rfdetr-large"
    assert len(doc["model"]["classes"]) == 13
