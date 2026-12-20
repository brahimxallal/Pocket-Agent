"""The HID link: one worker thread owns the transport and the protocol driver.

Every frame is stop-and-wait: it is sent, then the next one waits for the ESP32's reply (or a
retransmit timeout). That keeps key and button transitions in order, so a release can never
overtake its press. Mouse moves queued while a reply is pending collapse into the newest
position, so the pointer stays smooth even on a slow link.
"""

from __future__ import annotations

import collections
import itertools
import json
import os
import random
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from .config import Config
from .drivers import HID_OPS, LABELS, Driver, DriverError, Frame, make_driver
from .headers import read_firmware
from .hold_timer import HoldTimer, create_hold_timer
from .transports import SerialTransport, TransportError, UdpTransport

RETRY_STATUSES = ("ERR_CRC", "ERR_BUSY", "ERR_PENDING", "ERR_HISTORY_FULL", "ERR_TIMEOUT", "ERR_SUM")
BUSY_RETRY_STATUSES = ("ERR_BUSY", "ERR_PENDING", "ERR_HISTORY_FULL")
BUSY_RETRY_BACKOFF_S = 0.015
UP_WINDOW_S = 3.0
MAX_QUEUE = 81_920  # >= 20000 max_text_chars * 4 dead-key steps/char + batch headroom, and >= MAX_STEPS (40000)
AGENT_ACTIVE_S = 30.0   # an agent counts as "active" this long after its last action
HOLD_SLICE_S = 0.05     # requested held-input refresh interval; cancellation wakes the wait
_TICKET_IDS = itertools.count(1)


