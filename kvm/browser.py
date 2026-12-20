"""Open the viewer as a chromeless app window (Edge or Chrome), with its own browser profile so
camera permission for the capture card is remembered."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import List, Optional


def _windows_candidates(name: str) -> List[Path]:
    roots = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
             os.environ.get("LOCALAPPDATA")]
    rel = {"edge": r"Microsoft\Edge\Application\msedge.exe",
           "chrome": r"Google\Chrome\Application\chrome.exe"}[name]
    paths = [Path(root) / rel for root in roots if root]
    try:
        import winreg

        exe = {"edge": "msedge.exe", "chrome": "chrome.exe"}[name]
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
                    value, _ = winreg.QueryValueEx(key, "")
                    paths.insert(0, Path(value))
            except OSError:
                continue
    except ImportError:
        pass
    return paths


def find_browser(preference: str = "auto") -> Optional[str]:
    order = {"auto": ["edge", "chrome"], "edge": ["edge", "chrome"], "chrome": ["chrome", "edge"]}.get(
        preference, [])
    for name in order:
        if os.name == "nt":
            for path in _windows_candidates(name):
                if path.is_file():
                    return str(path)
        else:
            names = {"edge": ["microsoft-edge", "microsoft-edge-stable"],
                     "chrome": ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]}[name]
            for exe in names:
                found = shutil.which(exe)
                if found:
                    return found
            if sys.platform == "darwin":
                app = {"edge": "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                       "chrome": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"}[name]
                if os.path.exists(app):
                    return app
    return None


def profile_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    # Own profile, separate from the original LocalKVM: its own window process, flags and grants.
    path = base / "LocalKVM-Agent" / "browser-profile"
    path.mkdir(parents=True, exist_ok=True)
    return path


def open_app_window(url: str, preference: str = "auto", debug_port: int = 0) -> str:
    """Open the UI. Returns a short description of what was launched.

    The window owns the capture card and relays frames to agents, so it must keep running when it
    is covered or minimised: background throttling is switched off. debug_port > 0 opens Chrome's
    DevTools protocol on 127.0.0.1 so CDP agents (browser-use cdp_url) can attach to this window.
    """
    exe = find_browser(preference) if preference != "default" else None
    if exe:
        args = [
            exe,
            f"--app={url}",
            f"--user-data-dir={profile_dir()}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,msEdgeSidebarV2,msUndersideButton",
            "--autoplay-policy=no-user-gesture-required",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            "--window-size=1320,860",
        ]
        if debug_port > 0:
            args.append(f"--remote-debugging-port={int(debug_port)}")
        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0)
        try:
            subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True, creationflags=flags)
            return f"app window ({Path(exe).name})"
        except OSError:
            pass
    webbrowser.open(url)
    return "default browser"
