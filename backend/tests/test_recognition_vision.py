"""Issue #77: the vision-model recogniser and the `both` merge, with every SDK boundary faked.

Nothing here needs a key or the network: the Claude and OpenAI SDK clients are stand-ins, the
Roboflow transport is an httpx mock, and the route's provider dependencies are overridden.
"""

from __future__ import annotations

import base64
import io
import json
import logging
from collections.abc import Iterator
from pathlib import Path

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment
from app.config import Settings, resolve_recognition_mode
from app.recognition.client import ProviderError, RoboflowClient
from app.recognition.combine import DETECTOR_ONLY_NOTE, combine, iou
from app.recognition.mapping import Box, RawDetection, load_label_map, map_detections
from app.recognition.vision import (
    OUTPUT_SCHEMA,
    SYSTEM_PROMPT,
    ClaudeVisionClient,
    MockVisionClient,
    OpenAIVisionClient,
    VisionReply,
    map_text,
    user_prompt,
)
from app.recognition.vocabulary import BY_ID, VOCABULARY, vocabulary_text
from app.routes import equipment as equipment_route
from app.routes.equipment import get_roboflow_client, get_vision_client, privacy_note
from tests.conftest import TEST_ADMIN, make_client, sign_in

W, H = 1024, 768  # the prepared frame of the 1600×1200 test photo


# ---- fixtures -------------------------------------------------------------------------------


def _photo(size: tuple[int, int] = (1600, 1200)) -> bytes:
    img = Image.new("RGB", size, (90, 120, 90))
    out = io.BytesIO()
    img.save(out, format="JPEG")
    return out.getvalue()


def _item(equipment_id: str, confidence: float, box: dict | None = None, note: str = "") -> dict:
    return {"equipment_id": equipment_id, "confidence": confidence, "box": box, "note": note}


def _answer(*items: dict, none_visible: bool = False) -> str:
    return json.dumps({"items": list(items), "none_visible": none_visible})


def _nbox(x: float, y: float, w: float, h: float) -> dict:
    return {"x": x, "y": y, "width": w, "height": h}


def _pred(
    label: str, confidence: float, x: float, y: float, w: float = 200, h: float = 300
) -> dict:
    return {
        "x": x,
        "y": y,
        "width": w,
        "height": h,
        "confidence": confidence,
        "class": label,
        "class_id": 0,
    }


