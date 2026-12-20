"""Startup validation/forwarding only: no credential reads, listeners or devices."""
import argparse
from types import SimpleNamespace

import pytest

from agent_kit import mcp_server
from agent_kit.jev_types import Thresholds


GATES = ["--engine", "--backend", "wireless", "--tool-surface", "compact",
         "--url", "https://192.168.1.2", "--token-file", "synthetic-unused",
         "--ca-file", "synthetic-unused", "--keyboard-layout", "us"]
OPT_IN = ["--jev-key-file", "synthetic-unread", "--jev-send-screens"]


def options(args):
    parser = argparse.ArgumentParser()
    mcp_server.add_arguments(parser)
    return parser.parse_args(args)


def test_default_jev_options_remain_valid():
    opts = options([])
    mcp_server._validate_server_options(opts)
    assert opts.jev_tap_threshold == Thresholds().tap


@pytest.mark.parametrize("args", [
    ["--jev-icon-candidates"],
    ["--jev-candidate-threshold", ".9"],
])
def test_retired_candidate_options_refused_before_any_client(monkeypatch, args):
    from agent_kit.wireless_client import WirelessAgentClient
    monkeypatch.setattr(WirelessAgentClient, "from_device", lambda *a, **k: pytest.fail("must not open device"))
    monkeypatch.setattr(mcp_server, "_make_jev", lambda **k: pytest.fail("must not read credential"))
    with pytest.raises(SystemExit) as exc:
        mcp_server.build_server(options(GATES + OPT_IN + args))
    assert exc.value.code == 2


def test_valid_startup_forwards_shared_thresholds_without_real_clients(monkeypatch, tmp_path):
    from agent_kit import action_safety, agentic_server
    from agent_kit.wireless_client import WirelessAgentClient
    client, jev, received = object(), object(), {}
    monkeypatch.setattr(WirelessAgentClient, "from_device", lambda *a, **k: client)
    monkeypatch.setattr(mcp_server, "_make_jev", lambda **k: jev)
    monkeypatch.setattr(action_safety, "ApprovalStore", lambda *a: None)

    def server(client, **kwargs):
        received.update(kwargs)
        return SimpleNamespace()

    monkeypatch.setattr(agentic_server, "AgenticMcpServer", server)
    result = mcp_server.build_server(options(GATES + OPT_IN + [
        "--jev-tap-threshold", ".65", "--approval-db", str(tmp_path / "unused.sqlite")]))
    assert result.client is client and received["jev"] is jev
    assert received["jev_thresholds"] == Thresholds(tap=.65)
