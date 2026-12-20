"""Start the LocalKVM Agent helper and open the viewer window."""

from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import sys
import urllib.request
from pathlib import Path
from typing import List, Optional

from . import APP_NAME, DEFAULT_PORT, DISPLAY_NAME, __version__
from .agent import load_or_create_token, token_path
from .browser import open_app_window
from .config import APP_DIR, Config
from .server import App

log = logging.getLogger("localkvm")


def _setup_logging(level: str) -> Path:
    log_dir = APP_DIR / "logs"
    try:
        log_dir.mkdir(exist_ok=True)
    except OSError:
        log_dir = Path(os.environ.get("TEMP", "/tmp"))
    path = log_dir / "localkvm-agent.log"
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3,
                                                   encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger("localkvm")
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.addHandler(handler)
    if sys.stderr is not None and getattr(sys.stderr, "write", None):
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        root.addHandler(console)
    return path


def _alert(message: str) -> None:
    """Show an error even when started with pythonw (no console)."""
    log.error(message)
    if os.name == "nt" and (sys.stderr is None or "pythonw" in Path(sys.executable).name.lower()):
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, DISPLAY_NAME, 0x10)
            return
        except Exception:
            pass
    print(message, file=sys.stderr if sys.stderr else sys.stdout)


def _existing_instance(port: int) -> bool:
    """True only for another LocalKVM Agent (never the original LocalKVM on its own port)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/hello", timeout=1.5) as response:
            return json.loads(response.read().decode("utf-8")).get("app") == APP_NAME
    except (OSError, ValueError):
        return False


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog=APP_NAME,
                                     description="Local KVM viewer and AI-agent bridge for a capture card + ESP32.")
    parser.add_argument("--port", type=int, help=f"Local port (default from config.json, {DEFAULT_PORT})")
    parser.add_argument("--config", help="Path of the config.json to use (default: next to the app)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a window")
    parser.add_argument("--keep-open", action="store_true", help="Keep running after the window closes")
    parser.add_argument("--browser", choices=["auto", "edge", "chrome", "default"], help="Which browser to use")
    parser.add_argument("--remote-debugging-port", type=int, default=0,
                        help="Open the app window with Chrome DevTools on 127.0.0.1:PORT (for CDP agents)")
    parser.add_argument("--print-agent-token", action="store_true",
                        help="Print the agent API token (creating it if needed) and exit")
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = parser.parse_args(argv)

    if sys.version_info < (3, 8):
        _alert(f"{DISPLAY_NAME} needs Python 3.8 or newer.")
        return 1
    config = Config(Path(args.config).resolve()) if args.config else Config()
    if args.print_agent_token:
        print(load_or_create_token(token_path(config.path)))
        return 0
    log_path = _setup_logging(args.log_level)
    if config.load_error:
        log.warning(config.load_error)
    port = args.port or int(config.data.get("port", DEFAULT_PORT))
    browser = args.browser or config.data.get("browser", "auto")
    debug_port = max(0, int(args.remote_debugging_port or 0))
    app = App(config, port, keep_open=args.keep_open or args.no_browser)
    try:
        app.bind()
    except OSError:
        if _existing_instance(port):
            log.info("%s is already running on port %s: opening its window.", DISPLAY_NAME, port)
            if not args.no_browser:
                open_app_window(app.url, browser, debug_port)
            return 0
        _alert(f"Port {port} on this PC is used by another program.\n\n"
               f"Start {DISPLAY_NAME} with another port, for example:  LocalKVM.bat --port {port + 1}")
        return 1
    app.start()
    log.info("%s %s on %s (agent console %sagent, log: %s)", DISPLAY_NAME, __version__, app.url,
             app.url, log_path)
    if not args.no_browser:
        log.info("Opened the %s.", open_app_window(app.url, browser, debug_port))
    try:
        app.serve()
    except KeyboardInterrupt:
        pass
    log.info("Stopped.")
    return 0
