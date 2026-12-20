"""Engine contract using synthetic frames, local compilers and fake clients."""
from types import SimpleNamespace

import pytest
from PIL import Image

from agent_kit import script as S
from agent_kit.engine import Engine
from agent_kit.jev_types import Answers, Box, Choice, ERROR_CODES, JevError, Thresholds
from agent_kit.perception import Detection
from agent_kit.textreader import find_text
from wireless_kvm.timeline import Compiler


def frame(color="white", *, crc="same", epoch="epoch", source="source", frame_id=1):
    return SimpleNamespace(image=Image.new("RGB", (200, 100), color), width=200, height=100,
                           frame_id=frame_id, crc=crc, boot="boot", control_epoch=epoch,
                           source_generation=source, received_at=0)


class FakeClient:
    def __init__(self, frames=None):
        self.frames = list(frames or [frame()])
        self.frame_calls, self.executions, self.releases = [], [], 0
        self.frame_barriers = []
        self.keyboard, self.buttons, self.pointer = bytes(8), 0, None
        self.epoch, self.paused, self.hook, self.outcome = "epoch", False, None, True
        self.metadata = None

    def status(self):
        return {"agent": {"control_epoch": self.epoch, "paused": self.paused}}

    def compiler(self, profile, *, seed=None):
        return Compiler(profile, layout="us", seed=seed, keyboard=self.keyboard,
                        buttons=self.buttons, pointer=self.pointer)

    def execute(self, steps, **kwargs):
        steps = tuple(steps)
        self.executions.append((steps, kwargs))
        self.keyboard, self.buttons = kwargs["final_keyboard"], kwargs["final_buttons"]
        if self.hook:
            self.hook()
        return {"ok": self.outcome, "status": "done" if self.outcome else "failed",
                "input_acknowledged": self.outcome, "outcome_known": self.outcome,
                "reports_acknowledged": len(steps) if self.outcome else 0,
                "transport": "sequence", "request_count": 1}

    def frame(self, *, after_input=True, min_input_age_ms=None):
        self.frame_calls.append(after_input)
        self.frame_barriers.append(min_input_age_ms)
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def frame_meta(self):
        return self.metadata

    def release(self):
        self.releases += 1
        self.keyboard, self.buttons = bytes(8), 0
        return {"ok": True}


class FakeReader:
    def __init__(self, detections=None):
        self.detections = tuple(detections if detections is not None else [Detection("Ready", (20, 20, 80, 40), .99)])
        self.calls = []

    def read(self, image, **kwargs):
        self.calls.append(kwargs)
        return self.detections


class Clock:
    def __init__(self):
        self.now = 0

    def __call__(self):
        return self.now

    def sleep(self, duration):
        self.now += duration


def engine(client=None, reader=None, **kwargs):
    return Engine(client or FakeClient(), reader or FakeReader(), None,
                  default_profile="robotic", target_os="windows", layout="us",
                  raw_points=kwargs.pop("raw_points", False), profile_lock=False, **kwargs)


def run(instance, text, **kwargs):
    program = S.expand(S.parse(text), {}.__getitem__, {})
    return instance.run(program, cancelled=kwargs.pop("cancelled", lambda: False), **kwargs)


def test_consecutive_inputs_are_one_timeline_and_wait_is_a_delay():
    c = FakeClient()
    result = run(engine(c), "KEY enter\nTYPE ab\nWAIT 100\nKEY tab")
    assert result["ok"] and result["executed"] == 4 and result["inputs"] == 3
    assert len(c.executions) == 1 and not c.frame_calls
    assert any(step.delay_ms == 100 for step in c.executions[0][0])
    assert result["application_success"] == "unverified" and not result["replay_permitted"]
    assert all(key in result for key in ("state", "statements", "reports", "transport", "elapsed_ms",
                                         "reads", "checkpoints", "timings"))


def test_ten_statements_two_checkpoints_batch_and_unchanged_read_reuse():
    c, r = FakeClient(), FakeReader()
    text = 'KEY enter\nTYPE ab\nWAIT 0\nKEY tab\nEXPECT "Ready"\nKEY ctrl+a\nTYPE cd\nWAIT 0\nKEY enter\nEXPECT "Ready"'
    result = run(engine(c, r), text)
    assert result["ok"] and result["executed"] == result["statements"] == 10
    assert len(result["checkpoints"]) == 2 and len(c.executions) == 2
    assert len(r.calls) <= 2 and len(c.frame_calls) == 2
    assert result["application_success"] == "unverified"


RECEIPT = 'EXPECT RECEIPT "Revision 7 saved" IN bottom AT "Folder A" IN top WITHIN 0'


class ReceiptReader:
    def read(self, image, *, roi, binding):
        return image.info["lines"]


def receipt_frame(number, *, receipt="", context="Folder A", boot="boot"):
    screen = frame(crc=None, frame_id=number)
    screen.boot = boot
    screen.image.info["lines"] = [Detection(text, box, .99) for text, box in (
        (context, (0, 5, 90, 25)), (receipt, (0, 68, 95, 85))) if text]
    return screen


def test_only_a_new_receipt_in_the_expected_destination_can_confirm_input():
    c = FakeClient([receipt_frame(1), receipt_frame(2, receipt="Revision 7 saved")])
    result = run(engine(c, ReceiptReader()), "KEY enter\n" + RECEIPT)
    assert result["ok"] and result["application_success"] == "effect_observed"
    assert result["checkpoints"] == [{"line": 2, "kind": "receipt", "passed": True}]
    assert len(c.executions) == 1 and not result["replay_permitted"]


@pytest.mark.parametrize("post", [dict(context="Folder B"), dict(receipt="Revision 7 SAVED"),
                                  dict(context="folder a"), dict(context="")])
def test_receipt_and_context_must_match_on_the_same_post_action_frame(post):
    after = {"receipt": "Revision 7 saved", **post}
    c = FakeClient([receipt_frame(1), receipt_frame(2, **after)])
    result = run(engine(c, ReceiptReader()), "KEY enter\n" + RECEIPT)
    assert result["code"] == "expectation_timeout"
    assert result["application_success"] == "unverified" and len(c.executions) == 1


@pytest.mark.parametrize("before,after", [(1, 1), (3, 2), (3, None)])
def test_old_or_unidentified_frame_cannot_confirm_a_receipt(before, after):
    c = FakeClient([receipt_frame(before), receipt_frame(after, receipt="Revision 7 saved")])
    result = run(engine(c, ReceiptReader()), "KEY enter\n" + RECEIPT)
    assert not result["ok"] and result["application_success"] == "unverified"
    assert len(c.executions) == 1 and result["replay_permitted"] is False


