"""Client contract checks using fake keys, synthetic pixels and local transports."""
from __future__ import annotations

import base64
import http.client
import importlib
import io
import json
import socket
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from agent_kit.jev_types import MAX_QUESTIONS, MAX_TEXT, JevError, box, choice, noul
from fake_typesafe import FakeClock, FakeTransport, loopback_server, reply

FAKE_KEY = "obviously-fake-test-key-J1"
QUESTIONS = {"visible": noul("a synthetic dialog is visible")}


@pytest.fixture
def make_client(tmp_path):
    client_class = importlib.import_module("agent_kit.jev").JevClient
    key_file = tmp_path / "fake-key.txt"
    key_file.write_text(" \n" + FAKE_KEY + "\n", encoding="ascii")

    def make(transport=None, **kwargs):
        return client_class(key_file, transport=transport or FakeTransport(), **kwargs)

    return make


@pytest.fixture
def image():
    return Image.new("RGB", (1920, 1080), "navy")


def sent_image(call):
    payload = json.loads(call[3])
    asset = next(iter(payload["assets"].values()))
    data = base64.b64decode(asset["data_base64"], validate=True)
    return payload, Image.open(io.BytesIO(data))


def test_request_shape_resize_and_fresh_asset(make_client, image):
    transport = FakeTransport()
    client = make_client(transport)
    client.ask(image, QUESTIONS, state_text="synthetic context")
    client.ask(image, QUESTIONS)
    call = transport.calls[0]
    payload, jpeg = sent_image(call)
    assert call[0] == "POST"
    assert call[1] == "https://api.typesafe.ai/v1/systemone"
    assert call[2] == {"Authorization": "Bearer " + FAKE_KEY,
                       "Content-Type": "application/json", "TypeSafe-Danger-Zone-Images": "true"}
    assert call[4] == 2.5
    assert jpeg.size == (1568, 882)
    assert jpeg.mode == "RGB" and jpeg.format == "JPEG"
    assert not jpeg.getexif() and not jpeg.info.get("progressive")
    assert payload["model"] == "jev-latest"
    assert payload["questions"] == {"visible": {"type": "noul", "instructions": QUESTIONS["visible"].instructions}}
    asset_key = next(iter(payload["assets"]))
    assert payload["state"] == {"screen": asset_key, "context": "synthetic context"}
    assert json.dumps({k: v for k, v in payload.items() if k != "assets"}).count(asset_key) == 1
    assert asset_key != next(iter(json.loads(transport.calls[1][3])["assets"]))
    assert next(iter(payload["assets"].values()))["format"] == "jpg"


def test_choice_order_and_valid_answers(make_client, image):
    answer = {"pick": {"type": "choice", "choice": "one", "confidence": 0.8,
                       "probabilities": {"none": 0.1, "several": 0.1, "one": 0.8}}}
    transport = FakeTransport((200, reply(answer)))
    result = make_client(transport).ask(image, {"pick": choice("count", [("none", "none"), ("several", "many"), ("one", "one")])})
    assert list(json.loads(transport.calls[0][3])["questions"]["pick"]["criteria"]) == ["none", "several", "one"]
    assert result.choices["pick"].probability == 0.8
    assert result.model == "jev-test"




def test_crop_upscale_and_mapping(make_client, image):
    transport = FakeTransport((200, reply({"where": {"type": "box", "confidence": 0.9,
        "box": {"left": 0.1, "right": 0.9, "top": 0.2, "bottom": 0.8}}})))
    result = make_client(transport).ask(image, {"where": box("button")}, crop=(100, 200, 100, 50))
    assert sent_image(transport.calls[0])[1].size == (560, 280)
    found = result.boxes["where"]
    assert (found.left, found.top, found.right, found.bottom) == pytest.approx((110/1920, 210/1080, 190/1920, 240/1080))


@pytest.mark.parametrize("size", [(1, 1), (280, 280), (1568, 1568), (800, 200), (3000, 1000)])
def test_image_limits(make_client, size):
    transport = FakeTransport()
    make_client(transport).ask(Image.new("RGB", size), QUESTIONS)
    w, h = sent_image(transport.calls[0])[1].size
    assert 280 <= min(w, h) <= max(w, h) <= 1568
    assert 78400 <= w*h <= 2458624