def _roboflow(predictions: list[dict], fail: int | None = None) -> RoboflowClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if fail is not None:
            return httpx.Response(fail, json={"message": "nope"})
        return httpx.Response(
            200,
            json={
                "predictions": predictions,
                "image": {"width": W, "height": H},
                "time": 0.1,
                "inference_id": "inf-rf",
            },
        )

    return RoboflowClient(
        api_url="https://serverless.roboflow.com",
        api_key="test-roboflow-key",  # test-only value
        model_id="gym-equipment-ersfc-ae34r/1",
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    equipment_route.reset_rate_limit()
    monkeypatch.delenv("AWP_RECOGNITION_PROVIDER", raising=False)
    with make_client(tmp_path / "vision.db", monkeypatch) as c:
        sign_in(c, TEST_ADMIN["username"], TEST_ADMIN["password"])
        yield c
    c.app.dependency_overrides.clear()
    from app import db

    db.reset_engine_for_tests()


def _inject(api: TestClient, vision: MockVisionClient | None, roboflow: RoboflowClient | None):
    api.app.dependency_overrides[get_vision_client] = lambda: vision
    api.app.dependency_overrides[get_roboflow_client] = lambda: roboflow


def _upload(api: TestClient, data: bytes | None = None):
    return api.post(
        "/api/equipment/recognize", files={"photo": ("gym.jpg", data or _photo(), "image/jpeg")}
    )


# ---- vocabulary and prompt ------------------------------------------------------------------


def test_vocabulary_is_every_equipment_item_except_bodyweight_with_unique_labels() -> None:
    assert {v.id for v in VOCABULARY} == set(Equipment) - {Equipment.bodyweight}
    labels = [v.label for v in VOCABULARY]
    assert len(set(labels)) == len(labels)
    assert all(v.description for v in VOCABULARY)
    text = vocabulary_text()
    for v in VOCABULARY:
        assert f"- {v.id.value}: {v.label} — " in text
    # the two cable items carry the distinction the owner's gym needs
    assert "ONE adjustable pulley" in BY_ID["cable_station"].description
    assert "TWO pulley columns" in BY_ID["cable_crossover_station"].description


def test_prompt_carries_the_closed_list_and_the_rules() -> None:
    prompt = user_prompt()
    assert f"Vocabulary ({len(VOCABULARY)} ids" in prompt
    assert "never invent an id" in SYSTEM_PROMPT and "brand" in SYSTEM_PROMPT
    assert "one entry per kind" in SYSTEM_PROMPT and "null" in SYSTEM_PROMPT
    assert OUTPUT_SCHEMA["required"] == ["items", "none_visible"]
    item = OUTPUT_SCHEMA["properties"]["items"]["items"]
    assert item["required"] == ["equipment_id", "confidence", "box", "note"]
    assert item["properties"]["box"]["type"] == ["object", "null"]


# ---- parsing and mapping --------------------------------------------------------------------


def test_map_text_maps_several_items_drops_unknown_ids_and_filters_confidence() -> None:
    text = _answer(
        _item("chest_press_machine", 0.92, _nbox(0.1, 0.1, 0.5, 0.8), "plate-loaded press"),
        _item("bench", 0.7, None, "flat bench on the left"),
        _item("dumbbells", 0.65, _nbox(0.7, 0.6, 0.25, 0.3)),
        _item("lateral_raise_machine", 0.8, None),  # not in the vocabulary: dropped, counted
        _item("Chest Press machine", 0.9, None),  # a label, not an id: dropped too
        _item("treadmill", 0.3, None),  # below the threshold
        _item("bench", 0.5, _nbox(0.6, 0.1, 0.2, 0.2)),  # second bench: merged
    )
    m = map_text(text, W, H, threshold=0.4)
    assert m.dropped_unknown_ids == 2 and m.below_threshold == 1
    assert [s.equipment for s in m.suggestions] == [
        Equipment.chest_press_machine,
        Equipment.bench,
        Equipment.dumbbells,
    ]
    assert all(s.source == "vision" for s in m.suggestions)
    bench = m.suggestions[1]
    assert bench.confidence == 0.7 and len(bench.detection_ids) == 2
    assert bench.note == "flat bench on the left"
    assert m.ambiguous == [] and m.unsupported == [] and m.unknown == []
    by_id = {d.id: d for d in m.detections}
    assert len(by_id) == 4 and all(d.kind == "equipment" for d in m.detections)
    # fractions (top-left origin) → centre-based pixels in the prepared frame
    press = by_id[m.suggestions[0].detection_ids[0]]
    assert press.label == "Chest press machine"
    assert press.box == Box(x=358.4, y=384.0, width=512.0, height=614.4)
    assert by_id[bench.detection_ids[0]].box is None  # named without a place: allowed


def test_map_text_clamps_confidence_and_degenerate_boxes() -> None:
    text = _answer(
        _item("treadmill", 1.4, _nbox(-0.2, 0.0, 0.5, 1.5)),
        _item("mat", 0.9, _nbox(0.5, 0.5, 0.0, 0.0)),
    )
    m = map_text(text, W, H, 0.4)
    assert m.suggestions[0].confidence == 1.0
    assert m.detections[0].box == Box(x=153.6, y=384.0, width=307.2, height=768.0)
    assert m.detections[1].box is None


def test_empty_answer_means_nothing_visible() -> None:
    m = map_text(_answer(none_visible=True), W, H, 0.4)
    assert m.detections == [] and m.suggestions == [] and m.dropped_unknown_ids == 0


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "{}",
        '{"items": "many", "none_visible": false}',
        '{"items": [{"equipment_id": "bench"}], "none_visible": false}',
        '{"items": [{"equipment_id": "bench", "confidence": "high", "box": null}]}',
        "<html>gateway</html>",
    ],
)
def test_malformed_answers_are_provider_errors_never_guesses(text: str) -> None:
    with pytest.raises(ProviderError) as exc:
        map_text(text, W, H, 0.4)
    assert exc.value.kind == "malformed"


# ---- the SDK boundaries ---------------------------------------------------------------------

_REQ = httpx2.Request("POST", "https://example.invalid/v1")