def test_receipt_already_visible_prevents_the_associated_input():
    c = FakeClient([receipt_frame(1, receipt="Revision 7 saved")])
    result = run(engine(c, ReceiptReader()), "KEY enter\n" + RECEIPT)
    assert result["code"] == "receipt_preexisting" and not c.executions


def test_unbound_receipt_is_refused_before_io():
    c = FakeClient()
    result = run(engine(c, ReceiptReader()), RECEIPT + "\nKEY enter")
    assert result["code"] == "receipt_without_input" and not c.executions and not c.frame_calls


def test_later_input_invalidates_an_earlier_observed_receipt():
    c = FakeClient([receipt_frame(1), receipt_frame(2, receipt="Revision 7 saved")])
    result = run(engine(c, ReceiptReader()), "KEY enter\n" + RECEIPT + "\nKEY tab")
    assert result["ok"] and result["checkpoints"][0]["passed"]
    assert result["application_success"] == "unverified"


def test_receipt_baseline_is_taken_between_prior_and_final_input():
    c = FakeClient([receipt_frame(1, receipt="Revision 7 saved")])
    result = run(engine(c, ReceiptReader()), "KEY tab\nKEY enter\n" + RECEIPT)
    assert result["code"] == "receipt_preexisting" and result["inputs"] == 1
    assert len(c.executions) == 1


@pytest.mark.parametrize("script", ["HOLD ctrl", "HOLD ctrl\nRELEASE ctrl"])
def test_receipt_refusal_cannot_dispatch_or_release_a_pending_hold(script):
    c = FakeClient([receipt_frame(1), receipt_frame(2)])
    result = run(engine(c, ReceiptReader()), script + "\n" + RECEIPT)
    assert result["code"] == "receipt_input_held"
    assert not c.executions and c.releases == 0


def test_receipt_refusal_leaves_external_hold_alone():
    c = FakeClient()
    c.keyboard = bytes([1] + [0] * 7)
    result = run(engine(c, ReceiptReader()), "KEY enter\n" + RECEIPT)
    assert result["code"] == "receipt_input_held"
    assert not c.executions and c.releases == 0


def test_grounded_click_refuses_receipt_that_appears_before_dispatch():
    c = FakeClient([receipt_frame(1), receipt_frame(2, receipt="Revision 7 saved"),
                    receipt_frame(3, receipt="Revision 7 saved")])
    result = run(engine(c, ReceiptReader()), 'CLICK "Folder A" IN top\n' + RECEIPT)
    assert result.get("code") == "receipt_preexisting" and not c.executions


def test_changed_grounding_frame_invalidates_click_before_dispatch():
    changed = receipt_frame(2)
    changed.image.putpixel((25, 25), (1, 2, 3))
    c = FakeClient([receipt_frame(1), changed])
    result = run(engine(c, ReceiptReader()), 'CLICK "Folder A" IN top\n' + RECEIPT)
    assert result["code"] == "stale_observation" and not c.executions


def test_at_capacity_ocr_cannot_establish_a_receipt_was_absent():
    from agent_kit.textreader import TextReader

    def detect(crop):
        return [Detection("Old status", (0, 1, 80, 9), .99),
                Detection("Revision 7 saved", (0, 15, 91, 23), .99)]

    c = FakeClient([receipt_frame(1)])
    result = run(engine(c, TextReader(lambda: detect, max_lines=1)), "KEY enter\n" + RECEIPT)
    assert result.get("code") == "receipt_ocr_incomplete" and not c.executions


@pytest.mark.parametrize("region,roi", [("top", (0, 0, 200, 50)), ("bottomright", (100, 50, 100, 50)),
                                        ("0.1,0.2,0.5,0.5", (20, 20, 100, 50))])
def test_read_uses_pixel_regions_and_exact_binding(region, roi):
    c, r = FakeClient(), FakeReader()
    result = run(engine(c, r), f"READ IN {region} AS output")
    assert result["ok"] and result["reads"]["output"] == ["Ready"]
    assert r.calls == [{"roi": roi, "binding": ("epoch", "source", 200, 100)}]


def test_text_pointer_flushes_resolves_subspan_and_normalizes():
    c = FakeClient()
    r = FakeReader([Detection("File Edit View", (0, 20, 140, 40), .99)])
    result = run(engine(c, r), 'KEY enter\nCLICK "Edit" IN top\nKEY tab')
    assert result["ok"] and len(c.executions) == 2 and len(c.frame_calls) == 1
    absolute = c.executions[1][0][0]
    import struct
    x, y = struct.unpack(">HH", absolute.report[:4])
    assert abs(x / 32767 - .35) < .01 and abs(y / 32767 - .30) < .01


@pytest.mark.parametrize("target,code", [('"Missing"', "target_not_found"), ('"Ready"', "ambiguous_target")])
def test_target_failure_stops_and_never_replays(target, code):
    c = FakeClient()
    r = FakeReader([Detection("Ready", (10, 10, 50, 20), .9), Detection("Ready", (10, 40, 50, 50), .9)])
    result = run(engine(c, r), f"CLICK {target}\nKEY enter")
    assert not result["ok"] and result["code"] == code and result["failed_line"] == 1
    assert result["needs_model"] and not result["replay_permitted"] and not c.executions
    assert "image" not in result


def test_explicit_nth_and_escaped_pipe_are_not_reparsed():
    c = FakeClient()
    r = FakeReader([Detection("A|B", (0, 0, 50, 20), .9), Detection("A|B", (0, 40, 50, 60), .9)])
    assert run(engine(c, r), r'CLICK "A\|B" #2')["ok"]


def test_entire_script_is_prevalidated_before_any_io():
    c = FakeClient()
    result = run(engine(c), "KEY enter\nTYPE ✓")
    assert result["state"] == "refused" and result["code"] == "unsupported_text"
    assert not c.frame_calls and not c.executions


@pytest.mark.parametrize("text", ["HOLD ctrl", "HOLD ctrl\nWAIT 3000", 'HOLD ctrl\nEXPECT "Missing" WITHIN 0'])
def test_held_state_is_released_at_end_or_failure_once(text):
    c = FakeClient()
    result = run(engine(c), text)
    assert c.keyboard == bytes(8) and not c.buttons
    if result["ok"]:
        assert c.releases == 0  # neutral release is part of the final timeline
        assert c.executions[-1][0][-1].report == bytes(12)
    else:
        assert c.releases == 1


def test_unknown_delivery_stops_without_retry():
    c = FakeClient()
    c.outcome = False
    result = run(engine(c), 'KEY enter\nEXPECT "Ready"\nTYPE no')
    assert result["code"] == "input_not_confirmed" and len(c.executions) == 1
    assert not c.frame_calls and not result["replay_permitted"]


