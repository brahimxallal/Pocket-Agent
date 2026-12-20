"""Regression tests for wireless_kvm, agent_kit.wireless_client, and Termux scripts.

All tests use synthetic fixtures, fake devices, and isolated temporary directories.
"""

import base64
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import shutil
import ssl
import stat
import subprocess
import sys
import tarfile
import threading
import time
from types import SimpleNamespace

import pytest
from PIL import Image

from agent_kit import file_secrets as files
from agent_kit.kvm_client import LocalKVMError
from agent_kit.wireless_client import WirelessAgentClient, _stale_diagnostics
from test_file_secrets import SyntheticPOSIX
from test_wireless import FakeDevice, capable_bridge, command_bodies
from test_wireless_agent import ScreenDevice
from test_wireless_sequence import FakeConnection, connected, transport_device
from wireless_fake_v3 import FakeDeviceV3
from wireless_kvm import bridge as bridge_mod
from wireless_kvm import d7_hd_trial, jev_eval, measure, offline_runtime, ota_upload
from wireless_kvm import phone_bundle, phone_codex, phone_secrets, provision, remote, video_mode
from wireless_kvm.bridge import Bridge, Device, FrameError
from wireless_kvm.mcp import serve as mcp_serve
from wireless_kvm.timeline import Compiler

ROOT = Path(__file__).resolve().parents[1]