class _Usage:
    def __init__(self, i: int, o: int) -> None:
        self.input_tokens, self.output_tokens = i, o


class _ClaudeMessages:
    def __init__(self, behaviour) -> None:
        self.behaviour, self.kwargs = behaviour, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.behaviour, Exception):
            raise self.behaviour
        return self.behaviour


class _ClaudeClient:
    def __init__(self, behaviour) -> None:
        self.messages = _ClaudeMessages(behaviour)


class _Block:
    def __init__(self, type_: str, text: str = "") -> None:
        self.type, self.text = type_, text


class _ClaudeResponse:
    def __init__(self, blocks, stop_reason: str = "end_turn") -> None:
        self.content, self.stop_reason = blocks, stop_reason
        self.id, self.usage = "msg_1", _Usage(1500, 120)


def _claude(behaviour) -> ClaudeVisionClient:
    return ClaudeVisionClient(
        api_key="test-key-not-real",
        model="test-claude",
        timeout_seconds=5,
        client=_ClaudeClient(behaviour),
    )


def test_claude_client_sends_the_image_block_and_schema_and_reads_usage() -> None:
    jpeg = _photo((200, 100))
    client = _claude(_ClaudeResponse([_Block("thinking"), _Block("text", _answer())]))
    reply = client.describe(jpeg, "sys", "user", OUTPUT_SCHEMA)
    assert isinstance(reply, VisionReply) and reply.text == _answer()
    assert reply.usage.input_tokens == 1500 and reply.usage.output_tokens == 120
    assert reply.response_id == "msg_1" and reply.latency_ms >= 0
    kwargs = client._client.messages.kwargs  # type: ignore[attr-defined]
    assert kwargs["model"] == "test-claude" and kwargs["system"] == "sys"
    assert kwargs["output_config"]["format"] == {"type": "json_schema", "schema": OUTPUT_SCHEMA}
    [message] = kwargs["messages"]
    image, text = message["content"]
    assert image["type"] == "image" and image["source"]["media_type"] == "image/jpeg"
    assert base64.b64decode(image["source"]["data"]) == jpeg
    assert text == {"type": "text", "text": "user"}


@pytest.mark.parametrize(
    "behaviour, kind",
    [
        (None, "timeout"),  # filled in below: the SDK classes need a request object
        (401, "auth"),
        (403, "auth"),
        (429, "rate_limited"),
        (503, "unavailable"),
        (418, "malformed"),
        ("connection", "network"),
        ("refusal", "malformed"),
        ("empty", "malformed"),
    ],
)
def test_claude_client_maps_every_failure(behaviour, kind: str) -> None:
    import anthropic

    if behaviour is None:
        fake: object = anthropic.APITimeoutError(request=_REQ)
    elif behaviour == "connection":
        fake = anthropic.APIConnectionError(request=_REQ)
    elif behaviour == "refusal":
        fake = _ClaudeResponse([], stop_reason="refusal")
    elif behaviour == "empty":
        fake = _ClaudeResponse([_Block("thinking")])
    else:
        fake = anthropic.APIStatusError(
            "boom", response=httpx2.Response(behaviour, request=_REQ), body=None
        )
    with pytest.raises(ProviderError) as exc:
        _claude(fake).describe(b"jpeg", "s", "u", OUTPUT_SCHEMA)
    assert exc.value.kind == kind
    assert "test-key-not-real" not in str(exc.value)


class _OpenAIResponses:
    def __init__(self, behaviour) -> None:
        self.behaviour, self.kwargs = behaviour, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.behaviour, Exception):
            raise self.behaviour
        return self.behaviour


class _OpenAIClient:
    def __init__(self, behaviour) -> None:
        self.responses = _OpenAIResponses(behaviour)


class _Part:
    def __init__(self, type_: str, text: str = "") -> None:
        self.type, self.text = type_, text


class _OutItem:
    def __init__(self, type_: str, content=()) -> None:
        self.type, self.content = type_, list(content)


class _OpenAIResponse:
    def __init__(self, output, status: str = "completed") -> None:
        self.output, self.status = output, status
        self.id, self.usage = "resp_1", _Usage(1200, 90)


def _openai(behaviour) -> OpenAIVisionClient:
    return OpenAIVisionClient(
        api_key="test-key-not-real",
        model="gpt-test",
        timeout_seconds=5,
        client=_OpenAIClient(behaviour),
    )