def test_extreme_aspect_no_send(make_client):
    transport = FakeTransport()
    with pytest.raises(ValueError):
        make_client(transport).ask(Image.new("RGB", (1000, 1)), QUESTIONS)
    assert not transport.calls


@pytest.mark.parametrize("kwargs", [
    {"questions": {}}, {"questions": {"bad name": noul("x")}},
    {"questions": {"x"*65: noul("x")}}, {"questions": {"1x": noul("x")}},
    {"questions": {f"q{i}": noul("x") for i in range(MAX_QUESTIONS+1)}},
    {"questions": {"q": "noul"}}, {"crop": (0, 0, 0, 1)},
    {"crop": (-1, 0, 1, 1)}, {"crop": (0, 0, 2000, 1)},
    {"crop": (0, 0, 1.5, 1)}, {"crop": (True, 0, 1, 1)},
    {"state_text": "x"*(MAX_TEXT+1)}, {"state_text": 42},
    {"questions": {"q": choice("x", [(str(i), "x") for i in range(256)])}},
])
def test_validation_before_send(make_client, image, kwargs):
    transport = FakeTransport()
    args = {"questions": QUESTIONS, **kwargs}
    with pytest.raises(ValueError):
        make_client(transport).ask(image, **args)
    assert not transport.calls


@pytest.mark.parametrize("status,code,retries", [
    (400, "bad_request", 0), (413, "bad_request", 0), (415, "bad_request", 0), (422, "bad_request", 0),
    (401, "unauthorized", 0), (429, "rate_limited", 1), (503, "overloaded", 1), (529, "overloaded", 1),
    (500, "unavailable", 0), (502, "unavailable", 0), (404, "bad_request", 0), (302, "bad_request", 0),
])
def test_status_mapping_retry_and_counters(make_client, image, status, code, retries):
    transport = FakeTransport((status, b"never include this server body"))
    sleeps = []
    client = make_client(transport, sleep=sleeps.append)
    with pytest.raises(JevError) as error:
        client.ask(image, QUESTIONS)
    assert error.value.code == code
    assert str(error.value) == code
    assert len(transport.calls) == retries+1
    assert sleeps == [0.2]*retries
    assert client.status()["requests"] == retries+1
    assert client.status()["failures"][code] == retries+1


@pytest.mark.parametrize("status", [429, 503, 529])
def test_retry_success_latency_only_successful_attempt(make_client, image, status):
    clock = FakeClock()
    transport = FakeTransport((status, {}), (200, reply()), clock=clock, duration=0.025)
    sleeps = []
    result = make_client(transport, clock=clock, sleep=sleeps.append).ask(image, QUESTIONS)
    assert result.latency_ms == pytest.approx(25)
    assert sleeps == [0.2] and len(transport.calls) == 2


@pytest.mark.parametrize("exc,code", [(socket.timeout(FAKE_KEY), "timeout"),
    (OSError(FAKE_KEY), "unavailable"), (http.client.HTTPException(FAKE_KEY), "unavailable")])
def test_transport_errors_sanitized(make_client, image, exc, code):
    transport = FakeTransport(exc)
    with pytest.raises(JevError) as error:
        make_client(transport).ask(image, QUESTIONS)
    assert error.value.code == code and FAKE_KEY not in str(error.value)
    assert len(transport.calls) == 1


def test_breaker_probe_doubles_caps_and_success_resets(make_client, image):
    clock = FakeClock()
    transport = FakeTransport(socket.timeout("fake"))
    client = make_client(transport, clock=clock)
    for _ in range(3):
        with pytest.raises(JevError, match="timeout"):
            client.ask(image, QUESTIONS)
    assert client.status()["breaker"] == "open"
    assert client.status()["seconds_until_probe"] == 120
    with pytest.raises(JevError, match="circuit_open"):
        client.ask(image, QUESTIONS)
    assert len(transport.calls) == 3
    cooldown = 120
    for expected in (240, 480, 600, 600):
        clock.advance(cooldown)
        with pytest.raises(JevError, match="timeout"):
            client.ask(image, QUESTIONS)
        assert client.status()["seconds_until_probe"] == expected
        cooldown = expected
    clock.advance(cooldown)
    transport.responses = [(200, reply())]
    client.ask(image, QUESTIONS)
    assert client.status()["breaker"] == "closed"
    transport.responses = [socket.timeout()]
    for _ in range(3):
        with pytest.raises(JevError):
            client.ask(image, QUESTIONS)
    assert client.status()["seconds_until_probe"] == 120


