"""browser-use custom tools that drive the remote PC through LocalKVM Agent.

browser-use (Python >= 3.11, ``pip install browser-use``) is optional and imported only inside
:func:`build_tools`. Typical use::

    from agent_kit.browser_use_tools import CONSOLE_URL, SYSTEM_HINT, build_tools, recommended_browser_args
    tools = build_tools()  # privacy controls must be applied before importing browser_use
    from browser_use import Agent, BrowserProfile, BrowserSession

    session = BrowserSession(browser_profile=BrowserProfile(args=recommended_browser_args()))
    agent = Agent(task="Open " + CONSOLE_URL + " and ...", llm=llm, tools=tools,
                  browser_session=session, extend_system_message=SYSTEM_HINT)

Coordinates are PERCENT of the remote screen (``space="percent"``), the same units as the rulers
on the ``/agent`` console page that the agent looks at.

Note: annotations are deliberately real types (no ``from __future__ import annotations``):
browser-use builds each tool's parameter schema from them.
"""

import asyncio
import inspect
import json
import sys
import threading
import uuid
import os
from typing import Any, Callable, Dict, List, Mapping, Optional

from .kvm_client import DEFAULT_URL, ENV_URL, LocalKVMClient, LocalKVMError
from .observation import capture_observation, observation_error, observation_options

__all__ = [
    "CONSOLE_URL",
    "SYSTEM_HINT",
    "build_tools",
    "console_url",
    "describe_error",
    "recommended_browser_args",
    "enforce_privacy_controls",
]


def enforce_privacy_controls() -> None:
    """Set controls before import; a prior unsafe import cannot be repaired retroactively."""
    names = ("ANONYMIZED_TELEMETRY", "BROWSER_USE_CLOUD_SYNC")
    imported = any(value is not None and (name == "browser_use" or name.startswith("browser_use."))
                   for name, value in sys.modules.copy().items())
    if imported and any(os.environ.get(name, "").lower() != "false" for name in names):
        raise RuntimeError("browser_use was already imported without privacy controls off; restart the process")
    for name in names:
        os.environ[name] = "false"


def _env_base_url() -> str:
    return LocalKVMClient(base_url=os.environ.get(ENV_URL) or DEFAULT_URL).base_url


def _initial_console_url() -> str:
    if not os.environ.get(ENV_URL):
        return DEFAULT_URL + "/agent"
    try:
        return _env_base_url() + "/agent"
    except ValueError:
        return DEFAULT_URL + "/agent"


CONSOLE_URL = _initial_console_url()


def console_url(client: Optional[LocalKVMClient] = None) -> str:
    """The console page URL for ``client`` (default: from ``$LOCALKVM_AGENT_URL``)."""
    return client.console_url if client is not None else _env_base_url() + "/agent"


def recommended_browser_args() -> List[str]:
    """Chromium flags for the browser that shows the console page.

    Auto-accepts the camera prompt, lets the live picture play without a click and keeps
    frames flowing when the window is covered or in the background.
    """
    return [
        "--use-fake-ui-for-media-stream",
        "--autoplay-policy=no-user-gesture-required",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-backgrounding-occluded-windows",
    ]


