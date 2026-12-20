"""Regression tests for agent-engine fixes (H7, H9-H11, MED-1..MED-7, MED-9..MED-13).

All tests use synthetic images, temporary directories, and fake clients/transports only.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import struct
import threading
from types import SimpleNamespace
import zipfile

from PIL import Image
import pytest

from agent_kit import grounding_client as GC
from agent_kit import jev as jev_mod
from agent_kit import perception as P
from agent_kit import retrieval as R
from agent_kit import script as S
from agent_kit import venice_reader as VR
from agent_kit import vision as V
from agent_kit import visual_worker as VW
from agent_kit.autopilot import Autopilot
from agent_kit.jev_types import MAX_TEXT, Answers, Box, Choice, JevError, Thresholds, noul
from agent_kit.kvm_client import LocalKVMError, Screenshot
from agent_kit.perception import Detection, PerceptionEngine, PerceptionError, RapidOCRDetector
from agent_kit.workflow import WorkflowLibrary
from fake_typesafe import FakeClock, FakeTransport, reply as jev_reply
from test_autopilot import Asker as PilotAsker, Client as PilotClient, answer as pilot_answer
from test_engine import (
    Clock,
    CropReader,
    FakeClient,
    FakeReader,
    FakeVision,
    engine,
    fast_answer,
    frame,
    large_frame,
    run as run_engine,
    target_answer,
)
from test_grounding_client import png as fake_png
from test_venice_reader import request as vr_request, tool_result as vr_tool_result
from test_visual_worker import AFTER as VW_AFTER, BEFORE as VW_BEFORE, CLICK as VW_CLICK, FakeClient as VWClient
from test_workflow import write_workflow


# ---- 1. [H7 / MED-9] venice_reader.py -----------------------------------------------------------

@pytest.mark.parametrize("marker,is_dir", [(".git", True), ("LocalKVM.pyw", False)])
def test_venice_rejects_repo_subdirectories(tmp_path, marker, is_dir):
    repo = tmp_path / "repo"
    sub = repo / "docs" / "public"
    sub.mkdir(parents=True)
    target = repo / marker
    if is_dir:
        target.mkdir()
    else:
        target.write_text("# synthetic marker", encoding="utf-8")
    with pytest.raises(ValueError, match="dedicated inbox"):
        VR.VeniceReader(sub)


@pytest.mark.parametrize("name", [
    "settings.local.h", "wifi_config.local.h", "app.local.json", "foo.local",
    "my_secret.txt", "user_passwords.md", "refresh_token.json",
    "service_api_key.txt", "service-api-key.txt", "prod.env", "prod.env.txt",
    "config.bak.json", "agent-token.bak.txt", "wireless.private.txt",
])
def test_venice_public_name_rejects_multi_dot_and_sensitive_variants(tmp_path, name):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "local_notes.md").write_text("public ok\n", encoding="utf-8")
    (inbox / "environment.md").write_text("public env doc\n", encoding="utf-8")
    (inbox / name).write_text("SYNTHETIC_CONFIDENTIAL\n", encoding="utf-8")
    (inbox / "runs").mkdir()
    (inbox / "runs" / "output.txt").write_text("SYNTHETIC_CONFIDENTIAL\n", encoding="utf-8")
    server = VR.VeniceReader(inbox)
    listed = vr_tool_result(server, "list_files")["files"]
    assert listed == ["environment.md", "local_notes.md"]
    for blocked in (name, "runs/output.txt"):
        resp = vr_request(server, "tools/call", name="read_file", arguments={"path": blocked})
        assert resp["result"]["isError"] is True
        assert "SYNTHETIC_CONFIDENTIAL" not in json.dumps(resp)
    assert vr_tool_result(server, "retrieve", query="SYNTHETIC_CONFIDENTIAL")["evidence"] == []


def test_venice_pdf_stdout_is_bounded(tmp_path, monkeypatch):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "sample.pdf").write_bytes(b"%PDF-1.4 synthetic")
    fake_pdf = tmp_path / "pdftotext.exe"
    fake_pdf.write_bytes(b"synthetic")
    monkeypatch.setattr(VR, "MAX_FILE_BYTES", 1024)  # expanded cap = 4096 bytes
    killed = []

    class FakeProc:
        def __init__(self, args, **_kwargs):
            self.args = args
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(b"A" * 10000)
            self._code = None

        def kill(self):
            killed.append(True)
            self._code = -9

        def poll(self):
            return self._code

        def wait(self, timeout=None):
            return 0 if self._code is None else self._code

    monkeypatch.setattr(VR.subprocess, "Popen", FakeProc)
    server = VR.VeniceReader(inbox, pdf_extractor=fake_pdf)
    resp = vr_request(server, "tools/call", name="read_file", arguments={"path": "sample.pdf"})
    assert resp["result"]["isError"] is True
    assert "expanded size limit" in resp["result"]["content"][0]["text"]
    assert killed


def test_venice_zip_bomb_forged_file_size_header_rejected(tmp_path, monkeypatch):
    import zlib
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    extractor = tmp_path / "ext.py"
    extractor.write_text("def extract_document_bytes(data, name): raise AssertionError('should not run')\n",
                         encoding="utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"0" * 10000)
    raw = bytearray(buf.getvalue())
    # Forge BOTH uncompressed size (10000 -> 10) AND CRC to match 10 bytes (bypasses ZipExtFile naive read!).
    real_size = struct.pack("<I", 10000)
    forged_size = struct.pack("<I", 10)
    real_crc = struct.pack("<I", zlib.crc32(b"0" * 10000) & 0xFFFFFFFF)
    forged_crc = struct.pack("<I", zlib.crc32(b"0" * 10) & 0xFFFFFFFF)
    assert raw.count(real_size) == 2 and raw.count(real_crc) == 2
    raw = raw.replace(real_size, forged_size).replace(real_crc, forged_crc)
    (inbox / "bomb.docx").write_bytes(bytes(raw))
    monkeypatch.setattr(VR, "MAX_FILE_BYTES", 1024)  # expanded cap = 4096
    server = VR.VeniceReader(inbox, office_extractor=extractor)
    resp = vr_request(server, "tools/call", name="read_file", arguments={"path": "bomb.docx"})
    assert resp["result"]["isError"] is True
    assert "expanded size limit" in resp["result"]["content"][0]["text"]


def test_venice_office_extractor_cached_and_rejects_linked_extractors(tmp_path, monkeypatch):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    counter = tmp_path / "loads.txt"
    extractor = tmp_path / "ext.py"
    extractor.write_text(
        f"from pathlib import Path\n"
        f"p = Path({str(counter)!r})\n"
        f"p.write_text((p.read_text() if p.exists() else '') + 'x', encoding='utf-8')\n"
        f"def extract_document_bytes(data, name): return 'doc:' + name\n",
        encoding="utf-8",
    )
    for fname in ("one.docx", "two.docx"):
        with zipfile.ZipFile(inbox / fname, "w") as archive:
            archive.writestr("word/document.xml", "ok")
    server = VR.VeniceReader(inbox, office_extractor=extractor)
    assert vr_tool_result(server, "read_file", path="one.docx")["text"] == "doc:one.docx"
    assert vr_tool_result(server, "read_file", path="two.docx")["text"] == "doc:two.docx"
    assert counter.read_text(encoding="utf-8") == "x"  # Loaded and executed once, not twice.

    # Simulate symlink/reparse point extractor without requiring Windows symlink privileges.
    real_linked = VR._linked
    monkeypatch.setattr(VR, "_linked", lambda p: p.resolve() == extractor.resolve() or real_linked(p))
    with pytest.raises(ValueError, match="links or junctions"):
        VR.VeniceReader(inbox, office_extractor=extractor)
    with pytest.raises(ValueError, match="links or junctions"):
        VR.VeniceReader(inbox, pdf_extractor=extractor)


def test_venice_files_handles_oserror_and_unicode_casefold_retrieve(tmp_path, monkeypatch):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    vanished = inbox / "vanished"
    vanished.mkdir()
    (inbox / "unicode.txt").write_text("ß" * 200 + "TARGET_PHRASE trailing\n", encoding="utf-8")
    server = VR.VeniceReader(inbox)
    real_linked = VR._linked

    def flaky_linked(p):
        if p == vanished:
            raise PermissionError("simulated vanished dir")
        return real_linked(p)

    monkeypatch.setattr(VR, "_linked", flaky_linked)
    assert vr_tool_result(server, "list_files")["files"] == ["unicode.txt"]
    evidence = vr_tool_result(server, "retrieve", query="target_phrase")["evidence"]
    assert len(evidence) == 1
    assert "TARGET_PHRASE" in evidence[0]["text"]


# ---- 2. [H9 / MED-6] engine.py & vision.py ------------------------------------------------------

def test_text_fast_match_short_circuits_alternatives_preventing_ambiguity_bypass():
    # "Save" is inside the crop; "Enregistrer" is outside it. Full read must see both -> ambiguous!
    full = [
        Detection("Save", (510, 270, 590, 290), 0.99),
        Detection("Enregistrer", (50, 50, 150, 70), 0.99),
    ]
    c, r, v = FakeClient([large_frame()]), CropReader([full[0]], full), FakeVision(fast_answer())
    result = run_engine(engine(c, r, vision=v), 'CLICK "Save|Enregistrer"')
    assert not result["ok"] and result["code"] == "ambiguous_target"
    assert not v.calls  # No wasted cloud upload.
    assert not c.executions


def test_vision_locate_rejects_several_choice_intersects_refinement_rechecks_area_and_closes_marked():
    img = Image.new("RGB", (2000, 1000), "white")

    # 1. count.choice == "several" with probability 0.45 (< thresholds.several 0.50) must fail.
    several_ans = Answers(
        nouls={"present": 0.95},
        choices={"count": Choice("several", {"none": 0.2, "several": 0.45, "one": 0.35}, 0.9)},
        boxes={"where": Box(0.3, 0.3, 0.5, 0.5, 0.9)},
    )
    class RawAsker:
        def __init__(self, *responses):
            self.responses = list(responses)
            self.calls = []

        def ask(self, image, questions, **kwargs):
            self.calls.append((image, questions, kwargs))
            ans = self.responses.pop(0)
            if isinstance(ans, Exception):
                raise ans
            return ans

    a1 = RawAsker(several_ans)
    res1 = V.locate(a1, img, "button", Thresholds())
    assert not res1.accepted and res1.code == "ambiguous_target" and len(a1.calls) == 1

    # 2. Refinement crop must intersect with region.
    small_coarse = target_answer(edges=(0.45, 0.3, 0.47, 0.32))
    a2 = RawAsker(small_coarse, Answers(boxes={"where": Box(0.45, 0.3, 0.47, 0.32, 0.9)}),
                  Answers(nouls={"on": 0.95}))
    region = (900, 250, 400, 200)
    res2 = V.locate(a2, img, "icon", Thresholds(), region=region)
    assert res2.accepted
    rx, ry, rw, rh = a2.calls[1][2]["crop"]
    assert rx >= region[0] and ry >= region[1]
    assert rx + rw <= region[0] + region[2] and ry + rh <= region[1] + region[3]
    # Verify temporary marked image was closed after verify_point returned.
    with pytest.raises(ValueError, match="closed"):
        a2.calls[2][0].getpixel((0, 0))

    # 3. Refined box exceeding max_box_area must be rejected before verify_point.
    a3 = RawAsker(small_coarse, Answers(boxes={"where": Box(0.16, 0.01, 0.76, 0.61, 0.9)}))
    res3 = V.locate(a3, img, "icon", Thresholds())
    assert not res3.accepted and res3.code == "box_too_large" and len(a3.calls) == 2

    # 4. verify_point closes marked image even when asker.ask raises.
    a4 = RawAsker(JevError("timeout"))
    with pytest.raises(JevError):
        V.verify_point(a4, img, (0.5, 0.5), "button", Thresholds())
    with pytest.raises(ValueError, match="closed"):
        a4.calls[0][0].getpixel((0, 0))


# ---- 3. [H10 / MED-1 / MED-2] engine.py & autopilot.py ------------------------------------------

def test_engine_profile_preserves_held_keyboard_buttons_and_pointer():
    c = FakeClient()
    result = run_engine(engine(c, raw_points=True), "HOLD ctrl\nMOVE @0.25,0.5\nPROFILE human\nCLICK here")
    assert result["ok"], result
    assert len(c.executions) == 2
    # Second execution (CLICK here + final release) must carry ctrl held into the click step.
    click_steps = c.executions[1][0]
    assert any(step.op == "relative" and (step.report[0] & 0x01) and (step.report[8] & 0x01) for step in click_steps)
    assert c.keyboard == bytes(8) and c.buttons == 0


def test_engine_release_handled_reset_and_mid_dispatch_local_kvm_error():
    c = FakeClient()
    calls = 0

    def flaky_execute(steps, **kwargs):
        nonlocal calls
        calls += 1
        c.executions.append((tuple(steps), kwargs))
        if calls == 1:
            return {"ok": True, "status": "done", "input_acknowledged": True,
                    "outcome_known": True, "reports_acknowledged": len(steps),
                    "release_requested": True}
        raise LocalKVMError("timeout", "lost reply mid-dispatch")

    c.execute = flaky_execute
    result = run_engine(engine(c), 'KEY enter\nEXPECT "Ready"\nKEY tab')
    assert not result["ok"] and result["code"] == "timeout"
    assert c.releases == 1  # release_handled reset to False before batch 2!


def test_autopilot_resets_release_handled_between_steps():
    client = PilotClient()
    calls = 0
    original = client.execute

    def flaky_execute(steps, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            out = original(steps, **kwargs)
            out["release_requested"] = True
            return out
        raise LocalKVMError("timeout", "step 2 lost")

    client.execute = flaky_execute
    asker = PilotAsker(pilot_answer(), pilot_answer("step 2", "KEY"))
    clock = Clock()
    res = Autopilot(client, asker, Thresholds(), clock=clock, sleep=clock.sleep).run(
        "goal", ["Click New", "Press [enter]"], max_steps=3, profile="robotic",
        cancelled=lambda: False, admit=lambda n: None, mode="execute",
    )
    assert res["reason"] == "input_not_confirmed" and client.releases == 1


def test_expect_stable_requires_two_distinct_frame_ids(monkeypatch):
    clock = Clock()
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    stalled = FakeClient([frame("black", crc="b", frame_id=7)])
    res = run_engine(engine(stalled, clock=clock), "EXPECT STABLE WITHIN 50")
    assert not res["ok"] and res["code"] == "expectation_timeout"

    advancing = FakeClient([frame("black", crc="b", frame_id=7), frame("black", crc="b", frame_id=8)])
    res2 = run_engine(engine(advancing, clock=clock), "EXPECT STABLE WITHIN 50")
    assert res2["ok"]


def test_engine_error_omits_stale_screen_text_from_earlier_frame():
    c = FakeClient([frame("white", crc="frame1", frame_id=1), frame("black", crc="frame2", frame_id=2)])
    r = FakeReader([Detection("StaleFromFrame1", (10, 10, 80, 30), 0.99)])
    v = FakeVision(JevError("timeout"))
    result = run_engine(engine(c, r, vision=v), 'READ AS first\nEXPECT SEE "dialog"')
    assert not result["ok"] and result["code"] == "vision_failed"
    assert result["reads"]["first"] == ["StaleFromFrame1"]
    assert result["screen_text"] == []


# ---- 4. [MED-3 / MED-4 / MED-5 / MED-7] jev.py, autopilot.py, script.py -------------------------

def test_jev_probe_clears_on_non_jev_exception(tmp_path):
    key_file = tmp_path / "key.txt"
    key_file.write_text("obviously-fake-key-123", encoding="ascii")
    clock = FakeClock()
    client = jev_mod.JevClient(key_file, transport=FakeTransport(TimeoutError("t")), clock=clock)
    img = Image.new("RGB", (400, 300), "white")
    q = {"visible": noul("visible")}
    for _ in range(3):
        with pytest.raises(JevError, match="timeout"):
            client.ask(img, q)
    assert client.status()["breaker"] == "open"
    clock.advance(120)

    def crash_transport(*_args):
        raise RuntimeError("unexpected non-Jev bug")

    client._transport = crash_transport
    with pytest.raises(RuntimeError):
        client.ask(img, q)
    assert client.status()["breaker"] == "open"  # Must NOT stay stuck in "probe"!

    client._transport = FakeTransport((200, jev_reply()))
    assert client.ask(img, q).nouls["visible"] == 0.9
    assert client.status()["breaker"] == "closed"


def test_jev_max_response_exact_boundary_and_key_file_hardening(tmp_path, monkeypatch):
    key_file = tmp_path / "key.txt"
    key_file.write_text("obviously-fake-key-123", encoding="ascii")
    img = Image.new("RGB", (400, 300), "white")
    q = {"visible": noul("visible")}
    base = json.dumps(jev_reply()).encode("ascii")
    exact_payload = base + b" " * (jev_mod._MAX_RESPONSE - len(base))
    assert len(exact_payload) == jev_mod._MAX_RESPONSE

    for body, should_succeed in ((exact_payload, True), (exact_payload + b" ", False)):
        class Conn:
            def __init__(self, *_a, **_kw):
                self._buf = io.BytesIO(body)
                self.status = 200

            def request(self, *_a, **_kw):
                pass

            def getresponse(self):
                return self

            def read(self, n):
                return self._buf.read(n)

            def close(self):
                pass

        monkeypatch.setattr(jev_mod.http.client, "HTTPSConnection", Conn)
        client = jev_mod.JevClient(key_file)
        if should_succeed:
            assert client.ask(img, q).nouls["visible"] == 0.9
        else:
            with pytest.raises(JevError, match="bad_response"):
                client.ask(img, q)

    # Oversized key_file rejected.
    huge = tmp_path / "huge.txt"
    huge.write_text("# " + "a" * (jev_mod._MAX_KEY_FILE_BYTES + 100) + "\nTYPESAFE_API_KEY=fake\n", encoding="ascii")
    with pytest.raises(JevError, match="disabled"):
        jev_mod.JevClient(huge, transport=FakeTransport())

    # Reparse-point / symlink key_file rejected.
    orig_lstat = Path.lstat

    def fake_lstat(self, *args, **kwargs):
        info = orig_lstat(self, *args, **kwargs)
        if self == key_file:
            return SimpleNamespace(st_mode=info.st_mode, st_size=info.st_size, st_file_attributes=0x400)
        return info

    monkeypatch.setattr(Path, "lstat", fake_lstat)
    with pytest.raises(JevError, match="disabled"):
        jev_mod.JevClient(key_file, transport=FakeTransport())


def test_autopilot_bounds_state_text_and_consequential_guards():
    long_goal = "G" * 500
    long_plan = [f"Click item {i} " + ("x" * 280) for i in range(1, 13)]
    asker = PilotAsker(pilot_answer(step="done"))
    clock = Clock()
    res = Autopilot(PilotClient(), asker, Thresholds(), clock=clock, sleep=clock.sleep).run(
        long_goal, long_plan, max_steps=1, profile="robotic",
        cancelled=lambda: False, admit=lambda n: None, mode="execute",
    )
    assert res["reason"] == "plan_complete"
    sent_state = asker.calls[0][2]["state_text"]
    assert len(sent_state) <= MAX_TEXT

    for combo in ("lctrl+s", "rctrl+s", "s+ctrl", "win+s", "ctrl+shift+s"):
        client = PilotClient()
        res = Autopilot(client, PilotAsker(pilot_answer(operation="KEY")), Thresholds(),
                        clock=clock, sleep=clock.sleep).run(
            "goal", [f"Press [{combo}]"], max_steps=1, profile="robotic",
            cancelled=lambda: False, admit=lambda n: None, mode="execute",
        )
        assert res["reason"] == "consequential" and not client.executions

    for word in ("deleting", "saving", "submitting", "confirming", "passwords",
                 "supprimer", "envoyer", "confirmer", "enregistrer"):
        client = PilotClient()
        res = Autopilot(client, PilotAsker(pilot_answer()), Thresholds(),
                        clock=clock, sleep=clock.sleep).run(
            "goal", [f"Click {word}"], max_steps=1, profile="robotic",
            cancelled=lambda: False, admit=lambda n: None, mode="execute",
        )
        assert res["reason"] == "consequential" and not client.executions


def test_script_whitespace_patterns_see_length_sub_ulp_regions_and_layout_combos():
    for bad in ('CLICK "   "', 'EXPECT " \t "', 'CLICK "Open|  "', 'CLICK SEE "  "'):
        with pytest.raises(S.ScriptError, match="syntax"):
            S.parse(bad)
    with pytest.raises(S.ScriptError, match="syntax"):
        S.expand(S.parse('CLICK "{label}"'), {}.__getitem__, {"label": "   "})

    # SEE target max length is 1950 (50-char verify_point framing -> 2000 == MAX_TEXT).
    ok_prog = S.expand(S.parse('CLICK SEE "' + "a" * 1950 + '"'), {}.__getitem__, {})
    S.prevalidate(ok_prog, layout="us", target_os="windows", raw_points=False,
                  profile_lock=False, vision_available=True)
    with pytest.raises(S.ScriptError, match="line_too_long"):
        S.parse('CLICK SEE "' + "a" * 1951 + '"')
    with pytest.raises(S.ScriptError, match="line_too_long"):
        S.expand(S.parse('CLICK SEE "{d}"'), {}.__getitem__, {"d": "a" * 1951})

    for bad_region in ("READ IN 0.5,0.5,1e-20,0.5 AS r", "READ IN 0.7,0,1e-16,1 AS r"):
        with pytest.raises(S.ScriptError, match="invalid_region"):
            S.parse(bad_region)

    prog = S.expand(S.parse("KEY ctrl+é"), {}.__getitem__, {})
    S.prevalidate(prog, layout="fr", target_os="windows", raw_points=False, profile_lock=False)
    with pytest.raises(S.ScriptError, match="invalid_key"):
        S.prevalidate(prog, layout="us", target_os="windows", raw_points=False, profile_lock=False)


# ---- 5. [MED-10 / MED-11 / MED-12] retrieval, perception, workflow, grounding, visual_worker ----

def test_retrieval_exclusions_deterministic_scandir_and_unique_sliced_evidence_ids(tmp_path, monkeypatch):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "allowed.md").write_text("alpha one\n" + ("filler line\n" * 40) + "omega two\n", encoding="utf-8")
    (corpus / "runs").mkdir()
    (corpus / "runs" / "log.txt").write_text("alpha private", encoding="utf-8")
    (corpus / "wireless.private").mkdir()
    (corpus / "wireless.private" / "note.txt").write_text("alpha private", encoding="utf-8")
    for stem in ("password", "passwords", "secret", "token", "tokens", "api-key", "api_key"):
        (corpus / f"{stem}.txt").write_text("alpha private", encoding="utf-8")
    svc = R.RetrievalService(corpus_root=corpus)
    search_res = svc.search("alpha")
    assert [e["source"] for e in search_res["evidence"]] == ["allowed.md"]

    # Two distinct slices of the SAME chunk must have distinct evidence_ids so navigate() keeps both.
    alpha_hit = svc.search("alpha one", max_chars=40)["evidence"][0]
    omega_hit = svc.search("omega two", max_chars=40)["evidence"][0]
    assert alpha_hit["evidence_id"] != omega_hit["evidence_id"]
    assert "alpha" in alpha_hit["text"] and "omega" in omega_hit["text"]
    # Also verify through navigate(): claim 1 takes full chunk (~350 chars), claim 2 gets truncated slice (~100 chars).
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    (nav_dir / "doc.md").write_text("alpha one\n" + ("filler line\n" * 25) + "omega two\n", encoding="utf-8")
    nav_svc = R.RetrievalService(corpus_root=nav_dir)
    nav = nav_svc.navigate(["alpha one", "omega two"], max_chars=450)
    assert len(nav["evidence"]) == 2
    assert nav["claims"][0]["evidence_ids"] != nav["claims"][1]["evidence_ids"]

    # Deterministic order even if os.scandir yields entries in reverse order.
    det = tmp_path / "det"
    det.mkdir()
    (det / "a.txt").write_text("needle a", encoding="utf-8")
    (det / "z.txt").write_text("needle z", encoding="utf-8")
    real_scandir = os.scandir

    class ReverseScan:
        def __init__(self, path):
            self._cm = real_scandir(path)

        def __enter__(self):
            return reversed(list(self._cm.__enter__()))

        def __exit__(self, *exc):
            return self._cm.__exit__(*exc)

    monkeypatch.setattr(R.os, "scandir", ReverseScan)
    res = R.RetrievalService(corpus_root=det, max_files=1).search("needle")
    assert [e["source"] for e in res["evidence"]] == ["a.txt"]


def test_perception_locked_lazy_init_closes_image_clamps_dbnet_and_partial_none(monkeypatch):
    buf = io.BytesIO()
    Image.new("RGB", (200, 100), "white").save(buf, format="PNG")
    shot = Screenshot(buf.getvalue(), "image/png", 200, 100, 200, 100, 0, observation_id="obs-1")

    # 1. Concurrent lazy init constructs RapidOCRDetector exactly once.
    inits = []
    gate = threading.Event()

    class CountingDetector:
        name = "counting"

        def __init__(self):
            inits.append(1)
            gate.wait(0.05)

        def __call__(self, image):
            return []

    monkeypatch.setattr(P, "RapidOCRDetector", CountingDetector)
    eng = PerceptionEngine()
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(eng.analyze, shot)
        f2 = pool.submit(eng.analyze, shot)
        f1.result(timeout=3)
        f2.result(timeout=3)
    assert len(inits) == 1

    # 2. Decoded image is closed even when detector fails.
    closed = []
    real_decode = P._decode_source

    def tracked_decode(s):
        img, meta = real_decode(s)
        orig_close = img.close
        img.close = lambda: (closed.append(True), orig_close())[1]
        return img, meta

    monkeypatch.setattr(P, "_decode_source", tracked_decode)
    with pytest.raises(PerceptionError):
        PerceptionEngine(detector=lambda _im: (_ for _ in ()).throw(RuntimeError("boom"))).analyze(shot)
    assert closed == [True]

    # 3. DBNet out-of-bounds polygon clamping & partial-None empty output handling.
    det = object.__new__(RapidOCRDetector)
    det._lock = threading.Lock()
    det._engine = lambda _im: SimpleNamespace(
        boxes=[[[-2.5, -1.0], [205.0, -1.0], [205.0, 104.0], [-2.5, 104.0]]],
        txts=("Edge",), scores=(0.95,),
    )
    res = PerceptionEngine(detector=det).analyze(shot)
    assert res.marks[0].bbox == (0.0, 0.0, 200.0, 100.0)

    for empty_out in (
        SimpleNamespace(boxes=[], txts=None, scores=None),
        SimpleNamespace(boxes=None, txts=(), scores=None),
    ):
        det._engine = lambda _im, out=empty_out: out
        assert PerceptionEngine(detector=det).analyze(shot).marks == ()

    det._engine = lambda _im: SimpleNamespace(
        boxes=[[[0, 0], [10, 0], [10, 10], [0, 10]]], txts=None, scores=(0.9,),
    )
    with pytest.raises(PerceptionError):
        PerceptionEngine(detector=det).analyze(shot)


def test_workflow_save_as_validates_full_header_and_blocks_directory_collision(tmp_path):
    root = tmp_path / "library"
    saved = tmp_path / "saved"
    write_workflow(root, "user.existing", target_os="linux")
    lib = WorkflowLibrary(root, save_dir=saved)
    with pytest.raises(S.ScriptError, match="line_too_long"):
        lib.save_as("ok", "KEY enter", target_os="windows", successful=True, description="x" * 2000)
    with pytest.raises(S.ScriptError, match="secret_refused"):
        lib.save_as("ok", "KEY enter", target_os="windows", successful=True, description="{{secret:pw}}")
    with pytest.raises(S.ScriptError, match="workflow_exists"):
        lib.save_as("existing", "KEY enter", target_os="windows", successful=True)
    assert not saved.exists()
    assert [e["name"] for e in lib.list()] == ["user.existing"]


def test_grounding_client_rejects_nan_caller_timeout_as_grounding_error():
    cfg = GC.GroundingConfig(endpoint_url="http://localhost:8080/v1/chat/completions", model="local")
    client = GC.GroundingClient(cfg, transport=lambda *_a: pytest.fail("transport must not be called"))
    for bad in (float("nan"), float("inf"), 0, -1, True):
        with pytest.raises(GC.GroundingError) as caught:
            client.ground(image_png=fake_png(), target="gear", original_width=40, original_height=20, timeout=bad)
        assert caught.value.code == "grounding_configuration_error"


def test_visual_worker_rejects_bool_bounds_and_boundary_post_action_frame(tmp_path, monkeypatch):
    for kwargs in ({"max_frame_age_ms": True}, {"observation_timeout_s": True}):
        with pytest.raises(ValueError):
            VW.VisualWorker(VWClient(), tmp_path, **kwargs)

    c1 = VWClient()
    c1.frames[0] = replace(VW_BEFORE, image_w=True)
    with pytest.raises(VW.WorkerStopped) as caught:
        VW.VisualWorker(c1, tmp_path).run_once(
            "bool-size", lambda _f: VW_CLICK, precondition=lambda a, b: True, verify=lambda a, b: True,
        )
    assert caught.value.code == "invalid_frame"

    c2 = VWClient()
    c2.frames[0] = replace(VW_BEFORE, age_ms=True)
    with pytest.raises(VW.WorkerStopped) as caught:
        VW.VisualWorker(c2, tmp_path).run_once(
            "bool-age", lambda _f: VW_CLICK, precondition=lambda a, b: True, verify=lambda a, b: True,
        )
    assert caught.value.code == "invalid_frame"

    # Post-action frame captured at exact deadline with captured_at >= completed_at must succeed.
    clock = [100.0]
    c3 = VWClient()
    orig_screenshot = c3.screenshot

    def boundary_screenshot(**opts):
        shot = orig_screenshot(**opts)
        if c3.captures == 3:
            # _frame() records requested_at=104.9 before screenshot(); transfer ends at 105.0 (deadline).
            clock[0] = 105.0
        return shot

    c3.screenshot = boundary_screenshot
    orig_actions = c3.actions

    def advance_on_actions(*a, **kw):
        out = orig_actions(*a, **kw)
        return out

    c3.actions = advance_on_actions
    orig_ready = VW.VisualWorker._ready

    def ready_then_advance(self, expected_epoch=None):
        ep = orig_ready(self, expected_epoch)
        if c3.sent and clock[0] == 100.0:
            clock[0] = 104.9  # Still <= deadline (105.0) before post-action _frame() starts.
        return ep

    monkeypatch.setattr(VW.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(VW.VisualWorker, "_ready", ready_then_advance)
    result = VW.VisualWorker(c3, tmp_path, observation_timeout_s=5.0).run_once(
        "boundary-ok", lambda _f: VW_CLICK,
        precondition=lambda a, b: a.data == b.data,
        verify=lambda a, b: b.data == VW_AFTER.data,
    )
    assert result["state"] == "confirmed"


# ---- 6. [H11 / MED-13] workflows/*.pks ----------------------------------------------------------

def test_shipped_workflows_parameter_safety_quoting_and_stable_waits():
    lib = WorkflowLibrary()
    # windows.settings enforces ms-settings: prefix via prepare() and nested CALLs.
    for valid_uri in ("ms-settings:", "ms-settings:display"):
        _, prog = lib.prepare(workflow="windows.settings", params={"uri": valid_uri})
        assert any(isinstance(s, S.Type) and s.text == valid_uri for s in prog.statements)
    for evil_uri in ("cmd /c calc", "powershell -c whoami", "ms-settings:display\ncmd"):
        with pytest.raises(S.ScriptError, match="invalid_parameter"):
            lib.prepare(workflow="windows.settings", params={"uri": evil_uri})
    with pytest.raises(S.ScriptError, match="invalid_parameter"):
        lib.prepare(script='CALL windows.settings uri="cmd /c calc"')

    # windows.dns-test quotes host and rejects injection payloads.
    _, dns_prog = lib.prepare(workflow="windows.dns-test", params={"host": "example.com"})
    assert any(isinstance(s, S.Type) and s.text == "Resolve-DnsName -Name 'example.com'"
               for s in dns_prog.statements)
    assert isinstance(dns_prog.statements[-2], S.Expect) and dns_prog.statements[-2].condition.kind == "stable"
    with pytest.raises(S.ScriptError, match="invalid_parameter"):
        lib.prepare(workflow="windows.dns-test", params={"host": "example.com'; calc #"})

    # gnome.settings waits after alt+f2 and rejects shell metacharacters in panel.
    _, gnome_prog = lib.prepare(workflow="gnome.settings", params={"panel": "display"})
    assert any(isinstance(s, S.Expect) and s.condition.kind == "stable" for s in gnome_prog.statements)
    with pytest.raises(S.ScriptError, match="invalid_parameter"):
        lib.prepare(workflow="gnome.settings", params={"panel": "display; id"})

    # All Windows diagnostic workflows wait for STABLE before READ.
    for wf_name in ("windows.disk-space", "windows.dns-test", "windows.failed-services",
                    "windows.ipconfig", "windows.network-adapters", "windows.pending-reboot",
                    "windows.recent-errors"):
        raw_prog = lib.load(wf_name)
        assert isinstance(raw_prog.statements[-2], S.Expect)
        assert raw_prog.statements[-2].condition.kind == "stable"
        assert isinstance(raw_prog.statements[-1], S.Read)
