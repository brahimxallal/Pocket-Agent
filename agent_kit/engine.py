"""Synchronous, checkpointed script execution. Screen text is never authority."""
import hashlib
import math
import time
import uuid

from . import script as S
from . import vision as V
from .jev_types import JevError, Thresholds, box, choice, noul
from .textreader import find_text
from .kvm_client import LocalKVMError

INPUT_TYPES = (S.Key, S.Hold, S.Release, S.Type, S.Pointer, S.Scroll)


def input_count(program):
    return sum(isinstance(statement, INPUT_TYPES) for statement in program.statements)


def _receipts_by_input(program):
    """Bind each receipt to a physical statement in expanded execution order."""
    checks = {}
    last_input = None
    for index, statement in enumerate(program.statements):
        if isinstance(statement, INPUT_TYPES):
            last_input = index
        elif isinstance(statement, S.Expect) and statement.condition.kind == "receipt":
            if last_input is None:
                raise S.ScriptError("receipt_without_input", statement.line)
            checks.setdefault(last_input, []).append(statement.condition)
    return checks


def pixel_region(region, width, height):
    if region is None:
        return None
    named = {"top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5),
             "left": (0, 0, .5, 1), "right": (.5, 0, .5, 1),
             "center": (.25, .25, .5, .5), "topleft": (0, 0, .5, .5),
             "topright": (.5, 0, .5, .5), "bottomleft": (0, .5, .5, .5),
             "bottomright": (.5, .5, .5, .5)}
    x, y, w, h = named[region] if isinstance(region, str) else region
    x0, y0 = math.floor(x * width), math.floor(y * height)
    x1, y1 = min(width, math.ceil((x + w) * width)), min(height, math.ceil((y + h) * height))
    return x0, y0, x1 - x0, y1 - y0


def _pattern(patterns):
    # find_text understands escaping: AST literals must not become alternatives again.
    return "|".join(p.replace("\\", "\\\\").replace("|", "\\|") for p in patterns)


def _fingerprint(frame, region=None):
    if region is not None:
        x, y, w, h = pixel_region(region, frame.width, frame.height)
        with frame.image.crop((x, y, x + w, y + h)) as crop:
            return hashlib.sha256(crop.tobytes()).digest()
    return (frame.control_epoch, frame.source_generation, frame.width, frame.height,
            frame.crc if frame.crc is not None else hashlib.sha256(frame.image.tobytes()).hexdigest())