def test_cancellation_and_epoch_change_stop_before_later_input():
    c = FakeClient()
    c.hook = lambda: setattr(c, "paused", True)
    result = run(engine(c), 'KEY enter\nEXPECT "Ready"\nKEY tab', cancelled=lambda: c.paused)
    assert result["state"] == "cancelled" and len(c.executions) == 1 and not c.frame_calls
    c = FakeClient([frame(epoch="changed")])
    result = run(engine(c), 'EXPECT "Ready"\nKEY enter')
    assert result["code"] == "stale_control" and not c.executions


def test_expect_metadata_reuse_timeout_and_continue(monkeypatch):
    clock, c, r = Clock(), FakeClient(), FakeReader()
    c.metadata = {"crc": "same", "boot_id": "boot", "interval_ms": 10}
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    result = run(engine(c, r, clock=clock), 'EXPECT "Missing" WITHIN 50 ELSE CONTINUE\nKEY enter')
    assert result["ok"] and result["application_success"] == "unverified"
    assert len(c.frame_calls) == 2 and len(r.calls) == 1 and clock.now >= .05
    assert result["checkpoints"][0]["passed"] is False


@pytest.mark.parametrize("crc", [True, False])
def test_change_and_stable_compare_crc_or_pixels_without_ocr(monkeypatch, crc):
    clock = Clock()
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    frames = [frame("white", crc="a" if crc else None, frame_id=1),
              frame("black", crc="b" if crc else None, frame_id=2),
              frame("black", crc="b" if crc else None, frame_id=3),
              frame("black", crc="b" if crc else None, frame_id=4)]
    c, r = FakeClient(frames), FakeReader()
    result = run(engine(c, r, clock=clock), "EXPECT CHANGE WITHIN 100\nEXPECT STABLE WITHIN 100")
    assert result["ok"] and not r.calls
    assert len(result["checkpoints"]) == 2


def test_failure_text_is_bounded_and_nearest_region():
    r = FakeReader([Detection(str(i), (0, i, 10, i + 1), .9) for i in range(90)])
    result = run(engine(reader=r), 'EXPECT "Missing" IN bottom WITHIN 0')
    assert not result["ok"] and len(result["screen_text"]) == 40
    assert all(int(text) >= 50 for text in result["screen_text"])


@pytest.mark.parametrize(("seen", "wanted", "passed"), [
    ("ready", "ready", True), ("aread", "ready", False),
    ("12 of 13", "12 of 13", True), ("13 of 13", "12 of 13", False),
    ("previous ready answer", "ready", False),
])
def test_exact_line_checkpoint_controls_subsequent_input(seen, wanted, passed):
    c = FakeClient()
    r = FakeReader([Detection(seen, (110, 60, 170, 85), .99)])
    result = run(engine(c, r), f'EXPECT EXACT "{wanted}" IN bottomright WITHIN 0\nKEY enter')
    assert result["ok"] is passed and bool(c.executions) is passed
    assert r.calls[0]["roi"] == (100, 50, 100, 50)


def test_regional_change_waits_for_attachment_and_stable_ignores_sidebar(monkeypatch):
    clock = Clock()
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    frames = [frame(crc=str(i), frame_id=i + 1) for i in range(5)]
    for i, f in enumerate(frames):
        f.image.putpixel((1, 1), (i, 0, 0))
        if i >= 2:
            f.image.paste("blue", (125, 60, 162, 82))
    c, r = FakeClient(frames), FakeReader()
    result = run(engine(c, r, clock=clock),
                 "KEY ctrl+v\nEXPECT CHANGE IN bottomright WITHIN 200\nEXPECT STABLE IN bottomright WITHIN 200",
                 result_image=True)
    assert result["ok"] and result["image_source"] == "final_checkpoint"
    assert len(c.frame_calls) == 5 and len(c.executions) == 1 and not r.calls


def test_regional_change_refuses_sidebar_only_motion():
    a, b = frame(crc="old"), frame(crc="new")
    b.image.paste("black", (0, 0, 40, 40))
    c, r = FakeClient([a, b]), FakeReader()
    result = run(engine(c, r), "EXPECT CHANGE IN bottomright WITHIN 0\nKEY enter")
    assert not result["ok"] and not c.executions and not r.calls


def test_admission_hook_runs_before_each_timeline_and_can_refuse():
    c, admitted = FakeClient(), []

    def admit(count):
        admitted.append(count)
        return "autonomy_budget_exhausted" if len(admitted) == 2 else None

    result = run(engine(c), 'KEY enter\nEXPECT "Ready"\nKEY tab', on_admit=admit)
    assert admitted == [1, 1] and len(c.executions) == 1
    assert result["code"] == "autonomy_budget_exhausted"


def test_change_uses_the_preceding_text_target_checkpoint():
    c = FakeClient([frame("white", crc="a"), frame("blue", crc="b"), frame("blue", crc="b")])
    result = run(engine(c), 'CLICK "Ready"\nEXPECT CHANGE WITHIN 0')
    assert not result["ok"] and result["code"] == "expectation_timeout"


def test_drag_failure_uses_the_destination_region():
    r = FakeReader([Detection(str(i), (0, i, 10, i + 1), .9) for i in range(90)])
    result = run(engine(reader=r, raw_points=True), 'DRAG @0.1,0.1 TO "Missing" IN bottom')
    assert not result["ok"] and all(int(text) >= 50 for text in result["screen_text"])


@pytest.mark.parametrize("text", ['CLICK "Ready"', 'DRAG "Ready" TO "Ready"',
                                  'SCROLL down 1 AT "Ready"', "READ AS output"])
@pytest.mark.parametrize("interval,barrier", [(None, 300), (33, 100), (250, 250), (900, 600)])
def test_target_and_read_frames_wait_one_bounded_frame_interval(text, interval, barrier):
    c = FakeClient()
    c.metadata = {"interval_ms": interval} if interval is not None else None
    result = run(engine(c), text)
    assert result["ok"]
    assert c.frame_calls == [True] and c.frame_barriers == [barrier]


def test_expect_polling_keeps_zero_barrier_even_with_frame_interval_metadata(monkeypatch):
    clock, c = Clock(), FakeClient()
    c.metadata = {"interval_ms": 250, "crc": "changed", "boot_id": "boot"}
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    result = run(engine(c, clock=clock), 'EXPECT "Missing" WITHIN 50 ELSE CONTINUE')
    assert result["ok"] and len(c.frame_barriers) >= 2
    assert all(value == 0 for value in c.frame_barriers)