def _posix_shell():
    for candidate in ("sh", "bash"):
        found = shutil.which(candidate)
        if not found:
            continue
        try:
            probe = subprocess.run([found, "-c", "exit 0"], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if probe.returncode == 0:
            return found
    pytest.skip("POSIX shell unavailable")


def _load_phoneuse_client(monkeypatch):
    scripts = ROOT / "wireless_kvm/termux/codex/skills/phone-use/scripts"
    monkeypatch.syspath_prepend(str(scripts))
    spec = importlib.util.spec_from_file_location("phoneuse_client_fix_test", scripts / "phoneuse_client.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- Group 1: C3 / C4 Phone Codex & Secrets ---


def test_phone_codex_alphanumeric_env_keys_and_atomic_0600_replace(tmp_path, monkeypatch):
    home = tmp_path / "home"
    env_bytes = (
        b"TRANSPORT=stdio\nURL=https://192.0.2.1\nBIND_ROUTE=127.0.0.1\n"
        b"LAYOUT=fr\nD7_MODE=1\nV3_FLAG=0\n"
    )
    updated = phone_codex._settings(env_bytes, home).decode("utf-8")
    assert "D7_MODE=1\n" in updated and "V3_FLAG=0\n" in updated
    with pytest.raises(ValueError):
        phone_codex._settings(b"1BAD=1\nTRANSPORT=stdio\nURL=https://192.0.2.1\nBIND_ROUTE=127.0.0.1\nLAYOUT=fr\n", home)

    opens = []
    real_open = os.open

    def spy_open(path, flags, mode=0o777, *args, **kwargs):
        opens.append((Path(path), flags, mode))
        return real_open(path, flags, mode, *args, **kwargs)

    monkeypatch.setattr(phone_codex.os, "open", spy_open)
    target = tmp_path / "nested/secret.toml"
    phone_codex._replace(target, b"synthetic", 0o600)
    assert target.read_bytes() == b"synthetic"
    assert len(opens) == 1
    _, flags, mode = opens[0]
    assert mode == 0o600 and (flags & os.O_CREAT) and (flags & os.O_EXCL)


def test_phone_secrets_dir_lock_and_bounded_backup_retention(tmp_path, monkeypatch):
    # 1. Verify _dir_lock calls flock LOCK_EX -> LOCK_UN (even on error) when real os + fcntl present.
    events = []
    fake_fcntl = SimpleNamespace(
        LOCK_EX=2, LOCK_UN=8,
        flock=lambda fd, op: events.append((fd, op)),
    )
    monkeypatch.setattr(phone_secrets, "_fcntl", fake_fcntl)
    monkeypatch.setattr(files, "_os", os)
    with phone_secrets._dir_lock(77):
        assert events == [(77, 2)]
    assert events == [(77, 2), (77, 8)]

    events.clear()
    with pytest.raises(RuntimeError):
        with phone_secrets._dir_lock(88):
            raise RuntimeError("boom")
    assert events == [(88, 2), (88, 8)]

    # 2. Verify _enroll bounds .env-before-typing-*.bak retention to _MAX_BACKUPS.
    fake = SyntheticPOSIX()
    monkeypatch.setattr(files, "_os", fake)
    monkeypatch.setattr(files, "_POSIX", True)
    home = tmp_path / "home"
    settings = home / ".config/pocket-agent/env"
    settings.parent.mkdir(parents=True)
    settings.write_bytes(b"TRANSPORT=stdio\nLAYOUT=fr\n")
    unrelated = settings.parent / "keep-me.bak"
    unrelated.write_bytes(b"operator-owned")
    for idx in range(phone_secrets._MAX_BACKUPS + 3):
        phone_secrets._enroll(home, f"alias{idx}", f"synthetic-val-{idx}")
        # Ensure deterministic distinct mtime ordering across fast Windows filesystems.
        for b_idx, backup in enumerate(sorted(settings.parent.glob(".env-before-typing-*.bak"))):
            t = 1_700_000_000 + idx * 100 + b_idx
            os.utime(backup, (t, t))
    backups = list(settings.parent.glob(".env-before-typing-*.bak"))
    assert len(backups) == phone_secrets._MAX_BACKUPS
    assert unrelated.read_bytes() == b"operator-owned"


# --- Group 2: H21 / H22 / MED-11..13 Bridge & WirelessAgentClient ---


def test_bridge_close_acquires_lock():
    b = Bridge(FakeDevice())
    b.connect()
    closed = threading.Event()

    def run_close():
        b.close()
        closed.set()

    with b.lock:
        worker = threading.Thread(target=run_close)
        worker.start()
        assert not closed.wait(0.05)
    worker.join(timeout=2)
    assert closed.is_set() and b.session is None


def test_run_steps_sequence_rejects_unready_absolute_before_dispatch(monkeypatch):
    b, d, _ = connected(monkeypatch)
    d.absolute = False
    b.connect()
    d.calls.clear()
    assert b.features.get("sequence") == 1
    assert b.absolute_pointer["ready"] is False
    steps = Compiler("robotic", layout="us").click(0.2, 0.3)
    with pytest.raises(ValueError, match="Absolute pointer unavailable"):
        b.run_steps(steps, "seq-no-abs")
    assert not d.calls and b.seq == 0 and "seq-no-abs" not in b.history


def test_run_steps_encode_failure_does_not_set_active_seq_or_query_device(monkeypatch):
    b, d, _ = connected(monkeypatch)
    monkeypatch.setattr(
        bridge_mod, "encode_sequence",
        lambda *a, **k: (_ for _ in ()).throw(ValueError("synthetic encode fail")),
    )
    result = b.run_steps(Compiler("robotic", layout="us").key("a"), "enc-fail")
    assert result["outcome"] == "unknown"
    assert b.seq == 0
    assert not any(path.startswith("/sequence") for _, path, _ in d.calls)


def test_run_steps_completed_sequence_stays_acknowledged_at_deadline(monkeypatch):
    b, d, now = connected(monkeypatch)
    original = d.request

    def slow_but_done(method, path, payload=b""):
        res = original(method, path, payload)
        if method == "POST" and path.startswith("/sequence"):
            now[0] += 5.0  # Clock crosses deadline right as device returns state == "done".
        return res

    d.request = slow_but_done
    result = b.run_steps(Compiler("robotic", layout="us").key("a"), "done-at-deadline", deadline=now[0] + 1.0)
    assert result["outcome"] == "acknowledged"
    assert b.session is not None
    assert not any(path == "/release" for _, path, _ in d.calls)


@pytest.mark.parametrize("bad_age", [None, True, -1, float("nan"), float("inf"), -float("inf"), "5"])
def test_run_steps_rejects_invalid_input_age_ms_without_poisoning_last_input(monkeypatch, bad_age):
    b, d, now = connected(monkeypatch)
    before = b.last_input
    original = d.request

    def bad_response(method, path, payload=b""):
        res, headers, raw = original(method, path, payload)
        if method == "POST" and path.startswith("/sequence"):
            res["input_age_ms"] = bad_age
        return res, headers, raw

    d.request = bad_response
    result = b.run_steps(Compiler("robotic", layout="us").key("a"), "bad-age")
    assert result["outcome"] == "unknown"
    assert b.last_input == before and math.isfinite(b.last_input)


@pytest.mark.parametrize("exc_cls", [ssl.SSLEOFError, ssl.SSLZeroReturnError])
def test_read_frame_retries_once_on_ssl_idle_close(exc_cls):
    d = FakeDevice()
    b = Bridge(d)
    original = d.request
    attempts = 0

    def flaky(method, path, body=b""):
        nonlocal attempts
        if path.startswith("/frame"):
            attempts += 1
            if attempts == 1:
                raise exc_cls("synthetic idle TLS EOF")
        return original(method, path, body)

    d.request = flaky
    frame = b.screenshot(raw=True)
    assert attempts == 2 and frame["frame_id"] == 1


def test_bridge_action_relative_drag_hold_expiry_and_post_delay_cancel(monkeypatch):
    # 1. Relative drag aborts on >=1.3s stall after press.
    b, d = capable_bridge()
    b.connect()
    now = [time.monotonic()]
    monkeypatch.setattr(bridge_mod, "time", SimpleNamespace(monotonic=lambda: now[0]))
    original = d.request

    def slow_drag_press(method, path, body=b""):
        res = original(method, path, body)
        if path == "/command":
            now[0] += 1.4
        return res

    d.request = slow_drag_press
    result = b.action("drag", {"button": "left", "dx": 10, "dy": 5}, "rel-drag")
    assert result["outcome"] == "unknown"
    assert len(command_bodies(d)) == 1

    # 2. Relative click rebuilds remaining step when pre-existing hold expires mid-action.
    b2, d2 = capable_bridge()
    b2.connect()
    b2.action("key_down", {"key": "ctrl"}, "hold-ctrl")
    now2 = [b2.last_input]
    monkeypatch.setattr(bridge_mod, "time", SimpleNamespace(monotonic=lambda: now2[0]))
    orig2 = d2.request

    def slow_click_press(method, path, body=b""):
        res = orig2(method, path, body)
        if path == "/command" and len(command_bodies(d2)) == 2:
            now2[0] += 2.0
        return res

    d2.request = slow_click_press
    res2 = b2.action("click", {"button": "left"}, "rel-click")
    assert res2["outcome"] == "acknowledged"
    assert command_bodies(d2)[-1]["report"] == "00" * 12
    assert not b2.held and not b2.buttons

    # 3. Cancel during final step delay is not reported as acknowledged.
    b3, d3 = capable_bridge()
    b3.connect()
    waits = 0

    def cancel_on_last_delay(seconds):
        nonlocal waits
        waits += 1
        if waits == 2:  # 'a' press delay then release delay (final step of type_text)
            b3.cancelled.set()
        return b3.cancelled.is_set()

    monkeypatch.setattr(b3.cancelled, "wait", cancel_on_last_delay)
    res3 = b3.action("type_text", {"text": "a", "layout": "us"}, "cancel-final-delay")
    assert waits == 2 and res3["outcome"] == "unknown"


def test_frame_locked_validates_before_mutating_watermark_and_wraps_headers():
    d = FakeDevice()
    b = Bridge(d)
    first = b.screenshot(raw=True)
    saved_boot, saved_frame = b.frame_boot, b.last_frame
    assert first["frame_id"] == saved_frame == 1

    original = d.request

    # New boot + corrupt JPEG must not mutate frame_boot / last_frame.
    def bad_jpeg_new_boot(method, path, body=b""):
        _, headers, _ = original(method, path, body)
        headers["x-boot-id"] = "c" * 32
        headers["x-frame-id"] = "5"
        return None, headers, b"not-a-jpeg"

    d.request = bad_jpeg_new_boot
    with pytest.raises(FrameError) as caught:
        b.screenshot(raw=True)
    assert caught.value.code == "frame_invalid"
    assert (b.frame_boot, b.last_frame) == (saved_boot, saved_frame)

    # Malformed headers must wrap as FrameError("frame_invalid"), not KeyError/ValueError.
    def missing_header(method, path, body=b""):
        return None, {"x-frame-age-ms": "not-a-float"}, b"\xff\xd8ok\xff\xd9"

    d.request = missing_header
    with pytest.raises(FrameError) as caught2:
        b.screenshot(raw=True)
    assert caught2.value.code == "frame_invalid"
    assert (b.frame_boot, b.last_frame) == (saved_boot, saved_frame)


def test_device_503_keeps_persistent_tls_when_body_cleanly_read(monkeypatch):
    video_conn = FakeConnection(status=503)
    control_conn = FakeConnection(status=503)
    d = transport_device(monkeypatch, [])
    d._video_conn = video_conn
    d._control_conn = control_conn

    with pytest.raises(ValueError, match="HTTP 503"):
        d._request_once("GET", "/frame?after=0&boot=", b"")
    assert d._video_conn is video_conn and not video_conn.closed

    with pytest.raises(ValueError, match="HTTP 503"):
        d._request_once("GET", "/frames", b"")
    assert d._control_conn is control_conn and not control_conn.closed

    # If response indicates will_close, connection must be dropped.
    closing_conn = FakeConnection(status=503)
    orig_getresponse = closing_conn.getresponse

    def will_close_response():
        resp = orig_getresponse()
        resp.will_close = True
        return resp

    closing_conn.getresponse = will_close_response
    d._video_conn = closing_conn
    with pytest.raises(ValueError, match="HTTP 503"):
        d._request_once("GET", "/frame?after=0&boot=", b"")
    assert d._video_conn is None and closing_conn.closed


def test_wireless_client_release_always_closes_sockets_compile_error_and_mid_compound_release(monkeypatch):
    # 1. _release(closing=True) always closes video & control even if release_all raises.
    class ClosableDevice(Device):
        def __init__(self):
            self.video_closed = False
            self.control_closed = False

        def close_video(self):
            self.video_closed = True

        def close_control(self):
            self.control_closed = True

        def request(self, method, path, body=b""):
            return ScreenDevice().request(method, path, body)

    dev = ClosableDevice()
    client = WirelessAgentClient(Bridge(dev), layout="us")
    client._owned = True
    monkeypatch.setattr(client.bridge, "action", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError, match="boom"):
        client.close()
    assert dev.video_closed and dev.control_closed

    # 2. _compile_action ValueError maps to LocalKVMError("bad_request") before sending anything.
    d2 = ScreenDevice()
    c2 = WirelessAgentClient(Bridge(d2), layout="us", profile="robotic")
    c2.resume()
    shot = c2.screenshot()
    monkeypatch.setattr(c2, "_compile_action", lambda *a, **k: (_ for _ in ()).throw(ValueError("bad timeline")))
    before = len(d2.calls)
    with pytest.raises(LocalKVMError) as err:
        c2.click(0.5, 0.5, observation_id=shot.observation_id, control_epoch=shot.control_epoch, request_id="c-err")
    assert err.value.code == "bad_request"
    assert not any(p == "/command" for _, p, _ in d2.calls[before:])

    # 3. Mid-compound failure when profile=None sends neutral release.
    d3 = ScreenDevice()
    c3 = WirelessAgentClient(Bridge(d3), layout="us", profile=None)
    c3.resume()
    shot3 = c3.screenshot()
    orig_action = c3.bridge.action
    count = 0

    def interrupt_after_first(name, args, request_id, **kwargs):
        nonlocal count
        res = orig_action(name, args, request_id, **kwargs)
        if name == "click_absolute":
            count += 1
            c3._stop_local()  # Epoch changes before second op ("click") in double_click.
        return res

    monkeypatch.setattr(c3.bridge, "action", interrupt_after_first)
    res3 = c3.double_click(0.5, 0.5, observation_id=shot3.observation_id,
                           control_epoch=shot3.control_epoch, request_id="mid-compound")
    assert count == 1 and res3["ok"] is False
    assert d3.calls[-1][1] == "/release"


def test_wireless_client_screenshot_closes_intermediates_and_strips_preflight(monkeypatch):
    d = ScreenDevice()
    c = WirelessAgentClient(Bridge(d), layout="us")
    closed_count = 0
    real_close = Image.Image.close

    def track_close(self):
        nonlocal closed_count
        closed_count += 1
        return real_close(self)

    monkeypatch.setattr(Image.Image, "close", track_close)
    c.screenshot(max_width=80, roi=[0, 0, 160, 90])
    # source + rgb + cropped + resized = at least 4 closed Image objects.
    assert closed_count >= 4

    assert _stale_diagnostics(FrameError("frame_stale", "msg", {
        "stage": "preflight", "preflight_reads": 2, "preflight_ms": 15.0,
    })) is None
    diag = _stale_diagnostics(FrameError("frame_stale", "msg", {
        "stage": "download", "preflight_reads": 2, "preflight_ms": 15.0, "bytes": 100,
    }))
    assert diag == {"stage": "download", "bytes": 100}


# --- Group 3: H23 Security & Credential Hardening ---


def test_provision_c_string_escaping_private_write_and_ca_extension(tmp_path, monkeypatch):
    assert provision._c_string('SYNTHÉTIQUE') == '"SYNTHÉTIQUE"'
    escaped = provision._c_string('a\\b"c\n\r\t\x01\x07\x7f??/0')
    assert "\\u" not in escaped
    assert escaped == '"a\\\\b\\"c\\n\\r\\t\\001\\007\\177?\\?/0"'

    # Verify _write_private uses O_CREAT | O_EXCL with 0o600 and Windows icacls before writing.
    events = []
    real_open = os.open
    real_run = subprocess.run

    def spy_open(path, flags, mode=0o777, *args, **kwargs):
        events.append(("open", Path(path).name, bool(flags & os.O_EXCL), mode))
        return real_open(path, flags, mode, *args, **kwargs)

    def spy_run(cmd, *args, **kwargs):
        if cmd and cmd[0] == "icacls":
            events.append(("icacls", Path(cmd[1]).name, Path(cmd[1]).stat().st_size, kwargs.get("check")))
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(provision.os, "open", spy_open)
    monkeypatch.setattr(provision.subprocess, "run", spy_run)
    secret_file = tmp_path / "device-token"
    provision._write_private(secret_file, "synthetic-secret\n", encoding="ascii")
    assert secret_file.read_text(encoding="ascii") == "synthetic-secret\n"
    assert events[0] == ("open", "device-token", True, 0o600)
    if os.name == "nt":
        # File was 0 bytes (empty) when icacls locked it down, with check=True.
        assert events[1] == ("icacls", "device-token", 0, True)

    # Verify _generate_cert emits CA:TRUE when OpenSSL is available.
    openssl = shutil.which("openssl")
    if not openssl and os.name == "nt":
        cand = Path("C:/Program Files/Git/usr/bin/openssl.exe")
        if cand.is_file():
            openssl = str(cand)
    if openssl:
        cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
        provision._generate_cert(openssl, "192.0.2.55", cert, key)
        info = subprocess.run([openssl, "x509", "-in", str(cert), "-noout", "-text"],
                              capture_output=True, text=True, check=True).stdout
        assert "CA:TRUE" in info and "192.0.2.55" in info


def test_phone_bundle_denylist_binary_preservation_modes_and_atomic_write(tmp_path):
    src = tmp_path / "src"
    for rel in (
        "agent_kit/__init__.py", "wireless_kvm/termux/install.sh",
        "wireless_kvm/termux/service/run", "wireless_kvm/termux/service/down",
        "wireless_kvm/termux/boot/00-pocket-agent",
        "wireless_kvm/termux/codex/skills/phone-use/LICENSE",
    ):
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"line1\r\nline2\r\n")
    binary = src / "wireless_kvm/termux/sample.bin"
    binary.write_bytes(b"\x00\r\n\xff\r\n")
    for denied in ("jev.env", "pw.secret", "old.bak", "dev.crt", "id.p12", ".phoneuse.json"):
        (src / "wireless_kvm/termux" / denied).write_bytes(b"secret-never-packed")

    out = tmp_path / "bundle.tar.gz"
    phone_bundle.build_bundle(out, root=src)
    with tarfile.open(out, "r:gz") as arc:
        items = {m.name: (m, arc.extractfile(m).read()) for m in arc.getmembers()}
    for denied in ("jev.env", "pw.secret", "old.bak", "dev.crt", "id.p12", ".phoneuse.json"):
        assert f"pocket-agent/wireless_kvm/termux/{denied}" not in items
    assert items["pocket-agent/wireless_kvm/termux/sample.bin"][1] == b"\x00\r\n\xff\r\n"
    assert items["pocket-agent/wireless_kvm/termux/install.sh"][1] == b"line1\nline2\n"
    assert items["pocket-agent/wireless_kvm/termux/install.sh"][0].mode == 0o755
    assert items["pocket-agent/wireless_kvm/termux/service/run"][0].mode == 0o755
    assert items["pocket-agent/wireless_kvm/termux/boot/00-pocket-agent"][0].mode == 0o755
    assert items["pocket-agent/wireless_kvm/termux/service/down"][0].mode == 0o644
    assert items["pocket-agent/wireless_kvm/termux/codex/skills/phone-use/LICENSE"][0].mode == 0o644
    assert not list(tmp_path.glob(".pocket-bundle-*.tmp"))


def test_jev_eval_rejects_absolute_traversal_symlink_and_oversized_images(tmp_path, monkeypatch):
    valid_img = tmp_path / "ok.png"
    Image.new("RGB", (32, 32)).save(valid_img)
    outside = tmp_path.parent / "outside-secret.png"
    Image.new("RGB", (32, 32)).save(outside)

    bad_images = [
        str(valid_img),
        "/etc/passwd.png",
        "C:\\Windows\\secret.png",
        "../outside-secret.png",
        "sub/../../outside-secret.png",
    ]
    for bad in bad_images:
        labels = [{"image": bad, "os": "other", "theme": "light", "targets": [], "see": [], "absent": []}]
        with pytest.raises(ValueError):
            jev_eval.evaluate(labels, object(), base_dir=tmp_path,
                              locate=lambda *a: pytest.fail("must reject before locate"),
                              see=lambda *a: pytest.fail("must reject before see"))

    # Symlink escaping base_dir must also be rejected.
    link = tmp_path / "escape.png"
    try:
        link.symlink_to(outside)
    except OSError:
        link = None
    if link is not None:
        labels = [{"image": "escape.png", "os": "other", "theme": "light", "targets": [], "see": [], "absent": []}]
        with pytest.raises(ValueError):
            jev_eval.evaluate(labels, object(), base_dir=tmp_path,
                              locate=lambda *a: pytest.fail("symlink escaped"), see=lambda *a: None)

    # Oversized / decompression-bomb image rejected cleanly as ValueError.
    monkeypatch.setattr(jev_eval, "_MAX_DIMENSION", 16)
    labels = [{"image": "ok.png", "os": "other", "theme": "light", "targets": [], "see": [], "absent": []}]
    with pytest.raises(ValueError, match="size limit"):
        jev_eval.evaluate(labels, object(), base_dir=tmp_path, locate=lambda *a: None, see=lambda *a: None)


def test_remote_new_token_hardening_and_reserved_extra_flags(tmp_path, monkeypatch):
    priv = tmp_path / "priv"
    tok = priv / "http-mcp-token"
    monkeypatch.setattr(remote, "PRIVATE", priv)
    monkeypatch.setattr(remote, "TOKEN", tok)

    # Reserved flags (exact, =val, and argparse abbreviations) are rejected.
    for extra in (
        ["--http-token-file", "/evil"],
        ["--http-token-file=/evil"],
        ["--http-token", "/evil"],
        ["--token-file", "/evil"],
        ["--token-f=/evil"],
        ["--ca-file", "/evil"],
        ["--ca-f", "/evil"],
        ["--backend", "rest"],
        ["--back=rest"],
        ["--keyboard-layout", "us"],
    ):
        with pytest.raises(ValueError, match="reserved option"):
            remote.server_arguments("127.0.0.1", 8767, "fr", extra, url="https://192.0.2.1")

    # On Windows, icacls failure must fail closed and leave no token or temp file; missing USERNAME falls back.
    if os.name == "nt":
        monkeypatch.delenv("USERNAME", raising=False)
        monkeypatch.setattr(remote.getpass, "getuser", lambda: "synthetic-owner")

        def fail_icacls(cmd, *args, **kwargs):
            assert kwargs.get("check") is True
            assert "synthetic-owner:F" in cmd
            raise subprocess.CalledProcessError(1, cmd)

        monkeypatch.setattr(remote.subprocess, "run", fail_icacls)
        with pytest.raises(subprocess.CalledProcessError):
            remote._new_token()
        assert not tok.exists()
        assert not list(priv.glob(".http-mcp-token-*.tmp"))
    else:
        assert remote._new_token() == 0
        assert stat.S_IMODE(tok.stat().st_mode) == 0o600


# --- Group 4: H24 Vendored phone-use ---


def test_phoneuse_clears_unverified_tls_pin_and_preserves_verified_pin(tmp_path, monkeypatch):
    mod = _load_phoneuse_client(monkeypatch)
    reg = tmp_path / "phoneuse.json"
    conn = mod.Connection(reg)
    pin = "a" * 64

    # 1. Unverified pairing (no token / tls_pin_verified) -> _forget_pairing clears tls_pin!
    conn._update("dev1", url="https://192.0.2.10:8443", tls_pin=pin, pending={"pairing_id": "p1"})
    conn._forget_pairing("dev1")
    saved = conn.config["devices"]["dev1"]
    assert "tls_pin" not in saved and "pending" not in saved

    # 2. Failed /pair/request in connect() clears unverified tls_pin persisted during bootstrap!
    monkeypatch.setattr(mod, "identify", lambda addr, tls_pin=None: {
        "device_id": "dev2", "service_instance_id": "inst-1", "tls_pin": "b" * 64,
    })
    monkeypatch.setattr(mod, "post", lambda *a, **k: (_ for _ in ()).throw(
        mod.BridgeError("PAIRING_DENIED", "denied", "dev2", action_executed=False)
    ))
    with pytest.raises(mod.BridgeError):
        conn.connect("https://192.0.2.11:8443")
    assert "tls_pin" not in conn.config["devices"]["dev2"]

    # 3. Verified pairing (has token / tls_pin_verified) -> 401 revocation preserves verified tls_pin!
    conn._update("dev3", url="https://192.0.2.12:8443", tls_pin="c" * 64,
                 token="tok", client_id="cid", tls_pin_verified=True)
    conn._forget_pairing("dev3")
    saved3 = conn.config["devices"]["dev3"]
    assert "token" not in saved3 and saved3.get("tls_pin") == "c" * 64


def test_phoneuse_save_screenshot_rejects_sdcard_and_symlinks(tmp_path, monkeypatch):
    mod = _load_phoneuse_client(monkeypatch)
    payload_b64 = base64.b64encode(b"\xff\xd8synthetic\xff\xd9").decode("ascii")

    def sample():
        return {"captured_at_ms": 1, "screenshot": {"available": True, "data_base64": payload_b64}}

    for bad_path in ("/sdcard/leak.jpg", "/storage/emulated/0/leak.jpg",
                     str(tmp_path / "storage/shared/leak.jpg")):
        val = sample()
        mod.save_screenshot(val, bad_path)
        assert "screenshot_output_error" in val
        assert "saved_path" not in val["screenshot"]

    # Symlink target refused.
    real_target = tmp_path / "outside.jpg"
    link = tmp_path / "link.jpg"
    try:
        link.symlink_to(real_target)
    except OSError:
        link = None
    if link is not None:
        val = sample()
        mod.save_screenshot(val, link)
        assert "screenshot_output_error" in val and not real_target.exists()

    # Private non-symlink target succeeds.
    ok_path = tmp_path / "private" / "ok.jpg"
    val = sample()
    mod.save_screenshot(val, ok_path)
    assert "screenshot_output_error" not in val
    assert ok_path.read_bytes() == b"\xff\xd8synthetic\xff\xd9"


def test_phoneuse_stdio_rejects_nan_and_invalid_tool_argument_types(tmp_path, monkeypatch, capsys):
    mod = _load_phoneuse_client(monkeypatch)
    conn = mod.Connection(tmp_path / "reg.json")
    lines = [
        '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"phoneuse_list_devices","arguments":{"x":NaN}}}\n',
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "phoneuse_list_devices", "arguments": {"refresh": "false"}}}) + "\n",
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "phoneuse_batch", "arguments": {"calls": [], "summary_only": "true"}}}) + "\n",
        json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                    "params": {"name": "phoneuse_connect", "arguments": {"confirm_pairing": 1}}}) + "\n",
        json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                    "params": {"name": "phoneuse_call", "arguments": {"device_id": "d1", "tool": 123}}}) + "\n",
    ]
    monkeypatch.setattr(mod.sys, "stdin", io.StringIO("".join(lines)))
    mod.bridge(conn)
    replies = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    by_id = {r["id"]: r for r in replies}
    assert by_id[None]["error"]["code"] == -32700
    for req_id in (2, 3, 4, 5):
        res = by_id[req_id]["result"]
        assert res["isError"] is True
        body = json.loads(res["content"][0]["text"])
        assert body["error"]["code"] == "INVALID_ARGUMENT"
        assert body["action_executed"] is False


