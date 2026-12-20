"""Compact MCP tools: local perception, reviewed/default or explicit full input.

Application observation/approval handles remain stateful. MCP negotiation does not.
Full autonomy is startup-only and shares dispatch and all non-approval safeguards.
No cloud models or private skill reads are performed; full input is locally audited.
"""
import base64
import copy
import hashlib
import hmac
import json
import math
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, replace
from contextlib import closing, contextmanager
from collections import deque

from .action_safety import SafetyError, screen_risk_flags
from .agentic_catalog import (ACT_SCHEMA as ACT_SCHEMA,
                             AUTONOMY_SECRET_WARNING as AUTONOMY_SECRET_WARNING,
                             COMPACT_SPECS, ENGINE_INSTRUCTIONS, FULL_ACT_DESCRIPTION,
                             FULL_CONTROL_DESCRIPTION, FULL_INSTRUCTIONS, INSTRUCTIONS,
                             OBSERVE_SCHEMA as OBSERVE_SCHEMA, RETRIEVE_SCHEMA as RETRIEVE_SCHEMA,
                             RUN_DESCRIPTION, RUN_SCHEMA)
from .grounding_client import GroundingClient, GroundingError, GroundingCancelled
from .mcp_server import LATEST_PROTOCOL, McpServer, ToolError, _ACTS
from .kvm_client import LocalKVMError
from .memory import recall
from .observation import capture_observation, observation_error, observation_options
from .perception import PerceptionEngine, PerceptionError, MAX_MARKS, prepare_grounding_png, append_visual_point
from .perception import _decode_source, image_only
from .retrieval import RetrievalService
from .textreader import TextReader
from .typing_secrets import (SecretError, validate_secret_names, parse_template, bind_references,
                             reference_versions, resolve_template, validate_expanded_text,
                             public_action_result, public_action_error, OBSERVATION_WARNING)


OBSERVATION_LIFETIME_S = 30
OCR_REFRESH_AFTER_S = OBSERVATION_LIFETIME_S / 2
LOOP_REPEAT_THRESHOLD = 3
LOOP_WINDOW_SECONDS = 120.0
LOOP_HISTORY_LIMIT = 32
LOOP_HASH_SIZE = 16
LOOP_TARGET_STEPS = 500
LOOP_WARNING_HINT = "Observe again, try another approach, or ask the operator."
_LOOP_HMAC_KEY = secrets.token_bytes(32)


@dataclass(frozen=True)
class _LoopFrame:
    source_sha256: str
    perceptual: str | None


@dataclass(frozen=True)
class _LoopEntry:
    confirmed_at: float
    action_key: tuple
    before: _LoopFrame | None
    after: _LoopFrame | None


def _loop_warning(count):
    return {"code": "no_progress_repeat", "count": count, "hint": LOOP_WARNING_HINT}


def _frame_fingerprint(shot):
    """Hash bounded, unannotated source pixels; retain only digests."""
    from PIL import Image

    source_sha256 = hashlib.sha256(shot.data).hexdigest()
    try:
        source, _ = _decode_source(shot)
        with closing(source), closing(source.convert("L")) as gray:
            with closing(gray.resize((LOOP_HASH_SIZE, LOOP_HASH_SIZE), Image.Resampling.LANCZOS)) as small:
                samples = small.tobytes()
                mean = sum(samples) / len(samples)
                bits = 0
                for sample in samples:
                    bits = (bits << 1) | (sample >= mean)
                return _LoopFrame(source_sha256, f"{bits:064x}")
    except PerceptionError:
        return _LoopFrame(source_sha256, None)


def _quantize_loop_point(point):
    return tuple(math.floor(n * LOOP_TARGET_STEPS + .5) for n in point)