class Engine:
    def __init__(self, client, reader, library, *, default_profile, target_os, layout,
                 raw_points, profile_lock, clock=time.monotonic, vision=None, thresholds=None):
        self.client, self.reader, self.library = client, reader, library
        self.default_profile, self.target_os, self.layout = default_profile, target_os, layout
        self.raw_points, self.profile_lock, self.clock = raw_points, profile_lock, clock
        self.vision = vision
        self.thresholds = thresholds if thresholds is not None else Thresholds()
        self.last_frame = None

    def run(self, program, *, profile=None, cancelled, on_admit=None, on_read=None, result_image=False):
        started = self.clock()
        result = {"ok": False, "state": "refused", "statements": len(program.statements),
                  "executed": 0, "inputs": 0, "reports": 0, "transport": None,
                  "elapsed_ms": 0, "reads": {}, "checkpoints": [], "timings": {},
                  "replay_permitted": False, "application_success": "unverified",
                  "text_fast_path": {"hits": 0, "fallbacks": 0}}
        compiler, pending, pending_statements = None, [], []
        current_line, current_region = 0, None
        detections, read_key, binding, baseline_frame = (), None, None, None
        self.last_frame = None
        uncertain, release_handled, dispatched_hold = False, False, False
        input_since_capture = False
        receipt_frame_id, receipt_boot = None, None
        effect_observed = False

        def guard():
            if cancelled():
                raise S.ScriptError("cancelled", current_line)

        def timed(name, function):
            at = self.clock()
            try:
                return function()
            finally:
                result["timings"][name] = result["timings"].get(name, 0) + (self.clock() - at) * 1000

        class GuardedVision:
            # Check cancellation between coarse/refinement requests as well as polls.
            def ask(_, *args, **kwargs):
                guard()
                try:
                    return timed("vision_ms", lambda: self.vision.ask(*args, **kwargs))
                finally:
                    guard()

        vision = GuardedVision()

        def capture(after_input=True, *, settled=False):
            nonlocal binding, input_since_capture
            guard()
            barrier = 0 if after_input else None
            if settled:
                meta = timed("metadata_ms", self.client.frame_meta)
                interval = meta.get("interval_ms", 300) if isinstance(meta, dict) else 300
                if type(interval) not in (int, float) or not math.isfinite(interval):
                    interval = 300
                barrier = max(100, min(600, math.ceil(interval)))
                guard()
            fresh = timed("capture_ms", lambda: self.client.frame(
                after_input=after_input, min_input_age_ms=barrier))
            guard()
            if fresh.control_epoch != epoch:
                raise S.ScriptError("stale_control", current_line)
            new_binding = (fresh.control_epoch, fresh.source_generation, fresh.width, fresh.height)
            if binding is not None and new_binding != binding:
                raise S.ScriptError("stale_observation", current_line)
            binding, self.last_frame = new_binding, fresh
            input_since_capture = False
            return fresh

        def read_roi(roi):
            nonlocal detections, read_key
            fresh = self.last_frame
            key = (_fingerprint(fresh), roi)
            if key != read_key:
                guard()
                detections = tuple(timed("read_ms", lambda: self.reader.read(
                    fresh.image, roi=roi, binding=binding)))
                read_key = key
                guard()
            return detections, roi

        def read(region):
            fresh = self.last_frame
            return read_roi(pixel_region(region, fresh.width, fresh.height))

        class GuardedReader:
            def read(_, image, *, roi=None):
                return read_roi(roi)[0]

        reader = GuardedReader()

        def text_fast_match(target):
            if target.nth is not None or len(target.patterns) != 1:
                return None
            fresh = self.last_frame
            region = pixel_region(target.region, fresh.width, fresh.height)
            pattern = target.patterns[0]
            try:
                answers = vision.ask(fresh.image, {
                    "present": noul(f'The text "{pattern}" is visible on the screen'),
                    "count": choice(f"How many separate places show the text {pattern}?", (
                        ("none", "No matching text is visible"),
                        ("several", "More than one place shows the text"),
                        ("one", "Exactly one place shows the text"))),
                    "where": box(f'the text "{pattern}"'),
                }, crop=region)
            except S.ScriptError:
                raise  # Script cancellation also inherits ValueError.
            except (JevError, ValueError):
                # Legal OCR patterns can exceed Jev question limits; cancellation
                # is a ScriptError and must still stop the run.
                return None
            count, coarse = answers.choices["count"], answers.boxes["where"]
            if (answers.nouls["present"] < self.thresholds.presence
                    or count.choice != "one" or count.probability < .5
                    or coarse.confidence < .3):
                return None
            roi = V.text_crop(fresh.image, coarse, region=region)
            if roi is None:
                return None
            lines, _ = read_roi(roi)
            match = find_text(lines, _pattern(target.patterns), region=roi, nth=1)
            # A crop cannot establish global match priority or nth reading order.
            if match is None or match.priority != "exact" or match.matches != 1:
                return None
            return match

        def flush():
            nonlocal uncertain, release_handled, dispatched_hold, input_since_capture, effect_observed
            if not pending:
                return
            guard()
            count = sum(isinstance(s, INPUT_TYPES) for s in pending_statements)
            if on_admit:
                code = on_admit(count)
                if code:
                    raise S.ScriptError(code, pending_statements[0].line if pending_statements else current_line)
            guard()
            uncertain = True
            release_handled = False
            try:
                outcome = timed("input_ms", lambda: self.client.execute(
                    tuple(pending), control_epoch=epoch, request_id=uuid.uuid4().hex,
                    final_keyboard=compiler.keyboard, final_buttons=compiler.buttons))
            except LocalKVMError as exc:
                if (getattr(exc, "ticket", None) is None
                        and getattr(exc, "code", None) not in ("timeout", "input_not_confirmed")):
                    uncertain = False
                raise
            except Exception:
                raise S.ScriptError("input_not_confirmed", pending_statements[0].line
                                    if pending_statements else current_line) from None
            result["inputs"] += count
            for field in ("request_id", "ticket"):
                if field in outcome:
                    result[field] = outcome[field]
            release_handled = outcome.get("release_requested", False)
            result["reports"] += outcome.get("reports_acknowledged", 0)
            result["transport"] = outcome.get("transport", result["transport"])
            if not (outcome.get("ok") is True and outcome.get("status") == "done"
                    and outcome.get("input_acknowledged") is not False
                    and outcome.get("outcome_known") is not False):
                raise S.ScriptError("input_not_confirmed", pending_statements[0].line
                                    if pending_statements else current_line)
            uncertain = False
            dispatched_hold = bool(any(compiler.keyboard) or compiler.buttons)
            input_since_capture = input_since_capture or count > 0
            if count:
                effect_observed = False
            result["executed"] += len(pending_statements)
            pending.clear()
            pending_statements.clear()
            guard()

        def resolve(target):
            nonlocal current_region
            if target.kind == "point":
                return target.point
            if target.kind == "here":
                if compiler.pointer is None:
                    raise S.ScriptError("pointer_unknown", current_line)
                return compiler.pointer
            current_region = target.region
            if target.kind == "see":
                fresh = self.last_frame
                match = V.locate(vision, fresh.image, target.patterns[0], self.thresholds,
                                 region=pixel_region(target.region, fresh.width, fresh.height),
                                 floor_raise=0, reader=reader)
                if not match.accepted:
                    raise S.ScriptError(match.code, current_line)
                return match.point
            match = None
            if self.vision is not None:
                match = text_fast_match(target)
                result["text_fast_path"]["hits" if match is not None else "fallbacks"] += 1
            if match is None:
                lines, roi = read(target.region)
                match = find_text(lines, _pattern(target.patterns), region=roi, nth=target.nth or 1)
            if match is None:
                raise S.ScriptError("target_not_found", current_line)
            if target.nth is None and match.matches > 1:
                raise S.ScriptError("ambiguous_target", current_line)
            return (min(1, (match.point[0] + .5) / self.last_frame.width),
                    min(1, (match.point[1] + .5) / self.last_frame.height))

        def settle(deadline):
            """Poll only cheap metadata; require a newer, repeated frame."""
            until = min(deadline, self.clock() + .6)
            if self.clock() >= until:
                return
            guard()
            previous = timed("metadata_ms", self.client.frame_meta)
            guard()
            if not isinstance(previous, dict):
                return
            interval = previous.get("interval_ms")
            if (type(interval) not in (int, float) or not math.isfinite(interval)
                    or interval <= 0 or not isinstance(previous.get("crc"), str)
                    or type(previous.get("id")) is not int or not previous.get("boot_id")):
                return
            interval /= 1000
            while self.clock() < until:
                time.sleep(min(interval, .1, max(0, until - self.clock())))
                guard()
                current = timed("metadata_ms", self.client.frame_meta)
                guard()
                if not isinstance(current, dict):
                    return
                if current.get("boot_id") != previous["boot_id"]:
                    raise S.ScriptError("stale_observation", current_line)
                if type(current.get("id")) is int and current["id"] > previous["id"]:
                    repeats = current.get("stable")
                    if (current.get("crc") == previous["crc"]
                            or type(repeats) is int and repeats >= 2):
                        return
                    previous = current

        def receipt_boxes(fresh, label, region):
            # Both scoped reads use the same frozen image. Bypass the general
            # engine OCR cache keyed by CRC; the text reader checks actual pixels.
            roi = pixel_region(region, fresh.width, fresh.height)
            guard()
            lines = timed("read_ms", lambda: tuple(self.reader.read(fresh.image, roi=roi, binding=binding)))
            guard()
            limit = getattr(self.reader, "max_lines", None)
            if limit is not None and len(lines) >= limit:
                raise S.ScriptError("receipt_ocr_incomplete", current_line)
            x, y, w, h = roi
            return {d.bbox for d in lines if d.text == label
                    and x <= (d.bbox[0] + d.bbox[2]) / 2 < x + w
                    and y <= (d.bbox[1] + d.bbox[3]) / 2 < y + h}

        def prepare_receipts(conditions, target_frame):
            nonlocal receipt_frame_id, receipt_boot
            if any(compiler.keyboard) or compiler.buttons:
                raise S.ScriptError("receipt_input_held", current_line)
            fresh = capture(settled=True)
            receipt_frame_id, receipt_boot = getattr(fresh, "frame_id", None), getattr(fresh, "boot", None)
            if type(receipt_frame_id) is not int or receipt_frame_id < 0 or not receipt_boot:
                raise S.ScriptError("receipt_frame_unavailable", current_line)
            for condition in conditions:
                if receipt_boxes(fresh, condition.patterns[0], condition.region):
                    raise S.ScriptError("receipt_preexisting", current_line)
            if target_frame is not None:
                # A click/scroll was grounded before this capture. A changed
                # screen invalidates its point even if the receipt is absent.
                target_id = getattr(target_frame, "frame_id", None)
                if (type(target_id) is not int or target_id > receipt_frame_id
                        or target_frame.boot != receipt_boot
                        or fresh.image.tobytes() != target_frame.image.tobytes()):
                    raise S.ScriptError("stale_observation", current_line)

        def observed_receipt(fresh, condition):
            if getattr(fresh, "boot", None) != receipt_boot:
                raise S.ScriptError("stale_observation", current_line)
            frame_id = getattr(fresh, "frame_id", None)
            if type(frame_id) is not int or frame_id <= receipt_frame_id:
                return False
            receipts = receipt_boxes(fresh, condition.patterns[0], condition.region)
            if len(receipts) != 1:
                return False
            destinations = receipt_boxes(fresh, condition.context, condition.context_region)
            if len(destinations) != 1:
                return False
            a, b = next(iter(receipts)), next(iter(destinations))
            return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]

        def expect(statement):
            nonlocal baseline_frame, effect_observed
            condition = statement.condition
            deadline = self.clock() + statement.within / 1000
            text_condition = condition.kind in ("text", "not", "exact")
            sampled_condition = text_condition or condition.kind in ("see", "receipt")
            if sampled_condition and input_since_capture:
                timed("settle_ms", lambda: settle(deadline))
            baseline = (_fingerprint(baseline_frame, condition.region)
                        if condition.kind == "change" and baseline_frame is not None else None)
            previous, previous_frame_id, passed, skip_capture = None, None, False, False
            final_look = False
            while True:
                guard()
                if not skip_capture:
                    final_look = self.clock() >= deadline
                    capture()
                fresh = self.last_frame
                frame_id = getattr(fresh, "frame_id", None)
                if condition.kind == "receipt":
                    passed = observed_receipt(fresh, condition)
                elif condition.kind == "see":
                    seen = V.see(vision, fresh.image, condition.patterns[0], self.thresholds,
                                 region=pixel_region(condition.region, fresh.width, fresh.height))
                    passed = seen.decision == "pass"
                elif text_condition:
                    lines, roi = read(condition.region)
                    found = find_text(lines, _pattern(condition.patterns), region=roi,
                                      exact=condition.kind == "exact") is not None
                    passed = not found if condition.kind == "not" else found
                else:
                    digest = _fingerprint(fresh, condition.region)
                    if condition.kind == "change":
                        passed = baseline is not None and digest != baseline
                    else:
                        distinct = (frame_id is None or previous_frame_id is None
                                    or frame_id != previous_frame_id)
                        passed = previous is not None and digest == previous and distinct
                    previous = digest
                if passed:
                    break
                if self.clock() >= deadline:
                    if not sampled_condition or final_look:
                        break
                    # Perception may have consumed the budget on an early frame. Decide
                    # only after one fresh capture requested at/after the deadline.
                    skip_capture = False
                    continue
                previous_frame_id = frame_id
                interval = .033
                meta = timed("metadata_ms", self.client.frame_meta)
                skip_capture = (condition.kind not in ("stable", "see", "receipt") and isinstance(meta, dict)
                                and fresh.crc is not None and meta.get("crc") == fresh.crc
                                and meta.get("boot_id") == fresh.boot)
                if isinstance(meta, dict):
                    value = meta.get("interval_ms", 33)
                    if type(value) in (int, float) and math.isfinite(value) and value > 0:
                        interval = value / 1000 if condition.kind == "see" else min(.1, value / 1000)
                timed("poll_ms", lambda: time.sleep(min(interval, max(0, deadline - self.clock()))))
            baseline_frame = fresh
            checkpoint = {"line": statement.line, "kind": condition.kind, "passed": passed}
            if condition.kind == "see":
                checkpoint["value"] = round(seen.value, 3)
            result["checkpoints"].append(checkpoint)
            if condition.kind == "receipt":
                effect_observed = passed
            if not passed and statement.on_failure == "stop":
                raise S.ScriptError("expectation_timeout", statement.line)

        try:
            if not program.expanded:
                loader = self.library.load if self.library else {}.__getitem__
                on_call = getattr(self.library, "validate_call", None) if self.library else None
                program = S.expand(program, loader, {}, _on_call=on_call)
            result["statements"] = len(program.statements)
            S.prevalidate(program, layout=self.layout, target_os=self.target_os,
                          raw_points=self.raw_points, profile_lock=self.profile_lock,
                          vision_available=self.vision is not None)
            receipt_inputs = _receipts_by_input(program)
            selected = profile or self.default_profile
            if selected not in S.PROFILES or (self.profile_lock and selected != self.default_profile):
                raise S.ScriptError("profile_locked" if self.profile_lock else "invalid_profile", 0)
            guard()
            state = self.client.status().get("agent", {})
            if state.get("paused") or state.get("killed") or not state.get("control_epoch"):
                raise S.ScriptError("paused", 0)
            epoch = state["control_epoch"]
            compiler = self.client.compiler(selected)
            result["state"] = "failed"
            if any(isinstance(s, S.Expect) and s.condition.kind == "change" for s in program.statements):
                baseline_frame = capture(after_input=False)
            for index, statement in enumerate(program.statements):
                current_line = statement.line
                current_region = (statement.condition.region if isinstance(statement, S.Expect)
                                  else statement.region if isinstance(statement, S.Read)
                                  else statement.target.region if isinstance(statement, S.Pointer) else None)
                guard()
                if index in receipt_inputs:
                    if any(compiler.keyboard) or compiler.buttons:
                        raise S.ScriptError("receipt_input_held", current_line)
                    flush()
                if isinstance(statement, (S.Expect, S.Read, S.Profile)):
                    flush()
                    if isinstance(statement, S.Expect):
                        expect(statement)
                    elif isinstance(statement, S.Read):
                        capture(settled=True)
                        lines, _ = read(statement.region)
                        if on_read is None:
                            result["reads"][statement.name] = [line.text for line in lines]
                        else:
                            timed("collect_ms", lambda: on_read(statement, self.last_frame, lines))
                            guard()
                        baseline_frame = self.last_frame
                    else:
                        previous_keyboard, previous_buttons, previous_pointer = (
                            compiler.keyboard, compiler.buttons, compiler.pointer)
                        compiler = self.client.compiler(statement.name)
                        compiler.keyboard = previous_keyboard
                        compiler.buttons = previous_buttons
                        compiler.pointer = previous_pointer
                    result["executed"] += 1
                    continue
                if isinstance(statement, S.Require):
                    result["executed"] += 1
                    continue
                grounded = ((isinstance(statement, S.Pointer) and any(t and t.kind in ("text", "see")
                             for t in (statement.target, statement.end)))
                            or (isinstance(statement, S.Scroll) and statement.target
                                and statement.target.kind in ("text", "see")))
                if grounded:
                    flush()
                    capture(settled=True)
                if isinstance(statement, S.Key):
                    for _ in range(statement.repeat):
                        for combo in statement.combos:
                            pending.extend(compiler.key(combo))
                elif isinstance(statement, S.Hold):
                    pending.extend(compiler.hold(statement.combo))
                elif isinstance(statement, S.Release):
                    pending.extend(compiler.release(statement.combo))
                elif isinstance(statement, S.Type):
                    pending.extend(compiler.text(statement.text + ("\n" if statement.newline else "")))
                elif isinstance(statement, S.Wait):
                    pending.extend(compiler.wait(statement.ms))
                elif isinstance(statement, S.Pointer):
                    point = resolve(statement.target)
                    if statement.verb == "move":
                        pending.extend(compiler.move(*point))
                    elif statement.verb == "drag":
                        pending.extend(compiler.drag(*point, *resolve(statement.end)))
                    else:
                        button = {"rclick": "right", "mclick": "middle"}.get(statement.verb, "left")
                        pending.extend(compiler.click(*point, button=button,
                                                      count=2 if statement.verb == "dclick" else 1))
                elif isinstance(statement, S.Scroll):
                    point = resolve(statement.target) if statement.target else (None, None)
                    pending.extend(compiler.scroll(statement.count if statement.direction == "up"
                                                   else -statement.count, x=point[0], y=point[1]))
                if grounded:
                    baseline_frame = self.last_frame
                pending_statements.append(statement)
                if index in receipt_inputs:
                    prepare_receipts(receipt_inputs[index], self.last_frame if grounded else None)
                    flush()
            if any(compiler.keyboard) or compiler.buttons:
                pending.extend(compiler.release())
                effect_observed = False
            checkpoint_at_end = (not pending and program.statements
                                 and isinstance(program.statements[-1], (S.Expect, S.Read)))
            flush()
            if result_image:
                guard()
                if checkpoint_at_end:
                    result["image_source"] = "final_checkpoint"
                else:
                    # A target or earlier checkpoint can predate the final input.
                    # Never present it as the result if the new capture fails.
                    self.last_frame = None
                    result["image_source"] = "unavailable"
                    capture(settled=True)
                    result["image_source"] = "final_capture"
            result.update(ok=True, state="done")
            if result["checkpoints"] and all(c["passed"] for c in result["checkpoints"]):
                if effect_observed:
                    result["application_success"] = "effect_observed"
                elif not result["inputs"]:
                    result["application_success"] = "checkpoints_passed"
        except Exception as exc:
            code = getattr(exc, "code", "engine_error")
            if isinstance(exc, JevError):
                code = ("vision_unavailable" if exc.code in ("disabled", "circuit_open")
                        else "vision_failed")
            if isinstance(exc, ValueError) and not isinstance(exc, S.ScriptError):
                code = "invalid_timeline"
            result.update(ok=False, code=code, failed_line=getattr(exc, "line", current_line), needs_model=True)
            if code == "cancelled":
                result["state"] = "cancelled"
            if not release_handled and (uncertain or dispatched_hold):
                try:
                    self.client.release()
                except Exception:
                    pass  # No retry; physical controls and the endpoint watchdog remain available.
            if (on_read is None and self.last_frame is not None
                    and read_key is not None and read_key[0] == _fingerprint(self.last_frame)):
                roi = pixel_region(current_region, self.last_frame.width, self.last_frame.height)
                lines = list(detections)
                if roi:
                    x, y, w, h = roi
                    lines = [d for d in lines if x <= (d.bbox[0] + d.bbox[2]) / 2 < x + w
                             and y <= (d.bbox[1] + d.bbox[3]) / 2 < y + h]
                    lines.sort(key=lambda d: abs((d.bbox[1] + d.bbox[3]) / 2 - (y + h / 2)))
                result["screen_text"] = [line.text for line in lines[:40]]
            else:
                result["screen_text"] = []
        result["elapsed_ms"] = round(max(0, self.clock() - started) * 1000, 3)
        result["timings"]["total_ms"] = result["elapsed_ms"]
        return result