@pytest.mark.parametrize("kind,appears,policy", [
    ("text", True, "STOP"), ("text", False, "STOP"),
    ("not", True, "STOP"), ("not", False, "CONTINUE"),
])
def test_slow_read_gets_one_final_fresh_look(kind, appears, policy):
    clock, c = Clock(), FakeClient()
    captures, reads = [], []

    def capture(**kwargs):
        captures.append(clock.now)
        ready = appears and clock.now >= 1
        return frame("black" if ready else "white", crc=str(ready))

    def read(image, **kwargs):
        reads.append(clock.now)
        ready = image.getpixel((0, 0)) == (0, 0, 0)
        clock.sleep(5)
        found = ready if kind == "text" else not ready
        return [Detection("Ready", (20, 20, 80, 40), .99)] if found else ()

    c.frame = capture
    r = FakeReader()
    r.read = read
    condition = '"Ready"' if kind == "text" else 'NOT "Ready"'
    result = run(engine(c, r, clock=clock),
                 f'EXPECT {condition} WITHIN 3000 ELSE {policy}\nKEY enter')
    assert captures == [0, 5]
    # An identical final image can reuse the complete, exact-pixel reading.
    assert reads == ([0, 5] if appears else [0])
    assert result["checkpoints"][0]["passed"] is appears
    assert result["ok"] is (appears or policy == "CONTINUE")
    if not appears and policy == "STOP":
        assert result["code"] == "expectation_timeout"


def test_final_look_never_skips_a_changed_frame_when_condition_stays_absent():
    clock = Clock()
    c = FakeClient([frame(crc="a"), frame("black", crc="b")])
    r = FakeReader([])

    def read(image, **kwargs):
        r.calls.append(kwargs)
        clock.sleep(5)
        return ()

    r.read = read
    result = run(engine(c, r, clock=clock), 'EXPECT "Ready" WITHIN 3000')
    assert result["code"] == "expectation_timeout"
    assert len(c.frame_calls) == len(r.calls) == 2
    assert clock.now == 10


def test_cancellation_during_slow_read_prevents_final_capture():
    clock, c, r = Clock(), FakeClient(), FakeReader([])

    def read(image, **kwargs):
        r.calls.append(kwargs)
        clock.sleep(5)
        return ()

    r.read = read
    result = run(engine(c, r, clock=clock), 'EXPECT "Ready" WITHIN 3000',
                 cancelled=lambda: clock.now >= 1)
    assert result["state"] == result["code"] == "cancelled"
    assert len(c.frame_calls) == len(r.calls) == 1


@pytest.mark.parametrize("changing_frames", [1, 3])
def test_post_input_animation_settles_using_metadata_before_one_read(monkeypatch, changing_frames):
    clock, c, r = Clock(), FakeClient(), FakeReader()
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)

    def meta():
        index = round(clock.now * 10)
        return {"id": index + 1, "boot_id": "boot", "crc": str(min(index, changing_frames)),
                "stable": max(1, index - changing_frames + 1), "interval_ms": 100}

    def capture(**kwargs):
        c.frame_calls.append(clock.now)
        ready = clock.now >= (changing_frames + 1) / 10
        return frame("black" if ready else "white", crc=str(clock.now))

    def read(image, **kwargs):
        r.calls.append(kwargs)
        return r.detections if image.getpixel((0, 0)) == (0, 0, 0) else ()

    c.frame_meta, c.frame, r.read = meta, capture, read
    result = run(engine(c, r, clock=clock), 'KEY enter\nEXPECT "Ready" WITHIN 3000')
    assert result["ok"]
    assert len(c.frame_calls) == len(r.calls) == 1
    assert result["timings"]["settle_ms"] == pytest.approx((changing_frames + 1) * 100)


@pytest.mark.parametrize("within,limit", [(3000, .6), (50, .05), (0, 0)])
def test_settle_wait_is_bounded_even_with_frozen_or_changing_metadata(monkeypatch, within, limit):
    clock, c = Clock(), FakeClient()
    c.metadata = {"id": 1, "boot_id": "boot", "crc": "a", "interval_ms": 100, "stable": 100}
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    result = run(engine(c, clock=clock), f'KEY enter\nEXPECT "Ready" WITHIN {within}')
    assert result["ok"]
    assert clock.now == pytest.approx(limit)
    assert result["timings"]["settle_ms"] == pytest.approx(limit * 1000)


def test_cancel_during_metadata_settle_prevents_capture(monkeypatch):
    clock, c = Clock(), FakeClient()
    c.metadata = {"id": 1, "boot_id": "boot", "crc": "a", "interval_ms": 100, "stable": 1}
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    result = run(engine(c, clock=clock), 'KEY enter\nEXPECT "Ready"',
                 cancelled=lambda: clock.now >= .1)
    assert result["code"] == "cancelled" and not c.frame_calls


@pytest.mark.parametrize("changed", [{"epoch": "other"}, {"source": "other"}])
def test_final_look_preserves_epoch_and_binding_checks(changed):
    clock = Clock()
    c = FakeClient([frame(), frame(crc="new", **changed)])
    r = FakeReader([])

    def read(image, **kwargs):
        clock.sleep(5)
        return ()

    r.read = read
    result = run(engine(c, r, clock=clock), 'EXPECT "Ready" WITHIN 3000')
    assert result["code"] in ("stale_control", "stale_observation")
    assert len(c.frame_calls) == 2


class FakeVision:
    def __init__(self, *answers, hook=None):
        self.answers = list(answers)
        self.calls = []
        self.hook = hook

    def ask(self, image, questions, **kwargs):
        recorded = image.copy() if list(questions) == ["on"] else image
        self.calls.append((recorded, questions, kwargs))
        if self.hook:
            self.hook()
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def target_answer(*, presence=.9, chosen="one", several=.05,
                  confidence=.8, edges=(.2, .2, .4, .4)):
    return Answers(nouls={"present": presence},
                   choices={"count": Choice(chosen, {"none": .05, "several": several,
                                                     "one": .9}, .9)},
                   boxes={"where": Box(*edges, confidence)})


@pytest.mark.parametrize("values", [[.1, .1, .9], [.4, .5, .85]])
def test_see_polls_fresh_frames_until_pass_and_records_only_value(monkeypatch, values):
    clock, c, r = Clock(), FakeClient(), FakeReader()
    c.metadata = {"interval_ms": 250, "crc": "same", "boot_id": "boot"}
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    vision = FakeVision(*(Answers(nouls={"see": v}) for v in values))
    result = run(engine(c, r, vision=vision, clock=clock),
                 'EXPECT SEE "a dialog is open" IN bottomright WITHIN 1000')
    assert result["ok"] and len(vision.calls) == len(c.frame_calls) == 3
    assert result["checkpoints"] == [{"line": 1, "kind": "see", "passed": True,
                                      "value": values[-1]}]
    assert all(call[2] == {"crop": (100, 50, 100, 50)} for call in vision.calls)
    assert clock.now >= .5 and not r.calls
    assert "vision_ms" in result["timings"]
    assert "a dialog is open" not in str(result)