class AgentRefused(Exception):
    """An agent request cannot be queued (paused, stale_control, busy, or link unavailable)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Ticket:
    """Completion record for one agent request (a list of actions, each compiled to link items).

    Each action is done when all of its items were acknowledged by the ESP32. The first failure
    ends the ticket: the action that failed gets the reason, the remaining actions are 'skipped'
    and their queued items are never sent.
    """

    def __init__(self, types: List[str]) -> None:
        self.id = next(_TICKET_IDS)
        self.created = time.monotonic()
        self.finished_at: Optional[float] = None
        self.state = "pending"  # pending | done | failed | cancelled
        self.code = ""
        self.error = ""
        self.results: List[Dict[str, Any]] = [
            {"index": i, "type": t, "ok": None, "status": "pending", "detail": ""} for i, t in enumerate(types)]
        self._pending = [0] * len(types)
        self._lock = threading.Lock()
        self.event = threading.Event()
        self.callbacks: List[Callable[["Ticket"], None]] = []

    @property
    def finished(self) -> bool:
        return self.event.is_set()

    def expect(self, index: int) -> None:
        self._pending[index] += 1

    def set_detail(self, index: int, detail: str) -> None:
        self.results[index]["detail"] = detail

    def seal(self) -> None:
        """Called once every item was added: actions without items are done at once."""
        with self._lock:
            for i, count in enumerate(self._pending):
                if count == 0 and self.results[i]["status"] == "pending":
                    self.results[i].update(ok=True, status="done")
        self._finish_if_complete()

    def item_ok(self, index: int) -> None:
        with self._lock:
            if self.finished:
                return
            self._pending[index] -= 1
            if self._pending[index] <= 0 and self.results[index]["status"] == "pending":
                self.results[index].update(ok=True, status="done")
        self._finish_if_complete()

    def item_failed(self, index: int, code: str, detail: str, state: str = "failed") -> None:
        with self._lock:
            if self.finished:
                return
            result = self.results[index]
            result.update(ok=False, status="cancelled" if state == "cancelled" else "failed",
                          detail=(result["detail"] + "; " if result["detail"] else "") + detail)
            for other in self.results:
                if other["status"] == "pending":
                    other.update(ok=False, status="skipped")
        self._finish(state, code, detail)

    def _finish_if_complete(self) -> None:
        if not self.finished and all(r["status"] == "done" for r in self.results):
            self._finish("done", "", "")

    def _finish(self, state: str, code: str, error: str) -> None:
        with self._lock:
            if self.finished:
                return
            self.state, self.code, self.error = state, code, error
            self.finished_at = time.monotonic()
            self.event.set()
        for callback in list(self.callbacks):
            try:
                callback(self)
            except Exception:  # a broken listener must never break the HID link
                pass

    def as_dict(self) -> Dict[str, Any]:
        end = self.finished_at or time.monotonic()
        return {"ok": self.state == "done", "ticket": self.id,
                "status": self.state, "elapsed_ms": round((end - self.created) * 1000.0),
                "results": [dict(r) for r in self.results], "error": self.error, "code": self.code}


@dataclass
class Item:
    op: str
    args: Dict[str, Any] = field(default_factory=dict)
    hold_ms: int = 0
    critical: bool = False
    source: str = "user"  # user | steps | keepalive | ping | test | resync | agent | cleanup
    dup_retry: bool = False
    ticket: Optional[Ticket] = None
    index: int = 0  # the agent action this item belongs to
    control_epoch: str = ""  # agent work and held-input refreshes cannot survive control changes
    observation_deadline: Optional[float] = None
    pending_frames: Optional[List[Frame]] = None
    pending_driver: Optional[Driver] = None


class Link:
    def __init__(self, config: Config, publish: Callable[[Dict[str, Any]], None],
                 state_path: Optional[Path] = None) -> None:
        self.config = config
        self.publish = publish
        self.state_path = state_path or config.path.with_name("state.json")
        self._cv = threading.Condition()
        self._hold_timer: Optional[HoldTimer] = None
        self._queue: Deque[Item] = collections.deque()
        self._halt = False
        self._reconfig = True
        self._stop_pending = False
        self._cancel = False
        self._thread = threading.Thread(target=self._run, name="hid-link", daemon=True)

        self.driver: Optional[Driver] = None
        self.transport: Any = None
        self._pending_transport: Any = None
        self.firmware: Dict[str, Any] = {}
        self.link_cfg: Dict[str, Any] = {}
        self.timing: Dict[str, Any] = config.timing()
        self.config_error = ""
        self.transport_error = ""
        self.last_status = ""
        self.killed = False
        self._stop_latched = False
        self.blocked_notice_at = 0.0
        self.next_open_at = 0.0
        self.next_ping_at = 0.0
        self.last_reply_at = 0.0
        self.last_hid_send = 0.0
        self.consecutive_fail = 0
        self.ping_failures = 0
        self.rtts: Deque[float] = collections.deque(maxlen=200)
        self.counters = {"sent": 0, "acked": 0, "retransmits": 0, "lost": 0, "rejected": 0,
                         "late": 0, "dropped_inputs": 0, "seq_jumps": 0}
        self.held_kb: Dict[str, Any] = {"mods": 0, "keys": []}
        self.held_mouse: Dict[str, Any] = {"op": "mouse_abs", "x": 0.5, "y": 0.5, "buttons": 0}
        self._last_published = ""
        self._last_publish_at = 0.0
        self._seq_saved = 0
        self._seq_saved_at = 0.0
        self._resync_needed = False
        self._resync_at = 0.0
        # Agent state (see kvm/agent.py): pause / human override and activity.
        self.agent_enabled = False
        self.agent_paused = False
        self.pause_reason = ""
        self.control_epoch = secrets.token_hex(16)
        self.last_agent_at = 0.0
        self._agent_abort = False
        self._current: Optional[Item] = None

    # ------------------------------------------------------------------ public API --
    def start(self) -> None:
        self._thread.start()

    def shutdown(self, timeout: float = 2.0) -> None:
        with self._cv:
            self._drop(list(self._queue), "the helper is shutting down")
            self._queue.clear()
            self._halt = True
            self._notify_locked()
        self._thread.join(timeout)

    def reconfigure(self) -> None:
        with self._cv:
            self.control_epoch = secrets.token_hex(16)
            self._abort_agent("the ESP32 link settings changed")
            self._reconfig = True
            self._notify_locked()

    def submit(self, event: Dict[str, Any]) -> Optional[str]:
        """Queue one validated UI event (see server.validate_event)."""
        op = event["op"]
        epoch_out: Optional[str] = None
        with self._cv:
            if op == "stop":
                self.control_epoch = secrets.token_hex(16)
                self.agent_paused = True
                self.pause_reason = "emergency stop"
                self._stop_pending = True
                self._agent_abort = True
                current = self._current
                in_flight = [current] if current is not None and current.source == "agent" else []
                self._drop(in_flight + list(self._queue), "emergency stop")
                self._queue.clear()
                self._queue.append(Item("stop", critical=True))
                epoch_out = self.control_epoch
            elif op == "cancel":
                # The human's Cancel stops the human's typing; agent work has its own release.
                self._cancel = True
                self._queue = collections.deque(
                    i for i in self._queue
                    if i.source == "agent" or (i.source != "steps" and i.op != "key_report"))
                self._queue.append(Item("release_all", critical=True))
            elif op == "release":
                self.control_epoch = secrets.token_hex(16)
                self._abort_agent("released by operator")
                self._queue.append(Item("release_all", critical=True))
                epoch_out = self.control_epoch
            elif op == "ping":
                self._queue.append(Item("ping", source="test"))
            elif self.transport is None:
                self.counters["dropped_inputs"] += 1
                return None
            elif op == "kb":
                self._queue.append(Item("key_report", {"mods": event["mods"], "keys": event["keys"]},
                                        critical=True))
            elif op == "ma":
                last = self._queue[-1] if self._queue else None
                # Moves merge only into a plain move: a press or release keeps its exact position.
                if (last is not None and last.op == "mouse_abs" and last.source == "user"
                        and not last.critical and last.args["buttons"] == event["buttons"]):
                    last.args["x"], last.args["y"] = event["x"], event["y"]
                else:
                    previous = last.args["buttons"] if last is not None and last.op == "mouse_abs" \
                        else self.held_mouse.get("buttons", 0)
                    self._queue.append(Item("mouse_abs", {"x": event["x"], "y": event["y"],
                                                          "buttons": event["buttons"]},
                                            critical=event["buttons"] != previous))
            elif op == "mr":
                last = self._queue[-1] if self._queue else None
                if (last is not None and last.op == "mouse_rel" and last.source == "user"
                        and not last.critical and last.args["buttons"] == event["buttons"]):
                    last.args["dx"] += event["dx"]
                    last.args["dy"] += event["dy"]
                else:
                    previous = last.args["buttons"] if last is not None and last.op == "mouse_rel" \
                        else self.held_mouse.get("buttons", 0)
                    self._queue.append(Item("mouse_rel", {"dx": event["dx"], "dy": event["dy"],
                                                          "buttons": event["buttons"]},
                                            critical=event["buttons"] != previous))
            elif op == "wh":
                last = self._queue[-1] if self._queue else None
                if last is not None and last.op == "wheel" and last.source == "user":
                    last.args["v"] += event["v"]
                    last.args["h"] += event["h"]
                else:
                    self._queue.append(Item("wheel", {"v": event["v"], "h": event["h"],
                                                      "buttons": event["buttons"]}))
            elif op == "steps":
                self._cancel = False
                for mods, keys, hold in event["steps"]:
                    self._queue.append(Item("key_report", {"mods": mods, "keys": list(keys)},
                                            hold_ms=hold, critical=True, source="steps"))
            if len(self._queue) > MAX_QUEUE:
                self._trim_queue()
            self._notify_locked()
        return epoch_out

    # ------------------------------------------------------------------ agent API ----
    def submit_agent(self, items: List[Item], ticket: Ticket, control_epoch: Any = None) -> None:
        """Queue the items of one agent request. Raises AgentRefused when they cannot run."""
        with self._cv:
            driver = self.driver
            if not self.agent_enabled:
                raise AgentRefused("disabled", "The agent API is turned off in the settings.")
            if self.killed or (getattr(driver, "name", None) == "pockethid" and (
                    self._stop_pending or self._stop_latched
                    or (self._current is not None and self._current.op == "stop"))):
                raise AgentRefused("killed", "The ESP32's kill switch is on: it refuses keyboard and "
                                             "mouse until someone resets it.")
            if self.agent_paused:
                raise AgentRefused("paused", f"The agent is paused ({self.pause_reason or 'by the operator'}).")
            if control_epoch is not None and control_epoch != self.control_epoch:
                raise AgentRefused("stale_control", "Control changed: discard the old observation and actions.")
            if self.transport is None:
                raise AgentRefused("offline", self.config_error or self.transport_error
                                   or "The ESP32 link is not open yet.")
            if driver is None or not driver.hid_enabled():
                raise AgentRefused("hid_off", (driver.notice() if driver else "")
                                   or "Keyboard and mouse are off (command map not confirmed).")
            if len(self._queue) + len(items) > MAX_QUEUE:
                raise AgentRefused("busy", "The input queue is full; wait for pending tickets before retrying.")
            self._agent_abort = False
            self.last_agent_at = time.monotonic()
            for item in items:
                item.source = "agent"
                item.critical = True
                item.ticket = ticket
                item.control_epoch = self.control_epoch
            self._queue.extend(items)
            self._notify_locked()

    def pause_agent(self, reason: str = "") -> str:
        """Human override: drop queued agent work, release what the agent holds, refuse new work."""
        with self._cv:
            self.agent_paused = True
            self.control_epoch = secrets.token_hex(16)
            self.pause_reason = (reason or "paused by the operator")[:200]
            self._abort_agent(f"agent paused: {self.pause_reason}")
            # A completed key_down has no pending ticket. A sent press may also still lack its ACK.
            self._queue_cleanup()
            self._notify_locked()
            return self.control_epoch

    def resume_agent(self) -> str:
        with self._cv:
            self.agent_paused = False
            self.control_epoch = secrets.token_hex(16)
            self.pause_reason = ""
            self._abort_agent("operator resumed with new control")
            self._queue_cleanup()
            self._notify_locked()
            return self.control_epoch

    def release_agent(self) -> str:
        """Agent's own 'stop what you are doing': drop its queue, release everything at once."""
        with self._cv:
            self.control_epoch = secrets.token_hex(16)
            self._abort_agent("released by request")
            self._queue_cleanup()
            self._notify_locked()
            return self.control_epoch

    def _queue_cleanup(self) -> None:
        """Caller holds _cv. A single priority release always has room, even at capacity."""
        self._queue = collections.deque(
            i for i in self._queue if not (i.source == "cleanup" and i.op == "release_all"))
        if len(self._queue) >= MAX_QUEUE:
            # Dropping one critical release could leave its press held. Discard stale backlog
            # as a whole, then reset all inputs instead of preserving an incomplete sequence.
            removed = list(self._queue)
            self._queue.clear()
            self.counters["dropped_inputs"] += len(removed)
            self.control_epoch = secrets.token_hex(16)
            self._abort_agent("input queue cleared for priority release")
            self._drop(removed, "input queue cleared for priority release")
            self._queue.clear()  # _drop may itself have scheduled the same cleanup
        self._queue.appendleft(Item("release_all", critical=True, source="cleanup"))

    def agent_busy(self) -> bool:
        with self._cv:
            current = self._current
            return (current is not None and current.source == "agent") or any(
                i.source == "agent" for i in self._queue)

    def agent_state(self) -> Dict[str, Any]:
        with self._cv:
            now = time.monotonic()
            ago = (now - self.last_agent_at) if self.last_agent_at else None
            busy = self.agent_busy()
            return {"enabled": self.agent_enabled, "paused": self.agent_paused, "reason": self.pause_reason,
                    "control_epoch": self.control_epoch,
                    "active": busy or (ago is not None and ago < AGENT_ACTIVE_S), "busy": busy,
                    "last_action_ago_s": int(ago) if ago is not None else None}

    def _abort_agent(self, reason: str) -> None:
        """Caller holds _cv. Drops queued agent items and interrupts the agent item in flight."""
        removed = [i for i in self._queue if i.source == "agent"]
        if removed:
            self._queue = collections.deque(i for i in self._queue if i.source != "agent")
        self._agent_abort = True
        current = self._current
        in_flight = [current] if current is not None and current.source == "agent" else []
        self._drop(in_flight + removed, reason, state="cancelled")

    def _drop(self, items: List[Item], reason: str, state: str = "cancelled") -> None:
        """Items that will never be sent: end their tickets at the earliest affected action (the
        later actions become 'skipped'). Caller may hold _cv."""
        first: Dict[int, Tuple[Ticket, int]] = {}
        for item in items:
            ticket = item.ticket
            if ticket is None or ticket.finished:
                continue
            if ticket.id not in first or item.index < first[ticket.id][1]:
                first[ticket.id] = (ticket, item.index)
        for ticket, index in first.values():
            ticket.item_failed(index, "cancelled" if state == "cancelled" else "failed", reason, state=state)
        if first and self._anything_held() and self.transport is not None and not self._halt:
            # Never leave a half-finished agent action (a held button or key) behind.
            self._queue_cleanup()

    def _finish_item(self, item: Item, outcome: str, status: str) -> None:
        """Resolve the item's ticket from the link outcome of the item."""
        with self._cv:
            if self._current is item:
                self._current = None
            ticket = item.ticket
            if ticket is None or ticket.finished:
                return
            if outcome == "ok":
                ticket.item_ok(item.index)
                return
            # Compile snapshots and queued successors may include this ticket's held inputs.
            # Invalidate both before a waiting submitter can enter the queue.
            current_epoch = item.control_epoch == self.control_epoch
            if current_epoch:
                self.control_epoch = secrets.token_hex(16)
            if outcome == "abort":
                ticket.item_failed(item.index, "cancelled",
                                   self.pause_reason and f"agent paused: {self.pause_reason}" or "stopped",
                                   state="cancelled")
            elif outcome == "timeout":
                ticket.item_failed(item.index, "failed", "no reply from the ESP32")
            elif outcome == "rejected":
                killed = status.upper().startswith("KILLED") or self.killed
                ticket.item_failed(item.index, "killed" if killed else "failed",
                                   "the ESP32's kill switch is on" if killed else f"the ESP32 refused it ({status})")
            else:
                ticket.item_failed(item.index, outcome or "failed", status or outcome)
            if not current_epoch:
                return  # an old dequeued item must not cancel work accepted after takeover
            self._abort_agent("cancelled because an earlier agent request failed")
            # A press may have reached the device even without an ACK or a remembered hold.
            self._queue_cleanup()

    def status(self) -> Dict[str, Any]:
        now = time.monotonic()
        with self._cv:
            samples = list(self.rtts)
            driver = self.driver
            cfg = dict(self.link_cfg)
            config_error = self.config_error
            transport = self.transport
            transport_error = self.transport_error
            last_reply_at = self.last_reply_at
            consecutive_fail = self.consecutive_fail
            killed = self.killed
            last_status = self.last_status
            counters = dict(self.counters)
            agent_info = self.agent_state()
        rtt = None
        if samples:
            ordered = sorted(samples)
            rtt = {"last": round(samples[-1], 2), "avg": round(sum(ordered) / len(ordered), 2),
                   "p95": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 2)}
        if config_error:
            state, text = "error", config_error
        elif self._needs_setup(cfg):
            state, text = "off", ("Choose the ESP32's COM port" if cfg.get("transport") == "serial"
                                  else "Enter the ESP32's address")
        elif transport is None:
            state, text = ("error", transport_error) if transport_error else ("off", "Connecting")
        elif last_reply_at and now - last_reply_at <= UP_WINDOW_S:
            state, text = "up", "Connected"
        elif consecutive_fail >= 3 or last_reply_at:
            state, text = "no_reply", "No reply from the ESP32"
        elif driver is not None and "ping" not in driver.ops():
            state, text = "waiting", ("Link open, but the map's ping command is unknown, so the ESP32 "
                                      "cannot be checked. Set the firmware folder in Settings.")
        else:
            state, text = "waiting", "Waiting for the ESP32"
        if state == "up" and killed:
            state, text = "killed", "The ESP32's kill switch is on"
        return {
            "t": "status",
            "state": state,
            "text": text,
            "detail": self._describe_target(cfg),
            "protocol": cfg.get("protocol", ""),
            "protocol_label": LABELS.get(cfg.get("protocol", ""), ""),
            "hid": bool(driver and driver.hid_enabled()),
            "ops": list(driver.ops()) if driver else [],
            "notice": driver.notice() if driver else "",
            "killed": killed,
            "rtt": rtt,
            "last_status": last_status,
            "counters": counters,
            "agent": agent_info,
        }

    def describe(self) -> Dict[str, Any]:
        with self._cv:
            driver = self.driver
            firmware = self.firmware
            config_error = self.config_error
        return {"driver": driver.describe() if driver else None,
                "firmware": firmware, "config_error": config_error}

    # ------------------------------------------------------------------ internals ----
    def _notify_locked(self) -> None:
        """Caller holds _cv; wake both ordinary waits and an active precise hold."""
        self._cv.notify_all()
        if self._hold_timer is not None:
            self._hold_timer.notify()

    def _needs_setup(self, cfg: Optional[Dict[str, Any]] = None) -> bool:
        cfg = self.link_cfg if cfg is None else cfg
        if not cfg:
            return True
        if cfg.get("transport") == "serial":
            return not cfg.get("serial_port")
        return not cfg.get("udp_host") or not cfg.get("udp_port")

    def _trim_queue(self) -> None:
        excess = len(self._queue) - MAX_QUEUE
        kept: Deque[Item] = collections.deque()
        dropped: List[Item] = []
        for item in self._queue:
            if excess > 0 and not item.critical:
                excess -= 1
                self.counters["dropped_inputs"] += 1
                dropped.append(item)
                continue
            kept.append(item)
        self._queue = kept
        self._drop(dropped, "the input queue was full")
        if len(self._queue) > MAX_QUEUE:
            # Critical transitions cannot be trimmed individually without losing a release.
            self._queue_cleanup()

    def _describe_target(self, cfg: Optional[Dict[str, Any]] = None) -> str:
        cfg = self.link_cfg if cfg is None else cfg
        if not cfg:
            return ""
        if cfg.get("transport") == "serial":
            port = cfg.get("serial_port") or "no port"
            return f"USB serial {port} at {cfg.get('serial_baud')} baud"
        return f"Wi-Fi {cfg.get('udp_host') or 'no address'}:{cfg.get('udp_port') or 'no port'}"

    def _load_seq(self) -> int:
        try:
            saved = int(json.loads(self.state_path.read_text(encoding="utf-8")).get("pockethid_seq", 0))
            if 0 < saved <= 0xFFFF:
                return (saved + 256) & 0xFFFF or 1
        except (OSError, ValueError, AttributeError):
            pass
        return random.randint(1, 0xFFFF)

    def _save_seq(self, force: bool = False) -> None:
        seq = getattr(self.driver, "seq", None)
        if seq is None:
            return
        now = time.monotonic()
        if not force and (seq == self._seq_saved or now - self._seq_saved_at < 5.0):
            return
        tmp = self.state_path.with_name(f".{self.state_path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
        try:
            tmp.write_text(json.dumps({"pockethid_seq": seq}), encoding="utf-8")
            os.replace(tmp, self.state_path)
            self._seq_saved, self._seq_saved_at = seq, now
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def _apply_config(self) -> None:
        self._save_seq(force=True)
        self._close_transport()
        link_cfg = self.config.link()
        timing = self.config.timing()
        firmware = read_firmware(link_cfg.get("firmware_dir", ""))
        header_ints = firmware.get("ints", {})
        map_path = self.config.resolve(link_cfg.get("map_file", ""))
        driver, error = make_driver(link_cfg["protocol"], map_path, header_ints, self._load_seq())
        pending_transport: Any = None
        if driver is not None and not self._needs_setup(link_cfg):
            if link_cfg["transport"] == "udp":
                pending_transport = UdpTransport(link_cfg["udp_host"], link_cfg["udp_port"])
            else:
                pending_transport = SerialTransport(link_cfg["serial_port"], link_cfg["serial_baud"])
        with self._cv:
            self._pending_transport = pending_transport
            self.link_cfg = link_cfg
            self.timing = timing
            self.firmware = firmware
            self.driver = driver
            self.config_error = error if driver is None else ""
            self.transport_error = ""
            self.killed = False
            self._stop_latched = False
            self.consecutive_fail = 0
            self.ping_failures = 0
            self.last_reply_at = 0.0
            self.rtts.clear()
            self.next_open_at = 0.0

    def _try_open(self) -> None:
        pending = self._pending_transport
        if pending is None or time.monotonic() < self.next_open_at:
            return
        try:
            pending.open()
        except TransportError as exc:
            with self._cv:
                self.transport_error = str(exc)
                self.next_open_at = time.monotonic() + 2.0
            return
        with self._cv:
            self.transport = pending
            self.transport_error = ""
            driver = self.driver
            if driver is not None:
                driver.reset_parser()
            self.next_ping_at = 0.0
            if driver is not None and driver.hid_enabled():
                # start from a known state: nothing held on the target
                self._queue.appendleft(Item("release_all", critical=True, source="resync"))
                if len(self._queue) > MAX_QUEUE:
                    self._trim_queue()

    def _close_transport(self) -> None:
        with self._cv:
            transport = self.transport
            self.transport = None
        if transport is not None:
            try:
                transport.close()
            except Exception:
                pass

    def _transport_failed(self, message: str) -> None:
        self._close_transport()
        self.transport_error = message
        self.next_open_at = time.monotonic() + 2.0
        self.last_reply_at = 0.0
        with self._cv:
            # Reconnection releases the device even when no agent ticket was in flight.
            self.control_epoch = secrets.token_hex(16)
            self._drop([i for i in self._queue if i.op != "stop"], f"the ESP32 link failed ({message})",
                       state="failed")
            self._queue = collections.deque(i for i in self._queue if i.op == "stop")

    def _run(self) -> None:
        while True:
            with self._cv:
                if self._halt:
                    break
                reconfig, self._reconfig = self._reconfig, False
            if reconfig:
                self._apply_config()
            if self.transport is None and self.driver is not None:
                self._try_open()
            if self.transport is None:
                self._wait_offline()
                continue
            item = self._take()
            try:
                if item is None:
                    self._idle()
                else:
                    self._process(item)
            except TransportError as exc:
                self._transport_failed(str(exc))
            self._save_seq()
            self._publish()
        self._finish()

    def _wait_offline(self) -> None:
        self._publish()
        with self._cv:
            if not self._halt and not self._reconfig:
                self._cv.wait(timeout=0.25)
            tests = [i for i in self._queue if i.op == "ping" and i.source == "test"]
            self._drop([i for i in self._queue if i.op != "stop"], "the ESP32 link is not open",
                       state="failed")
            self._queue = collections.deque(i for i in self._queue if i.op == "stop")
        reason = self.config_error or self.transport_error or (
            "Set the ESP32's address first." if self._needs_setup() else "Not connected yet.")
        for _ in tests:
            self.publish({"t": "ping", "ok": False, "rtt": None, "status": reason})

    def _finish(self) -> None:
        try:
            if self.transport is not None and self.driver is not None and self.driver.hid_enabled():
                for frame in self._encode("release_all", {}):
                    self.transport.send(frame.data)
        except (TransportError, DriverError):
            pass
        self._save_seq(force=True)
        self._close_transport()

    def _anything_held(self) -> bool:
        return bool(self.held_kb["mods"] or self.held_kb["keys"] or self.held_mouse["buttons"])

    @staticmethod
    def _feed(driver: Driver, transport: Any, data: bytes) -> List[Any]:
        datagram = not getattr(transport, "stream", True)
        return driver.feed(data, datagram=True) if datagram else driver.feed(data)

    def _take(self) -> Optional[Item]:
        now = time.monotonic()
        with self._cv:
            item: Optional[Item] = None
            if self._queue:
                item = self._queue.popleft()
            else:
                control_epoch = self.control_epoch
                driver = self.driver
                if driver is None:
                    return None
                if self._resync_needed and driver.hid_enabled() and now - self._resync_at >= 1.0:
                    # Construct the whole refresh while holding the queue lock, so a concurrent
                    # agent batch cannot consume the mouse refresh's queue capacity.
                    self._resync_at = now
                    if self.held_mouse["op"] == "mouse_abs":
                        self._queue.append(Item("mouse_abs", {"x": self.held_mouse["x"], "y": self.held_mouse["y"],
                                                              "buttons": self.held_mouse["buttons"], "full": True},
                                                critical=True, source="resync", control_epoch=control_epoch))
                    item = Item("key_report", {"mods": self.held_kb["mods"], "keys": list(self.held_kb["keys"]),
                                               "full": True},
                                critical=True, source="resync", control_epoch=control_epoch)
                else:
                    keepalive_s = self.timing["keepalive_ms"] / 1000.0
                    if self._anything_held() and driver.hid_enabled() and now - self.last_hid_send >= keepalive_s:
                        # The firmware's watchdog releases inputs after 500 ms of silence: refresh what is held.
                        if self.held_mouse["buttons"]:
                            mouse = dict(self.held_mouse)
                            op = mouse.pop("op")
                            if op == "mouse_rel":
                                mouse = {"dx": 0, "dy": 0, "buttons": mouse["buttons"]}
                            else:
                                mouse = {"x": mouse["x"], "y": mouse["y"], "buttons": mouse["buttons"]}
                            self._queue.append(Item(op, mouse, source="keepalive", control_epoch=control_epoch))
                        item = Item("key_report", {"mods": self.held_kb["mods"], "keys": list(self.held_kb["keys"])},
                                    source="keepalive", control_epoch=control_epoch)
                    elif "ping" in driver.ops() and now >= self.next_ping_at:
                        self.next_ping_at = now + self.timing["ping_ms"] / 1000.0
                        item = Item("ping", source="ping")
            self._current = item
            return item

    def _idle(self) -> None:
        # Late or unsolicited replies first, so the parser never holds stale bytes.
        for _ in range(32):
            transport = self.transport
            data = transport.poll() if transport is not None else None
            if not data:
                break
            assert self.driver is not None
            for reply in self._feed(self.driver, transport, data):
                self.counters["late"] += 1
                if reply.info.get("killed"):
                    self.killed = True
        now = time.monotonic()
        wait = 0.25
        if self.driver is not None and "ping" in self.driver.ops():
            wait = min(wait, max(0.0, self.next_ping_at - now))
        if self._anything_held():
            wait = min(wait, max(0.0, self.last_hid_send + self.timing["keepalive_ms"] / 1000.0 - now))
        with self._cv:
            if not self._queue and not self._halt and not self._reconfig and wait > 0:
                self._cv.wait(timeout=wait)

    def _encode(self, op: str, args: Dict[str, Any]) -> List[Frame]:
        driver = self.driver
        assert driver is not None
        if op == "release_all" and "release_all" not in driver.ops():
            frames: List[Frame] = []
            if "key_report" in driver.ops():
                frames += driver.encode("key_report", mods=0, keys=[])
            if "mouse_abs" in driver.ops() and self.held_mouse["op"] == "mouse_abs":
                frames += driver.encode("mouse_abs", x=self.held_mouse["x"], y=self.held_mouse["y"],
                                        buttons=0)
            elif "mouse_rel" in driver.ops():
                frames += driver.encode("mouse_rel", dx=0, dy=0, buttons=0)
            return frames
        return driver.encode(op, **args)

    def _process(self, item: Item) -> None:
        outcome, status = "failed", "internal error"
        finish = False
        try:
            with self._cv:
                self._current = item
                if item.ticket is not None and item.ticket.finished:
                    return  # its agent request already failed or was cancelled: never send the rest
                if self._agent_interrupted(item):
                    self._finish_item(item, "abort", "")
                    return
            finish = True
            outcome, status = self._process_item(item)
        except TransportError as exc:
            outcome, status = "failed", f"the ESP32 link failed ({exc})"
            raise
        finally:
            with self._cv:
                if self._current is item:
                    self._current = None
            if finish and outcome != "requeued":
                self._finish_item(item, outcome, status)

    def _process_item(self, item: Item) -> Tuple[str, str]:
        """Send one item. Returns (outcome, status): ok | timeout | rejected | abort |
        hid_off | failed | requeued."""
        driver = self.driver
        assert driver is not None
        if item.op == "noop":  # an agent 'wait': only the hold
            if item.hold_ms:
                self._hold(item)
            return ("abort", "") if self._agent_interrupted(item) else ("ok", "")
        if item.op == "stop":
            self._stop_pending = False
        if item.op in HID_OPS and not driver.hid_enabled():
            if item.source in ("user", "steps") and time.monotonic() - self.blocked_notice_at > 4.0:
                self.blocked_notice_at = time.monotonic()
                self.publish({"t": "notice", "level": "warn",
                              "text": driver.notice() or "Keyboard and mouse are off."})
            self.counters["dropped_inputs"] += 1
            return "hid_off", driver.notice() or "Keyboard and mouse are off."
        if item.pending_frames is not None and item.pending_driver is driver:
            frames = item.pending_frames
            item.pending_frames = None
            item.pending_driver = None
        else:
            item.pending_frames = None
            item.pending_driver = None
            try:
                frames = self._encode(item.op, item.args)
            except DriverError as exc:
                self.publish({"t": "notice", "level": "error", "text": str(exc)})
                if item.source == "test":
                    self.publish({"t": "ping", "ok": False, "rtt": None, "status": str(exc)})
                return "failed", str(exc)
        started = time.monotonic()
        outcome, status = "ok", ""
        for idx, frame in enumerate(frames):
            outcome, status = self._exchange(frame, item)
            if outcome == "dup":
                if not item.dup_retry and hasattr(driver, "jump_seq"):
                    # The ESP32 remembers this sequence number from an earlier session: skip ahead
                    # and re-stamp only the unexecuted remaining wire frames (never losing a
                    # coalesced MOUSE_CLICK or replaying earlier frames of a multi-frame item).
                    driver.jump_seq()  # type: ignore[attr-defined]
                    self.counters["seq_jumps"] += 1
                    item.dup_retry = True
                    if hasattr(driver, "resequence"):
                        item.pending_frames = [driver.resequence(f) for f in frames[idx:]]  # type: ignore[attr-defined]
                        item.pending_driver = driver
                    elif item.op in ("key_report", "mouse_abs", "mouse_rel"):
                        item.args["full"] = True  # fallback for drivers without resequence
                    with self._cv:
                        if len(self._queue) >= MAX_QUEUE:
                            self._queue_cleanup()
                            return "failed", "input queue full before duplicate retry"
                        self._queue.appendleft(item)
                    return "requeued", ""
                # A second duplicate/collision on attempt 0 means the command never executed.
                outcome = "failed"
                status = status or "DUPLICATE_SUPPRESSED"
                break
            if outcome in ("abort", "rejected", "timeout"):
                break
        if item.op in HID_OPS:
            self.last_hid_send = time.monotonic()
            if outcome in ("ok", "timeout"):
                # Track what the user means, not only what was confirmed: if a release is lost,
                # the keep-alive must not keep the key pressed. Lost transitions are resent below.
                self._remember(item)
            elif outcome == "rejected":
                # Refused (kill switch, bad map): nothing is held, so nothing is refreshed or
                # re-pressed later when the ESP32 comes back.
                self.held_kb = {"mods": 0, "keys": []}
                self.held_mouse["buttons"] = 0
                if hasattr(driver, "forget"):
                    driver.forget()  # type: ignore[attr-defined]
            if outcome in ("timeout", "failed") and item.critical:
                self._resync_needed = True
                if item.source == "resync":
                    # The rest of this resync round goes out again with the next round.
                    with self._cv:
                        self._queue = collections.deque(i for i in self._queue if i.source != "resync")
            elif outcome == "ok" and item.source == "resync":
                # Done only when every part of the round (keyboard, then mouse) got through.
                with self._cv:
                    more = any(i.source == "resync" for i in self._queue)
                if not more:
                    self._resync_needed = False
            elif outcome == "rejected":
                self._resync_needed = False  # nothing is held after a refusal
        if item.op == "stop":
            self.held_kb = {"mods": 0, "keys": []}
            self.held_mouse["buttons"] = 0
            confirmed = outcome == "ok"
            if not confirmed:
                text = (f"Emergency stop not confirmed ({status or 'no reply'}). "
                        "Press the ESP32's BOOT button.")
            elif driver.name == "pockethid":
                self._stop_latched = True
                text = ("Emergency stop confirmed. The ESP32 released everything and ignores keyboard "
                        "and mouse until it is reset.")
            else:
                text = "Emergency stop: every key and button is released."
            self.publish({"t": "notice", "level": "warn" if confirmed else "error", "text": text})
        if item.op == "ping":
            if outcome == "ok":
                self.ping_failures = 0
            else:
                self.ping_failures += 1
                if self.ping_failures % 3 == 0 and hasattr(driver, "jump_seq"):
                    driver.jump_seq()  # type: ignore[attr-defined]
                    self.counters["seq_jumps"] += 1
            if item.source == "test":
                rtt = round((time.monotonic() - started) * 1000.0, 2) if outcome == "ok" else None
                self.publish({"t": "ping", "ok": outcome == "ok", "rtt": rtt,
                              "status": status or ("No reply" if outcome == "timeout" else outcome)})
        if item.hold_ms and outcome == "ok":
            self._hold(item)
        if self._agent_interrupted(item):
            return "abort", ""
        return outcome, status

    def _agent_interrupted(self, item: Item) -> bool:
        if item.observation_deadline is not None and time.monotonic() >= item.observation_deadline:
            return True
        if item.source in ("keepalive", "resync") and item.control_epoch:
            return item.control_epoch != self.control_epoch
        return item.source == "agent" and (
            self._agent_abort or self.agent_paused or item.control_epoch != self.control_epoch
            or (item.ticket is not None and item.ticket.finished))

    def _hold_interrupted(self, item: Item) -> bool:
        if self._stop_pending or self._halt:
            return True
        return self._agent_interrupted(item) if item.source == "agent" else self._cancel

    def _hold(self, item: Item) -> None:
        """Pace accurately while retaining immediate cancellation and held-input refresh."""
        deadline = time.monotonic() + item.hold_ms / 1000.0
        timer = create_hold_timer()
        with self._cv:
            self._hold_timer = timer
        try:
            while True:
                with self._cv:
                    now = time.monotonic()
                    remaining = deadline - now
                    if remaining <= 0 or self._hold_interrupted(item):
                        return
                    delay = min(remaining, HOLD_SLICE_S)
                    if item.source == "agent" and item.observation_deadline is not None:
                        delay = min(delay, max(0.0, item.observation_deadline - now))
                    # Guard, reset and arm share the notification lock, so a cancellation
                    # between releasing _cv and entering the native wait remains signalled.
                    if timer is not None and not timer.prepare(delay):
                        self._hold_timer = None
                        timer.close()
                        timer = None
                    if timer is None:
                        # Preserve interruptibility when native precision is unavailable.
                        self._cv.wait(timeout=delay)
                        if self._hold_interrupted(item):
                            return
                if timer is not None:
                    if not timer.wait():
                        with self._cv:
                            self._hold_timer = None
                            timer.close()
                            timer = None
                        continue  # Retry the remaining duration with the condition.
                    with self._cv:
                        if self._hold_interrupted(item):
                            return
                if deadline - time.monotonic() > 0:
                    if not self._refresh_held(item):
                        with self._cv:
                            if self.killed or self._hold_interrupted(item):
                                return
        finally:
            with self._cv:
                self._hold_timer = None
                if timer is not None:
                    timer.close()

    def _refresh_held(self, item: Item) -> bool:
        driver, transport = self.driver, self.transport
        if (driver is None or transport is None or driver.name != "pockethid" or not driver.hid_enabled()
                or not self._anything_held()):
            return True
        # Same state again: the press/release driver sends only its watchdog refresh, when due.
        control_epoch = item.control_epoch if item.source == "agent" else self.control_epoch
        frames = driver.encode("key_report", mods=self.held_kb["mods"], keys=list(self.held_kb["keys"]))
        refresh = Item("key_report", source="keepalive", control_epoch=control_epoch,
                       observation_deadline=item.observation_deadline)
        for frame in frames:
            outcome, _ = self._exchange(frame, refresh)
            if outcome == "dup" and hasattr(driver, "jump_seq") and hasattr(driver, "resequence"):
                driver.jump_seq()  # type: ignore[attr-defined]
                self.counters["seq_jumps"] += 1
                outcome, _ = self._exchange(driver.resequence(frame), refresh)  # type: ignore[attr-defined]
            if outcome == "ok":
                self.last_hid_send = time.monotonic()
                continue
            if outcome == "rejected":
                self.held_kb = {"mods": 0, "keys": []}
                self.held_mouse["buttons"] = 0
                if hasattr(driver, "forget"):
                    driver.forget()  # type: ignore[attr-defined]
                self._resync_needed = False
                return False
            if outcome == "abort":
                return False
            # timeout or repeated collision: do not advance last_hid_send; trigger resync
            self._resync_needed = True
            return False
        return True

    def _remember(self, item: Item) -> None:
        if item.op == "key_report":
            self.held_kb = {"mods": item.args.get("mods", 0), "keys": list(item.args.get("keys", []))}
        elif item.op == "mouse_abs":
            self.held_mouse = {"op": "mouse_abs", "x": item.args["x"], "y": item.args["y"],
                               "buttons": item.args.get("buttons", 0)}
        elif item.op == "mouse_rel":
            self.held_mouse = {"op": "mouse_rel", "x": self.held_mouse.get("x", 0.5),
                               "y": self.held_mouse.get("y", 0.5), "buttons": item.args.get("buttons", 0)}
        elif item.op == "release_all":
            self.held_kb = {"mods": 0, "keys": []}
            self.held_mouse["buttons"] = 0

    def _attempts(self, item: Item) -> int:
        retries = self.timing["max_retries"]
        if item.op == "stop":
            return 1 + max(retries, 6)
        if item.op in ("mouse_abs", "mouse_rel") and not item.critical:
            return 1 + min(retries, 1)  # a newer position is usually queued already
        if item.op == "ping":
            return 1
        return 1 + retries

    def _ack_timeout(self) -> float:
        with self._cv:
            base = self.timing["ack_timeout_ms"] / 1000.0
            samples = list(self.rtts)
        if len(samples) >= 5:
            ordered = sorted(samples)
            p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))] / 1000.0
            base = max(base, min(1.0, p95 * 2.5))
        return base

    def _wait_reply(self, frame: Frame, item: Item, sent_at: float, deadline: float,
                    first: bool) -> Tuple[str, str]:
        """Wait for the reply to one transmission. Returns (outcome, status);
        outcome is ok | dup | rejected | retry | timeout | abort."""
        transport, driver = self.transport, self.driver
        assert transport is not None and driver is not None
        while True:
            if (self._stop_pending and item.op != "stop") or self._agent_interrupted(item):
                return "abort", ""
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return "timeout", ""
            data = transport.recv(min(remaining, 0.05))
            if data is None:
                continue
            for reply in self._feed(driver, transport, data):
                if reply.key != frame.key:
                    self.counters["late"] += 1
                    if reply.info.get("killed"):
                        self.killed = True
                    continue
                now = time.monotonic()
                self.last_reply_at = now
                self.consecutive_fail = 0
                self.last_status = reply.status
                if first:
                    with self._cv:
                        self.rtts.append((now - sent_at) * 1000.0)
                if reply.info.get("killed"):
                    self.killed = True
                elif (item.op in HID_OPS or item.op == "ping") and reply.ok:
                    self.killed = False
                    self._stop_latched = False
                if reply.info.get("dup") and first:
                    return "dup", reply.status
                upper = reply.status.upper()
                if reply.info.get("seq_collision") or upper == "ERR_SEQ_COLLISION":
                    self.counters["rejected"] += 1
                    return "dup", reply.status
                if reply.ok:
                    self.counters["acked"] += 1
                    return "ok", reply.status
                self.counters["rejected"] += 1
                if upper.startswith(RETRY_STATUSES):
                    return "retry", reply.status
                return "rejected", reply.status

    def _exchange(self, frame: Frame, item: Item) -> Tuple[str, str]:
        transport = self.transport
        assert transport is not None
        attempts = self._attempts(item)
        timeout = self._ack_timeout()
        status = ""
        for attempt in range(attempts):
            # Linearize the final gate check with pause; never hold this lock while awaiting an ACK.
            with self._cv:
                if (self._stop_pending and item.op != "stop") or self._agent_interrupted(item):
                    return "abort", ""
                sent_at = time.monotonic()
                transport.send(frame.data)
            self.counters["sent"] += 1
            if attempt:
                self.counters["retransmits"] += 1
            if frame.key is None:
                return "ok", ""
            outcome, status = self._wait_reply(frame, item, sent_at, sent_at + timeout, attempt == 0)
            if outcome in ("ok", "dup", "abort"):
                return outcome, status
            if outcome == "rejected":
                if not self.killed:
                    self.publish({"t": "notice", "level": "error",
                                  "text": f"The ESP32 rejected {frame.op or item.op}: {status}"})
                return "rejected", status
            if outcome == "retry" and attempt + 1 < attempts and status.upper().startswith(BUSY_RETRY_STATUSES):
                with self._cv:
                    if not (self._stop_pending and item.op != "stop") and not self._agent_interrupted(item) and not self._halt:
                        self._cv.wait(timeout=min(timeout, BUSY_RETRY_BACKOFF_S))
        self.counters["lost"] += 1
        self.consecutive_fail += 1
        return "timeout", status

    def _publish(self) -> None:
        now = time.monotonic()
        snapshot = self.status()
        core = json.dumps({k: v for k, v in snapshot.items() if k not in ("counters", "rtt")},
                          sort_keys=True)
        if core != self._last_published or now - self._last_publish_at >= 1.0:
            self._last_published = core
            self._last_publish_at = now
            self.publish(snapshot)