def test_openai_client_sends_input_image_and_strict_schema_and_reads_usage() -> None:
    jpeg = _photo((200, 100))
    response = _OpenAIResponse(
        [_OutItem("reasoning"), _OutItem("message", [_Part("output_text", _answer())])]
    )
    client = _openai(response)
    reply = client.describe(jpeg, "sys", "user", OUTPUT_SCHEMA)
    assert reply.text == _answer() and reply.usage.input_tokens == 1200
    assert reply.response_id == "resp_1"
    kwargs = client._client.responses.kwargs  # type: ignore[attr-defined]
    assert kwargs["model"] == "gpt-test" and kwargs["instructions"] == "sys"
    assert kwargs["store"] is False and kwargs["reasoning"] == {"effort": "low"}
    fmt = kwargs["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True
    assert fmt["schema"]["additionalProperties"] is False
    [message] = kwargs["input"]
    image, text = message["content"]
    assert image["type"] == "input_image"
    assert image["image_url"] == "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    assert text == {"type": "input_text", "text": "user"}


@pytest.mark.parametrize(
    "behaviour, kind",
    [
        (None, "timeout"),
        (401, "auth"),
        (429, "rate_limited"),
        (500, "unavailable"),
        ("connection", "network"),
        ("refusal", "malformed"),
        ("empty", "malformed"),
    ],
)
def test_openai_client_maps_every_failure(behaviour, kind: str) -> None:
    import openai

    if behaviour is None:
        fake: object = openai.APITimeoutError(request=_REQ)
    elif behaviour == "connection":
        fake = openai.APIConnectionError(request=_REQ)
    elif behaviour == "refusal":
        fake = _OpenAIResponse([_OutItem("message", [_Part("refusal", "no")])])
    elif behaviour == "empty":
        fake = _OpenAIResponse([_OutItem("reasoning")])
    else:
        fake = openai.APIStatusError(
            "boom", response=httpx2.Response(behaviour, request=_REQ), body=None
        )
    with pytest.raises(ProviderError) as exc:
        _openai(fake).describe(b"jpeg", "s", "u", OUTPUT_SCHEMA)
    assert exc.value.kind == kind


# ---- settings -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "wanted, vision, roboflow, expected",
    [
        (None, True, True, "vision"),
        (None, True, False, "vision"),
        (None, False, True, "roboflow"),
        (None, False, False, "none"),
        ("both", True, True, "both"),
        ("both", True, False, "vision"),
        ("both", False, True, "roboflow"),
        ("vision", True, True, "vision"),
        ("vision", False, True, "none"),
        ("roboflow", True, True, "roboflow"),
        ("roboflow", True, False, "none"),
    ],
)
def test_mode_resolution(wanted, vision: bool, roboflow: bool, expected: str) -> None:
    assert resolve_recognition_mode(wanted, vision, roboflow) == expected