@pytest.mark.parametrize("value", [.1, .5])
@pytest.mark.parametrize("policy", ["STOP", "CONTINUE"])
def test_see_deadline_never_passes_and_continue_is_explicit(monkeypatch, value, policy):
    clock, c, r = Clock(), FakeClient(), FakeReader()
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    vision = FakeVision(Answers(nouls={"see": value}))
    result = run(engine(c, r, vision=vision, clock=clock),
                 f'EXPECT SEE "dialog" WITHIN 50 ELSE {policy}\nKEY enter')
    assert result["ok"] is (policy == "CONTINUE")
    assert result["checkpoints"] == [{"line": 1, "kind": "see", "passed": False,
                                      "value": value}]
    assert result["application_success"] == "unverified"
    assert len(c.executions) == (1 if policy == "CONTINUE" else 0)
    assert clock.now >= .05 and not r.calls
    if policy == "STOP":
        assert result["code"] == "expectation_timeout" and result["screen_text"] == []


@pytest.mark.parametrize("final_value", [.9, .5])
def test_see_slow_ask_gets_one_final_fresh_look(final_value):
    clock, c = Clock(), FakeClient([frame(crc="a"), frame(crc="b")])
    vision = FakeVision(Answers(nouls={"see": .1}), Answers(nouls={"see": final_value}),
                        hook=lambda: clock.sleep(5))
    result = run(engine(c, vision=vision, clock=clock), 'EXPECT SEE "ready" WITHIN 3000')
    assert len(vision.calls) == len(c.frame_calls) == 2 and clock.now == 10
    assert result["ok"] is (final_value >= .85)
    assert result["timings"]["vision_ms"] == 10000


@pytest.mark.parametrize("condition", ['EXPECT SEE "ready"', 'CLICK SEE "button"'])
@pytest.mark.parametrize("error", [False, True])
def test_cancel_during_ask_stops_before_any_further_request_or_input(condition, error):
    clock, c, r = Clock(), FakeClient(), FakeReader()
    answer = JevError("timeout") if error else (Answers(nouls={"see": .9})
             if condition.startswith("EXPECT") else target_answer(edges=(.2, .2, .21, .3)))
    vision = FakeVision(answer, hook=lambda: clock.sleep(5))
    result = run(engine(c, r, vision=vision, clock=clock), condition + '\nKEY enter',
                 cancelled=lambda: clock.now >= 1)
    assert result["state"] == result["code"] == "cancelled"
    assert len(c.frame_calls) == len(vision.calls) == 1
    assert not c.executions and not r.calls


@pytest.mark.parametrize("within,limit", [(3000, .6), (50, .05), (0, 0)])
def test_see_checkpoint_uses_existing_bounded_post_input_settle(monkeypatch, within, limit):
    clock, c = Clock(), FakeClient()
    c.metadata = {"id": 1, "boot_id": "boot", "crc": "a", "interval_ms": 100, "stable": 1}
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    vision = FakeVision(Answers(nouls={"see": .9}))
    result = run(engine(c, vision=vision, clock=clock),
                 f'KEY enter\nEXPECT SEE "ready" WITHIN {within}')
    assert result["ok"] and clock.now == pytest.approx(limit)
    assert result["timings"]["settle_ms"] == pytest.approx(limit * 1000)
    assert len(vision.calls) == len(c.frame_calls) == 1