def test_phoneuse_zh_readme_matches_pocket_restrictions():
    readme = (ROOT / "wireless_kvm/termux/codex/skills/phone-use/README.zh-CN.md").read_text(encoding="utf-8")
    assert "/skills/phone-use.zip" not in readme
    assert "/skills/manifest.json" not in readme
    assert "ADB" in readme and "/sdcard" in readme


# --- Group 5: MED-15..20 Termux shell & helper scripts ---


def test_pocket_agent_shell_hardening(tmp_path):
    shell = _posix_shell()
    root = tmp_path / "project"
    script = root / "wireless_kvm/termux/pocket-agent.sh"
    script.parent.mkdir(parents=True)
    script.write_bytes((ROOT / "wireless_kvm/termux/pocket-agent.sh").read_bytes().replace(b"\r\n", b"\n"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    wake_log = tmp_path / "wake.log"
    stub_shell = "/bin/sh" if os.name == "nt" else shell
    (bin_dir / "termux-wake-lock").write_bytes(
        f"#!{stub_shell}\nprintf 'locked\\n' >> \"{wake_log.as_posix()}\"\nexit 0\n".encode("utf-8")
    )
    (bin_dir / "termux-wake-lock").chmod(0o700)
    (bin_dir / "termux-wake-unlock").write_bytes(f"#!{stub_shell}\nexit 0\n".encode("utf-8"))
    (bin_dir / "termux-wake-unlock").chmod(0o700)
    (bin_dir / "python").write_bytes(f"#!{stub_shell}\nprintf '%s\\n' \"$@\"\n".encode("utf-8"))
    (bin_dir / "python").chmod(0o700)
    cfg = tmp_path / ".config/pocket-agent/env"
    cfg.parent.mkdir(parents=True)

    def run_sh(raw_bytes, extra_env=None):
        wake_log.unlink(missing_ok=True)
        cfg.unlink(missing_ok=True)
        cfg.write_bytes(raw_bytes)
        env = {**os.environ, "HOME": tmp_path.as_posix(),
               "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
               "CDPATH": str(tmp_path)}
        if extra_env:
            env.update(extra_env)
        return subprocess.run([shell, str(script)], cwd=tmp_path, capture_output=True, text=True, timeout=10, env=env)

    # 1. CRLF env + TRANSPORT=stdio without BIND_ROUTE succeeds and does NOT take wake-lock.
    r1 = run_sh(b"TRANSPORT=stdio\r\nLAYOUT=fr\r\nURL=https://[::1]:8443\r\n")
    assert r1.returncode == 0, r1.stderr
    assert "--stdio" in r1.stdout.splitlines()
    assert not wake_log.exists()

    # 2. IPv6 without port succeeds.
    r2 = run_sh(b"TRANSPORT=stdio\nLAYOUT=us\nURL=https://[::1]\n")
    assert r2.returncode == 0, r2.stderr

    # 3. Invalid URL ports (0, 65536, IPv6 >65535) refused before wake-lock.
    for bad_url in ("https://192.0.2.1:0", "https://192.0.2.1:65536", "https://[::1]:70000"):
        r = run_sh(f"TRANSPORT=http\nBIND_ROUTE=127.0.0.1\nLAYOUT=us\nURL={bad_url}\n".encode())
        assert r.returncode == 2 and not wake_log.exists()

    # 4. '..' traversal in capability dirs and JEV_KEY_FILE refused before wake-lock.
    for bad in ("WORKFLOW_SAVE_DIR=/synthetic/../etc\n", "CORPUS_ROOT=/synthetic/..\n",
                "JEV_KEY_FILE=/synthetic/../jev.env\nJEV_SEND_SCREENS=1\n"):
        r = run_sh(f"TRANSPORT=http\nBIND_ROUTE=127.0.0.1\nLAYOUT=us\nURL=https://192.0.2.1\n{bad}".encode())
        assert r.returncode == 2 and not wake_log.exists()

    # 5. Valid HTTP mode takes wake-lock AFTER validation.
    r_http = run_sh(b"TRANSPORT=http\nBIND_ROUTE=127.0.0.1\nLAYOUT=us\nURL=https://192.0.2.1\n")
    assert r_http.returncode == 0, r_http.stderr
    assert wake_log.read_text().strip() == "locked"

    # 6. Symlink env refused (if OS supports symlinks).
    real_env = tmp_path / "real-env"
    real_env.write_bytes(b"TRANSPORT=stdio\nLAYOUT=us\nURL=https://192.0.2.1\n")
    cfg.unlink()
    try:
        cfg.symlink_to(real_env)
    except OSError:
        pass
    else:
        env = {**os.environ, "HOME": tmp_path.as_posix(),
               "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"]}
        r_sym = subprocess.run([shell, str(script)], cwd=tmp_path, capture_output=True, text=True, timeout=10, env=env)
        assert r_sym.returncode == 2 and "symlink" in r_sym.stderr


def test_service_run_exits_cleanly_on_stdio_and_scripts_clear_cdpath(tmp_path):
    shell = _posix_shell()
    cfg = tmp_path / ".config/pocket-agent/env"
    cfg.parent.mkdir(parents=True)
    cfg.write_bytes(b"TRANSPORT=stdio\r\nLAYOUT=fr\r\nURL=https://192.0.2.1\r\n")
    svc_run = tmp_path / "run"
    svc_run.write_bytes((ROOT / "wireless_kvm/termux/service/run").read_bytes().replace(b"\r\n", b"\n"))
    result = subprocess.run(
        [shell, str(svc_run)], cwd=tmp_path, capture_output=True, text=True, timeout=10,
        env={**os.environ, "HOME": tmp_path.as_posix(), "CDPATH": str(tmp_path)},
    )
    assert result.returncode == 0
    assert "TRANSPORT=stdio" in result.stdout

    # Check CDPATH= and cd -- across shell helpers + chmod 700 in install.sh.
    for rel in (
        "wireless_kvm/termux/install.sh",
        "wireless_kvm/termux/codex/pocket-offline.sh",
        "wireless_kvm/termux/codex/pocket-local-model.sh",
        "wireless_kvm/termux/codex/pocket-secret.sh",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "CDPATH=" in text and "cd --" in text
    assert 'chmod 700 "$HOME/.config/pocket-agent"' in (ROOT / "wireless_kvm/termux/install.sh").read_text(encoding="utf-8")


def test_ota_upload_checks_safety_closes_sockets_and_sanitizes_output(monkeypatch, capsys):
    # 1. Response sanitizer strips ANSI escapes, newlines, and non-ASCII.
    sanitized = ota_upload._sanitize_response(b"\x1b[31mboom\r\nline2\x00\xff")
    assert "\x1b" not in sanitized and "\n" not in sanitized and "\r" not in sanitized
    assert json.loads(ota_upload._sanitize_response(b'{"ok":true,"rebooting":true,"secret":"x"}')) == {
        "ok": True, "rebooting": True,
    }

    # 2. Refuses upload on killed or control_connected and always closes device sockets.
    for status in ({"boot_id": "a" * 32, "killed": True, "control_connected": False},
                   {"boot_id": "a" * 32, "killed": False, "control_connected": True}):
        closed = []

        class StubDevice:
            def request(self, method, path, body=b""):
                return status, {}, b""

            def close_video(self):
                closed.append("video")

            def close_control(self):
                closed.append("control")

        monkeypatch.setattr(ota_upload, "_device", lambda **kw: StubDevice())
        assert ota_upload.upload(b"\xE9" + b"\x00" * 300) == 1
        assert closed == ["video", "control"]

    # 3. Uses proxy tunnel on OTA HTTPSConnection when device.proxy is set.
    tunnels = []
    closed_tunnel = []

    class ProxyDevice:
        host, port = "192.0.2.5", 443
        proxy = ("127.0.0.1", 1055)
        context = None
        token = "a" * 64

        def request(self, method, path, body=b""):
            return {"boot_id": "a" * 32, "killed": False, "control_connected": False}, {}, b""

        def close_video(self):
            closed_tunnel.append("video")

        def close_control(self):
            closed_tunnel.append("control")

    class FakeOtaConn:
        def __init__(self, host, port, timeout=None, context=None):
            tunnels.append(("init", host, port))

        def set_tunnel(self, host, port):
            tunnels.append(("tunnel", host, port))

        def putrequest(self, *a):
            pass

        def putheader(self, *a):
            pass

        def endheaders(self):
            pass

        def send(self, data):
            pass

        def getresponse(self):
            return SimpleNamespace(status=500, read=lambda n: b"\x1b[31merr\n")

        def close(self):
            tunnels.append(("close",))

    monkeypatch.setattr(ota_upload, "_device", lambda **kw: ProxyDevice())
    monkeypatch.setattr(ota_upload.http.client, "HTTPSConnection", FakeOtaConn)
    monkeypatch.setattr(ota_upload.time, "sleep", lambda _: None)
    assert ota_upload.upload(b"\xE9" + b"\x00" * 300, tailscale_proxy="http://127.0.0.1:1055") == 1
    assert ("init", "127.0.0.1", 1055) in tunnels
    assert ("tunnel", "192.0.2.5", 443) in tunnels
    assert ("close",) in tunnels
    assert "video" in closed_tunnel and "control" in closed_tunnel
    printed = capsys.readouterr().out
    assert "\x1b" not in printed


def test_ota_upload_cli_passes_pin_and_tailscale_proxy(tmp_path, monkeypatch):
    fw = tmp_path / "fw.bin"
    fw.write_bytes(b"\xE9" + b"\x00" * 512)
    seen = []
    monkeypatch.setattr(ota_upload, "upload", lambda image, **kw: seen.append((len(image), kw)) or 0)
    rc = ota_upload.main([str(fw), "--yes", "--pin-certificate", "--tailscale-proxy", "http://127.0.0.1:1055"])
    assert rc == 0
    assert seen == [(513, {"pin_certificate": True, "tailscale_proxy": "http://127.0.0.1:1055"})]


def test_wireless_mcp_per_request_cancel_does_not_brick_session():
    class PipeIncoming:
        def __init__(self):
            self._lines = []
            self._cond = threading.Condition()
            self._closed = False

        def push(self, obj):
            with self._cond:
                self._lines.append((json.dumps(obj) + "\n").encode("utf-8"))
                self._cond.notify()

        def close(self):
            with self._cond:
                self._closed = True
                self._cond.notify()

        def readline(self, limit=-1):
            with self._cond:
                while not self._lines and not self._closed:
                    self._cond.wait()
                if not self._lines:
                    return b""
                return self._lines.pop(0)

    class WaitableOut:
        def __init__(self):
            self.lines = []
            self._cond = threading.Condition()

        def write(self, data):
            with self._cond:
                self.lines.append(json.loads(data))
                self._cond.notify_all()
            return len(data)

        def flush(self):
            pass

        def wait_count(self, n, timeout=3.0):
            deadline = time.monotonic() + timeout
            with self._cond:
                while len(self.lines) < n:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        return False
                    self._cond.wait(rem)
                return True

    d = FakeDevice()
    b = Bridge(d)
    entered = threading.Event()
    orig_request = d.request

    def slow_cmd(method, path, body=b""):
        if path == "/command" and not entered.is_set():
            entered.set()
            b.cancelled.wait(2.0)
        return orig_request(method, path, body)

    d.request = slow_cmd
    inc, out = PipeIncoming(), WaitableOut()
    worker = threading.Thread(target=mcp_serve, args=(b, inc, out), daemon=True)
    worker.start()
    try:
        inc.push({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}})
        inc.push({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "connect"}})
        assert out.wait_count(2)
        inc.push({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": "type_text", "arguments": {"text": "abc", "layout": "us", "request_id": "r1"}}})
        assert entered.wait(2.0)
        inc.push({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 3}})
        # Subsequent request after per-request cancel must NOT be permanently bricked!
        inc.push({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "connect"}})
        inc.push({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                  "params": {"name": "move", "arguments": {"dx": 1, "dy": 0, "request_id": "r2"}}})
        assert out.wait_count(4)
    finally:
        inc.close()
        worker.join(timeout=3.0)

    by_id = {m["id"]: m for m in out.lines}
    assert 3 not in by_id  # cancelled request suppressed
    assert by_id[4]["result"]["isError"] is False
    assert by_id[5]["result"]["isError"] is False
    assert json.loads(by_id[5]["result"]["content"][0]["text"])["outcome"] == "acknowledged"


