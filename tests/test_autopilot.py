"""Jev-first control with synthetic frames; no network or hardware."""
import importlib.util

import pytest

from agent_kit.jev_types import Answers, Box, Choice, JevError, Thresholds
from test_engine import Clock, FakeClient, frame


def answer(step="step 1", operation="CLICK", p_step=.95, p_operation=.95,
           confidence=.95, bounds=(.1, .1, .3, .3), blocked=0):
    return Answers(choices={"step": Choice(step, {step: p_step}, p_step),
                            "operation": Choice(operation, {operation: p_operation}, p_operation)},
                   nouls={"blocked": blocked},
                   boxes={f"box_{k}": Box(*bounds, confidence) for k in range(1, 13)})


class Asker:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def ask(self, image, questions, **kwargs):
        self.calls.append((image, questions, kwargs))
        if list(questions) == ["on"] and (not self.answers or isinstance(self.answers[0], Answers)
                                          and "on" not in self.answers[0].nouls):
            return Answers(nouls={"on": .99}, latency_ms=5)
        value = self.answers.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    def status(self):
        return {"requests": len(self.calls), "breaker": "closed"}


class Client(FakeClient):
    layout = "us"

    def __init__(self, *, changes=True):
        super().__init__()
        self.changes = changes
        self.counter = 0
        self.meta_id = 0

    def frame(self, **kwargs):
        self.frame_calls.append(kwargs)
        return frame(crc=str(self.counter))

    def frame_meta(self):
        self.meta_id += 1
        return {"id": self.meta_id, "crc": str(self.counter), "boot_id": "boot", "stable": 2}

    def execute(self, *args, **kwargs):
        result = super().execute(*args, **kwargs)
        if self.changes:
            self.counter += 1
        return result


def run(asker, client=None, plan=None, **kwargs):
    assert importlib.util.find_spec("agent_kit.autopilot"), "autopilot behavior is missing"
    from agent_kit.autopilot import Autopilot
    clock = Clock()
    client = client or Client()
    pilot = Autopilot(client, asker, Thresholds(), clock=clock, sleep=clock.sleep)
    result = pilot.run("Open a note", plan or ["Click New"],
                       max_steps=kwargs.pop("max_steps", 3), profile="robotic",
                       cancelled=kwargs.pop("cancelled", lambda: False),
                       admit=kwargs.pop("admit", lambda count: None),
                       mode=kwargs.pop("mode", "execute"), **kwargs)
    assert result["state"] != "done" and result["application_success"] == "unverified"
    assert result["replay_permitted"] is False
    return result, client


@pytest.mark.parametrize("changes,plan,reason", [
    ({"step": "done"}, None, "plan_complete"),
    ({"step": "other"}, None, "off_plan"),
    ({"p_step": .59}, None, "step_confidence"),
    ({"p_operation": .69}, None, "operation_confidence"),
    ({"confidence": .54}, None, "click_confidence"),
    ({"bounds": (0, 0, .8, .8)}, None, "large_target"),
    ({"bounds": (.1, .1, .12, .2)}, None, "small_target"),
    ({"blocked": .5}, None, "blocked"),
    ({"operation": "WAIT"}, None, "wait"),
    ({"operation": "SCROLL"}, None, "scroll"),
    ({"operation": "TYPE"}, None, "text_argument"),
    ({"operation": "KEY"}, None, "key_argument"),
    ({}, ["Click DELETE"], "consequential"),
    ({"operation": "KEY"}, ["Press [ctrl+s]"], "consequential"),
])
def test_gate_never_sends_input(changes, plan, reason):
    result, client = run(Asker(answer(**changes)), plan=plan)
    assert result["reason"] == reason and result["state"] == "handed_back"
    assert not client.executions