def test_failure_window_and_bad_request_not_counted(make_client, image):
    clock = FakeClock()
    transport = FakeTransport(socket.timeout())
    client = make_client(transport, clock=clock)
    for _ in range(5):
        with pytest.raises(JevError):
            client.ask(image, QUESTIONS)
        clock.advance(61)
    assert client.status()["breaker"] == "closed"
    transport.responses = [(400, {})]
    for _ in range(5):
        with pytest.raises(JevError, match="bad_request"):
            client.ask(image, QUESTIONS)
    assert client.status()["breaker"] == "closed"


def test_unauthorized_permanent(make_client, image):
    clock = FakeClock()
    transport = FakeTransport((401, {}))
    client = make_client(transport, clock=clock)
    with pytest.raises(JevError, match="unauthorized"):
        client.ask(image, QUESTIONS)
    clock.advance(100000)
    with pytest.raises(JevError, match="circuit_open"):
        client.ask(image, QUESTIONS)
    assert len(transport.calls) == 1
    assert client.status()["breaker"] == "unauthorized"


@pytest.mark.parametrize("answer", [
    {}, {"visible": {"type": "box", "noul": 0.8}}, {"visible": {"type": "noul", "noul": True}},
    {"visible": {"type": "noul", "noul": float("nan")}}, {"visible": {"type": "noul", "noul": 1.1}},
])
def test_invalid_noul_or_missing_answer(make_client, image, answer):
    client = make_client(FakeTransport((200, reply(answer))))
    with pytest.raises(JevError, match="bad_response"):
        client.ask(image, QUESTIONS)


@pytest.mark.parametrize("probabilities,chosen", [
    ({"none": 0.1, "one": 0.1}, "one"), ({"none": 0.9, "one": 0.1}, "one"),
    ({"none": 0.5, "other": 0.5}, "none"), ({"none": True, "one": 0}, "none"),
    ({"none": 0.5, "one": 0.5, "extra": 0}, "one"),
])
def test_invalid_choice(make_client, image, probabilities, chosen):
    answer = {"pick": {"type": "choice", "choice": chosen, "confidence": 0.9, "probabilities": probabilities}}
    with pytest.raises(JevError, match="bad_response"):
        make_client(FakeTransport((200, reply(answer)))).ask(image, {"pick": choice("count", {"none": "none", "one": "one"})})


@pytest.mark.parametrize("confidence,edges", [
    (None, [0, 0, 1, 1]), (0.9, [0.8, 0, 0.2, 1]), (0.9, [0, 1, 1, 0]),
    (0.9, [0, 0, 0, 1]), (0.9, [-0.01, 0, 1, 1]), (True, [0, 0, 1, 1]),
])
def test_invalid_box(make_client, image, confidence, edges):
    answer = {"where": {"type": "box", "confidence": confidence, "box": dict(zip(("left", "top", "right", "bottom"), edges))}}
    with pytest.raises(JevError, match="bad_response"):
        make_client(FakeTransport((200, reply(answer)))).ask(image, {"where": box("button")})


def test_box_roundoff_and_choice_tie(make_client, image):
    answers = {"where": {"type": "box", "confidence": 0.9,
        "box": {"left": -1e-10, "top": 0, "right": 1+1e-10, "bottom": 1}},
        "pick": {"type": "choice", "choice": "none", "confidence": 0.5,
                 "probabilities": {"none": 0.5-1e-7, "one": 0.5+1e-7}}}
    result = make_client(FakeTransport((200, reply(answers)))).ask(image,
        {"where": box("x"), "pick": choice("x", {"none": "none", "one": "one"})})
    assert result.boxes["where"].left == 0 and result.boxes["where"].right == 1


