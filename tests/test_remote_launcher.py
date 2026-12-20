"""Launcher tests never read provisioned secrets or start a real listener."""

import json
import os
import shutil
import socket
import subprocess
from pathlib import Path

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


@pytest.fixture
def termux_launcher(tmp_path, posix_shell):
    root = tmp_path / "project"
    script = root / "wireless_kvm/termux/pocket-agent.sh"
    script.parent.mkdir(parents=True)
    source = Path(__file__).resolve().parents[1] / "wireless_kvm/termux/pocket-agent.sh"
    script.write_bytes(source.read_bytes().replace(b"\r\n", b"\n"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # These executables only record launcher arguments; no MCP or device starts.
    stub_shell = "/bin/sh" if os.name == "nt" else posix_shell
    for name, body in {"termux-wake-lock": "exit 0\n", "python": "printf '%s\\n' \"$@\"\n"}.items():
        stub = bin_dir / name
        stub.write_bytes(("#!" + stub_shell + "\n" + body).encode("utf-8"))
        stub.chmod(0o700)
    config = tmp_path / ".config/pocket-agent/env"
    config.parent.mkdir(parents=True)
    def run(settings):
        config.write_bytes(settings.encode("utf-8"))
        result = subprocess.run([posix_shell, str(script)], cwd=tmp_path, capture_output=True, text=True,
                                timeout=10, env={**os.environ, "HOME": tmp_path.as_posix(),
                                                 "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"]})
        assert not (root / "injected").exists()
        assert not (tmp_path / "injected").exists()
        return result

    return run


TERMUX_SETTINGS = "BIND_ROUTE=127.0.0.1\nLAYOUT=fr\nURL=https://192.168.1.2\nAUTONOMY=off\n"


@pytest.mark.parametrize("proxy", [None, "", "http://127.0.0.1:1055", "http://[::1]:1055"])
@pytest.mark.parametrize("pin", [None, "0", "1"])
def test_termux_tailnet_options_are_explicit(termux_launcher, monkeypatch, proxy, pin):
    monkeypatch.setenv("TAILSCALE_PROXY", "http://127.0.0.1:1055")
    monkeypatch.setenv("PIN_CERTIFICATE", "1")
    settings = TERMUX_SETTINGS + "TRANSPORT=stdio\n"
    if proxy is not None:
        settings += f"TAILSCALE_PROXY={proxy}\n"
    if pin is not None:
        settings += f"PIN_CERTIFICATE={pin}\n"
    result = termux_launcher(settings)
    assert result.returncode == 0, result.stderr
    args = result.stdout.splitlines()
    assert args.count("--tailscale-proxy") == bool(proxy)
    if proxy:
        assert args[args.index("--tailscale-proxy") + 1] == proxy
    assert args.count("--pin-certificate") == (pin == "1")


@pytest.mark.parametrize("setting", [
    "TAILSCALE_PROXY=http://10.0.0.1:1055", "TAILSCALE_PROXY=http://localhost:1055",
    "TAILSCALE_PROXY=http://127.0.0.1:0", "TAILSCALE_PROXY=http://127.0.0.1:65536",
    "TAILSCALE_PROXY=http://127.0.0.1:1055;touch injected",
    "TAILSCALE_PROXY=http://127.0.0.1:1055/path", "PIN_CERTIFICATE=true",
])
def test_invalid_tailnet_launcher_stops_before_python(termux_launcher, setting):
    result = termux_launcher(TERMUX_SETTINGS + setting + "\n")
    assert result.returncode == 2 and result.stdout == ""


@pytest.mark.parametrize("transport", ["http", "stdio"])
@pytest.mark.parametrize("value", [None, "0", "1"])
def test_termux_raw_points_require_explicit_operator_setting(termux_launcher, monkeypatch, transport, value):
    monkeypatch.setenv("ENGINE_RAW_POINTS", "1")
    settings = TERMUX_SETTINGS + "TRANSPORT=" + transport + "\n"
    if value is not None:
        settings += "ENGINE_RAW_POINTS=" + value + "\n"
    result = termux_launcher(settings)
    assert result.returncode == 0, result.stderr
    arguments = result.stdout.splitlines()
    assert arguments.count("--engine-raw-points") == (1 if value == "1" else 0)
    assert "--engine" in arguments


@pytest.mark.parametrize("setting,message", [
    ("ENGINE_RAW_POINTS=true\n", "ENGINE_RAW_POINTS must be 0 or 1"),
    ("ENGINE_RAW_POINTS=1;touch injected\n", "ENGINE_RAW_POINTS must be 0 or 1"),
    ("ENGINE=0\nENGINE_RAW_POINTS=1\n", "ENGINE_RAW_POINTS requires ENGINE=1"),
    ("ENGINE_RAW_POINTS=1\nENGINE_RAW_POINTS=0\n", "duplicate setting"),
])
def test_termux_invalid_raw_points_refused_before_python(termux_launcher, setting, message):
    result = termux_launcher(TERMUX_SETTINGS + setting)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == "Pocket Agent launcher refused: " + message + "\n"


@pytest.mark.parametrize("transport", ["http", "stdio", "", "tcp", "stdio;touch injected"])
def test_termux_selects_one_transport(termux_launcher, transport):
    result = termux_launcher(TERMUX_SETTINGS + "TRANSPORT=" + transport + "\nPROTOCOL_COMPATIBILITY=1\n")
    if transport not in ("http", "stdio"):
        assert result.returncode == 2
        assert result.stdout == ""
        assert result.stderr == "Pocket Agent launcher refused: TRANSPORT must be http or stdio\n"
        return
    assert result.returncode == 0, result.stderr
    args = result.stdout.splitlines()
    assert ("--stdio" in args) == (transport == "stdio")
    assert ("--bind-route" in args) == (transport == "http")
    assert ("--port" in args) == (transport == "http")
    assert "--protocol-compatibility" in args


@pytest.mark.parametrize("value", [None, "0", "1", "", "true", "2", "1;touch injected"])
def test_termux_protocol_compatibility_is_explicit(termux_launcher, monkeypatch, value):
    monkeypatch.setenv("PROTOCOL_COMPATIBILITY", "1")
    settings = TERMUX_SETTINGS
    if value is not None:
        settings += "PROTOCOL_COMPATIBILITY=" + value + "\n"
    result = termux_launcher(settings)
    if value in (None, "0", "1"):
        assert result.returncode == 0, result.stderr
        assert result.stdout.splitlines().count("--protocol-compatibility") == (value == "1")
        assert "off" in result.stdout.splitlines()
    else:
        assert result.returncode == 2
        assert result.stdout == ""
        assert result.stderr == "Pocket Agent launcher refused: PROTOCOL_COMPATIBILITY must be 0 or 1\n"


@pytest.mark.parametrize("host", [None, "100.64.0.12", "pocket-agent.example.ts.net", "fd7a:115c:a1e0::12",
                                  "*.example.com", "https://example.com", "x;touch injected",
                                  "$(touch injected)", "host --autonomy full", "", "a" * 254])
def test_termux_allow_host_is_one_optional_argument(termux_launcher, host):
    settings = TERMUX_SETTINGS
    if host is not None:
        settings += "ALLOW_HOST=" + host + "\n"
    result = termux_launcher(settings)
    if host in (None, "100.64.0.12", "pocket-agent.example.ts.net", "fd7a:115c:a1e0::12"):
        assert result.returncode == 0, result.stderr
        args = result.stdout.splitlines()
        assert args[args.index("--bind-route") + 1] == "127.0.0.1"
        assert args[args.index("--autonomy") + 1] == "off"
        if host is None:
            assert "--allow-host" not in args
        else:
            assert args.count("--allow-host") == 1
            assert args[args.index("--allow-host") + 1] == host
    else:
        assert result.returncode == 2
        assert result.stdout == ""
        assert "ALLOW_HOST" in result.stderr


@pytest.mark.parametrize("settings", ["", "JEV_SEND_SCREENS=0\n", "JEV_KEY_FILE=\nJEV_SEND_SCREENS=0\n"])
def test_termux_jev_is_disabled_by_default(termux_launcher, monkeypatch, settings):
    # Only startup settings may enable Jev, including when the parent has these names.
    monkeypatch.setenv("JEV_KEY_FILE", "/synthetic/inherited-secret")
    monkeypatch.setenv("JEV_SEND_SCREENS", "1")
    result = termux_launcher(TERMUX_SETTINGS + settings)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout.splitlines() == [
        "-m", "wireless_kvm.remote", "--bind-route", "127.0.0.1", "--port", "8767",
        "--layout", "fr", "--url", "https://192.168.1.2", "--engine", "--target-os", "unknown",
        "--profile", "normal", "--autonomy", "off",
    ]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("autonomy", [None, "off", "full"])
def test_termux_jev_pair_is_quoted_without_reading_key_file(termux_launcher, reverse, autonomy):
    # This file does not exist. The launcher must only forward its path to Python.
    key_path = "/synthetic/not provisioned/jev credential"
    pair = ["JEV_KEY_FILE=" + key_path, "JEV_SEND_SCREENS=1"]
    if reverse:
        pair.reverse()
    settings = TERMUX_SETTINGS.replace("AUTONOMY=off\n", "") + "ALLOW_HOST=100.64.0.12\n"
    if autonomy is not None:
        settings += "AUTONOMY=" + autonomy + "\n"
    if autonomy == "full":
        settings += "AUTONOMY_MAX_ACTIONS=7\nAUTONOMY_MAX_SECONDS=30\nAUTONOMY_STOP_ON_LOOP=1\n"
    result = termux_launcher(settings + "\n".join(pair) + "\n")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    args = result.stdout.splitlines()
    assert args.count("--jev-key-file") == args.count("--jev-send-screens") == 1
    index = args.index("--jev-key-file")
    assert args[index:index + 3] == ["--jev-key-file", key_path, "--jev-send-screens"]
    remaining = args[:index] + args[index + 3:]
    expected = ["-m", "wireless_kvm.remote", "--bind-route", "127.0.0.1", "--port", "8767",
                "--layout", "fr", "--url", "https://192.168.1.2", "--allow-host", "100.64.0.12",
                "--engine", "--target-os", "unknown", "--profile", "normal"]
    if autonomy is not None:
        expected += ["--autonomy", autonomy]
    if autonomy == "full":
        expected += ["--autonomy-max-actions", "7", "--autonomy-max-seconds", "30", "--autonomy-stop-on-loop"]
    assert remaining == expected


@pytest.mark.parametrize("settings", [
    "JEV_KEY_FILE=/synthetic/sensitive-path\n",
    "JEV_KEY_FILE=/synthetic/sensitive-path\nJEV_SEND_SCREENS=0\n",
    "JEV_SEND_SCREENS=1\n",
    "JEV_KEY_FILE=\nJEV_SEND_SCREENS=1\n",
])
def test_termux_jev_one_sided_settings_refused_before_python(termux_launcher, settings):
    result = termux_launcher(TERMUX_SETTINGS + settings)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == (
        "Pocket Agent launcher refused: Jev requires JEV_KEY_FILE and JEV_SEND_SCREENS=1 together\n"
    )


@pytest.mark.parametrize("duplicate", [
    "JEV_KEY_FILE=/synthetic/sensitive-path\n", "JEV_SEND_SCREENS=1\n", "JEV_SEND_SCREENS=0\n",
])
def test_termux_jev_duplicates_refused_before_python(termux_launcher, duplicate):
    settings = "JEV_KEY_FILE=/synthetic/sensitive-path\nJEV_SEND_SCREENS=1\n" + duplicate
    result = termux_launcher(TERMUX_SETTINGS + settings)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == "Pocket Agent launcher refused: duplicate setting\n"


@pytest.mark.parametrize("value", ["", "2", "01", "true", "yes", " 1", "1 ", "1;touch injected",
                                   "$(touch injected)", "`touch injected`"])
def test_termux_jev_invalid_acknowledgement_refused_without_values(termux_launcher, value):
    settings = "JEV_KEY_FILE=/synthetic/sensitive-path\nJEV_SEND_SCREENS=" + value + "\n"
    result = termux_launcher(TERMUX_SETTINGS + settings)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == "Pocket Agent launcher refused: JEV_SEND_SCREENS must be 0 or 1\n"


@pytest.mark.parametrize("path", [
    "relative/sensitive-path", "~/sensitive-path", "C:/synthetic/sensitive-path",
    " /synthetic/sensitive-path", '"/synthetic/sensitive path"',
    "/synthetic/$(touch injected)", "/synthetic/`touch injected`", "/synthetic/${HOME}",
    "/synthetic/x;touch injected", "/synthetic/x&touch injected", "/synthetic/x|touch injected",
    "/synthetic/x>injected", "/synthetic/x<injected", "/synthetic/(touch injected)",
    "/synthetic/{a,b}", "/synthetic/[ab]", "/synthetic/*", "/synthetic/?", "/synthetic/!x",
    "/synthetic/#comment", "/synthetic/~x", "/synthetic/'quoted'", '/synthetic/"quoted"',
    "/synthetic/\\escaped", "/synthetic/tab\tpath", "/synthetic/cr\rpath",
])
def test_termux_jev_invalid_or_shell_path_refused_without_execution_or_values(termux_launcher, path):
    settings = "JEV_KEY_FILE=" + path + "\nJEV_SEND_SCREENS=1\n"
    result = termux_launcher(TERMUX_SETTINGS + settings)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == "Pocket Agent launcher refused: invalid JEV_KEY_FILE path\n"


def test_termux_capability_paths_and_secret_aliases_are_single_arguments(termux_launcher):
    result = termux_launcher(TERMUX_SETTINGS + "TRANSPORT=stdio\n"
        "WORKFLOW_SAVE_DIR=/synthetic/my workflows\nCORPUS_ROOT=/synthetic/notes\n"
        "TYPING_SECRET_DIR=/synthetic/typing.private\nTYPING_SECRETS=login,work-pass\n")
    assert result.returncode == 0, result.stderr
    args = result.stdout.splitlines()
    for option, value in [("--workflow-save-dir", "/synthetic/my workflows"),
                          ("--corpus-root", "/synthetic/notes"),
                          ("--typing-secret-dir", "/synthetic/typing.private")]:
        assert args[args.index(option) + 1] == value
    assert args.count("--typing-secret") == 2
    assert args[-4:] == ["--typing-secret", "login", "--typing-secret", "work-pass"]


@pytest.mark.parametrize("extra", [
    "WORKFLOW_SAVE_DIR=/synthetic\nENGINE=0\n", "CORPUS_ROOT=relative\n",
    "CORPUS_ROOT=/synthetic/$(bad)\n", "TYPING_SECRETS=login\n",
    "TYPING_SECRET_DIR=/synthetic\nTYPING_SECRETS=login,login\n",
    "TYPING_SECRET_DIR=/synthetic\nTYPING_SECRETS=Login\n",
    "TYPING_SECRET_DIR=/synthetic\nTYPING_SECRETS=login,\n",
    "TYPING_SECRET_DIR=/synthetic\nTYPING_SECRETS=login;bad\n",
    "TYPING_SECRET_DIR=/synthetic\nTYPING_SECRETS=login\nTRANSPORT=http\n",
])
def test_termux_invalid_capability_settings_fail_before_python(termux_launcher, extra):
    result = termux_launcher(TERMUX_SETTINGS + extra)
    assert result.returncode == 2
    assert result.stdout == ""


def test_empty_phone_credential_store_does_not_enable_secret_access(termux_launcher):
    result = termux_launcher(TERMUX_SETTINGS + "TYPING_SECRET_DIR=/synthetic\nTYPING_SECRETS=\n")
    assert result.returncode == 0, result.stderr
    assert "--typing-secret" not in result.stdout


@pytest.mark.parametrize("value", ["0", "1", "true", "1;touch injected"])
def test_retired_icon_setting_preserves_disabled_profiles_only(termux_launcher, value):
    result = termux_launcher(TERMUX_SETTINGS + f"JEV_ICON_CANDIDATES={value}\n")
    if value == "0":
        assert result.returncode == 0, result.stderr
        assert "--jev-icon-candidates" not in result.stdout
    else:
        assert result.returncode == 2 and result.stdout == ""
        assert "icon candidate strategy was removed" in result.stderr
