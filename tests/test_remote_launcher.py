"""Launcher tests never read provisioned secrets or start a real listener."""

import json
import shutil
import socket
import subprocess

import pytest

from wireless_kvm import remote


@pytest.fixture
def private(tmp_path, monkeypatch):
    directory = tmp_path / "synthetic-private"
    directory.mkdir()
    token = directory / "http-mcp-token"
    token.write_text("synthetic-only", encoding="ascii")
    monkeypatch.setattr(remote, "PRIVATE", directory)
    monkeypatch.setattr(remote, "TOKEN", token)
    return directory


def config(private):
    arguments = ["--url", "https://192.168.1.2", "--token-file", "synthetic-device-token",
                 "--ca-file", "synthetic-device-cert"]
    (private / "mcp-client.json").write_text(json.dumps({"mcpServers": {"wireless-kvm": {"args": arguments}}}))


@pytest.mark.parametrize("configured", [False, True])
def test_stdio_needs_no_http_token_or_route(private, configured, capsys):
    if configured:
        config(private)
    remote.TOKEN.unlink()
    called = []
    result = remote.main(["--stdio", "--layout", "fr", "--url", "https://10.0.0.2",
                          "--engine", "--autonomy", "off", "--protocol-compatibility"],
                         route_resolver=lambda _: pytest.fail("stdio must not resolve a bind route"),
                         serve=lambda args: called.append(args) or 0)
    assert result == 0
    assert called == [["--backend", "wireless", "--url", "https://10.0.0.2",
                       "--token-file", "synthetic-device-token" if configured else str(private / "device-token"),
                       "--ca-file", "synthetic-device-cert" if configured else str(private / "device-cert.pem"),
                       "--keyboard-layout", "fr", "--engine", "--autonomy", "off", "--protocol-compatibility"]]
    assert capsys.readouterr() == ("", "")


def test_stdio_and_bind_route_mutually_exclusive(private):
    with pytest.raises(SystemExit) as error:
        remote.main(["--stdio", "--bind-route", "127.0.0.1", "--layout", "fr"])
    assert error.value.code == 2


@pytest.mark.parametrize("address", ["127.0.0.1", "127.9.8.7", "::1", "10.0.0.1", "10.255.255.254",
                                    "172.16.0.1", "172.31.255.254", "192.168.0.1", "192.168.255.254",
                                    "100.64.0.1", "100.127.255.254", "fc00::1", "fdff::1"])
def test_route_approved_classes(private, address, capsys):
    called = []
    result = remote.main(["--layout", "fr", "--bind-route", "192.168.1.7", "--url", "https://10.0.0.2",
                          "--engine", "--target-os", "windows", "--profile", "normal"],
                         route_resolver=lambda peer: address, serve=lambda args: called.append(args) or 0)
    assert result == 0
    args = called[0]
    assert args[args.index("--bind") + 1] == address
    assert args[args.index("--token-file") + 1] == str(private / "device-token")
    assert args[args.index("--ca-file") + 1] == str(private / "device-cert.pem")
    assert "--autonomy" not in args
    assert args[-5:] == ["--engine", "--target-os", "windows", "--profile", "normal"]
    output = capsys.readouterr()
    assert address in output.err and output.out == ""


@pytest.mark.parametrize("address", ["0.0.0.0", "::", "8.8.8.8", "172.15.255.255", "172.32.0.1",
                                    "100.63.255.255", "100.128.0.1", "169.254.0.1", "224.0.0.1",
                                    "255.255.255.255", "fe80::1", "2001:4860::1", "ff02::1",
                                    "host.invalid", "::ffff:192.168.1.1"])
def test_route_public_wildcard_and_other_classes_refused(private, address, capsys):
    def forbidden(args):
        pytest.fail("unsafe address reached server")

    with pytest.raises(SystemExit) as error:
        remote.main(["--layout", "us", "--bind-route", "10.0.0.3", "--url", "https://10.0.0.2"],
                    route_resolver=lambda peer: address, serve=forbidden)
    assert error.value.code == 2
    assert "never bound to a public or wildcard address" in capsys.readouterr().err


def test_bind_and_bind_route_mutually_exclusive(private):
    with pytest.raises(SystemExit) as error:
        remote.main(["--layout", "us", "--bind", "127.0.0.1", "--bind-route", "10.0.0.1"],
                    serve=lambda args: pytest.fail("must not serve"))
    assert error.value.code == 2


def test_existing_configuration_path_unchanged(private):
    config(private)
    expected = ["--bind", "127.0.0.1", "--port", "8767", "--http-token-file", str(remote.TOKEN),
                "--backend", "wireless", "--url", "https://192.168.1.2", "--token-file",
                "synthetic-device-token", "--ca-file", "synthetic-device-cert", "--keyboard-layout", "us",
                "--engine"]
    assert remote.server_arguments("127.0.0.1", 8767, "us", ["--engine"]) == expected
    called = []
    assert remote.main(["--layout", "us", "--engine"], serve=lambda args: called.append(args) or 0) == 0
    assert called == [expected]


def test_absent_configuration_requires_url(private, capsys):
    with pytest.raises(SystemExit) as error:
        remote.main(["--layout", "us"], serve=lambda args: pytest.fail("must not serve"))
    assert error.value.code == 2
    assert "--url is required" in capsys.readouterr().err


def test_route_failure_stops_before_start(private, capsys):
    def resolver(peer):
        raise OSError("private detail")

    with pytest.raises(SystemExit) as error:
        remote.main(["--layout", "us", "--bind-route", "10.0.0.1"], route_resolver=resolver,
                    serve=lambda args: pytest.fail("must not serve"))
    assert error.value.code == 2
    assert "private detail" not in capsys.readouterr().err


def test_udp_route_resolution_connects_but_never_sends():
    calls = []

    class Socket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            calls.append("close")

        def connect(self, peer):
            calls.append(peer)

        def getsockname(self):
            return ("100.64.1.2", 1234)

    def factory(family, kind, protocol):
        assert (family, kind, protocol) == (socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        return Socket()

    def addresses(peer, port, **kwargs):
        assert peer == "100.64.1.1" and port == 9
        return [(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP, "", (peer, port))]

    assert remote.source_address("100.64.1.1", socket_factory=factory, resolver=addresses) == "100.64.1.2"
    assert calls == [("100.64.1.1", 9), "close"]


def test_explicit_public_bind_refused(private):
    with pytest.raises(SystemExit):
        remote.main(["--layout", "us", "--bind", "0.0.0.0", "--url", "https://10.0.0.2"],
                    serve=lambda args: pytest.fail("must not serve"))


@pytest.fixture(scope="session")
def posix_shell():
    shell = shutil.which("sh")
    if shell is None:
        pytest.skip("POSIX shell unavailable; run launcher tests on the phone")
    try:
        result = subprocess.run([shell, "-c", "exit 0"], capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("POSIX shell cannot run here; run launcher tests on the phone")
    if result.returncode != 0:
        pytest.skip("POSIX shell cannot run here; run launcher tests on the phone")
    return shell




TERMUX_SETTINGS = "BIND_ROUTE=127.0.0.1\nLAYOUT=fr\nURL=https://192.168.1.2\nAUTONOMY=off\n"


