def test_offline_runtime_strips_sensitive_env_and_enforces_offline_flags():
    env = offline_runtime.environment({
        "PATH": "/usr/bin",
        "HF_TOKEN": "tok",
        "HF_TOKEN_PATH": "/tok",
        "NO_PROXY": "*",
        "LD_PRELOAD": "/evil.so",
        "LD_LIBRARY_PATH": "/evil",
        "LLAMA_CACHE": "/tmp",
        "HF_HUB_OFFLINE": "0",
        "DO_NOT_TRACK": "0",
    })
    assert env == {"PATH": "/usr/bin", "HF_HUB_OFFLINE": "1", "DO_NOT_TRACK": "1"}


def test_d7_hd_trial_null_checks_port_regex_and_default_keeps_pixels_in_memory(monkeypatch):
    monkeypatch.setattr(
        d7_hd_trial.subprocess, "run",
        lambda *a, **k: SimpleNamespace(stdout=json.dumps({"parent": "USB\\ROOT", "location": "no-port-here"})),
    )
    with pytest.raises(RuntimeError, match="port number"):
        d7_hd_trial.usb_link()

    source = (ROOT / "wireless_kvm/d7_hd_trial.py").read_text(encoding="utf-8")
    assert '"--save-sample"' in source
    assert "if args.save_sample else None" in source