@pytest.mark.parametrize("text,requests", [
    ('CLICK SEE "button" IN top', 2), ('DCLICK SEE "button"', 2),
    ('RCLICK SEE "button"', 2), ('MCLICK SEE "button"', 2),
    ('MOVE SEE "button"', 2), ('DRAG SEE "source" TO SEE "destination"', 4),
    ('SCROLL down 1 AT SEE "list"', 2),
])
def test_see_targets_use_the_same_settled_frame_for_pointer_input(text, requests):
    import struct
    captured = frame()
    c, r = FakeClient([captured]), FakeReader()
    vision = FakeVision(*([target_answer(), Answers(nouls={"on": .85})] * (requests // 2)))
    result = run(engine(c, r, vision=vision), text)
    assert result["ok"] and len(c.executions) == 1
    assert c.frame_calls == [True] and c.frame_barriers == [300]
    assert len(vision.calls) == requests and not r.calls
    assert all(call[0] is captured.image for call in vision.calls[::2])
    assert all(call[0] is not captured.image and call[0].size == captured.image.size
               and call[0].getpixel((60, 30)) == (255, 0, 0)
               and list(call[1]) == ["on"] and call[2] == {}
               for call in vision.calls[1::2])
    if text.startswith("CLICK"):
        x, y = struct.unpack(">HH", c.executions[0][0][0].report[:4])
        assert x / 32767 == pytest.approx(.3, abs=.0001)
        assert y / 32767 == pytest.approx(.3, abs=.0001)
        assert vision.calls[0][2] == {"crop": (0, 0, 200, 50)}


@pytest.mark.parametrize("answer,code", [
    (target_answer(presence=.1), "target_not_found"),
    (target_answer(several=.6), "ambiguous_target"),
    (target_answer(confidence=.5), "low_confidence"),
    (target_answer(edges=(0, 0, 1, 1)), "box_too_large"),
    (target_answer(edges=(.2, .2, .21, .3)), "refine_rejected"),
])
def test_see_target_refusals_stop_before_input_without_running_ocr(answer, code):
    c, r = FakeClient(), FakeReader()
    vision = FakeVision(answer, Answers(boxes={"where": Box(.8, .8, .9, .9, .8)}))
    result = run(engine(c, r, vision=vision), 'CLICK SEE "button"\nKEY enter')
    assert result["code"] == code and result["failed_line"] == 1
    assert not c.executions and not r.calls and result["screen_text"] == []


@pytest.mark.parametrize("code", ERROR_CODES)
@pytest.mark.parametrize("statement", ['EXPECT SEE "ready"', 'CLICK SEE "button"'])
def test_see_jev_errors_map_and_release_held_keys(code, statement):
    c, r = FakeClient(), FakeReader()
    vision = FakeVision(JevError(code))
    result = run(engine(c, r, vision=vision), 'HOLD ctrl\n' + statement + '\nKEY enter')
    assert result["code"] == ("vision_unavailable" if code in ("disabled", "circuit_open")
                              else "vision_failed")
    assert result["failed_line"] == 2 and c.releases == 1
    assert len(c.executions) == 1 and not r.calls and result["screen_text"] == []


@pytest.mark.parametrize("statement", ['EXPECT SEE "ready"', 'CLICK SEE "button"',
                                       'DRAG HERE TO SEE "button"',
                                       'SCROLL down 1 AT SEE "button"'])
def test_see_without_vision_is_refused_before_any_io(statement):
    c, r = FakeClient(), FakeReader()
    c.status = lambda: pytest.fail("prevalidation must precede status")
    result = run(engine(c, r), 'KEY enter\n' + statement)
    assert result["state"] == "refused" and result["code"] == "vision_unavailable"
    assert result["failed_line"] == 2 and not c.executions and not c.frame_calls and not r.calls


def test_see_failure_uses_only_existing_ocr_detections():
    c, r = FakeClient(), FakeReader()
    vision = FakeVision(JevError("timeout"))
    result = run(engine(c, r, vision=vision), 'READ AS text\nEXPECT SEE "ready"')
    assert result["code"] == "vision_failed" and result["screen_text"] == ["Ready"]
    assert len(r.calls) == 1


def test_see_target_updates_the_change_baseline():
    c = FakeClient([frame(crc="initial"), frame(crc="target"), frame(crc="target")])
    result = run(engine(c, vision=FakeVision(target_answer(), Answers(nouls={"on": .85}))),
                 'CLICK SEE "button"\nEXPECT CHANGE WITHIN 0')
    assert result["code"] == "expectation_timeout"
    assert len(c.executions) == 1


def test_engine_see_uses_operator_thresholds_and_rounds_checkpoint_value():
    vision = FakeVision(Answers(nouls={"see": .80004}))
    result = run(engine(vision=vision, thresholds=Thresholds(see_pass=.8)),
                 'EXPECT SEE "ready"')
    assert result["ok"] and result["checkpoints"][0]["value"] == .8


@pytest.mark.parametrize("changed,code", [({"epoch": "other"}, "stale_control"),
                                         ({"source": "other"}, "stale_observation")])
def test_see_final_look_keeps_epoch_and_binding_guards(changed, code):
    clock = Clock()
    c = FakeClient([frame(), frame(crc="new", **changed)])
    vision = FakeVision(Answers(nouls={"see": .1}), hook=lambda: clock.sleep(5))
    result = run(engine(c, vision=vision, clock=clock), 'EXPECT SEE "ready" WITHIN 3000')
    assert result["code"] == code and len(vision.calls) == 1 and not c.executions



def test_see_target_verification_failure_stops_before_input():
    c, r = FakeClient(), FakeReader()
    vision = FakeVision(target_answer(), Answers(nouls={"on": .8499}))
    result = run(engine(c, r, vision=vision), 'CLICK SEE "button"\nKEY enter')
    assert not result["ok"] and result["code"] == "unverified_target"
    assert result["failed_line"] == 1 and result["needs_model"]
    assert result["replay_permitted"] is False
    assert len(vision.calls) == 2 and list(vision.calls[1][1]) == ["on"]
    assert not c.executions and not r.calls and result["screen_text"] == []


class CropReader:
    """Synthetic detections exist only inside the requested pixel ROI."""
    def __init__(self, cropped=None, full=None, *, clock=None):
        self.cropped = tuple(cropped if cropped is not None else [Detection("Ready", (510, 270, 590, 290), .99)])
        self.full = tuple(full if full is not None else self.cropped)
        self.calls = []
        self.clock = clock

    def read(self, image, *, roi=None, binding=None):
        self.calls.append({"roi": roi, "binding": binding})
        if self.clock:
            self.clock.sleep(.2)
        lines = self.full if roi is None or roi == (500, 0, 500, 600) else self.cropped
        if roi is None:
            return lines
        x, y, w, h = roi
        return tuple(d for d in lines if x <= (d.bbox[0] + d.bbox[2]) / 2 < x + w
                     and y <= (d.bbox[1] + d.bbox[3]) / 2 < y + h)


def large_frame(*, crc="same"):
    fresh = frame(crc=crc)
    fresh.image = Image.new("RGB", (1000, 600), "white")
    fresh.width, fresh.height = fresh.image.size
    return fresh


def fast_answer(**kwargs):
    return target_answer(edges=(.5, .4, .6, .5), **kwargs)


def pointer_reports(client):
    return [step.report for steps, _ in client.executions for step in steps]


@pytest.mark.parametrize("text,hits", [
    ('CLICK "Ready"', 1), ('DCLICK "Ready"', 1), ('RCLICK "Ready"', 1),
    ('MCLICK "Ready"', 1), ('MOVE "Ready"', 1),
    ('DRAG "Ready" TO "Ready"', 2), ('SCROLL down 1 AT "Ready"', 1),
])
def test_text_fast_path_crop_only_same_point_and_binding(text, hits):
    c, r, clock = FakeClient([large_frame()]), CropReader(), Clock()
    v = FakeVision(fast_answer(), hook=lambda: clock.sleep(.1))
    r.clock = clock
    result = run(engine(c, r, vision=v, clock=clock), text)
    plain = FakeClient([large_frame()])
    assert run(engine(plain, CropReader()), text)["ok"]
    assert result["ok"] and pointer_reports(c) == pointer_reports(plain)
    assert result["text_fast_path"] == {"hits": hits, "fallbacks": 0}
    assert len(v.calls) == hits and len(c.frame_calls) == 1
    assert all(call == {"roi": (350, 150, 400, 240),
                        "binding": ("epoch", "source", 1000, 600)} for call in r.calls)
    assert result["timings"]["vision_ms"] == pytest.approx(100 * hits)
    assert result["timings"]["read_ms"] == pytest.approx(200 * len(r.calls))
    _, questions, opts = v.calls[0]
    assert opts == {"crop": None}
    assert questions["present"].instructions == 'The text "Ready" is visible on the screen'
    assert questions["where"].instructions == 'the text "Ready"'
    assert questions["count"].instructions == 'How many separate places show the text Ready?'
    assert [k for k, _ in questions["count"].criteria] == ["none", "several", "one"]


@pytest.mark.parametrize("answer", [fast_answer(presence=.849), fast_answer(chosen="none"),
    fast_answer(chosen="several", several=.8), fast_answer(confidence=.299),
    Answers(nouls={"present": .99}, boxes={"where": Box(.5, .4, .6, .5, .8)},
            choices={"count": Choice("one", {"none": .3, "several": .3, "one": .4}, .99)}),
    *[JevError(code) for code in ERROR_CODES]])
def test_text_fast_path_refusal_falls_back_to_identical_full_read(answer):
    c, r = FakeClient([large_frame()]), CropReader()
    result = run(engine(c, r, vision=FakeVision(answer)), 'CLICK "Ready"')
    plain = FakeClient([large_frame()])
    assert run(engine(plain, CropReader()), 'CLICK "Ready"')["ok"]
    assert result["ok"] and pointer_reports(c) == pointer_reports(plain)
    assert r.calls == [{"roi": None, "binding": ("epoch", "source", 1000, 600)}]
    assert result["text_fast_path"] == {"hits": 0, "fallbacks": 1}
    assert "vision_ms" in result["timings"] and "read_ms" in result["timings"]


@pytest.mark.parametrize("cropped,target", [([], '"Ready"'),
    ([Detection("Ready", (510, 250, 590, 270), .99),
      Detection("Ready", (510, 280, 590, 300), .99)], '"Ready"'),
    ([Detection("Ready", (510, 250, 590, 270), .99)], '"Ready" #2')])
def test_text_fast_path_missing_ambiguous_or_nth_missing_retries_full_rules(cropped, target):
    full = [Detection("Ready", (510, 250, 590, 270), .99),
            Detection("Ready", (810, 450, 890, 470), .99)] if "#2" in target else [
                Detection("Ready", (810, 450, 890, 470), .99)]
    c, r, v = FakeClient([large_frame()]), CropReader(cropped, full), FakeVision(fast_answer())
    result = run(engine(c, r, vision=v), f'CLICK {target}')
    plain = FakeClient([large_frame()])
    assert run(engine(plain, CropReader(full=full)), f'CLICK {target}')["ok"]
    assert result["ok"] and pointer_reports(c) == pointer_reports(plain)
    if "#2" in target:
        assert not v.calls and [call["roi"] for call in r.calls] == [None]
    else:
        assert len(v.calls) == 1 and [call["roi"] for call in r.calls] == [(350, 150, 400, 240), None]
    assert result["text_fast_path"] == {"hits": 0, "fallbacks": 1}


@pytest.mark.parametrize("region", ["", " IN right"])
@pytest.mark.parametrize("crop_text,priority", [
    ("Ready now", "words"), ("ReadyMade", "substring"), ("Reaady", "fuzzy"),
])
def test_text_fast_path_nonexact_crop_falls_back_to_original_selection(crop_text, priority, region):
    cropped = [Detection(crop_text, (510, 270, 590, 290), .99)]
    assert find_text(cropped, "Ready").priority == priority
    full = cropped + [Detection("Ready", (810, 450, 890, 470), .99)]
    if region:
        full.append(Detection("Ready", (10, 20, 90, 40), .99))
    c, clock = FakeClient([large_frame()]), Clock()
    r = CropReader(cropped, full, clock=clock)
    v = FakeVision(fast_answer(), hook=lambda: clock.sleep(.1))
    text = f'CLICK "Ready"{region}'
    result = run(engine(c, r, vision=v, clock=clock), text)
    plain = FakeClient([large_frame()])
    assert run(engine(plain, CropReader(full=full)), text)["ok"]
    assert result["ok"] and pointer_reports(c) == pointer_reports(plain)
    assert result["text_fast_path"] == {"hits": 0, "fallbacks": 1}
    original_roi = (500, 0, 500, 600) if region else None
    crop_roi = (500, 150, 250, 240) if region else (350, 150, 400, 240)
    assert r.calls == [{"roi": roi, "binding": ("epoch", "source", 1000, 600)}
                       for roi in (crop_roi, original_roi)]
    assert len(v.calls) == len(c.frame_calls) == 1
    assert result["timings"]["vision_ms"] == pytest.approx(100)
    assert result["timings"]["read_ms"] == pytest.approx(400)


@pytest.mark.parametrize("region", ["", " IN right"])
@pytest.mark.parametrize("nth,crop_count", [(1, 1), (1, 2), (2, 2)])
def test_text_fast_path_explicit_nth_falls_back_to_original_selection(nth, crop_count, region):
    cropped = [Detection("Ready", (510, 250, 590, 270), .99),
               Detection("Ready", (510, 280, 590, 300), .99)][:crop_count]
    full = [Detection("Ready", (810, 50, 890, 70), .99), *cropped]
    if region:
        full.append(Detection("Ready", (10, 20, 90, 40), .99))
    c, r, v = FakeClient([large_frame()]), CropReader(cropped, full), FakeVision(fast_answer())
    text = f'CLICK "Ready" #{nth}{region}'
    result = run(engine(c, r, vision=v), text)
    plain = FakeClient([large_frame()])
    assert run(engine(plain, CropReader(full=full)), text)["ok"]
    assert result["ok"] and pointer_reports(c) == pointer_reports(plain)
    assert result["text_fast_path"] == {"hits": 0, "fallbacks": 1}
    original_roi = (500, 0, 500, 600) if region else None
    assert r.calls == [{"roi": original_roi, "binding": ("epoch", "source", 1000, 600)}]
    assert not v.calls and len(c.frame_calls) == 1


@pytest.mark.parametrize("target,lines", [
    ('"Save|Enregistrer"', [Detection("Enregistrer", (510, 270, 590, 290), .99)]),
    ('"Ready"', [Detection("Ready", (510, 270, 590, 290), .99),
                Detection("Ready now", (510, 310, 590, 330), .99)]),
    (r'"A\|B"', [Detection("A|B", (510, 270, 590, 290), .99)]),
])
def test_text_fast_path_preserves_alternatives_and_exact_match_priority(target, lines):
    c, r, v = FakeClient([large_frame()]), CropReader(lines), FakeVision(fast_answer())
    result = run(engine(c, r, vision=v), f'CLICK {target}')
    plain = FakeClient([large_frame()])
    assert run(engine(plain, CropReader(lines)), f'CLICK {target}')["ok"]
    assert result["ok"] and pointer_reports(c) == pointer_reports(plain)
    if "Save|" in target:
        assert result["text_fast_path"] == {"hits": 0, "fallbacks": 1}
        assert not v.calls and r.calls == [{"roi": None, "binding": ("epoch", "source", 1000, 600)}]
    else:
        assert result["text_fast_path"] == {"hits": 1, "fallbacks": 0}
        assert len(r.calls) == 1 and r.calls[0]["roi"] is not None


def test_text_fast_path_region_limits_request_crop_and_matching():
    c, r, v = FakeClient([large_frame()]), CropReader(), FakeVision(fast_answer())
    result = run(engine(c, r, vision=v), 'CLICK "Ready" IN right')
    assert result["ok"] and v.calls[0][2] == {"crop": (500, 0, 500, 600)}
    assert r.calls[0]["roi"] == (500, 150, 250, 240)
    assert result["text_fast_path"] == {"hits": 1, "fallbacks": 0}


def test_text_fast_path_cancellation_after_jev_never_reads_or_inputs():
    c, r, state = FakeClient([large_frame()]), CropReader(), []
    v = FakeVision(fast_answer(), hook=lambda: state.append(True))
    result = run(engine(c, r, vision=v), 'CLICK "Ready"', cancelled=lambda: bool(state))
    assert result["code"] == "cancelled" and result["state"] == "cancelled"
    assert len(v.calls) == 1 and not r.calls and not c.executions


def test_text_fast_path_preserves_change_baseline_and_ocr_checkpoint():
    c, r = FakeClient([large_frame(crc="before"), large_frame(), large_frame(crc="changed")]), CropReader()
    result = run(engine(c, r, vision=FakeVision(fast_answer())),
                 'CLICK "Ready"\nEXPECT CHANGE WITHIN 0\nEXPECT "Ready" WITHIN 0')
    assert result["ok"] and result["checkpoints"][0]["passed"]
    assert result["text_fast_path"] == {"hits": 1, "fallbacks": 0}
    assert [call["roi"] for call in r.calls] == [(350, 150, 400, 240), None]


def test_engine_passes_guarded_reader_to_see_snap():
    c, r = FakeClient([large_frame()]), CropReader([Detection("Créer", (510, 270, 590, 290), .99)])
    v = FakeVision(fast_answer(), Answers(nouls={"on": .1}), Answers(nouls={"on": .9}))
    result = run(engine(c, r, vision=v), "CLICK SEE \"the 'Créer' button\"")
    assert result["ok"] and len(v.calls) == 3 and len(r.calls) == 1
    assert r.calls[0] == {"roi": (350, 150, 400, 240), "binding": ("epoch", "source", 1000, 600)}
    assert "read_ms" in result["timings"]


@pytest.mark.parametrize("lines,code", [([], "target_not_found"), (
    [Detection("Ready", (810, 450, 890, 470), .99),
     Detection("Ready", (810, 500, 890, 520), .99)], "ambiguous_target")])
def test_text_fast_path_fallback_preserves_full_frame_failure(lines, code):
    c, r = FakeClient([large_frame()]), CropReader([], lines)
    result = run(engine(c, r, vision=FakeVision(fast_answer())), 'CLICK "Ready"')
    original = run(engine(FakeClient([large_frame()]), CropReader(full=lines)), 'CLICK "Ready"')
    assert result["code"] == original["code"] == code and not c.executions
    assert result["text_fast_path"] == {"hits": 0, "fallbacks": 1}
    assert [call["roi"] for call in r.calls] == [(350, 150, 400, 240), None]


def test_text_fast_path_disjoint_hint_keeps_original_in_region_read():
    c, r = FakeClient([large_frame()]), CropReader()
    v = FakeVision(target_answer(edges=(0, .4, .05, .5)))
    result = run(engine(c, r, vision=v), 'CLICK "Ready" IN right')
    assert result["ok"] and [call["roi"] for call in r.calls] == [(500, 0, 500, 600)]
    assert result["text_fast_path"] == {"hits": 0, "fallbacks": 1}


def test_text_fast_path_threshold_boundaries_and_custom_presence():
    from dataclasses import replace
    boundary = Answers(nouls={"present": .9},
        boxes={"where": Box(.5, .4, .6, .5, .3)},
        choices={"count": Choice("one", {"none": .25, "several": .25, "one": .5}, .5)})
    for presence, hits in [(.9, 1), (.9001, 0)]:
        c, r = FakeClient([large_frame()]), CropReader()
        result = run(engine(c, r, vision=FakeVision(boundary),
                     thresholds=replace(Thresholds(), presence=presence)), 'CLICK "Ready"')
        assert result["ok"] and result["text_fast_path"] == {"hits": hits, "fallbacks": 1 - hits}
        assert r.calls[0]["roi"] == ((350, 150, 400, 240) if hits else None)


def test_text_fast_path_long_legal_script_target_falls_back_when_question_exceeds_limit():
    label = "x" * 1980
    c, r, v = FakeClient([large_frame()]), CropReader(
        full=[Detection(label, (510, 270, 590, 290), .99)]), FakeVision(fast_answer())
    result = run(engine(c, r, vision=v), 'CLICK "' + label + '"')
    assert result["ok"] and not v.calls and [call["roi"] for call in r.calls] == [None]
    assert result["text_fast_path"] == {"hits": 0, "fallbacks": 1}


@pytest.mark.parametrize("see", [False, True])
def test_crop_read_cancellation_stops_before_input_or_snap_verification(see):
    state = []
    class CancellingReader(CropReader):
        def read(self, *args, **kwargs):
            result = super().read(*args, **kwargs)
            state.append(True)
            return result
    c, r = FakeClient([large_frame()]), CancellingReader()
    v = FakeVision(fast_answer(), Answers(nouls={"on": .1}))
    text = "CLICK SEE \"the 'Ready' button\"" if see else 'CLICK "Ready"'
    result = run(engine(c, r, vision=v), text, cancelled=lambda: bool(state))
    assert result["code"] == "cancelled" and not c.executions and len(r.calls) == 1
    assert len(v.calls) == (2 if see else 1)


def test_see_snap_cancellation_after_failed_verification_never_reads():
    c, r = FakeClient([large_frame()]), CropReader()
    v = FakeVision(fast_answer(), Answers(nouls={"on": .1}))
    result = run(engine(c, r, vision=v), "CLICK SEE \"the 'Ready' button\"",
                 cancelled=lambda: len(v.calls) >= 2)
    assert result["code"] == "cancelled" and not r.calls and not c.executions


def test_text_fast_path_counters_accumulate_hits_and_fallbacks():
    c, r = FakeClient([large_frame()]), CropReader()
    v = FakeVision(fast_answer(), JevError("timeout"), fast_answer())
    result = run(engine(c, r, vision=v), 'CLICK "Ready"\nMOVE "Ready"\nCLICK "Ready"')
    assert result["ok"] and result["text_fast_path"] == {"hits": 2, "fallbacks": 1}
    assert [call["roi"] for call in r.calls] == [(350, 150, 400, 240), None, (350, 150, 400, 240)]


def test_text_fast_path_transient_cancellation_is_not_swallowed_as_question_validation():
    c, r, state = FakeClient([large_frame()]), CropReader(), []
    v = FakeVision(fast_answer(), hook=lambda: state.append(True))
    result = run(engine(c, r, vision=v), 'CLICK "Ready"',
                 cancelled=lambda: state.pop() if state else False)
    assert result.get("code") == "cancelled" and result["state"] == "cancelled"
    assert len(v.calls) == 1 and not r.calls and not c.executions


def test_regional_stable_requires_distinct_frame_ids(monkeypatch):
    clock = Clock()
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    c = FakeClient([frame(frame_id=7), frame(frame_id=7)])
    result = run(engine(c, clock=clock), "EXPECT STABLE IN bottomright WITHIN 40\nKEY enter")
    assert not result["ok"] and not c.executions
