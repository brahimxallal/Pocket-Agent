"""One visual action at a time; no model, scheduler, or implicit KVM connection.

Callers supply local perception callbacks and an explicitly configured client. This module
does not authorize target capture/input. A manually paused agent needs an explicit resume
before a run. Callback code remains responsible for visual interpretation.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from .kvm_client import LocalKVMClient, LocalKVMError, Screenshot


class WorkerStopped(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class VisualWorker:
    """A locked, durable observe/act/verify cycle using percent coordinates.

    ``directory`` contains the private ledger, minimal audit logs, and OS lock. Use one
    directory for every worker controlling the same target. Action IDs must be stable,
    non-sensitive identifiers; an existing ID is never automatically retried.
    """

    def __init__(self, client: LocalKVMClient, directory: Path, *,
                 max_frame_age_ms: float = 1000.0, observation_timeout_s: float = 5.0) -> None:
        if not all(not isinstance(value, bool) and isinstance(value, (int, float))
                   and math.isfinite(value) and value > 0
                   for value in (max_frame_age_ms, observation_timeout_s)):
            raise ValueError("Frame and observation limits must be finite and positive")
        self.client = client
        self.directory = Path(directory)
        self.max_frame_age_ms = max_frame_age_ms
        self.observation_timeout_s = observation_timeout_s

    @contextmanager
    def _exclusive(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / "visual_ops.lock").open("a+b") as lock:
            if lock.seek(0, os.SEEK_END) == 0:
                lock.write(b"\0")
                lock.flush()
            lock.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise WorkerStopped("busy", "Another worker owns this target's local lock") from None
            try:
                yield
            finally:
                lock.seek(0)
                if os.name == "nt":
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _ready(self, expected_epoch: Optional[str] = None) -> str:
        status = self.client.status()
        agent, link, screen = status.get("agent", {}), status.get("link", {}), status.get("screen", {})
        if agent.get("paused") is not False:
            raise WorkerStopped("paused", "Operator pause is active or its state is unknown")
        epoch = agent.get("control_epoch")
        if not isinstance(epoch, str) or not epoch:
            raise WorkerStopped("stale_control", "A valid control token is required")
        if expected_epoch is not None and epoch != expected_epoch:
            raise WorkerStopped("stale_control", "Control changed; discard the previous observation")
        if (status.get("ok") is not True or agent.get("enabled") is not True
                or link.get("state") != "up" or link.get("hid") is not True
                or link.get("killed") is not False or screen.get("available") is not True):
            raise WorkerStopped("unavailable", "Capture and HID must both be available")
        return epoch

    def _frame(self) -> Tuple[Screenshot, float]:
        requested_at = time.monotonic()
        shot = self.client.screenshot(fresh=True)
        age = shot.age_ms
        if (not shot.data or not all(type(size) is int and size > 0 for size in
                                    (shot.image_w, shot.image_h, shot.screen_w, shot.screen_h))
                or isinstance(age, bool) or not isinstance(age, (float, int)) or not math.isfinite(age)
                or age < 0 or age > self.max_frame_age_ms):
            raise WorkerStopped("invalid_frame", "The capture is missing, stale, or has invalid metadata")
        if getattr(shot, "freshness", "unknown") == "stale":
            raise WorkerStopped("invalid_frame", "The capture reports a stalled source")
        # This bounds relay acquisition/delivery, not HDMI source time. The visual
        # callbacks must still reject misleading, buffered, or ambiguous content.
        captured_at = requested_at - age / 1000.0
        if (time.monotonic() - captured_at) * 1000 > self.max_frame_age_ms:
            raise WorkerStopped("invalid_frame", "Capture delivery exceeded the freshness limit")
        return shot, captured_at

    def _record(self, db: sqlite3.Connection, action_id: str, state: str,
                ticket: Optional[int] = None) -> None:
        timestamp = datetime.now(timezone.utc).isoformat()
        db.execute("INSERT INTO actions VALUES (?, ?, ?, ?) "
                   "ON CONFLICT(action_id) DO UPDATE SET state=excluded.state, "
                   "ticket=excluded.ticket, updated_at=excluded.updated_at",
                   (action_id, state, ticket, timestamp))
        db.commit()
        event = {"timestamp": timestamp, "action_id": action_id, "state": state, "ticket": ticket}
        lines = (("visual_ops.jsonl", json.dumps(event, separators=(",", ":"))),
                 ("visual_ops.log", f"{timestamp} {action_id} {state} ticket={ticket}"))
        for filename, line in lines:
            with (self.directory / filename).open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
                stream.flush()
                os.fsync(stream.fileno())

    def run_once(self, action_id: str, plan: Callable[[Screenshot], Mapping[str, Any]], *,
                 precondition: Callable[[Screenshot, Screenshot], bool],
                 verify: Callable[[Screenshot, Screenshot], bool]) -> Dict[str, Any]:
        """Observe, plan one bounded action, recheck the visible state, dispatch and verify.

        Both visual checks must return literal True. No screenshots, typed text, callback
        exceptions or policy content are stored. An HID ACK alone never confirms success.
        There is no implicit resume or retry loop. Interrupted dispatched records remain
        unresolved until separately reconciled by the operator.
        """
        if not isinstance(action_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", action_id):
            raise ValueError("Use a stable non-sensitive action ID of 1..128 ASCII identifier characters")
        with self._exclusive():
            try:
                with closing(sqlite3.connect(self.directory / "visual_ops.sqlite3")) as db:
                    db.execute("CREATE TABLE IF NOT EXISTS actions (action_id TEXT PRIMARY KEY, "
                               "state TEXT NOT NULL, ticket INTEGER, updated_at TEXT NOT NULL)")
                    db.commit()
                    if db.execute("SELECT 1 FROM actions WHERE action_id=?", (action_id,)).fetchone():
                        raise WorkerStopped("already_recorded", "This action ID requires review, not an automatic retry")
                    if db.execute("SELECT 1 FROM actions WHERE state IN "
                                  "('prepared', 'dispatched', 'unknown') LIMIT 1").fetchone():
                        self._pause("unresolved earlier action; operator reconciliation required")
                        raise WorkerStopped("unresolved", "Reconcile the earlier action before starting new work")
                    return self._run(db, action_id, plan, precondition, verify)
            except WorkerStopped:
                raise
            except Exception:
                self._pause("worker storage unavailable")
                raise WorkerStopped("storage_failed", "Worker storage is unavailable; no retry was attempted") from None

    def _pause(self, reason: str) -> None:
        try:
            self.client.pause(reason)
        except Exception:
            # Local execution still stops if the server cannot be reached.
            pass

    def _run(self, db, action_id, plan, precondition, verify):
        recorded = dispatched = False
        ticket = None
        try:
            epoch = self._ready()
            before, observed_at = self._frame()
            action = copy.deepcopy(dict(plan(before)))
            if action.get("type") not in {"click", "double_click", "move", "drag", "scroll", "type", "key"}:
                raise WorkerStopped("invalid_action", "Only one bounded, self-releasing action is allowed")
            self._ready(epoch)
            current, current_at = self._frame()
            if (before.image_w, before.image_h, before.screen_w, before.screen_h) != (
                    current.image_w, current.image_h, current.screen_w, current.screen_h):
                raise WorkerStopped("changed_frame", "The capture dimensions changed; discard coordinates")
            if precondition(before, current) is not True:
                raise WorkerStopped("precondition_failed", "The visible state no longer satisfies the action")
            if (time.monotonic() - observed_at > self.observation_timeout_s
                    or (time.monotonic() - current_at) * 1000 > self.max_frame_age_ms):
                raise WorkerStopped("stale_observation", "Observation or planning took too long")
            self._ready(epoch)
            recorded = True
            self._record(db, action_id, "prepared")
            # Durable intent is written before calling the transport. A crash after this
            # point is conservatively unresolved, even if input was never actually sent.
            self._record(db, action_id, "dispatched")
            self._ready(epoch)
            if (time.monotonic() - observed_at > self.observation_timeout_s
                    or (time.monotonic() - current_at) * 1000 > self.max_frame_age_ms):
                raise WorkerStopped("stale_observation", "Observation expired while recording intent")
            dispatched = True
            result = self.client.actions([action], space="percent", control_epoch=epoch, timeout_ms=30000,
                                         observation_id=before.observation_id, request_id=action_id)
            completed_at = time.monotonic()
            ticket = result.get("ticket")
            if result.get("ok") is not True or result.get("status") != "done":
                raise WorkerStopped("unknown", "The input outcome is unresolved")
            deadline = completed_at + self.observation_timeout_s
            while True:
                self._ready(epoch)
                if time.monotonic() > deadline:
                    raise WorkerStopped("unknown", "No timely post-action frame was available")
                after, captured_at = self._frame()
                if captured_at >= completed_at and captured_at <= deadline:
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise WorkerStopped("unknown", "No timely post-action frame was available")
                # Wait for fresh evidence only. Never resend the action to obtain it.
                time.sleep(min(0.05, remaining))
            if verify(before, after) is not True:
                raise WorkerStopped("unknown", "The visible business outcome is unconfirmed")
            self._ready(epoch)
            self._record(db, action_id, "confirmed", ticket)
            return {"action_id": action_id, "state": "confirmed", "ticket": ticket}
        except BaseException as exc:
            if isinstance(exc, LocalKVMError) and exc.ticket is not None:
                ticket = exc.ticket
            if recorded:
                try:
                    self._record(db, action_id, "unknown" if dispatched else "rejected", ticket)
                except Exception:
                    # A previous durable intent remains unresolved. Never retry on this path.
                    pass
            if not isinstance(exc, WorkerStopped) or exc.code != "paused":
                self._pause("visual worker stopped; operator review required")
            if isinstance(exc, (WorkerStopped, KeyboardInterrupt, SystemExit)):
                raise
            raise WorkerStopped("worker_failed", "Worker stopped; inspect local state before another attempt") from None