def test_three_step_compiled_reports_and_abstain_first_questions():
    asker = Asker(answer(), answer("step 2", "TYPE"), answer("step 3", "KEY"))
    result, client = run(asker, plan=["Click New", 'Type "hello"', "Press [enter]"])
    assert result["reason"] == "max_steps" and len(client.executions) == 3
    compiler = client.compiler("robotic")
    expected = [compiler.click(.2, .2), compiler.text("hello"), compiler.key("enter")]
    assert [list(steps) for steps, _ in client.executions] == expected
    assert all(row["changed"] for row in result["steps"])
    questions = asker.calls[0][1]
    assert [key for key, _ in questions["step"].criteria] == ["other", "done", "step 1", "step 2", "step 3"]
    assert [key for key, _ in questions["operation"].criteria] == ["WAIT", "SCROLL", "CLICK", "TYPE", "KEY"]
    assert all(f"box_{k}" in questions for k in (1, 2, 3))
    assert "CLICK step 1 -> screen changed" in asker.calls[2][2]["state_text"]


def test_no_change_raises_click_floor_and_stops_after_two():
    result, client = run(Asker(answer(), answer(bounds=(.5, .5, .7, .7), confidence=.6)),
                         Client(changes=False))
    assert result["reason"] == "click_confidence" and len(client.executions) == 1
    result, client = run(Asker(answer(), answer(bounds=(.5, .5, .7, .7))), Client(changes=False))
    assert result["reason"] == "no_progress" and len(client.executions) == 2
    assert [row["changed"] for row in result["steps"]] == [False, False]


def test_repeat_click_is_not_replayed():
    result, client = run(Asker(answer(), answer()))
    assert result["reason"] == "repeat_click" and len(client.executions) == 1


def test_propose_is_exact_and_sends_nothing():
    result, client = run(Asker(answer()), mode="propose")
    assert result["proposal"] == {"operation": "CLICK", "step": 1, "point": [.2, .2],
                                  "observation": result["observation"]}
    assert not client.executions


@pytest.mark.parametrize("code,reason", [("unavailable", "vision_unavailable"),
    ("disabled", "vision_unavailable"), ("circuit_open", "vision_unavailable"),
    ("timeout", "vision_failed"), ("bad_response", "vision_failed")])
def test_vision_failure_is_a_hand_back(code, reason):
    result, client = run(Asker(JevError(code)))
    assert result["reason"] == reason and not client.executions


def test_cancel_mid_ask_and_budget_stop_before_input():
    client = Client()
    asker = Asker(answer())
    original = asker.ask
    stopped = False

    def ask(*args, **kwargs):
        nonlocal stopped
        stopped = True
        return original(*args, **kwargs)

    asker.ask = ask
    result, client = run(asker, client, cancelled=lambda: stopped)
    assert result["state"] == "cancelled" and not client.executions
    result, client = run(Asker(answer()), admit=lambda count: "autonomy_budget_exhausted")
    assert result["state"] == "budget" and not client.executions


def test_uncertain_input_releases_once_and_never_replays():
    client = Client()
    client.outcome = False
    result, client = run(Asker(answer()), client)
    assert result["reason"] == "input_not_confirmed" and result["state"] == "failed"
    assert client.releases == 1 and len(client.executions) == 1


@pytest.mark.parametrize("plan", [["Type {{secret:fake}}"], ['Type "a" and "b"'],
    ["Press [not-a-key]"], ['Type "\u2713"'], [], ["x"] * 13])
def test_invalid_plan_is_validated_before_io(plan):
    from agent_kit.autopilot import Autopilot
    client, asker = Client(), Asker()
    result = Autopilot(client, asker, Thresholds()).run("goal", plan, max_steps=2,
        profile="robotic", cancelled=lambda: False, admit=lambda count: None, mode="execute")
    assert not result["ok"] and not client.frame_calls and not asker.calls and not client.executions


@pytest.mark.parametrize("goal,maximum", [("", 1), ("x" * 501, 1), ("goal", 0),
    ("goal", 21), ("goal", True), ("{{secret:fake}}", 1)])
def test_invalid_goal_or_step_limit_precedes_all_io(goal, maximum):
    from agent_kit.autopilot import Autopilot
    client, asker = Client(), Asker()
    client.status = lambda: pytest.fail("validation must precede status")
    result = Autopilot(client, asker, Thresholds()).run(goal, ["Click New"], max_steps=maximum,
        profile="robotic", cancelled=lambda: False, admit=lambda count: None, mode="execute")
    assert not result["ok"] and not client.frame_calls and not asker.calls