def test_settings_defaults_and_blank_values(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("AWP_RECOGNITION_PROVIDER", "AWP_AI_API_KEY", "AWP_ROBOFLOW_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("ROBOFLOW_API_KEY", raising=False)
    s = Settings(_env_file=None)
    assert s.recognition_provider is None and s.effective_recognition_provider == "none"
    assert s.recognition_configured is False and s.vision_configured is False
    assert s.recognition_vision_model_id == s.ai_model
    monkeypatch.setenv("AWP_RECOGNITION_PROVIDER", "")
    monkeypatch.setenv("AWP_AI_PROVIDER", "openai")
    monkeypatch.setenv("AWP_AI_API_KEY", "k")  # test-only value
    monkeypatch.setenv("AWP_AI_MODEL", "gpt-6-luna")
    s = Settings(_env_file=None)
    assert s.recognition_provider is None and s.effective_recognition_provider == "vision"
    assert s.recognition_vision_model_id == "gpt-6-luna" and s.recognition_configured
    monkeypatch.setenv("AWP_RECOGNITION_VISION_MODEL", "gpt-6.2-sol")
    monkeypatch.setenv("AWP_ROBOFLOW_API_KEY", "r")  # test-only value
    monkeypatch.setenv("AWP_RECOGNITION_PROVIDER", "both")
    s = Settings(_env_file=None)
    assert s.recognition_vision_model_id == "gpt-6.2-sol"
    assert s.effective_recognition_provider == "both"
    monkeypatch.setenv("AWP_AI_PROVIDER", "mock")  # not a vision provider
    assert Settings(_env_file=None).effective_recognition_provider == "roboflow"


# ---- the API: vision mode -------------------------------------------------------------------


def test_recognition_info_reports_mode_providers_and_privacy(api: TestClient) -> None:
    vision = MockVisionClient(_answer(), name="openai", model="gpt-6-luna")
    _inject(api, vision, None)
    body = api.get("/api/equipment/recognition").json()
    assert body["configured"] is True and body["mode"] == "vision"
    assert body["provider"] == "openai" and body["model_id"] == "gpt-6-luna"
    assert body["vision"] == {
        "provider": "openai",
        "vendor": "OpenAI",
        "model_id": "gpt-6-luna",
        "prompt_version": "v1",
        "vocabulary_size": len(VOCABULARY),
    }
    assert body["roboflow"] is None
    assert body["privacy_note"].startswith(
        "The photo is sent to OpenAI (vision model gpt-6-luna) to recognise gym equipment."
    )
    assert "Roboflow" not in body["privacy_note"]
    assert len(body["labels"]) == 13  # the detector's label map is still described

    _inject(api, MockVisionClient(_answer(), name="claude", model="claude-x"), _roboflow([]))
    body = api.get("/api/equipment/recognition").json()
    assert body["mode"] == "vision" and body["roboflow"]["classes"] == 13  # auto prefers vision
    assert "Anthropic (vision model claude-x)" in body["privacy_note"]
    assert "Roboflow" not in body["privacy_note"]


def test_privacy_note_names_both_parties_in_both_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)
    note = privacy_note(
        "both", MockVisionClient(_answer(), name="openai", model="gpt-6-luna"), settings
    )
    assert note.startswith(
        "The photo is sent to OpenAI (vision model gpt-6-luna) and Roboflow (hosted inference, "
        "model gym-equipment-ersfc-ae34r/1) to recognise gym equipment."
    )
    assert "Keep this photo" in note and "nothing changes" in note
    assert "Roboflow (hosted inference" in privacy_note("roboflow", None, settings)
    assert "OpenAI or Anthropic" in privacy_note("none", None, settings)


def test_recognize_vision_happy_path(api: TestClient) -> None:
    vision = MockVisionClient(
        _answer(
            _item("chest_press_machine", 0.93, _nbox(0.2, 0.1, 0.5, 0.8), "plate-loaded press"),
            _item("arm_curl_machine", 0.88, None, "preacher pad"),
            _item("bench", 0.45, _nbox(0.0, 0.7, 0.2, 0.3)),
            _item("lateral_raise_machine", 0.8, None),
            _item("mat", 0.2, None),
        ),
        name="openai",
        model="gpt-6-luna",
    )
    _inject(api, vision, None)
    res = _upload(api)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["mode"] == "vision"
    assert body["provider"]["name"] == "openai" and body["provider"]["model_id"] == "gpt-6-luna"
    assert body["providers"] == [
        {
            "name": "openai",
            "model_id": "gpt-6-luna",
            "latency_ms": 1,
            "inference_id": "mock",
            "input_tokens": None,
            "output_tokens": None,
            "failed": None,
        }
    ]
    assert body["image"] == {"width": W, "height": H}
    assert [s["equipment"] for s in body["suggestions"]] == [
        "chest_press_machine",
        "arm_curl_machine",
        "bench",
    ]
    assert all(s["source"] == "vision" for s in body["suggestions"])
    assert body["suggestions"][0]["note"] == "plate-loaded press"
    assert body["detections"][0]["box"] == {"x": 460.8, "y": 384.0, "width": 512.0, "height": 614.4}
    assert body["detections"][1]["box"] is None
    assert body["ambiguous"] == [] and body["unsupported"] == [] and body["unknown"] == []
    assert body["dropped_unknown_ids"] == 1 and body["below_threshold"] == 1
    assert any("nothing is added until you confirm" in n for n in body["notes"])
    assert any("brand catalogue" in n for n in body["notes"])
    assert any("1 answer(s) outside the app's equipment list" in n for n in body["notes"])
    assert not any("detector" in n.lower() for n in body["notes"])
    # the prompt carried the vocabulary and the prepared JPEG, never the original upload
    [call] = vision.calls
    assert "- chest_press_machine: Chest press machine" in call["user"]
    assert call["jpeg_bytes"] < len(_photo())
    # recognition is read-only
    assert api.get("/api/locations").json() == []


def test_recognize_vision_nothing_visible(api: TestClient) -> None:
    _inject(api, MockVisionClient(_answer(none_visible=True)), None)
    body = _upload(api).json()
    assert body["detections"] == [] and body["suggestions"] == []
    assert any("No equipment was recognised" in n for n in body["notes"])


@pytest.mark.parametrize(
    "error, status, words",
    [
        (ProviderError("timeout", "The vision model did not answer in time"), 504, "in time"),
        (ProviderError("auth", "The vision model rejected the server's credentials"), 502, "cred"),
        (ProviderError("rate_limited", "The vision model is busy; try again shortly"), 503, "busy"),
        (ProviderError("unavailable", "The vision model is unavailable"), 502, "unavailable"),
        (ProviderError("network", "The vision model could not be reached"), 502, "reached"),
    ],
)
def test_recognize_vision_failures_point_to_manual_entry(
    api: TestClient, error: ProviderError, status: int, words: str
) -> None:
    _inject(api, MockVisionClient(error), None)
    res = _upload(api)
    assert res.status_code == status
    detail = res.json()["detail"]
    assert words in detail and "by hand" in detail


def test_recognize_vision_malformed_json_is_a_502(api: TestClient) -> None:
    _inject(api, MockVisionClient("I see a chest press and a bench."), None)
    res = _upload(api)
    assert res.status_code == 502 and "unreadable" in res.json()["detail"]


def test_recognize_without_any_key_is_503(api: TestClient) -> None:
    _inject(api, None, None)
    res = _upload(api)
    assert res.status_code == 503 and "no AI or Roboflow key" in res.json()["detail"]


def test_explicit_setting_narrows_the_providers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AWP_RECOGNITION_PROVIDER", "roboflow")
    equipment_route.reset_rate_limit()
    vision = MockVisionClient(_answer(_item("bench", 0.9)))
    with make_client(tmp_path / "narrow.db", monkeypatch) as c:
        sign_in(c, TEST_ADMIN["username"], TEST_ADMIN["password"])
        _inject(c, vision, _roboflow([_pred("leg press", 0.9, 300, 300)]))
        body = _upload(c).json()
        assert body["mode"] == "roboflow" and vision.calls == []
        assert [s["equipment"] for s in body["suggestions"]] == ["leg_press_machine"]
        assert body["provider"]["name"] == "roboflow"
        monkeypatch.setenv("AWP_RECOGNITION_PROVIDER", "vision")
        from app.config import get_settings

        get_settings.cache_clear()
        _inject(c, None, _roboflow([]))
        assert _upload(c).status_code == 503
    c.app.dependency_overrides.clear()
    get_settings.cache_clear()
    from app import db

    db.reset_engine_for_tests()


def test_nothing_sensitive_is_logged(api: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    jpeg = _photo()
    vision = MockVisionClient(ProviderError("timeout", "The vision model did not answer in time"))
    vision.name = "openai"
    _inject(api, vision, None)
    with caplog.at_level(logging.DEBUG):
        res = _upload(api, jpeg)
    assert res.status_code == 504
    text = caplog.text + res.text
    assert "test-key" not in text
    assert base64.b64encode(jpeg[:64]).decode()[:40] not in text


# ---- the merge (mode both) ------------------------------------------------------------------


def _both_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWP_RECOGNITION_PROVIDER", "both")
    from app.config import get_settings

    get_settings.cache_clear()


@pytest.fixture
def both(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    _both_env(monkeypatch)
    yield api
    from app.config import get_settings

    get_settings.cache_clear()


def test_iou_is_symmetric_and_zero_without_a_box() -> None:
    a = Box(x=100, y=100, width=100, height=100)
    b = Box(x=150, y=100, width=100, height=100)
    assert iou(a, a) == 1.0 and round(iou(a, b), 4) == round(1 / 3, 4) == round(iou(b, a), 4)
    assert iou(a, None) == 0.0 and iou(None, b) == 0.0


def test_combine_merges_resolves_supersedes_and_appends() -> None:
    label_map = load_label_map()
    vision = map_text(
        _answer(
            # the owner's case: a chest press the detector calls a lateral raise machine
            _item("chest_press_machine", 0.9, _nbox(0.3, 0.2, 0.4, 0.6)),
            _item("seated_leg_curl_machine", 0.8, _nbox(0.75, 0.3, 0.2, 0.5)),
            _item("bench", 0.6, None),
        ),
        W,
        H,
        0.4,
    )
    roboflow = map_detections(
        [
            # same box as the chest press → superseded (dropped, counted)
            RawDetection(
                label="lateral raises machine",
                confidence=0.5,
                box=Box(x=512, y=384, width=400, height=450),
            ),
            # ambiguous label whose candidate the vision model named → resolved into it
            RawDetection(
                label="reg curl machine",
                confidence=0.7,
                box=Box(x=870, y=420, width=200, height=380),
            ),
            # something the vision model did not name, elsewhere → detector-only suggestion
            RawDetection(
                label="Lat Pull Down", confidence=0.66, box=Box(x=80, y=600, width=120, height=200)
            ),
            # unknown label far from any vision box → still listed
            RawDetection(
                label="treadmill", confidence=0.9, box=Box(x=900, y=700, width=100, height=100)
            ),
        ],
        0.4,
        label_map,
    )
    m = combine(vision, roboflow)
    assert m.superseded == 1 and m.unsupported == [] and m.below_threshold == 0
    assert [(s.equipment.value, s.source) for s in m.suggestions] == [
        ("chest_press_machine", "vision"),
        ("seated_leg_curl_machine", "both"),
        ("bench", "vision"),
        ("lat_pulldown_machine", "roboflow"),
    ]
    seated = m.suggestions[1]
    assert seated.labels == ["Seated leg curl machine", "reg curl machine"]
    assert len(seated.detection_ids) == 2
    assert m.suggestions[3].note == DETECTOR_ONLY_NOTE
    assert m.ambiguous == []  # the detector's question was answered by the vision model
    assert [u.label for u in m.unknown] == ["treadmill"]
    ids = [d.id for d in m.detections]
    assert ids == list(range(1, len(ids) + 1))  # renumbered without gaps
    assert len(m.detections) == 3 + 3  # three vision, three detector (one dropped)
    assert {d.kind for d in m.detections} == {"equipment", "unknown"}


def test_combine_turns_a_conflict_into_an_ambiguity_question() -> None:
    vision = map_text(
        _answer(_item("chest_fly_machine", 0.7, _nbox(0.3, 0.2, 0.4, 0.6))), W, H, 0.4
    )
    roboflow = map_detections(
        [
            RawDetection(
                label="Chest Press machine",
                confidence=0.75,
                box=Box(x=512, y=384, width=400, height=450),
            )
        ],
        0.4,
        load_label_map(),
    )
    m = combine(vision, roboflow)
    assert m.suggestions == []  # withdrawn: the user decides
    [a] = m.ambiguous
    assert a.detection_id == 1 and a.confidence == 0.75
    assert a.candidates == [Equipment.chest_fly_machine, Equipment.chest_press_machine]
    assert "vision model sees a chest fly (pec deck) machine" in a.question
    assert "detector a chest press machine" in a.question
    assert all(d.kind == "ambiguous" for d in m.detections) and len(m.detections) == 2


def test_combine_without_boxes_cannot_conflict_and_keeps_detector_labels() -> None:
    vision = map_text(_answer(_item("chest_press_machine", 0.9, None)), W, H, 0.4)
    roboflow = map_detections(
        [
            RawDetection(
                label="lateral raises machine",
                confidence=0.5,
                box=Box(x=512, y=384, width=400, height=450),
            ),
            RawDetection(
                label="chest fly machine",
                confidence=0.6,
                box=Box(x=512, y=384, width=400, height=450),
            ),
        ],
        0.4,
        load_label_map(),
    )
    m = combine(vision, roboflow)
    assert m.superseded == 0 and [u.label for u in m.unsupported] == ["lateral raises machine"]
    assert [(s.equipment.value, s.source) for s in m.suggestions] == [
        ("chest_press_machine", "vision"),
        ("chest_fly_machine", "roboflow"),
    ]
    assert m.ambiguous == []


def test_combine_with_one_side_only_is_that_side() -> None:
    vision = map_text(_answer(_item("bench", 0.9, None)), W, H, 0.4)
    assert combine(vision, None) == vision and combine(None, vision) == vision
    with pytest.raises(ValueError):
        combine(None, None)


def test_recognize_both_merges_and_reports_both_providers(both: TestClient) -> None:
    vision = MockVisionClient(
        _answer(_item("chest_press_machine", 0.9, _nbox(0.3, 0.2, 0.4, 0.6))),
        name="openai",
        model="gpt-6-luna",
    )
    _inject(
        both,
        vision,
        _roboflow(
            [
                _pred("lateral raises machine", 0.41, 512, 384, 400, 450),
                _pred("Lat Pull Down", 0.8, 80, 600, 120, 200),
            ]
        ),
    )
    body = _upload(both).json()
    assert body["mode"] == "both"
    assert [p["name"] for p in body["providers"]] == ["openai", "roboflow"]
    assert body["provider"]["name"] == "openai"  # the vision model is the primary answer
    assert [(s["equipment"], s["source"]) for s in body["suggestions"]] == [
        ("chest_press_machine", "vision"),
        ("lat_pulldown_machine", "roboflow"),
    ]
    assert body["unsupported"] == []  # the lateral-raise label under the chest press is gone
    assert any(
        "1 detector label(s) under an item the vision model named" in n for n in body["notes"]
    )
    assert any("brand catalogue" in n for n in body["notes"])
    assert any("13 kinds of gym machine" in n for n in body["notes"])


def test_recognize_both_survives_one_provider_failing(both: TestClient) -> None:
    _inject(
        both,
        MockVisionClient(ProviderError("timeout", "The vision model did not answer in time")),
        _roboflow([_pred("leg press", 0.9, 300, 300)]),
    )
    body = _upload(both).json()
    assert [s["equipment"] for s in body["suggestions"]] == ["leg_press_machine"]
    assert body["providers"][0]["failed"] == "timeout" and body["providers"][1]["failed"] is None
    assert body["provider"]["name"] == "roboflow"
    assert any("vision model did not answer" in n for n in body["notes"])

    _inject(both, MockVisionClient(_answer(_item("bench", 0.9))), _roboflow([], fail=500))
    body = _upload(both).json()
    assert [s["equipment"] for s in body["suggestions"]] == ["bench"]
    assert body["providers"][1]["failed"] == "unavailable"
    assert any("detector did not answer" in n for n in body["notes"])


def test_recognize_both_fails_only_when_both_fail(both: TestClient) -> None:
    _inject(
        both,
        MockVisionClient(ProviderError("timeout", "The vision model did not answer in time")),
        _roboflow([], fail=500),
    )
    res = _upload(both)
    assert res.status_code == 504 and "by hand" in res.json()["detail"]


# ---- confirmation → planner: what the owner's two machines unlock --------------------------


def _unlocked(level: str, item: str) -> set[str]:
    allowed = {"beginner": {"beginner"}, "intermediate": {"beginner", "intermediate"}}[level]

    def feasible(equipment: set[str]) -> set[str]:
        return {
            ex.id
            for ex in load_catalog().exercises
            if ex.level.value in allowed and {e.value for e in ex.equipment} <= equipment
        }

    return feasible({item}) - feasible(set())


def test_recognised_chest_press_and_arm_curl_unlock_only_their_exercises() -> None:
    """Regression (#77): the owner's two machines, once confirmed, unlock exactly the reviewed
    exercises performed on them and nothing else (no cable, barbell or other machine entry)."""
    catalog = load_catalog()
    press = _unlocked("intermediate", "chest_press_machine")
    assert press == {"Leverage_Chest_Press", "Machine_Bench_Press"}
    curl = _unlocked("intermediate", "arm_curl_machine")
    assert curl == {"Machine_Bicep_Curl", "Machine_Preacher_Curls"}
    for ex in catalog.exercises:
        if ex.id in press | curl:
            assert len(ex.equipment) == 1, ex.id
    # and nothing the detector's wrong label would have offered: unsupported unlocks nothing
    assert load_label_map().labels["lateral raises machine"].kind == "unsupported"