def _semantic_action_key(args, points, perception):
    """Identity only: exclude observation/review IDs and retain no source text."""
    action = args["action"]
    def target(field):
        if field not in points:
            return None
        mark = next(mark for mark in perception.marks if mark.id == args[field])
        return (mark.kind, _quantize_loop_point(points[field]))
    if action == "type_text":
        digest = hmac.new(_LOOP_HMAC_KEY, args["text"].encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()
        return (action, digest, args.get("layout"))
    if action == "key":
        return (action, args["keys"])
    if action == "scroll":
        return (action, args.get("direction", "down"), args.get("amount", 3), target("mark_id"))
    if action == "move":
        return (action, target("mark_id"))
    if action == "drag":
        return (action, args.get("button", "left"), target("mark_id"), target("to_mark_id"))
    return (action, args.get("button", "left"), target("mark_id"))


def _validate_autonomy_options(mode, stop_on_loop, max_actions, max_seconds):
    if mode not in ("off", "full") or not isinstance(stop_on_loop, bool):
        raise ValueError("invalid autonomy mode or loop stop")
    if max_actions is not None and (type(max_actions) is not int or max_actions <= 0):
        raise ValueError("autonomy max actions must be a positive integer")
    if max_seconds is not None and (type(max_seconds) not in (int, float)
            or not math.isfinite(max_seconds) or max_seconds <= 0):
        raise ValueError("autonomy max seconds must be finite and positive")
    if mode != "full" and (stop_on_loop or max_actions is not None or max_seconds is not None):
        raise ValueError("autonomy stop options require compact full mode")
    return (mode, stop_on_loop, max_actions, max_seconds)


class _ProposalClient:
    """Expose one registered full-scene PNG as a frame for normal act review."""
    options = {"max_width": 3840, "format": "png", "quality": .85, "grid": False}

    def __init__(self, client, clock):
        self.client, self.clock = client, clock
        self.shot = None
        self.captured_at = None

    def __getattr__(self, name):
        return getattr(self.client, name)

    def frame(self, *, after_input=True):
        import io
        from types import SimpleNamespace
        from PIL import Image
        self.captured_at = self.clock()
        self.shot = shot = self.client.screenshot(**self.options)
        with Image.open(io.BytesIO(shot.data)) as source:
            image = source.convert("RGB")
        return SimpleNamespace(image=image, width=shot.image_w, height=shot.image_h,
            frame_id=shot.source_seq, crc=None, boot=shot.source_generation,
            control_epoch=shot.control_epoch, source_generation=shot.source_generation,
            observation_id=shot.observation_id)


class AgenticMcpServer(McpServer):
    def __init__(self, client, *, approvals, perception=None, retrieval=None, grounding=None,
                 protocol_compatibility=False, typing_secret_names=frozenset(), secret_resolver=None,
                 autonomy="off", autonomy_stop_on_loop=False, autonomy_max_actions=None, autonomy_max_seconds=None,
                 engine=False, profile="normal", profile_lock=False, target_os="unknown",
                 workflow_dir=None, workflow_save_dir=None, engine_raw_points=False, reader=None, library=None,
                 jev=None, jev_thresholds=None):
        self._autonomy = _validate_autonomy_options(
            autonomy, autonomy_stop_on_loop, autonomy_max_actions, autonomy_max_seconds)
        super().__init__(client, protocol_compatibility=protocol_compatibility)
        self.approvals = approvals
        self.typing_secret_names = validate_secret_names(typing_secret_names)
        self.secret_resolver = secret_resolver
        self.perception = perception or PerceptionEngine()
        self.reader = reader if reader is not None else TextReader()
        self.retrieval = retrieval or RetrievalService()
        self.grounding = grounding if grounding is not None else GroundingClient()
        self.clock = time.monotonic
        self.timing_clock = time.perf_counter
        self._marks_lock = threading.Lock()
        self._marked = {}
        self._generation = 0
        self._input_busy = False
        self._autonomy_actions_admitted = 0
        self._autonomy_first_admitted_at = None
        self._autonomy_stop_reason = None
        self._autonomy_loop_latched = False
        self._autonomy_budget_reason = None
        self._autonomy_session_id = uuid.uuid4().hex
        self._loop_history = deque(maxlen=LOOP_HISTORY_LIMIT)
        self._loop_run_length = 0
        self._loop_context = None
        self._loop_revision = 0
        self._loop_pending = False
        self.instructions = FULL_INSTRUCTIONS if autonomy == "full" else INSTRUCTIONS
        self.specs = copy.deepcopy(COMPACT_SPECS)
        if autonomy == "full":
            self.specs[1]["description"] = FULL_ACT_DESCRIPTION
            self.specs[4]["description"] = FULL_CONTROL_DESCRIPTION
        from .jev_types import Thresholds
        if jev is not None and not engine:
            raise ValueError("Jev requires engine mode")
        self.jev = jev
        self.jev_thresholds = jev_thresholds if jev_thresholds is not None else Thresholds()
        self._jev_proposals = {}
        self.engine = None
        if engine:
            from .engine import Engine
            from .workflow import WorkflowLibrary
            self.engine = Engine(client, self.reader,
                library if library is not None else WorkflowLibrary(workflow_dir, save_dir=workflow_save_dir),
                default_profile=profile, target_os=target_os, layout=client.layout,
                raw_points=engine_raw_points, profile_lock=profile_lock,
                vision=self.jev, thresholds=self.jev_thresholds)
            self.instructions += ENGINE_INSTRUCTIONS
            self.specs[0]["inputSchema"]["properties"]["image"] = {"type": "boolean"}
            run_schema, run_description = copy.deepcopy(RUN_SCHEMA), RUN_DESCRIPTION
            self.specs.append({"name": "run", "description": run_description,
                "inputSchema": run_schema, "annotations": _ACTS})
        self.schemas = {item["name"]: item["inputSchema"] for item in self.specs}
        self._handlers = {"observe": self._observe, "act": self._act, "retrieve": self._retrieve,
                          "status": self._inspect, "control": self._control}
        self.action_tool_names = {"act"}
        if engine:
            self._handlers["run"] = self._run
            self.action_tool_names.add("run")
        self.read_tool_names = {"observe", "status", "retrieve"}

    def _autonomy_metadata(self, *, service=False):
        mode, loop, count, seconds = self._autonomy
        result = {"mode": mode, "operator_review_required": mode == "off",
            "stop_rules": {"no_progress_repeat": loop, "max_actions": count, "max_seconds": seconds},
            "stop_reason": self._autonomy_stop_reason}
        if service:
            started = self._autonomy_first_admitted_at
            result.update(actions_admitted=self._autonomy_actions_admitted,
                session_elapsed_seconds=None if started is None else max(0.0, self.clock() - started))
        return result

    def _check_autonomy_limits(self):
        if self._autonomy[0] != "full":
            return None, False
        with self._marks_lock:
            if self._autonomy_budget_reason is not None:
                return "autonomy_budget_exhausted", False
            if self._autonomy_loop_latched:
                return "autonomy_stop_latched", False
            started = self._autonomy_first_admitted_at
            limit = self._autonomy[3]
            expired = started is not None and limit is not None and self.clock() - started >= limit
            count_limit = self._autonomy[2]
            reason = ("max_actions" if count_limit is not None and self._autonomy_actions_admitted >= count_limit
                      else "max_seconds")
        if expired:
            code = "autonomy_budget_exhausted" if reason == "max_actions" else "max_seconds"
            return code, self._latch_autonomy_pause(reason)
        return None, False

    def _latch_autonomy_pause(self, reason):
        # Publish the stop before any blocking I/O, including a failed Pause.
        with self._marks_lock:
            priority = {"max_actions": 0, "max_seconds": 1, "no_progress_repeat": 2, None: 3}
            if priority[self._autonomy_stop_reason] <= priority[reason]:
                # Completion, duration checks and the admission backstop can
                # repeat a stop; invalidate racing Resume without another Pause/event.
                self._generation += 1
                self._marked.clear()
                self._jev_proposals.clear()
                self._reset_loop_tracking()
                return False
            if reason == "no_progress_repeat":
                self._autonomy_loop_latched = True
            else:
                self._autonomy_budget_reason = reason
            self._autonomy_stop_reason = reason
            self._generation += 1
            self._marked.clear()
            self._jev_proposals.clear()
            self._reset_loop_tracking()
        delivery = "failed"
        try:
            result = self.client.pause(reason="MCP autonomy stop: " + reason)
            if result.get("ok") is not False:
                delivery = "queued"
        except Exception:
            pass
        try:
            self.approvals.record_autonomy_event(session_id=self._autonomy_session_id,
                event="stop_latched", reason=reason, pause_delivery=delivery)
        except Exception:
            return True
        return False

    def _autonomy_refusal(self, args, risks, audit_id=None, code=None, event_failed=False):
        reason = self._autonomy_stop_reason
        data = {"ok": False, "action": None, "observation": None, "risk_flags": list(risks),
            "replay_permitted": False, "application_success": "unverified",
            "blockers": [{"code": code or "autonomy_stop_latched"}], "stop_reason": reason}
        if event_failed:
            data["blockers"].append({"code": "audit_finalize_failed"})
        if audit_id is not None:
            data["audit_id"] = audit_id
            try:
                self.approvals.finish_autonomous(audit_id, "aborted_before_dispatch")
            except Exception:
                data["action"] = public_action_error(SafetyError("audit_finalize_failed"))
                data["blockers"] = [{"code": "audit_finalize_failed"}]
        if audit_id is not None:
            return self._complete_autonomy_result(data)
        return self._result(data)

    def _complete_autonomy_result(self, data, images=(), *, loop_stop=False):
        failure = None
        count_limit = self._autonomy[2]
        if data.get("audit_id") is not None and count_limit is not None and self._autonomy_actions_admitted >= count_limit:
            failure = self._latch_autonomy_pause("max_actions")
        elif loop_stop and self._autonomy[1]:
            failure = self._latch_autonomy_pause("no_progress_repeat")
        data["stop_reason"] = self._autonomy_stop_reason
        observation = data.get("observation")
        if observation is not None and self._autonomy_stop_reason is not None:
            observation["observation_actionable"] = False
            observation["autonomy"] = self._autonomy_metadata()
        if failure and {"code": "audit_finalize_failed"} not in data.get("blockers", []):
            data.setdefault("blockers", []).append({"code": "audit_finalize_failed"})
        return self._result(data, images)

    def is_action_request(self, msg):
        if self._request_tool_name(msg) == "control":
            arguments = msg.get("params", {}).get("arguments", {})
            return isinstance(arguments, dict) and arguments.get("command") == "resume"
        return super().is_action_request(msg)

    def call_tool(self, params):
        previous = tuple(getattr(self._local, name, None) for name in ("timings", "timing_started", "result_text"))
        timed = params.get("name") in ("observe", "act")
        self._local.timings = {} if timed else None
        self._local.timing_started = self.timing_clock() if timed else None
        self._local.result_text = None
        try:
            result = super().call_tool(params)
            data = getattr(self._local, "structured", None)
            if isinstance(data, dict) and data.get("ok") is False:
                result["isError"] = True
            supports_structured = getattr(self._local, "protocol", self.protocol) in (LATEST_PROTOCOL, "2025-06-18")
            block = self._local.result_text
            has_block = block is not None and any(item is block for item in result["content"])
            args = params.get("arguments")
            if (params.get("name") == "act" and isinstance(args, dict) and args.get("action") == "type_text"
                    and isinstance(args.get("text"), str) and "{{secret:" in args["text"]):
                if not isinstance(data, dict):
                    data = {"ok": not result["isError"]}
                data["warnings"] = [dict(OBSERVATION_WARNING)]
                if supports_structured:
                    result["structuredContent"] = data
                if has_block:
                    block["text"] = json.dumps(data, ensure_ascii=True)
                else:
                    result["content"].append({"type": "text", "text": json.dumps({"warnings": data["warnings"]})})
            # Only extend compact payloads; base protocol/error responses keep their shape.
            if timed and isinstance(data, dict) and has_block:
                if params["name"] == "act" and "validation_ms" not in self._local.timings:
                    self._record_timing("validation_ms", self._local.timing_started)
                self._record_timing("total_ms", self._local.timing_started)
                data["timings"] = self._local.timings
                block["text"] = json.dumps(data, ensure_ascii=True)
            return result
        finally:
            self._local.timings, self._local.timing_started, self._local.result_text = previous

    def _record_timing(self, name, started):
        if getattr(self._local, "timings", None) is not None:
            self._local.timings[name] = round(max(0.0, self.timing_clock() - started) * 1000, 3)

    @contextmanager
    def _timed_stage(self, name):
        started = self.timing_clock() if getattr(self._local, "timings", None) is not None else None
        try:
            yield
        finally:
            if started is not None:
                self._record_timing(name, started)

    def handle(self, msg):
        # Modern cancellation suppresses a read's response in the base server;
        # retain its ID during capture so it also prevents cache publication.
        previous = getattr(self._local, "observe_request_id", None)
        self._local.observe_request_id = (msg.get("id") if isinstance(msg, dict)
            and self._request_tool_name(msg) == "observe" else None)
        try:
            response = super().handle(msg)
            if response is None and self._local.observe_request_id is not None:
                # A cancellation after publication must also revoke cached marks.
                self._invalidate()
            return response
        finally:
            self._local.observe_request_id = previous

    def _result(self, data, images=()):
        self._local.structured = data
        block = {"type": "text", "text": json.dumps(data, ensure_ascii=True)}
        self._local.result_text = block
        return list(images) + [block]

    def _invalidate(self):
        with self._marks_lock:
            self._generation += 1
            self._marked.clear()
            self._jev_proposals.clear()
            self._reset_loop_tracking()

    def _reset_loop_tracking(self):
        # All detector state helpers require _marks_lock; none performs I/O.
        self._loop_history.clear()
        self._loop_run_length = 0
        self._loop_context = None
        self._loop_pending = False
        self._loop_revision += 1

    def _sync_loop_context(self, *, shot=None, state=None):
        if state and (state.get("paused") or state.get("killed")):
            self._reset_loop_tracking()
            return
        previous = self._loop_context
        if shot is not None:
            context = (shot.control_epoch, shot.source_generation, shot.screen_w, shot.screen_h,
                       shot.roi, shot.image_w, shot.image_h)
        else:
            context = list(previous or (None,) * 7)
            for index, field in enumerate(("control_epoch", "source_generation")):
                if state and state.get(field) is not None:
                    context[index] = state[field]
            context = tuple(context)
        if previous is not None and any(old is not None and old != new for old, new in zip(previous, context)):
            self._reset_loop_tracking()
        self._loop_context = context
        self._loop_repeat_count(None, self.clock())

    def _break_loop_run(self):
        # Detector state helpers are called with _marks_lock held.
        self._loop_repeat_count(None, self.clock())
        self._loop_run_length = 0
        self._loop_pending = False

    def _loop_repeat_count(self, key, now):
        while self._loop_history and now - self._loop_history[0].confirmed_at > LOOP_WINDOW_SECONDS:
            self._loop_history.popleft()
        self._loop_run_length = min(self._loop_run_length, len(self._loop_history))
        count = 0
        for entry in reversed(self._loop_history):
            if (count >= self._loop_run_length or entry.action_key != key
                    or not 0 <= now - entry.confirmed_at <= LOOP_WINDOW_SECONDS):
                break
            count += 1
        if self._loop_run_length < LOOP_REPEAT_THRESHOLD:
            self._loop_pending = False
        return count

    def _record_loop_entry(self, key, before, after, confirmed_at, generation, revision, context):
        if (generation != self._generation or revision != self._loop_revision
                or context != self._loop_context or self.cancelled.is_set()):
            return None
        now = self.clock()
        previous = self._loop_repeat_count(key, now)
        self._loop_history.append(_LoopEntry(confirmed_at, key, before, after))
        if (before is not None and after is not None and before.perceptual is not None
                and before.perceptual == after.perceptual):
            self._loop_run_length = min(previous + 1, LOOP_HISTORY_LIMIT)
        else:
            self._break_loop_run()
        count = self._loop_repeat_count(key, now)
        self._loop_pending = count >= LOOP_REPEAT_THRESHOLD
        return _loop_warning(count) if self._loop_pending else None

    def _interrupted(self, generation, request_id=None):
        with self._marks_lock:
            changed = generation != self._generation or self.cancelled.is_set()
        with self._state_lock:
            return changed or request_id is not None and request_id in self._cancelled_ids

    @staticmethod
    def _grounding_error(code):
        return {"status": "error", "code": code, "message": str(GroundingError(code))}

    def _ground(self, shot, ocr, query, captured_at, interrupted):
        deadline = captured_at + OBSERVATION_LIFETIME_S
        request_deadline = None
        try:
            if interrupted():
                raise GroundingCancelled()
            if self.clock() >= deadline:
                raise GroundingError("grounding_observation_expired")
            if self.grounding.config.error_code:
                raise GroundingError(self.grounding.config.error_code)
            if len(ocr.marks) >= MAX_MARKS:
                raise GroundingError("grounding_capacity_exceeded")
            image_png = prepare_grounding_png(shot)
            if interrupted():
                raise GroundingCancelled()
            now = self.clock()
            if now >= deadline:
                raise GroundingError("grounding_observation_expired")
            request_deadline = min(now + self.grounding.config.timeout, deadline)
            point = self.grounding.ground(image_png=image_png, target=query,
                original_width=shot.image_w, original_height=shot.image_h,
                clock=self.clock, deadline=request_deadline, cancelled=interrupted)
            result = append_visual_point(ocr, point=(point.x, point.y), query=query,
                model=self.grounding.config.model, model_family=self.grounding.config.model_family,
                endpoint=self.grounding.config.endpoint)
            if interrupted():
                raise GroundingCancelled()
            if self.clock() >= request_deadline:
                raise GroundingError("grounding_timeout")
            return result, {"status": "ok", "mark_id": result.marks[-1].id}
        except GroundingCancelled:
            raise ToolError("control changed during grounding; observe again") from None
        except (GroundingError, PerceptionError) as exc:
            if interrupted():
                raise ToolError("control changed during grounding; observe again") from None
            code = exc.code if isinstance(exc, GroundingError) else "grounding_invalid_response"
            if self.clock() >= deadline:
                code = "grounding_observation_expired"
            elif request_deadline is not None and self.clock() >= request_deadline:
                code = "grounding_timeout"
            return ocr, self._grounding_error(code)

    def _capture(self, args, reference=None):
        args = dict(args)
        find = args.pop("find", None)
        detail = False
        use_ocr = args.pop("ocr", True)
        mark_ocr = use_ocr
        if not isinstance(use_ocr, bool):
            raise ToolError("ocr must be a boolean")
        if not use_ocr and find is not None:
            raise ToolError("find requires OCR; use ocr:true")
        if find is not None and (not isinstance(find, str) or not 1 <= len(find) <= 200 or not find.strip()):
            raise ToolError("find must contain 1 through 200 characters and non-whitespace text")
        with self._marks_lock:
            generation = self._generation
            loop_revision = self._loop_revision
            if self._input_busy and reference is None:
                raise ToolError("input is executing; inspect its result before observing")
        options = observation_options(dict(args), reference)
        if detail:
            width = options["roi"][2]
            if options.get("format", "png") != "png" or width > 3840:
                raise ToolError("detail requires a PNG ROI up to 3840 pixels wide")
            options.update(format="png", max_width=max(width, options["max_width"]))
        try:
            with self._timed_stage("capture_ms"):
                shot = capture_observation(self.client, options, reference, self.cancelled)
        except Exception as exc:
            if getattr(exc, "code", None) in ("stale_control", "stale_observation", "cancelled"):
                with self._marks_lock:
                    self._reset_loop_tracking()
            raise
        captured_at = self.clock()
        with self._marks_lock:
            if generation != self._generation or loop_revision != self._loop_revision:
                raise ToolError("control changed during capture; observe again")
            self._sync_loop_context(shot=shot)
            loop_context, loop_revision = self._loop_context, self._loop_revision
        if shot.freshness == "stale":
            raise ToolError("stale capture; observe again")
        if detail and ((shot.image_w, shot.image_h) != shot.roi[2:] or shot.mime != "image/png"):
            raise ToolError("detail requires a native-resolution PNG crop from the capture backend")
        loop_frame = (None if detail else _frame_fingerprint(shot), loop_context, loop_revision, generation)
        with self._timed_stage("ocr_ms" if mark_ocr else "image_ms"):
            perception = self.perception.analyze(shot) if mark_ocr else image_only(shot)
        request_id = getattr(self._local, "observe_request_id", None)
        changed_during_ocr = False
        if (mark_ocr and perception.marks and find is None and self.clock() >= captured_at + OCR_REFRESH_AFTER_S
                and not self._interrupted(generation, request_id)):
            # A slow read cannot extend the old capture's lifetime. Bind the
            # marks to a new capture only when the source and bytes still match.
            with self._timed_stage("ocr_refresh_capture_ms"):
                fresh = capture_observation(self.client, options, shot, self.cancelled)
                fresh_at = self.clock()
                changed_during_ocr = ((fresh.roi, fresh.image_w, fresh.image_h, fresh.mime) !=
                    (shot.roi, shot.image_w, shot.image_h, shot.mime) or
                    hashlib.sha256(fresh.data).hexdigest() != perception.source_sha256)
            if not changed_during_ocr:
                shot, captured_at = fresh, fresh_at
                perception = replace(perception, observation_id=fresh.observation_id)
            else:
                loop_frame = (None, loop_context, loop_revision, generation)
        ocr = perception
        risks = screen_risk_flags(mark.text for mark in perception.marks if mark.kind == "ocr_text")
        if not mark_ocr:
            risks.append("screen_text_not_checked")
        grounding_status = None
        if find is not None and not changed_during_ocr:
            with self._timed_stage("grounding_ms"):
                perception, grounding_status = self._ground(shot, ocr, find, captured_at,
                    lambda: self._interrupted(generation, request_id))
            state = self.client.status().get("agent", {})
            if (state.get("control_epoch") != shot.control_epoch or state.get("paused") or state.get("killed")
                    or state.get("source_generation", shot.source_generation) != shot.source_generation):
                self._invalidate()
                raise ToolError("control or source changed during grounding; observe again")
        data = dict(perception.metadata(), ok=True, visual_integrity="unverified")
        if grounding_status is not None:
            data["grounding"] = grounding_status
        data.update({name: getattr(shot, name) for name in
                     ("freshness", "source_age_ms", "age_ms", "source_age_basis")})
        if perception.truncated:
            risks.append("perception_truncated")
        if not shot.source_generation:
            risks.append("source_generation_unknown")
        data["risk_flags"] = risks
        data["autonomy"] = self._autonomy_metadata()
        image = {"type": "image", "mimeType": perception.mime,
                 "data": base64.b64encode(perception.data).decode("ascii")}
        if self._interrupted(generation, request_id):
            with self._state_lock:
                request_cancelled = request_id is not None and request_id in self._cancelled_ids
            if self.cancelled.is_set() or request_cancelled or self._autonomy_stop_reason is None:
                raise ToolError("control changed during perception; observe again")
        with self._marks_lock, self._state_lock:
            if (self.cancelled.is_set() or request_id is not None and request_id in self._cancelled_ids
                    or (generation != self._generation or loop_revision != self._loop_revision
                        or loop_context != self._loop_context) and self._autonomy_stop_reason is None):
                raise ToolError("control changed during perception; observe again")
            now = self.clock()
            time_expired = now >= captured_at + OBSERVATION_LIFETIME_S
            autonomy_stopped = self._autonomy_stop_reason is not None
            actionable = not (detail or changed_during_ocr or time_expired or autonomy_stopped)
            data["autonomy"] = self._autonomy_metadata()
            if not actionable:
                data["observation_actionable"] = False
            for observation_id, entry in list(self._marked.items()):
                if now >= entry[2] + OBSERVATION_LIFETIME_S:
                    del self._marked[observation_id]
            if actionable:
                self._marked[shot.observation_id] = (shot, perception, captured_at, risks, options, loop_frame[0])
            while len(self._marked) > 32:
                del self._marked[next(iter(self._marked))]
        if time_expired:
            data.update(ocr.metadata(), observation_actionable=False)
            if find is not None:
                data["grounding"] = self._grounding_error("grounding_observation_expired")
            image = {"type": "image", "mimeType": ocr.mime,
                     "data": base64.b64encode(ocr.data).decode("ascii")}
        elif autonomy_stopped:
            data["observation_actionable"] = False
        if detail:
            data["observation_blocker"] = {"code": "detail_evidence_only",
                "recovery": "Use a fresh ordinary observation before acting."}
        elif changed_during_ocr:
            data["observation_blocker"] = {"code": "screen_changed_during_ocr",
                "recovery": "Use a fresh image-only observation or read a smaller ROI before acting."}
        images = [image]
        return data, images, loop_frame

    def _observe(self, args):
        args = dict(args)
        include_image = args.pop("image", True) if self.engine is not None else True
        if not include_image and args.get("ocr", True) is False:
            raise ToolError("image:false requires OCR; use ocr:true")
        try:
            data, images, loop_frame = self._capture(args)
        except PerceptionError as exc:
            return self._result({"ok": False, "blockers": [{"code": exc.code, "message": str(exc)}]})
        _, context, revision, generation = loop_frame
        request_id = getattr(self._local, "observe_request_id", None)
        def warning_count():
            entry = self._marked.get(data["observation_id"])
            count = self._loop_repeat_count(self._loop_history[-1].action_key, self.clock()) if self._loop_history else 0
            if (self._loop_pending and count >= LOOP_REPEAT_THRESHOLD
                    and generation == self._generation and revision == self._loop_revision
                    and context == self._loop_context and entry is not None
                    and self.clock() < entry[2] + OBSERVATION_LIFETIME_S and not self.cancelled.is_set()
                    and request_id not in self._cancelled_ids):
                return count
            return 0
        with self._marks_lock, self._state_lock:
            count = warning_count()
            if count:
                data["loop_warning"] = _loop_warning(count)
        if not include_image:
            marks = data.pop("marks", [])
            data["lines"] = [[mark["id"], *(mark["point"] if mark.get("kind") == "visual_point"
                else [math.floor((mark["bbox"][0] + mark["bbox"][2]) / 2),
                      math.floor((mark["bbox"][1] + mark["bbox"][3]) / 2)]),
                mark.get("text", mark.get("label", ""))] for mark in marks]
            images = []
        result = self._result(data, images)
        if "loop_warning" in data:
            with self._marks_lock, self._state_lock:
                current_count = warning_count()
                if current_count:
                    self._loop_pending = False
                    data["loop_warning"] = _loop_warning(current_count)
                else:
                    del data["loop_warning"]
            if current_count != count:
                result = self._result(data, images)
        return result

    def _run(self, args):
        selectors = [name for name in ("script", "workflow", "list", "describe", "match", "goal") if name in args]
        if len(selectors) != 1:
            raise ToolError("run requires exactly one of script, workflow, list, describe, match or goal")
        selector = selectors[0]
        if "workflow_os" in args and selector not in ("list", "match") and not (
                selector == "script" and "save_as" in args):
            raise ToolError("workflow_os requires list, match, or script with save_as")
        if ("plan" in args or "max_steps" in args) and selector != "goal":
            raise ToolError("plan and max_steps require goal")
        if selector == "goal":
            if set(args) - {"goal", "plan", "max_steps", "profile", "approval_id"}:
                raise ToolError("argument is not applicable to goal")
            return self._run_goal(args)
        if ("params" in args and selector != "workflow") or selector == "list" and args["list"] is not True:
            raise ToolError("params requires workflow; list must be true")
        if selector in ("list", "describe", "match"):
            allowed = {selector, "summary"} if selector == "describe" else {selector, "workflow_os"}
            if set(args) - allowed:
                raise ToolError("unexpected workflow discovery argument")
            library = self.engine.library
            if selector == "list":
                data = {"workflows": library.list(os=args.get("workflow_os"))}
            elif selector == "describe":
                workflow = library.describe(args[selector])
                if args.get("summary"):
                    workflow = {key: value for key, value in workflow.items() if key != "script"}
                data = {"workflow": workflow}
            else:
                data = {"matches": library.match(args[selector], os=args.get("workflow_os"))}
            return self._result(dict(data, ok=True, configured_target_os=self.engine.target_os))
        return self._run_program(args)

    def _run_goal(self, args):
        from .autopilot import Autopilot, validate
        from . import script as S
        if self.jev is None:
            return self._result(self._run_refused("vision_unavailable"))
        full = self._autonomy[0] == "full"
        if full and "approval_id" in args:
            raise ToolError("approval_id is not accepted in full autonomy mode")
        profile = args.get("profile", self.engine.default_profile)
        plan = args.get("plan")
        try:
            validate(args["goal"], plan, args.get("max_steps", 8), self.client.layout)
            if self.engine.profile_lock and profile != self.engine.default_profile:
                raise S.ScriptError("profile_locked", 0)
        except S.ScriptError as exc:
            return self._result(self._run_refused(exc.code, line=exc.line))
        state = self.client.local_state().get("agent", {})
        epoch = state.get("control_epoch")
        if not epoch or state.get("paused") or state.get("killed"):
            return self._result(self._run_refused("paused"))
        canonical = json.dumps({"goal": args["goal"], "plan": plan, "profile": profile,
                                "control_epoch": epoch}, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if "approval_id" in args:
            with self._marks_lock:
                cached = self._jev_proposals.get(args["approval_id"])
            if cached is None or cached[0] != digest:
                return self._result(self._run_refused("approval_refused"))
            # Never ask Jev again or execute a loop after review. The existing act
            # path revalidates the exact observation and consumes one approval.
            return self._act(dict(cached[1], approval_id=args["approval_id"]))
        with self._marks_lock:
            if self._input_busy or self.cancelled.is_set():
                return self._result(self._run_refused("cancelled" if self.cancelled.is_set() else "input_busy"))
            self._input_busy = True
            self._generation += 1
            generation = self._generation
            self._marked.clear()
            self._jev_proposals.clear()
            self._reset_loop_tracking()

        def interrupted():
            state = self.client.local_state().get("agent", {})
            return (self._interrupted(generation) or state.get("control_epoch") != epoch
                    or state.get("paused") or state.get("killed"))

        event_failed = False

        def admit(count):
            nonlocal event_failed
            code, failed = self._check_autonomy_limits()
            if failed:
                event_failed = True
            if code:
                return code
            insufficient = False
            with self._marks_lock:
                if generation != self._generation or self.cancelled.is_set():
                    return "cancelled"
                limit = self._autonomy[2]
                if limit is not None and count > limit - self._autonomy_actions_admitted:
                    insufficient = True
                else:
                    self._autonomy_actions_admitted += count
                    if count and self._autonomy_first_admitted_at is None:
                        self._autonomy_first_admitted_at = self.clock()
            if insufficient:
                if self._latch_autonomy_pause("max_actions"):
                    event_failed = True
                return "autonomy_budget_exhausted"
            return None

        audit_id, data = None, None
        audit_finished = False
        proposal_client = None
        try:
            try:
                if full:
                    code, failed = self._check_autonomy_limits()
                    if code:
                        refused = self._run_refused(code)
                        if failed:
                            refused["blockers"].append({"code": "audit_finalize_failed"})
                        return self._result(refused)
                    limit = self._autonomy[2]
                    if limit is not None and self._autonomy_actions_admitted >= limit:
                        failed = self._latch_autonomy_pause("max_actions")
                        refused = self._run_refused("autonomy_budget_exhausted")
                        if failed:
                            refused["blockers"].append({"code": "audit_finalize_failed"})
                        return self._result(refused)
                    # As with scripts, audit counts declare the admitted program's
                    # upper bound; result inputs/reports retain actual dispatch counts.
                    count = args.get("max_steps", 8)
                    audit = {"action": "run", "script_sha256": digest, "statements": count, "inputs": count}
                    audit_id = self.approvals.begin_autonomous(audit,
                        {"session_id": self._autonomy_session_id, "record_type": "action", **audit})
                else:
                    proposal_client = _ProposalClient(self.client, self.clock)
                pilot = Autopilot(self.client if full else proposal_client, self.jev,
                                  self.jev_thresholds, clock=self.clock)
                data = pilot.run(args["goal"], plan, max_steps=args.get("max_steps", 8),
                                 profile=profile, cancelled=interrupted, admit=admit,
                                 mode="execute" if full else "propose")
                if audit_id is not None:
                    data["audit_id"] = audit_id
                    outcome = ("delivery_unconfirmed" if data["reason"] == "input_not_confirmed" else
                               "input_acknowledged" if data["inputs"] else "aborted_before_dispatch")
                    self.approvals.finish_autonomous(audit_id, outcome,
                        status=data["state"] if data["state"] in ("done", "failed", "cancelled") else "failed")
                    audit_finished = True
            except Exception as exc:
                code = str(exc) if isinstance(exc, SafetyError) and str(exc) in (
                    "audit_begin_failed", "audit_finalize_failed") else "autopilot_failed"
                if audit_id is not None and not audit_finished and code != "audit_finalize_failed":
                    outcome = ("delivery_unconfirmed" if data and data.get("reason") == "input_not_confirmed" else
                               "input_acknowledged" if data and data.get("inputs") else "aborted_before_dispatch")
                    try:
                        self.approvals.finish_autonomous(audit_id, outcome, status="failed")
                    except SafetyError:
                        code = "audit_finalize_failed"
                data = dict(data or self._run_refused(code), ok=False, code=code, reason=code,
                            state="failed", blockers=[{"code": code}])
                if audit_id is not None:
                    data["audit_id"] = audit_id
            if full:
                if event_failed and {"code": "audit_finalize_failed"} not in data.get("blockers", []):
                    data.setdefault("blockers", []).append({"code": "audit_finalize_failed"})
                return self._complete_autonomy_result(data)
            if "proposal" not in data:
                return self._result(data)
            if interrupted():
                return self._result(self._run_refused("cancelled"))
            try:
                act = self._register_jev_proposal(data["proposal"], proposal_client, generation, busy_held=True)
                response = self._act(act)
                public = self._local.structured
                if "approval" in public:
                    approval_id = public["approval"]["approval_id"]
                    with self._marks_lock:
                        for key, (_, _, at) in list(self._jev_proposals.items()):
                            if self.clock() >= at + 30:
                                del self._jev_proposals[key]
                        self._jev_proposals[approval_id] = (digest, act, proposal_client.captured_at)
                        while len(self._jev_proposals) > 32:
                            del self._jev_proposals[next(iter(self._jev_proposals))]
                    public.update(code="approval_required", reason="approval_required", act=act,
                        state="handed_back", steps=[], observation=data["observation"],
                        application_success="unverified", replay_permitted=False, needs_model=True)
                    return self._result(public)
                return response
            except Exception:
                return self._result(self._run_refused("proposal_invalidated"))
        finally:
            with self._marks_lock:
                self._input_busy = False

    def _register_jev_proposal(self, proposal, adapter, generation, *, busy_held=False):
        from .perception import Mark, PerceptionResult
        shot = adapter.shot
        marks = ()
        act = {"action": {"CLICK": "click", "TYPE": "type_text", "KEY": "key"}[proposal["operation"]],
               "observation_id": shot.observation_id}
        if proposal["operation"] == "CLICK":
            x, y = proposal["point"]
            point = (max(0, min(shot.image_w - 1, round(x * shot.image_w - .5))),
                     max(0, min(shot.image_h - 1, round(y * shot.image_h - .5))))
            marks = (Mark(1, "Jev proposed target", kind="visual_point", point=point,
                          model="jev", model_family="jev", endpoint="operator-configured"),)
            act["mark_id"] = 1
        elif proposal["operation"] == "TYPE":
            act["text"] = proposal["text"]
        else:
            act["keys"] = proposal["combo"]
        perception = PerceptionResult(shot.data, shot.observation_id, shot.control_epoch,
            shot.source_generation, shot.image_w, shot.image_h, shot.screen_w, shot.screen_h,
            shot.roi, marks, "jev", hashlib.sha256(shot.data).hexdigest(), source_metadata_present=True)
        with self._marks_lock:
            if generation != self._generation or (not busy_held and self._input_busy) or self.cancelled.is_set():
                raise ToolError("control changed during perception")
            if self.clock() >= adapter.captured_at + 30:
                raise ToolError("observation expired during perception")
            self._sync_loop_context(shot=shot)
            self._marked[shot.observation_id] = (shot, perception, adapter.captured_at, [],
                                               adapter.options, _frame_fingerprint(shot))
        return act

    @staticmethod
    def _run_refused(code, *, line=0, statements=0, inputs=0):
        return {"ok": False, "state": "refused", "statements": statements, "executed": 0,
                "inputs": inputs, "reports": 0, "transport": None, "elapsed_ms": 0,
                "reads": {}, "checkpoints": [], "timings": {}, "replay_permitted": False,
                "application_success": "unverified", "failed_line": line, "code": code,
                "needs_model": True, "screen_text": [], "blockers": [{"code": code}]}

    def _run_program(self, args):
        from . import script as S
        from .engine import input_count
        full = self._autonomy[0] == "full"
        if full and "approval_id" in args:
            raise ToolError("approval_id is not accepted in full autonomy mode")
        params = args.get("params", {})
        if any(not S.IDENTIFIER.fullmatch(name) for name in params):
            raise ToolError("invalid workflow parameter name")
        save_description = args.get("save_description", "User saved workflow").strip()
        if "save_description" in args:
            if "save_as" not in args:
                raise ToolError("save_description requires save_as")
            if not save_description or not args["save_description"].isprintable():
                raise ToolError("save_description must be a printable line")
        if "save_as" in args:
            if not S.valid_workflow_name(args["save_as"]) or not S.valid_workflow_name("user." + args["save_as"]):
                raise ToolError("invalid save_as name")
            if self.engine.library.save_dir is None:
                return self._result(self._run_refused("save_disabled"))
        with self._marks_lock:
            if self._input_busy:
                raise ToolError("input is executing; inspect its result before running")
            generation = self._generation
        if self.cancelled.is_set():
            return self._result(self._run_refused("cancelled"))
        try:
            save_os = args.get("workflow_os", self.engine.target_os)
            raw_script, program = self.engine.library.prepare(
                script=args.get("script"), workflow=args.get("workflow"), params=params)
            if "save_as" in args and "workflow" in args:
                save_os = self.engine.library.describe(args["workflow"])["os"]
            S.prevalidate(program, layout=self.engine.layout, target_os=self.engine.target_os,
                          raw_points=self.engine.raw_points, profile_lock=self.engine.profile_lock,
                          vision_available=self.engine.vision is not None)
            if "save_as" in args and save_os != self.engine.target_os:
                raise S.ScriptError("requirement_failed", 0)
            profile = args.get("profile", self.engine.default_profile)
            if self.engine.profile_lock and profile != self.engine.default_profile:
                raise S.ScriptError("profile_locked", 0)
            digest = S.sha256(program)
            needed = input_count(program)
        except S.ScriptError as exc:
            return self._result(self._run_refused(exc.code, line=exc.line))
        stop, event_failed = self._check_autonomy_limits() if full else (None, False)
        if stop:
            refused = self._run_refused(stop, statements=len(program.statements))
            if event_failed:
                refused["blockers"].append({"code": "audit_finalize_failed"})
            return self._result(refused)
        if full and self._autonomy[2] is not None:
            remaining = self._autonomy[2] - self._autonomy_actions_admitted
            if needed > remaining:
                code = "autonomy_budget_insufficient" if remaining > 0 else "autonomy_budget_exhausted"
                data = self._run_refused(code, statements=len(program.statements))
                data.update(inputs_needed=needed, inputs_remaining=max(0, remaining))
                return self._result(data)
        # Proposals bind the local epoch without a frame/status request. execute()
        # rechecks current device state and the exact epoch before any HID input.
        state = self.client.local_state().get("agent", {})
        if state.get("paused") or state.get("killed") or not state.get("control_epoch"):
            return self._result(self._run_refused("paused", statements=len(program.statements)))
        command = {"action": "run", "script_sha256": digest, "script": S.canonical(program),
                   "profile": profile, "control_epoch": state["control_epoch"], "inputs": needed}
        if args.get("image"):
            command["result_image"] = True
        save = None
        if "save_as" in args:
            save = {"name": args["save_as"], "description": save_description,
                    "params": tuple(sorted(params)), "target_os": save_os}
            command["save"] = {**save,
                               "source_sha256": hashlib.sha256(raw_script.encode("utf-8")).hexdigest()}
        def interrupted():
            state = self.client.local_state().get("agent", {})
            return (self._interrupted(generation) or state.get("control_epoch") != command["control_epoch"]
                    or state.get("paused") or state.get("killed"))
        if not full and "approval_id" not in args:
            approval = self.approvals.request(command, ["operator_confirmation_required"])
            if interrupted():
                self.approvals.reject(approval["approval_id"])
                return self._result(self._run_refused("cancelled"))
            data = self._run_refused("approval_required", statements=len(program.statements))
            data["approval"] = approval
            return self._result(data)
        with self._marks_lock:
            if generation != self._generation or self._input_busy or self.cancelled.is_set():
                raise ToolError("control changed or input is busy")
            self._input_busy = True
            self._generation += 1
            generation = self._generation
            self._marked.clear()
            self._jev_proposals.clear()
            self._reset_loop_tracking()
        audit_id = None
        data = None
        audit_finished = False
        admit_event_failed = False
        result_frame = None
        try:
            if full:
                audit = {"action": "run", "script_sha256": digest,
                         "statements": len(program.statements), "inputs": needed}
                audit_id = self.approvals.begin_autonomous(audit,
                    {"session_id": self._autonomy_session_id, "record_type": "action", **audit})
            else:
                self.approvals.consume(args["approval_id"], command)
            if interrupted():
                data = self._run_refused("cancelled")
            else:
                def admit(count):
                    nonlocal admit_event_failed
                    code, failed = self._check_autonomy_limits() if full else (None, False)
                    if failed:
                        admit_event_failed = True
                    if code:
                        return code
                    with self._marks_lock:
                        if generation != self._generation or self.cancelled.is_set():
                            return "cancelled"
                        if full:
                            limit = self._autonomy[2]
                            if limit is not None and count > limit - self._autonomy_actions_admitted:
                                return ("autonomy_budget_insufficient" if limit > self._autonomy_actions_admitted
                                        else "autonomy_budget_exhausted")
                            self._autonomy_actions_admitted += count
                            if count and self._autonomy_first_admitted_at is None:
                                self._autonomy_first_admitted_at = self.clock()
                    return None
                self.engine.clock = self.clock
                data = self.engine.run(program, profile=profile,
                    cancelled=interrupted, on_admit=admit, result_image=args.get("image", False))
                if args.get("image"):
                    result_frame = self.engine.last_frame
            if audit_id is not None:
                data["audit_id"] = audit_id
                outcome = ("delivery_unconfirmed" if data.get("code") == "input_not_confirmed" else
                           "aborted_before_dispatch" if not data["reports"] and not data["inputs"] else
                           "input_acknowledged")
                self.approvals.finish_autonomous(audit_id, outcome,
                    status=data["state"] if data["state"] in ("done", "failed", "cancelled") else "failed")
                audit_finished = True
            if data["ok"] and save is not None:
                if any(not checkpoint["passed"] for checkpoint in data["checkpoints"]):
                    raise S.ScriptError("workflow_checkpoint_failed", 0)
                try:
                    saved = self.engine.library.save_as(script=raw_script, successful=True,
                        effect_verified=data.get("application_success") == "effect_observed", **save)
                    data["saved_workflow"] = saved
                except S.ScriptError:
                    raise
                except Exception:
                    raise S.ScriptError("workflow_save_failed", 0) from None
            if args.get("summary") and data["ok"] and all(check["passed"] for check in data["checkpoints"]):
                data["checkpoints_passed"] = len(data.pop("checkpoints"))
                data.pop("timings", None)
                data.pop("text_fast_path", None)
            images = []
            if result_frame is not None:
                import io
                stream = io.BytesIO()
                data.setdefault("image_source", "last_diagnostic_capture")
                image = result_frame.image
                if image.width > 1280:
                    from PIL import Image
                    with image.resize((1280, max(1, round(image.height * 1280 / image.width))),
                                      Image.Resampling.LANCZOS) as scaled:
                        scaled.save(stream, "PNG")
                else:
                    image.save(stream, "PNG")
                images.append({"type": "image", "mimeType": "image/png",
                               "data": base64.b64encode(stream.getvalue()).decode("ascii")})
            if admit_event_failed and {"code": "audit_finalize_failed"} not in data.get("blockers", []):
                data.setdefault("blockers", []).append({"code": "audit_finalize_failed"})
            return self._complete_autonomy_result(data, images) if full else self._result(data, images)
        except (SafetyError, S.ScriptError) as exc:
            code = (exc.code if isinstance(exc, S.ScriptError) else
                    str(exc) if str(exc) in ("audit_begin_failed", "audit_finalize_failed") else
                    "audit_begin_failed" if full and audit_id is None else "approval_refused")
            if data is None:
                data = self._run_refused(code, statements=len(program.statements))
            else:
                data = dict(data, ok=False, state="failed", code=code, needs_model=True,
                            failed_line=getattr(exc, "line", 0), blockers=[{"code": code}])
            if audit_id is not None:
                data["audit_id"] = audit_id
                if not audit_finished and code != "audit_finalize_failed":
                    try:
                        self.approvals.finish_autonomous(audit_id, "aborted_before_dispatch", status="failed")
                    except SafetyError:
                        pass
            return self._complete_autonomy_result(data) if full else self._result(data)
        finally:
            with self._marks_lock:
                self._input_busy = False

    def _prepare(self, args, shot, perception):
        action = args["action"]
        fields = {"click": {"mark_id", "button"}, "double_click": {"mark_id", "button"},
                  "move": {"mark_id"}, "drag": {"mark_id", "to_mark_id", "button"},
                  "scroll": {"mark_id", "direction", "amount"},
                  "type_text": {"text", "layout"}, "key": {"keys"}}[action]
        if set(args) - fields - {"action", "observation_id", "approval_id", "post_ocr"}:
            raise ToolError("argument is not applicable to this action")
        command = {key: value for key, value in args.items() if key != "approval_id"}
        points = {}
        target_review = {}
        for field in ("mark_id", "to_mark_id"):
            if field in fields and (field in args or action != "scroll"):
                mark = next((mark for mark in perception.marks if mark.id == args.get(field)), None)
                if mark is None:
                    raise ToolError("select a mark_id from this exact observation")
                if mark.kind == "visual_point":
                    points[field] = shot.to_norm(*mark.point)
                    target_review[field] = mark.metadata()
                else:
                    x0, y0, x1, y1 = mark.bbox
                    points[field] = shot.to_norm((x0 + x1) / 2 - .5, (y0 + y1) / 2 - .5)
                    target_review[field] = mark.metadata()
        if action == "type_text" and not args.get("text"):
            raise ToolError("type_text requires text")
        if action == "key" and not args.get("keys"):
            raise ToolError("key requires keys")
        command.update(control_epoch=shot.control_epoch, source_sha256=perception.source_sha256,
                       resolved_points={key: list(value) for key, value in points.items()})
        command["target_review"] = target_review
        command["review_frame"] = {
            "mime": shot.mime, "image_size": [shot.image_w, shot.image_h],
            "screen_size": [shot.screen_w, shot.screen_h], "roi": list(shot.roi)}
        return command, points

    def _typing_review(self, args, command, template, status):
        if args.get("approval_id"):
            review = self.approvals.inspect(args["approval_id"])
            approved = review["action"]
            if not isinstance(approved, dict):
                messages = {"consumed": "approval already consumed; inspect action outcome before proceeding",
                            "expired": "approval expired; observe and request again"}
                raise SafetyError(messages.get(review["status"], "action not approved by the operator"))
            refs = approved.get("typing_secret_refs")
            reference_versions(template, refs)
            layout = approved.get("typing_secret_layout")
        else:
            typing = status.get("typing")
            layout = args.get("layout") or (typing.get("default_layout") if isinstance(typing, dict) else None)
            if layout not in ("us", "fr"):
                raise SecretError("typing_secret_layout_unsupported")
            refs = bind_references(template, self.secret_resolver)
        if layout not in ("us", "fr"):
            raise SecretError("typing_secret_layout_unsupported")
        command.update(typing_secret_refs=refs, typing_secret_layout=layout)

    def _resolve_typing_text(self, template, command, status):
        failure = None
        try:
            text = resolve_template(template, command["typing_secret_refs"], self.secret_resolver)
            return validate_expanded_text(text, command["typing_secret_layout"], status)
        except SecretError as exc:
            failure = exc.code
        except Exception:
            pass
        raise SecretError(failure)

    def _act(self, args):
        try:
            return self._act_checked(args)
        except (ToolError, SafetyError, SecretError) as exc:
            if (args.get("action") != "type_text" or not isinstance(args.get("text"), str)
                    or "{{secret:" not in args["text"]):
                raise
            # Early approval/state checks run before the dispatch exception boundary.
            outcome = public_action_error(exc)
            data = {"ok": False, "action": outcome, "observation": None,
                "replay_permitted": False, "application_success": "unverified",
                "blockers": [{"code": outcome["code"]}]}
            if self._autonomy[0] == "full":
                with self._marks_lock:
                    entry = self._marked.get(args.get("observation_id"))
                    data["risk_flags"] = list(entry[3]) if entry else []
            return self._result(data)

    def _autonomous_audit_fields(self, command, risks, secret_typing):
        targets = []
        for field in ("mark_id", "to_mark_id"):
            if field not in command["resolved_points"]:
                continue
            review = command["target_review"][field]
            target = {"role": ("start" if field == "mark_id" else "end") if command["action"] == "drag" else "target",
                      "kind": review["kind"], "point": command["resolved_points"][field]}
            if review["kind"] == "visual_point":
                target["labels"] = ["interactivity unknown", "content untrusted", "model guess"]
            targets.append(target)
        return {"session_id": self._autonomy_session_id, "record_type": "action", "action": command["action"],
                "targets": targets or None, "risk_flags": list(risks),
                "warning_codes": ["secret_may_appear_in_observation"] if secret_typing else []}

    def _act_checked(self, args):
        full = self._autonomy[0] == "full"
        if full and "approval_id" in args:
            raise ToolError("approval_id is not accepted in full autonomy mode")
        if self.cancelled.is_set():
            raise ToolError("session cancelled; restart before acting")
        with self._marks_lock:
            refusal_entry = self._marked.get(args["observation_id"]) if full else None
        stop_code, event_failed = self._check_autonomy_limits() if full else (None, False)
        if stop_code:
            return self._autonomy_refusal(args, refusal_entry[3] if refusal_entry else [], code=stop_code, event_failed=event_failed)
        with self._marks_lock:
            if (full or args.get("approval_id")) and self._input_busy:
                raise ToolError("control changed or input is busy; observe again")
            entry = self._marked.get(args["observation_id"])
            generation = self._generation
        if entry is None or self.clock() >= entry[2] + OBSERVATION_LIFETIME_S:
            with self._marks_lock:
                self._marked.pop(args["observation_id"], None)
            raise ToolError("unknown or expired observation; observe again" if full else
                            "unknown or expired observation; observe again and request fresh approval")
        shot, perception, captured_at, risks, options, before = entry
        def check_lifetime():
            if self.clock() >= captured_at + OBSERVATION_LIFETIME_S:
                raise ToolError("observation expired; observe again" if full else
                                "observation expired; observe again and request fresh approval")
        if not shot.source_generation:
            raise ToolError("source generation is unknown; cannot bind input to the capture source")
        command, points = self._prepare(args, shot, perception)
        template = parse_template(args["text"], self.typing_secret_names) if args["action"] == "type_text" else None
        secret_typing = template is not None and bool(template.names)
        status = self.client.status()
        state = status.get("agent", {})
        with self._marks_lock:
            if generation == self._generation:
                self._sync_loop_context(state=state)
        if state.get("control_epoch") != shot.control_epoch or state.get("paused") or state.get("killed"):
            self._invalidate()
            raise ToolError("control changed or stopped; follow operator instructions and observe again")
        if secret_typing:
            self._typing_review(args, command, template, status)
            stop_code, event_failed = self._check_autonomy_limits() if full else (None, False)
            if stop_code:
                return self._autonomy_refusal(args, risks, code=stop_code, event_failed=event_failed)
            check_lifetime()
            if self._interrupted(generation):
                raise ToolError("control changed during secret review; observe again")
        loop_key = _semantic_action_key(args, points, perception)
        if secret_typing:
            loop_key += (tuple((ref["name"], ref["last_written"]) for ref in command["typing_secret_refs"]),
                         command["typing_secret_layout"])
        if not full and not args.get("approval_id"):
            check_lifetime()
            reasons = ["operator_confirmation_required"] + risks
            if secret_typing:
                reasons.append("secret_may_appear_in_observation")
            with self._marks_lock:
                if self._loop_repeat_count(loop_key, self.clock()) >= LOOP_REPEAT_THRESHOLD:
                    reasons.append("repeated_no_progress")
            approval = self.approvals.request(command, reasons, review_image=shot.data)
            if self._interrupted(generation) or self.clock() >= captured_at + OBSERVATION_LIFETIME_S:
                self.approvals.reject(approval["approval_id"])
                check_lifetime()
                raise ToolError("control changed during approval; observe again")
            return self._result({"ok": False, "approval": approval,
                                 "blockers": [{"code": "approval_required"}]})
        stop_code, event_failed = self._check_autonomy_limits() if full else (None, False)
        if stop_code:
            return self._autonomy_refusal(args, risks, code=stop_code, event_failed=event_failed)
        with self._marks_lock:
            if full and self._autonomy_stop_reason is not None:
                code = "autonomy_budget_exhausted" if self._autonomy_budget_reason else "autonomy_stop_latched"
                return self._autonomy_refusal(args, risks, code=code)
            count_exhausted = (full and self._autonomy_budget_reason is None and self._autonomy[2] is not None
                               and self._autonomy_actions_admitted >= self._autonomy[2])
            if not count_exhausted:
                if generation != self._generation or self._input_busy or self.cancelled.is_set():
                    raise ToolError("control changed or input is busy; observe again")
                self._input_busy = True
                loop_revision = self._loop_revision
                loop_context = self._loop_context
        if count_exhausted:
            event_failed = self._latch_autonomy_pause("max_actions")
            return self._autonomy_refusal(args, risks, code="autonomy_budget_exhausted", event_failed=event_failed)
        dispatched = False
        context = {}
        audit_id = None
        try:
            # DB waits must never hold the lock needed by priority stop controls.
            if full:
                audit_id = self.approvals.begin_autonomous(command, self._autonomous_audit_fields(command, risks, secret_typing))
                with self._marks_lock:
                    self._autonomy_actions_admitted += 1
                    if self._autonomy_first_admitted_at is None:
                        self._autonomy_first_admitted_at = self.clock()
                    interrupted_during_db = generation != self._generation or self.cancelled.is_set()
                    if not interrupted_during_db:
                        self._generation += 1
                        generation = self._generation
                        self._marked.clear()
                        self._jev_proposals.clear()
            else:
                self.approvals.consume(args["approval_id"], command)
                with self._marks_lock:
                    interrupted_during_db = generation != self._generation or self.cancelled.is_set()
                    if not interrupted_during_db:
                        self._generation += 1
                        generation = self._generation
                        self._marked.clear()
                        self._jev_proposals.clear()
            stop_code, event_failed = self._check_autonomy_limits() if full else (None, False)
            if stop_code:
                return self._autonomy_refusal(args, risks, audit_id, code=stop_code, event_failed=event_failed)
            check_lifetime()
            if interrupted_during_db:
                raise ToolError("control changed before input; observe again" if full else "control changed before input; approval consumed")
            with self._marks_lock:
                if generation != self._generation or self.cancelled.is_set():
                    raise ToolError("control changed before input; observe again" if full else "control changed before input; approval consumed")
            # Human review may outlast the device source-age limit. Revalidate the
            # exact source bytes/geometry on a fresh observation before dispatch.
            with self._timed_stage("validation_capture_ms"):
                fresh = capture_observation(self.client, options, shot, self.cancelled)
            stop_code, event_failed = self._check_autonomy_limits() if full else (None, False)
            if stop_code:
                return self._autonomy_refusal(args, risks, audit_id, code=stop_code, event_failed=event_failed)
            check_lifetime()
            with self._marks_lock:
                if generation == self._generation and loop_revision == self._loop_revision:
                    self._sync_loop_context(shot=fresh)
                    loop_context, loop_revision = self._loop_context, self._loop_revision
            if (hashlib.sha256(fresh.data).hexdigest() != perception.source_sha256
                    or fresh.roi != shot.roi
                    or (fresh.image_w, fresh.image_h) != (shot.image_w, shot.image_h)):
                raise ToolError("screen changed since observation; observe again" if full else "screen changed since approval; observe and request a new approval")
            # Exact source-byte/geometry equality above binds the cached fingerprint.
            # Do not decode/hash pixels between revalidation and dispatch.
            with self._marks_lock:
                if generation != self._generation:
                    raise ToolError("control changed during revalidation; observe again" if full else "control changed during revalidation; approval consumed")
            context = {"control_epoch": fresh.control_epoch, "observation_id": fresh.observation_id,
                       "request_id": uuid.uuid4().hex}
            if self.cancelled.is_set():
                raise ToolError("session cancelled before input; observe again" if full else "session cancelled before input; approval consumed")
            check_lifetime()
            action = args["action"]
            button = args.get("button", "left")
            typing_text = None
            if secret_typing:
                typing_text = self._resolve_typing_text(template, command, status)
                stop_code, event_failed = self._check_autonomy_limits() if full else (None, False)
                if stop_code:
                    return self._autonomy_refusal(args, risks, audit_id, code=stop_code, event_failed=event_failed)
                check_lifetime()
                if self._interrupted(generation):
                    raise ToolError("control changed during secret resolution; observe again" if full else "control changed during secret resolution; approval consumed")
            stop_code, event_failed = self._check_autonomy_limits() if full else (None, False)
            if stop_code:
                return self._autonomy_refusal(args, risks, audit_id, code=stop_code, event_failed=event_failed)
            self._record_timing("validation_ms", getattr(self._local, "timing_started", None))
            dispatched = True
            with self._timed_stage("input_ms"):
                if action in ("click", "double_click"):
                    result = getattr(self.client, action)(*points["mark_id"], button=button, space="norm", **context)
                elif action == "move":
                    result = self.client.move(*points["mark_id"], space="norm", **context)
                elif action == "drag":
                    result = self.client.drag(*points["mark_id"], *points["to_mark_id"], button=button, space="norm", **context)
                elif action == "scroll":
                    x, y = points.get("mark_id", (None, None))
                    result = self.client.scroll(args.get("direction", "down"), args.get("amount", 3), x=x, y=y, space="norm", **context)
                elif action == "type_text":
                    result = self.client.type_text(typing_text if secret_typing else args["text"],
                        layout=command["typing_secret_layout"] if secret_typing else args.get("layout"), **context)
                    typing_text = None
                else:
                    result = self.client.key(args["keys"], **context)
            if secret_typing or full:
                result = public_action_result(result, request_id=context["request_id"])
            confirmed = (result.get("ok") is True and result.get("status") == "done"
                         and result.get("outcome_known") is not False and result.get("input_acknowledged") is not False)
            confirmed_at = self.clock() if confirmed else None
            data = {"ok": confirmed, "action": result, "observation": None,
                    "application_success": "unverified", "replay_permitted": False,
                    "approval_observation_id": shot.observation_id,
                    "execution_observation_id": fresh.observation_id}
            if full:
                data.update(risk_flags=list(risks), audit_id=audit_id, stop_reason=self._autonomy_stop_reason)
            images = []
            if confirmed:
                after = None
                try:
                    with self._timed_stage("post_observation_ms"):
                        observation, images, after_frame = self._capture(
                            dict(options, ocr=args.get("post_ocr", perception.detector != "none")), fresh)
                    after = after_frame[0]
                    data["observation"] = observation
                except Exception as exc:
                    data["observation_error"] = (observation_error(RuntimeError()) if secret_typing or full else observation_error(exc))
                with self._marks_lock:
                    warning = self._record_loop_entry(loop_key, before, after, confirmed_at,
                        generation, loop_revision, loop_context)
                    if warning:
                        data["loop_warning"] = warning
            else:
                with self._marks_lock:
                    self._break_loop_run()
                data["blockers"] = [{"code": "input_not_confirmed", "recovery": "Inspect request/ticket status; never replay."}]
            response = self._result(data, images)
            if "loop_warning" in data:
                with self._marks_lock:
                    if (generation != self._generation or loop_revision != self._loop_revision
                            or loop_context != self._loop_context or self.cancelled.is_set()):
                        del data["loop_warning"]
                if "loop_warning" not in data:
                    response = self._result(data, images)
            if full:
                public = result
                warning_codes = (["secret_may_appear_in_observation"] if secret_typing else [])
                if "loop_warning" in data:
                    warning_codes.append("no_progress_repeat")
                try:
                    self.approvals.finish_autonomous(audit_id,
                        "input_acknowledged" if confirmed else "delivery_unconfirmed",
                        request_id=public.get("request_id"), ticket=public.get("ticket"), status=public["status"],
                        post_observation_id=data["observation"]["observation_id"] if data["observation"] else None,
                        warning_codes=warning_codes)
                except SafetyError:
                    if data["observation"] is not None:
                        with self._marks_lock:
                            self._marked.pop(data["observation"]["observation_id"], None)
                    return self._complete_autonomy_result({"ok": False, "action": data["action"], "observation": None,
                        "risk_flags": list(risks), "audit_id": audit_id, "stop_reason": self._autonomy_stop_reason,
                        "replay_permitted": False, "application_success": "unverified",
                        "blockers": [{"code": "audit_finalize_failed"}]}, loop_stop="loop_warning" in data)
                return self._complete_autonomy_result(data, images, loop_stop="loop_warning" in data)
            return response
        except Exception as exc:
            if getattr(exc, "code", None) in ("stale_control", "stale_observation", "cancelled"):
                with self._marks_lock:
                    self._reset_loop_tracking()
            elif dispatched:
                with self._marks_lock:
                    self._break_loop_run()
            if full:
                outcome = public_action_error(exc, request_id=context.get("request_id"), dispatched=dispatched)
                code = (str(exc) if isinstance(exc, SafetyError) and str(exc) in
                        ("audit_begin_failed", "audit_finalize_failed") else outcome["code"])
                if audit_id is not None:
                    try:
                        self.approvals.finish_autonomous(audit_id,
                            "delivery_unconfirmed" if dispatched else "aborted_before_dispatch",
                            request_id=outcome.get("request_id"), ticket=outcome.get("ticket"), status=outcome["status"])
                    except SafetyError:
                        code = "audit_finalize_failed"
                return self._complete_autonomy_result({"ok": False, "action": outcome, "observation": None,
                    "risk_flags": list(risks), "audit_id": audit_id, "stop_reason": self._autonomy_stop_reason,
                    "replay_permitted": False, "application_success": "unverified", "blockers": [{"code": code}]})
            if secret_typing:
                outcome = public_action_error(exc, request_id=context.get("request_id"), dispatched=dispatched)
                return self._result({"ok": False, "action": outcome, "observation": None,
                    "replay_permitted": False, "application_success": "unverified",
                    "blockers": [{"code": outcome["code"]}]})
            raise
        finally:
            typing_text = None
            with self._marks_lock:
                self._input_busy = False

    def _inspect(self, args):
        if "ticket" in args and "request_id" in args:
            raise ToolError("provide either ticket or request_id")
        if "ticket" in args or "request_id" in args:
            try:
                result = (self.client.ticket(args["ticket"]) if "ticket" in args
                          else self.client.request_status(args["request_id"]))
                result = public_action_result(result, **args)
            except Exception as exc:
                raw = exc.body if isinstance(exc, LocalKVMError) else {}
                result = public_action_result(raw, **args)
                status = raw.get("status")
                result.update(ok=False, code="lookup_failed", error="Status lookup failed; never replay input.",
                    status=status if isinstance(status, str) and status in ("not_found", "unknown") else "unknown",
                    outcome_known=False, input_acknowledged=False)
            return self._result(result)
        with self._marks_lock:
            revision = self._loop_revision
        status = self.client.status()
        with self._marks_lock:
            if revision == self._loop_revision:
                self._sync_loop_context(state=status.get("agent", {}))
        status = dict(status, autonomy=self._autonomy_metadata(service=True),
                      jev={**(self.jev.status() if self.jev is not None else {}), "enabled": self.jev is not None})
        return self._result(status)

    def _control(self, args):
        command = args["command"]
        if command == "resume":
            with self._marks_lock:
                if self.cancelled.is_set():
                    raise ToolError("cancelled sessions must restart")
                if self._input_busy:
                    raise ToolError("input is executing; inspect its result before resuming")
                self._input_busy = True
                self._generation += 1
                generation = self._generation
                self._marked.clear()
                self._jev_proposals.clear()
                self._reset_loop_tracking()
            try:
                result = self.client.resume()
                state = result.get("agent", {})
                cleared = False
                with self._marks_lock:
                    if (self._autonomy[0] == "full" and self._autonomy_loop_latched
                            and generation == self._generation and not self.cancelled.is_set()
                            and result.get("ok") is not False and not state.get("paused") and not state.get("killed")):
                        self._autonomy_loop_latched = False
                        self._autonomy_stop_reason = self._autonomy_budget_reason
                        cleared = True
                if cleared:
                    try:
                        self.approvals.record_autonomy_event(session_id=self._autonomy_session_id,
                            event="latch_cleared", reason="no_progress_repeat")
                    except Exception:
                        with self._marks_lock:
                            self._autonomy_loop_latched = True
                            self._autonomy_stop_reason = self._autonomy_budget_reason or "no_progress_repeat"
                        return self._result(dict(result, ok=False, observe_again=True,
                            blockers=[{"code": "audit_finalize_failed"}]))
                return self._result(dict(result, observe_again=True))
            finally:
                with self._marks_lock:
                    self._input_busy = False
        self._invalidate()
        if command == "cancel":
            result = self.cancel()
        elif command == "pause":
            result = self.client.pause(reason="MCP operator pause")
        else:
            result = self.client.release()
        return self._result(dict(result, observe_again=True))

    def cancel(self):
        self._invalidate()
        return super().cancel()

    def _retrieve(self, args):
        values = dict(args)
        if ("query" in values) == ("claims" in values):
            raise ToolError("provide query OR claims")
        if "query" in values:
            if set(values) - {"query", "backend", "limit", "max_chars"}:
                raise ToolError("claim navigation arguments require claims")
            if values.get("backend") == "memory":
                if not values["query"].strip():
                    raise ToolError("memory query must be nonempty")
                del values["backend"]
                result = recall(retrieval=self.retrieval, **values,
                                library=self.engine.library if self.engine else None,
                                target_os=self.engine.target_os if self.engine else "unknown")
            else:
                result = self.retrieval.search(**values)
        else:
            if values.get("backend") == "memory":
                raise ToolError("memory requires a query")
            if "limit" in values:
                raise ToolError("limit applies to query search only")
            result = self.retrieval.navigate(**values)
        return self._result(result)
