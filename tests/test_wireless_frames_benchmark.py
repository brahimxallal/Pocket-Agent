"""The frame benchmark must stay synthetic and preserve output comparisons."""
import pytest

from benchmark_wireless_frames import FrameDevice, make_jpeg, run_case


def test_frame_benchmark_fixture_is_deterministic_and_read_only():
    image = make_jpeg((320, 180), "detail", seed=17)
    assert image == make_jpeg((320, 180), "detail", seed=17)
    device = FrameDevice(image, (320, 180))
    with pytest.raises(AssertionError, match="Only synthetic status/frame reads"):
        device.request("POST", "/connect")


def test_frame_benchmark_checks_both_pipelines_and_exact_outputs():
    from agent_kit.wireless_client import WirelessAgentClient
    from wireless_kvm.bridge import Bridge
    result = run_case((Bridge, WirelessAgentClient), (Bridge, WirelessAgentClient),
                      size=(320, 180), kind="ui", iterations=2, warmup=1, seed=17)
    assert result["output_equivalent"] is True
    for name in ("frame_conversion", "adapter_screenshot"):
        assert result[name]["samples_per_variant"] == 2
        for variant in ("before", "after"):
            assert result[name][variant]["median_ms"] >= 0
            assert result[name][variant]["p95_ms"] >= 0
    assert result["requests_per_adapter_capture"] == {"status": 1, "frame": 2}