@pytest.mark.parametrize("payload", [b"not json", b"[]", b"{}", b"x"*(1024*1024+1),
    json.dumps({**reply(), "model": 42}).encode(),
    json.dumps({**reply(), "usage": {"input_tokens": True, "output_tokens": -1}}).encode()],
    ids=["malformed", "array", "empty", "oversize", "model", "usage"])
def test_invalid_envelope(make_client, image, payload):
    with pytest.raises(JevError, match="bad_response"):
        make_client(FakeTransport((200, payload))).ask(image, QUESTIONS)


@pytest.mark.parametrize("key", ["", " "*10, "x"*513, "fake\x00key", "fake\tkey", "caf\u00e9"])
def test_invalid_keys_disabled(tmp_path, key):
    client_class = importlib.import_module("agent_kit.jev").JevClient
    path = tmp_path / "fake-key.txt"
    path.write_text(key, encoding="utf-8")
    with pytest.raises(JevError) as error:
        client_class(path, transport=FakeTransport())
    assert error.value.code == "disabled"


def test_key_read_once_and_status_redacted(make_client, tmp_path, image):
    client = make_client()
    (tmp_path / "fake-key.txt").write_text("changed-fake-key", encoding="ascii")
    client.ask(image, QUESTIONS)
    status = client.status()
    assert status["enabled"] is True and status["url_host"] == "official"
    assert status["last_model"] == "jev-test"
    assert status["last_latency_ms"] >= 0
    assert FAKE_KEY not in repr(client) + str(client) + json.dumps(status)
    assert "synthetic" not in json.dumps(status) and "https" not in json.dumps(status)
    assert client._transport.calls[0][2]["Authorization"] == "Bearer " + FAKE_KEY


@pytest.mark.parametrize("kwargs", [{"url": "http://api.typesafe.ai/v1/systemone"}, {"url": "https://localhost/x"},
    {"url": "https://user:pass@example.org/x"}, {"url": "https://example.org/x#frag"},
    {"url": "http://127.0.0.1:8765/x"}, {"timeout_ms": 499}, {"timeout_ms": 10001}, {"timeout_ms": True}])
def test_constructor_validation(make_client, kwargs):
    with pytest.raises(ValueError):
        make_client(**kwargs)


def test_custom_status_and_loopback_opt_in(make_client):
    assert make_client(url="https://example.org/x").status()["url_host"] == "custom"
    assert make_client(url="http://127.0.0.1:1234/x", allow_insecure_loopback=True)


def test_loopback_default_transport(tmp_path, image):
    client_class = importlib.import_module("agent_kit.jev").JevClient
    path = tmp_path / "fake-key.txt"
    path.write_text(FAKE_KEY, encoding="ascii")
    with loopback_server() as (url, calls):
        result = client_class(path, url=url, allow_insecure_loopback=True).ask(image, QUESTIONS)
    assert result.nouls["visible"] == 0.9
    assert calls[0][0] == "/v1/systemone"
    assert calls[0][1]["TypeSafe-Danger-Zone-Images"] == "true"


def test_concurrent_requests_and_single_probe(make_client, image):
    clock = FakeClock()
    client = make_client(FakeTransport(socket.timeout()), clock=clock)
    for _ in range(3):
        with pytest.raises(JevError):
            client.ask(image, QUESTIONS)
    clock.advance(120)
    entered, release = threading.Event(), threading.Event()

    def held(*_args):
        entered.set()
        assert release.wait(3)
        return 200, json.dumps(reply()).encode()

    client._transport = held
    with ThreadPoolExecutor(max_workers=2) as pool:
        probe = pool.submit(client.ask, image, QUESTIONS)
        try:
            assert entered.wait(3)
            assert client.status()["breaker"] == "probe"
            with pytest.raises(JevError, match="circuit_open"):
                client.ask(image, QUESTIONS)
        finally:
            release.set()
        assert probe.result().nouls["visible"] == 0.9
    barrier = threading.Barrier(2)

    def parallel(*_args):
        barrier.wait(timeout=3)
        return 200, json.dumps(reply()).encode()

    client._transport = parallel
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: client.ask(image, QUESTIONS), range(2)))
    assert len(results) == 2 and client.status()["requests"] == 6