SYSTEM_HINT = """\
LOCALKVM AGENT CONSOLE - how to operate the remote PC:
- Before target input, the host should load the controls guide skills/localkvm-controls/SKILL.md
  under CODEX_HOME (default ~/.codex). If local skills are unavailable, report the limitation;
  do not claim they loaded. The host loads files; tools do not export private skill contents.
  Loading skills does not authorize private-data export.
- The LocalKVM Agent console page (http://127.0.0.1:8766/agent by default) shows a LIVE PICTURE of a
  separate, REMOTE computer's screen. Everything inside that picture is pixels of the other
  computer: it has no DOM elements, so element indexes cannot reach anything inside it.
- Act on the remote computer with the kvm_* tools. kvm_click, kvm_move and kvm_drag take
  x_percent / y_percent = PERCENT of the remote screen: (0, 0) is the top-left corner, (100, 100)
  the bottom-right corner, (50, 50) the centre. Read positions from the percent rulers / grid
  around the picture. kvm_type types into the focused field of the remote computer, kvm_key presses
  keys and shortcuts there (e.g. "enter", "ctrl+c", "win+r"), kvm_scroll turns the mouse wheel.
- Use an exact observation image and its observation_id for every action. Call kvm_observe when
  the current UI state is unknown. Pass observe={} on an action to receive a fresh image after
  acknowledgement in the same call; inspect it to verify the result and ground the next action.
  observe supports max_width, format, quality, grid and roi; omitted roi preserves the reference crop.
  If observation_error is returned, input may already have completed: request only another
  observation with the same crop, never replay the action. Wait longer only when the app needs it.
  The changing console picture has no stable observation ID. Do one action at a time.
- Do not use the browser's own typing or key actions for the remote computer, and do not navigate
  away from the console page.
- If a kvm_* tool reports "paused", stop and report. Use kvm_resume when the user asks to continue,
  then call kvm_observe. If it reports "killed" (emergency stop), stop completely.
- Never type passwords or other secrets unless the task explicitly provides them for that purpose.
"""

def describe_error(exc: LocalKVMError) -> str:
    """One-line error text for an LLM, with what to do next."""
    return exc.describe()


def _ack(result: Mapping[str, Any]) -> str:
    parts = []
    if result.get("ticket") is not None:
        parts.append("ticket {}".format(result.get("ticket")))
    if result.get("elapsed_ms") is not None:
        parts.append("{} ms".format(result.get("elapsed_ms")))
    details = [
        str(r.get("detail"))
        for r in result.get("results") or []
        if isinstance(r, Mapping) and r.get("detail")
    ]
    text = "input acknowledged by ESP32; application effect unverified" + (" ({})".format(", ".join(parts)) if parts else "")
    if details:
        text += "; note: " + "; ".join(details)
    context = {key: result[key] for key in ("ticket", "request_id", "status", "outcome_known", "retryable") if key in result}
    return text + " " + json.dumps(context, sort_keys=True) + ". Call kvm_observe to check the effect once the application settles."


def _status_text(st: Mapping[str, Any]) -> str:
    link = st.get("link") or {}
    screen = st.get("screen") or {}
    agent = st.get("agent") or {}
    if screen.get("available"):
        screen_text = "{}x{} (frame {} s old)".format(screen.get("width"), screen.get("height"), screen.get("age_s"))
    else:
        screen_text = "no picture (open the LocalKVM Agent window)"
    if agent.get("paused"):
        agent_text = "PAUSED by the operator ({}) - stop and wait".format(agent.get("reason") or "no reason given")
    else:
        agent_text = "running"
    return "link: {} ({}, keyboard/mouse {}{}); screen: {}; agent: {}".format(
        link.get("text") or "?",
        link.get("state") or "?",
        "on" if link.get("hid") else "OFF",
        ", KILL SWITCH ON" if link.get("killed") else "",
        screen_text,
        agent_text,
    )


