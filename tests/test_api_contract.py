"""Machine-readable fields needed by independent local tool hosts."""
from kvm.agent import build_openapi


def test_observation_headers_are_documented_with_opaque_ids():
    schema = build_openapi("http://127.0.0.1:8766")
    headers = schema["paths"]["/screenshot"]["get"]["responses"]["200"]["headers"]
    for key in ("X-Observation-Id", "X-Control-Epoch", "X-Source-Generation"):
        assert headers[key]["schema"]["type"] == "string"
    assert headers["X-Frame-Age-Ms"]["schema"]["type"] == "number"
    assert "not physical" in headers["X-Frame-Age-Ms"]["description"]
    assert headers["X-Source-Age-Basis"]["schema"]["type"] == "string"
    assert "lower bound" in headers["X-Source-Age-Ms"]["description"]


def test_raw_timing_reaches_http_headers_and_python_client():
    from unittest.mock import patch

    from agent_kit import LocalKVMClient
    from test_agent_api import Harness
    from test_observations import Relay

    harness = Harness()
    try:
        broker = harness.app.agent.frames
        Relay(broker)
        deliver = broker.deliver_metadata

        def raw_metadata(conn, msg):
            deliver(conn, dict(msg, source_mode="track_processor", source_age_basis="track_timeline",
                              source_age_ms=25, source_seq=7, freshness="fresh"))

        client = LocalKVMClient(f"http://127.0.0.1:{harness.port}", token=harness.token)
        with patch.object(broker, "deliver_metadata", side_effect=raw_metadata):
            shot = client.screenshot(fresh=True)
        assert shot.source_mode == "track_processor"
        assert shot.source_age_basis == "track_timeline"
        assert shot.source_seq == 7
        assert shot.source_age_ms >= 25
    finally:
        harness.close()


def test_action_contract_includes_context_and_uncertainty_errors():
    schema = build_openapi("http://127.0.0.1:8766")
    operation = schema["paths"]["/click"]["post"]
    properties = operation["requestBody"]["content"]["application/json"]["schema"]["properties"]
    assert {"observation_id", "control_epoch", "request_id"} <= properties.keys()
    for code in ("400", "401", "409", "502", "503", "504"):
        assert "application/json" in operation["responses"][code]["content"]
    assert "Retry-After" in operation["responses"]["503"]["headers"]


def test_request_lookup_decodes_supported_identifier_characters():
    from test_agent_api import Harness
    from agent_kit import LocalKVMClient

    harness = Harness()
    try:
        client = LocalKVMClient(f"http://127.0.0.1:{harness.port}", token=harness.token)
        result = client.actions([{"type": "wait", "ms": 1}], request_id="synthetic:one", timeout_ms=10000)
        assert client.request_status("synthetic:one")["ticket"] == result["ticket"]
    finally:
        harness.close()