def test_oversized_error_body_keeps_http_status_and_tls_verification(tmp_path, image, monkeypatch):
    module = importlib.import_module("agent_kit.jev")
    responses = iter([(429, b"x"*(1024*1024)), (200, json.dumps(reply()).encode())])
    connections = []
    reads = []

    class Connection:
        def __init__(self, host, port, *, timeout, context):
            import ssl

            assert host == "api.typesafe.ai" and timeout == 2.5
            assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
            self.status, self.data = next(responses)
            self.closed = False
            connections.append(self)

        def request(self, method, path, *, body, headers):
            assert method == "POST" and path == "/v1/systemone"
            assert headers["TypeSafe-Danger-Zone-Images"] == "true"

        def getresponse(self):
            return self

        def read(self, limit):
            reads.append(limit)
            return self.data[:limit]

        def close(self):
            self.closed = True

    monkeypatch.setattr(module.http.client, "HTTPSConnection", Connection)
    path = tmp_path / "fake-key.txt"
    path.write_text(FAKE_KEY, encoding="ascii")
    sleeps = []
    result = module.JevClient(path, sleep=sleeps.append).ask(image, QUESTIONS)
    assert result.nouls["visible"] == 0.9
    assert sleeps == [0.2]
    assert reads == [1024*1024]*2 and all(connection.closed for connection in connections)


def test_echoed_key_in_model_is_never_exposed(make_client, image):
    transport = FakeTransport((200, {**reply(), "model": "jev-" + FAKE_KEY}))
    client = make_client(transport)
    with pytest.raises(JevError, match="bad_response") as error:
        client.ask(image, QUESTIONS)
    assert FAKE_KEY not in str(error.value) + repr(client) + json.dumps(client.status())


@pytest.mark.parametrize("contents", [
    FAKE_KEY,
    "# raw key file\n\n" + FAKE_KEY + "\n# trailing comment\n",
    "TYPESAFE_API_KEY=" + FAKE_KEY,
    "# synthetic configuration\n\nOTHER=unrelated\n TYPESAFE_API_KEY = " + FAKE_KEY + "\n",
    'TYPESAFE_API_KEY="' + FAKE_KEY + '"\n',
    "TYPESAFE_API_KEY='" + FAKE_KEY + "'\n",
    "UNRELATED=TYPESAFE_API_KEY=misleading-fake-key\nTYPESAFE_API_KEY=" + FAKE_KEY,
    "# synthetic caf\u00e9 comment\nOTHER=caf\u00e9\nTYPESAFE_API_KEY=" + FAKE_KEY,
], ids=["raw", "raw-comments", "env", "env-comments", "double-quotes", "single-quotes", "unrelated", "utf8-comments"])
def test_key_file_forms(tmp_path, image, contents):
    client_class = importlib.import_module("agent_kit.jev").JevClient
    path = tmp_path / "synthetic-key-config.txt"
    path.write_text(contents, encoding="utf-8")
    transport = FakeTransport()
    client = client_class(path, transport=transport)
    client.ask(image, QUESTIONS)
    assert transport.calls[0][2]["Authorization"] == "Bearer " + FAKE_KEY
    assert FAKE_KEY not in repr(client) + str(client) + json.dumps(client.status())


@pytest.mark.parametrize("contents", [
    "", "# placeholder\n\n", "TYPESAFE_API_KEY=", "TYPESAFE_API_KEY=   ",
    'TYPESAFE_API_KEY=""', "TYPESAFE_API_KEY='  '",
    "OTHER=TYPESAFE_API_KEY=obviously-fake-key-like-text\n",
    "# TYPESAFE_API_KEY=obviously-fake-commented-key\nOTHER=unrelated\n",
], ids=["empty", "comments", "empty-env", "whitespace", "empty-quotes", "quoted-whitespace", "unrelated", "commented-out"])
def test_missing_env_key_message_is_fixed(tmp_path, contents):
    client_class = importlib.import_module("agent_kit.jev").JevClient
    path = tmp_path / "synthetic-key-config.txt"
    path.write_text(contents, encoding="ascii")
    with pytest.raises(JevError) as error:
        client_class(path, transport=FakeTransport())
    assert error.value.code == "disabled"
    assert str(error.value) == "Jev key not set"