def test_measure_video_mode_close_sockets_accept_lease_locks_and_start_holo_null_guard(tmp_path, monkeypatch):
    # 1. measure.main closes Bridge in finally even if status() fails.
    closed_measure = []

    class StubBridge:
        def __init__(self, device):
            pass

        def status(self):
            raise OSError("synthetic fail")

        def close(self):
            closed_measure.append(True)

    monkeypatch.setattr(measure, "Device", lambda *a, **k: object())
    monkeypatch.setattr(measure, "Bridge", StubBridge)
    monkeypatch.setattr(sys, "argv", [
        "measure", "--url", "https://192.0.2.1", "--token-file", "t", "--ca-file", "c",
        "--seconds", "1", "--output", str(tmp_path / "m.json"),
    ])
    with pytest.raises(OSError, match="synthetic fail"):
        measure.main()
    assert closed_measure == [True]

    # 2. video_mode.main closes video & control sockets in finally even on error.
    closed_vm = []

    class StubVmDevice:
        def close_video(self):
            closed_vm.append("video")

        def close_control(self):
            closed_vm.append("control")

    priv_cfg = tmp_path / "wireless.private/mcp-client.json"
    priv_cfg.parent.mkdir(parents=True)
    priv_cfg.write_text(json.dumps({"mcpServers": {"wireless-kvm": {
        "args": ["--url", "https://192.0.2.1", "--token-file", "t", "--ca-file", "c"]
    }}}), encoding="utf-8")
    monkeypatch.setattr(video_mode, "Device", lambda *a, **k: StubVmDevice())
    monkeypatch.setattr(video_mode, "select_mode", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("timeout")))
    monkeypatch.setattr(video_mode, "__file__", str(tmp_path / "wireless_kvm/video_mode.py"))
    monkeypatch.setattr(sys, "argv", ["video_mode", "720"])
    with pytest.raises(TimeoutError):
        video_mode.main()
    assert closed_vm == ["video", "control"]

    # 3. accept.Acceptance.lease acquires self.bridge.lock when mutating self.bridge.seq.
    from wireless_kvm.accept import Acceptance
    d = FakeDeviceV3()
    acc = Acceptance(SimpleNamespace(output=tmp_path / "a.jsonl"), d, time.monotonic, lambda _: None, None, io.StringIO())
    acc.bridge.connect()
    acc.record = {"stage": "lease", "checks": [], "measurements": {}}
    lock_used = []
    real_lock = acc.bridge.lock

    class TrackingLock:
        def __enter__(self):
            lock_used.append("enter")
            return real_lock.__enter__()

        def __exit__(self, *args):
            lock_used.append("exit")
            return real_lock.__exit__(*args)

    acc.bridge.lock = TrackingLock()
    acc.lease()
    assert lock_used == ["enter", "exit"] and acc.bridge.seq == 1

    # 4. start-holo.ps1 guards against $null from Get-CimInstance.
    ps1 = (ROOT / "wireless_kvm/start-holo.ps1").read_text(encoding="utf-8")
    assert "$null -eq $owner" in ps1