def test_pause_and_epoch_change_during_perception_prevent_input():
    asker, client = Asker(answer()), Client()
    original = asker.ask

    def ask(*args, **kwargs):
        result = original(*args, **kwargs)
        client.paused = True
        return result

    asker.ask = ask
    result, client = run(asker, client, cancelled=lambda: client.paused)
    assert result["state"] == "cancelled" and not client.executions


def test_settle_requires_newer_frame_and_stops_at_600ms():
    from agent_kit.autopilot import Autopilot
    client, clock = Client(), Clock()
    client.frame_meta = lambda: {"id": 1, "crc": "0", "boot_id": "boot", "stable": 2}
    result = Autopilot(client, Asker(answer(step="other")), Thresholds(),
                       clock=clock, sleep=clock.sleep).run("goal", ["Click New"], max_steps=1,
        profile="robotic", cancelled=lambda: False, admit=lambda count: None, mode="execute")
    assert result["reason"] == "off_plan" and clock.now == pytest.approx(.6)


def test_whole_word_guard_does_not_reject_substrings():
    result, client = run(Asker(answer()), plan=["Click postage"], max_steps=1)
    assert len(client.executions) == 1 and result["reason"] == "max_steps"


def test_first_metadata_after_input_can_already_confirm_a_new_changed_frame():
    client = Client()
    original = client.frame_meta

    def meta():
        if client.executions:
            return {"id": 100, "crc": "changed", "boot_id": "boot", "stable": 2}
        return original()

    client.frame_meta = meta
    result, _ = run(Asker(answer()), client, max_steps=1)
    assert result["steps"][0]["changed"] is True
    assert result["steps"][0]["timings"]["change_ms"] == 0


@pytest.mark.parametrize("mode", ["execute", "propose"])
@pytest.mark.parametrize("value,passed", [(.85, True), (.8499, False)])
def test_click_verification_before_execute_or_propose(mode, value, passed):
    asker = Asker(answer(), Answers(nouls={"on": value}, latency_ms=7))
    result, client = run(asker, mode=mode, max_steps=1, plan=["Click New"])
    assert len(asker.calls) == 2
    image, questions, kwargs = asker.calls[1]
    assert image is not asker.calls[0][0] and kwargs == {}
    assert questions["on"].instructions == (
        "The red crosshair is inside the clickable area of Click New")
    if not passed:
        assert result["reason"] == "unverified_target"
        assert result["state"] == "handed_back"
        assert not client.executions and "proposal" not in result
        assert result["inputs"] == 0
    elif mode == "execute":
        assert len(client.executions) == 1
        assert result["steps"][0]["verification"] == value
        assert "verification_ms" in result["steps"][0]["timings"]
    else:
        assert result["reason"] == "proposal" and result["proposal"]["point"] == [.2, .2]
        assert not client.executions


def test_verification_failure_and_cancellation_never_admit_input():
    asker = Asker(answer(), JevError("timeout"))
    result, client = run(asker, admit=lambda _: pytest.fail("must not admit input"))
    assert result["reason"] == "vision_failed" and len(asker.calls) == 2
    assert not client.executions
    asker = Asker(answer(), Answers(nouls={"on": .99}))
    original = asker.ask
    stopped = False

    def ask(*args, **kwargs):
        nonlocal stopped
        value = original(*args, **kwargs)
        stopped = len(asker.calls) == 2
        return value

    asker.ask = ask
    result, client = run(asker, cancelled=lambda: stopped,
                         admit=lambda _: pytest.fail("must not admit input"))
    assert result["state"] == "cancelled" and len(asker.calls) == 2
    assert not client.executions


@pytest.mark.parametrize("operation,plan", [("TYPE", ['Type "hello"']), ("KEY", ["Press [enter]"])])
def test_keyboard_operations_do_not_verify(operation, plan):
    asker = Asker(answer(operation=operation))
    result, client = run(asker, plan=plan, max_steps=1)
    assert len(asker.calls) == 1 and len(client.executions) == 1
    assert result["steps"][0].get("verification") is None