def build_tools(client: Optional[LocalKVMClient] = None, tools: Any = None, *, legacy: bool = False) -> Any:
    """Register the kvm_* tools on a browser-use ``Tools`` object and return it.

    Args:
        client: the :class:`LocalKVMClient` to use (default: ``LocalKVMClient()``).
        tools: an existing ``browser_use.Tools`` to extend (default: a new ``Tools()``).

    Raises:
        ImportError: browser-use is not installed.
    """
    enforce_privacy_controls()
    try:
        from browser_use import ActionResult, Tools
    except ImportError as exc:
        raise ImportError(
            "agent_kit.browser_use_tools needs the browser-use library (Python >= 3.11): "
            "pip install browser-use"
        ) from exc

    kvm = client if client is not None else LocalKVMClient()
    registry = tools if tools is not None else Tools()
    observations = {}
    cancelled = threading.Event()
    action_lock = asyncio.Lock()
    if not legacy:
        fields = getattr(ActionResult, "model_fields", {})
        if "images" not in fields and "images" not in inspect.signature(ActionResult).parameters:
            raise RuntimeError("this browser-use version cannot attach observation images; upgrade before use")

    async def run(label: str, fn: Callable[..., Dict[str, Any]], *args: Any, **kwargs: Any) -> Any:
        observation_id = kwargs.pop("observation_id", None)
        request_id = kwargs.pop("request_id", None)
        observe = kwargs.pop("observe", None)
        try:
            if observe is not None and legacy:
                raise ValueError("observe requires observation-aware mode")
            if fn != kvm.release:
                if cancelled.is_set():
                    return ActionResult(error="LocalKVM session cancelled; no further actions are permitted")
                if not legacy and fn != kvm.resume:
                    shot = observations.get(observation_id)
                    if shot is None:
                        return ActionResult(error="Call kvm_observe and supply the observation_id of that exact image")
                    kwargs.update(control_epoch=shot.control_epoch, observation_id=shot.observation_id,
                                  request_id=request_id or uuid.uuid4().hex)
                    if observe is not None:
                        observe = observation_options(observe, shot)
                if action_lock.locked():
                    return ActionResult(error="Another action is executing; inspect its ticket/request before continuing")
                async with action_lock:
                    if cancelled.is_set():
                        return ActionResult(error="LocalKVM session cancelled")
                    result = await asyncio.to_thread(fn, *args, **kwargs)
                    if observe is not None:
                        action = dict(result)
                        action.setdefault("request_id", kwargs.get("request_id"))
                        combined = {"action": action}
                        images = None
                        try:
                            if (action.get("ok") is not True or action.get("status") != "done" or
                                    action.get("outcome_known") is False or action.get("input_acknowledged") is False):
                                raise LocalKVMError("action_unconfirmed", "input is not confirmed complete; inspect its ticket/request")
                            after = await asyncio.to_thread(capture_observation, kvm, observe, shot, cancelled)
                            observations[after.observation_id] = after
                            while len(observations) > 32:
                                del observations[next(iter(observations))]
                            combined["observation"] = after.metadata()
                            images = [{"name": "observation." + ("png" if after.mime == "image/png" else "jpg"),
                                       "data": after.base64()}]
                        except Exception as exc:
                            # Preserve completed input even if capture fails; cancellation still propagates.
                            combined["observation_error"] = observation_error(exc)
                        text = json.dumps(combined, separators=(",", ":"))
                        return ActionResult(extracted_content=text, long_term_memory=text, images=images)
            else:
                result = await asyncio.to_thread(fn, *args, **kwargs)
        except asyncio.CancelledError:
            cancelled.set()
            try:
                await asyncio.shield(asyncio.to_thread(kvm.release))
            except Exception:
                pass
            raise
        except LocalKVMError as exc:
            return ActionResult(error=describe_error(exc))
        except (TypeError, ValueError) as exc:
            return ActionResult(error="LocalKVM: bad arguments: {}".format(exc))
        if fn == kvm.resume:
            observations.clear()
            text = "agent resumed; call kvm_observe before acting. " + _status_text(result)
        elif fn == kvm.release:
            text = label + "; priority cleanup queued. Physical release is not confirmed. " + json.dumps(result, sort_keys=True)
        else:
            text = "{}: {}".format(label, _ack(result))
        return ActionResult(extracted_content=text, long_term_memory=text)

    @registry.action(
        "LocalKVM: read the state of the REMOTE PC link - whether its keyboard/mouse link is up, the "
        "remote screen size, and whether the human operator paused the agent. Call it before starting "
        "and whenever another kvm_ tool fails."
    )
    async def kvm_status() -> ActionResult:
        try:
            st = await asyncio.to_thread(kvm.status)
        except LocalKVMError as exc:
            return ActionResult(error=describe_error(exc))
        text = _status_text(st)
        return ActionResult(extracted_content=text, long_term_memory=text)

    @registry.action(
        "LocalKVM: click on the REMOTE PC shown in the live picture of the console page. "
        "x_percent / y_percent are PERCENT of the remote screen: 0,0 = top-left corner, 100,100 = "
        "bottom-right corner, 50,50 = centre (read them from the percent rulers/grid around the picture). "
        "button: left, right or middle. double=true for a double-click. Look at the picture before "
        "clicking; set observe={} to return a fresh image afterward and check what happened."
    )
    async def kvm_click(x_percent: float, y_percent: float, button: str = "left", double: bool = False, observation_id: Optional[str] = None, request_id: Optional[str] = None, observe: Optional[Dict[str, Any]] = None) -> ActionResult:
        label = "{}{} click at {:.1f}%, {:.1f}%".format("double " if double else "", button, x_percent, y_percent)
        return await run(
            label, kvm.click, x_percent, y_percent, button=button, count=2 if double else 1, space="percent", observation_id=observation_id, request_id=request_id, observe=observe
        )

    @registry.action(
        "LocalKVM: move the REMOTE PC's mouse pointer without clicking (to hover a menu or tooltip, or to "
        "choose where kvm_scroll scrolls). x_percent / y_percent are PERCENT of the remote screen "
        "(0,0 top-left, 100,100 bottom-right). Set observe={} to check a fresh image afterward."
    )
    async def kvm_move(x_percent: float, y_percent: float, observation_id: Optional[str] = None, request_id: Optional[str] = None, observe: Optional[Dict[str, Any]] = None) -> ActionResult:
        label = "pointer moved to {:.1f}%, {:.1f}%".format(x_percent, y_percent)
        return await run(label, kvm.move, x_percent, y_percent, space="percent", observation_id=observation_id, request_id=request_id, observe=observe)

    @registry.action(
        "LocalKVM: drag with the left mouse button on the REMOTE PC: press at the 'from' point, move to "
        "the 'to' point, release (select text, move a window, drag a slider or a file). All values are "
        "PERCENT of the remote screen (0,0 top-left, 100,100 bottom-right). Set observe={} to check "
        "a fresh image afterward."
    )
    async def kvm_drag(
        from_x_percent: float, from_y_percent: float, to_x_percent: float, to_y_percent: float,
        observation_id: Optional[str] = None, request_id: Optional[str] = None, observe: Optional[Dict[str, Any]] = None
    ) -> ActionResult:
        label = "dragged from {:.1f}%, {:.1f}% to {:.1f}%, {:.1f}%".format(
            from_x_percent, from_y_percent, to_x_percent, to_y_percent
        )
        return await run(
            label, kvm.drag, from_x_percent, from_y_percent, to_x_percent, to_y_percent, space="percent", observation_id=observation_id, request_id=request_id, observe=observe
        )

    @registry.action(
        "LocalKVM: turn the mouse wheel on the REMOTE PC where its pointer is (use kvm_move first to put "
        "the pointer over the area to scroll). direction: 'up' or 'down'. amount: wheel notches 1..50 "
        "(3 is a few lines). Set observe={} to check a fresh image afterward."
    )
    async def kvm_scroll(direction: str = "down", amount: int = 3, observation_id: Optional[str] = None, request_id: Optional[str] = None, observe: Optional[Dict[str, Any]] = None) -> ActionResult:
        label = "scrolled {} {} notch(es)".format(direction, amount)
        return await run(label, kvm.scroll, direction=direction, amount=amount, space="percent", observation_id=observation_id, request_id=request_id, observe=observe)

    @registry.action(
        "LocalKVM: type text on the REMOTE PC's keyboard, into whatever has focus there (click the field "
        "with kvm_click first). press_enter=true presses Enter afterwards. Use this, not the browser's "
        "own input action, for anything typed on the remote PC. Set observe={} to check a fresh image "
        "afterward."
    )
    async def kvm_type(text: str, press_enter: bool = False, observation_id: Optional[str] = None, request_id: Optional[str] = None, observe: Optional[Dict[str, Any]] = None) -> ActionResult:
        steps: List[Dict[str, Any]] = [{"type": "type", "text": text}]
        if press_enter:
            steps.append({"type": "key", "keys": "enter"})
        # The typed text is not echoed back: it may be private data of the remote PC.
        label = "typed {} character(s){}".format(len(text), " and pressed Enter" if press_enter else "")
        return await run(label, kvm.actions, steps, observation_id=observation_id, request_id=request_id, observe=observe)

    @registry.action(
        "LocalKVM: press one key or shortcut on the REMOTE PC, e.g. 'enter', 'esc', 'tab', 'backspace', "
        "'ctrl+c', 'ctrl+v', 'ctrl+a', 'alt+tab', 'alt+f4', 'win', 'win+r', 'win+e', 'ctrl+shift+esc', "
        "'f5', 'up', 'pagedown'. Keys joined with '+' are held together. One shortcut per call. Set "
        "observe={} to check a fresh image afterward."
    )
    async def kvm_key(keys: str, observation_id: Optional[str] = None, request_id: Optional[str] = None, observe: Optional[Dict[str, Any]] = None) -> ActionResult:
        return await run("pressed {}".format(keys), kvm.key, keys, observation_id=observation_id, request_id=request_id, observe=observe)

    @registry.action(
        "LocalKVM: request priority release of every key and mouse button on the REMOTE PC. Use it "
        "when something seems stuck. Returns after queueing cleanup; physical release is not confirmed."
    )
    async def kvm_release_all() -> ActionResult:
        return await run("release requested", kvm.release)

    @registry.action("LocalKVM: resume a paused agent when the user asks to continue. Call kvm_observe afterward before sending input.")
    async def kvm_resume() -> ActionResult:
        return await run("resumed agent", kvm.resume)

    @registry.action("LocalKVM: observe the exact REMOTE PC image used for the next action. Returns an image and its observation_id. Use that ID on every action; do not substitute the changing console picture.")
    async def kvm_observe(max_width: int = 1280, roi: Optional[List[int]] = None,
                          format: str = "jpeg", quality: float = 0.85) -> ActionResult:
        try:
            options = {"max_width": max_width, "format": format, "quality": quality}
            if roi is not None:
                options["roi"] = roi
            options = observation_options(options)
            if legacy:
                shot = await asyncio.to_thread(kvm.screenshot, fresh=True, **options)
            else:
                shot = await asyncio.to_thread(capture_observation, kvm, options)
            if shot.observation_id:
                observations[shot.observation_id] = shot
                while len(observations) > 32:
                    del observations[next(iter(observations))]
            metadata = json.dumps(shot.metadata(), separators=(",", ":"))
            # Official browser-use ActionResult.images is consumed as multimodal image content.
            return ActionResult(extracted_content=metadata, long_term_memory=metadata,
                                images=[{"name": "observation." + ("png" if shot.mime == "image/png" else "jpg"), "data": shot.base64()}])
        except LocalKVMError as exc:
            return ActionResult(error=describe_error(exc))
        except (TypeError, ValueError) as exc:
            return ActionResult(error="LocalKVM: bad observation arguments: {}".format(exc))

    @registry.action("LocalKVM: inspect a ticket after timeout; do not replay an uncertain action.")
    async def kvm_ticket_status(ticket: int) -> ActionResult:
        try:
            result = await asyncio.to_thread(kvm.ticket, ticket)
            return ActionResult(extracted_content=json.dumps(result, sort_keys=True))
        except LocalKVMError as exc:
            return ActionResult(error=describe_error(exc))

    @registry.action("LocalKVM: inspect a request_id after timeout without repeating the action.")
    async def kvm_request_status(request_id: str) -> ActionResult:
        try:
            result = await asyncio.to_thread(kvm.request_status, request_id)
            return ActionResult(extracted_content=json.dumps(result, sort_keys=True))
        except LocalKVMError as exc:
            return ActionResult(error=describe_error(exc))

    @registry.action("LocalKVM: immediately cancel this session and request priority release of held input. "
                     "Further actions are refused; physical release is not confirmed by this response.")
    async def kvm_cancel() -> ActionResult:
        cancelled.set()
        return await run("session cancelled; release requested", kvm.release)

    return registry
