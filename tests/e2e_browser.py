"""End-to-end run in a real Chrome: fake capture card (Chrome's fake camera) + fake ESP32 v2 over UDP.

python tests/e2e_browser.py [--out screenshots_dir]   (needs: pip install playwright, and Chrome)

Without Playwright the run is skipped with a message (exit code 0); under pytest the single test in
this file is skipped with the same reason. Everything uses a temp config on a free port and the fake
board on 127.0.0.1, never the real ESP32.
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import List, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from fake_esp32 import FakeEsp32, FakeEsp32Udp, names_from_map  # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # Playwright is optional: this is a manual browser run
    sync_playwright = None

MAP = HERE / "test_map.json"
CHECKS = []
SKIP_REASON = "playwright is not installed (py -m pip install playwright)"


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def wait_for(pred, timeout=4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def near(value, target, tolerance=40):
    return abs(value - target) <= tolerance


def main(argv: Optional[List[str]] = None) -> int:
    if sync_playwright is None:
        print(f"SKIP: {SKIP_REASON}. Nothing was run.")
        return 0
    from kvm.config import Config
    from kvm.server import App

    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path(tempfile.mkdtemp()) / "shots")
    parser.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium"))
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    CHECKS.clear()

    tmp = Path(tempfile.mkdtemp())
    map_copy = tmp / "map.json"  # the app may rewrite the map's "verified" flag: never touch the repo's
    map_copy.write_text(MAP.read_text(encoding="utf-8"), encoding="utf-8")
    device = FakeEsp32(names_from_map(MAP))
    udp = FakeEsp32Udp(device, delay_ms=1.0)
    udp.start()
    config = Config(tmp / "config.json")
    config.update({"udp_host": "127.0.0.1", "udp_port": udp.port, "map_file": str(map_copy), "firmware_dir": ""},
                  {"ping_ms": 500})
    port = free_port()
    app = App(config, port, keep_open=True)
    app.bind()
    app.start()
    threading.Thread(target=app.serve, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"

    def landed(clicks_before, events_before):
        """(x, y, button) of every click, or press, the board saw since the marks."""
        out = list(device.clicks[clicks_before:])
        out += [(x, y, mask) for kind, mask, x, y in device.button_events[events_before:] if kind == "press"]
        return out

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chrome, headless=True, args=[
            "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
            "--autoplay-policy=no-user-gesture-required"])
        # bypass_csp: Playwright's wait_for_function needs eval, which the app's CSP forbids.
        context = browser.new_context(viewport={"width": 1320, "height": 840}, device_scale_factor=1, bypass_csp=True)
        context.grant_permissions(["camera", "microphone", "clipboard-read", "clipboard-write"], origin=url[:-1])
        page = context.new_page()
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)

        page.wait_for_selector('#previewBox[data-state="live"]', timeout=15000)
        check("capture card preview goes live", True)
        page.wait_for_function("document.querySelector('#homeLink').dataset.state === 'up'", timeout=8000)
        check("ESP32 link shows connected", True)
        page.click("#testLink")
        page.wait_for_function("document.querySelector('#homeLinkText').textContent.startsWith('Replied in')", timeout=5000)
        check("Test link reports a reply time", True)
        check("link starts with a release-all", device.commands("release_all") != [])
        page.wait_for_timeout(300)
        page.screenshot(path=str(args.out / "01_home_light.png"))
        page.emulate_media(color_scheme="dark")
        page.wait_for_timeout(150)
        page.screenshot(path=str(args.out / "02_home_dark.png"))
        page.emulate_media(color_scheme="light")

        # --- session ---
        page.click("#connectBtn")
        page.wait_for_selector("#session:not([hidden])")
        page.wait_for_function("document.querySelector('#screen').videoWidth > 0")
        rect = page.evaluate("LKVM_TEST.contentRect()")
        cx, cy = rect["left"] + rect["width"] / 2, rect["top"] + rect["height"] / 2
        page.mouse.move(cx, cy)
        ok = wait_for(lambda: any(near(x, 16384) and near(y, 16384) for x, y in device.moves))
        check("pointer at the centre maps to the target's centre", ok, str(device.moves[-3:]))

        clicks_before, events_before = len(device.clicks), len(device.button_events)
        tx, ty = rect["left"] + rect["width"] * 0.25, rect["top"] + rect["height"] * 0.75
        page.mouse.move(tx, ty)
        page.mouse.down()
        page.mouse.up()
        wait_for(lambda: landed(clicks_before, events_before) and device.buttons == 0)
        hits = landed(clicks_before, events_before)
        check("click lands where it was made (25%, 75%)",
              len(hits) == 1 and near(hits[0][0], round(0.25 * 32767)) and near(hits[0][1], round(0.75 * 32767))
              and hits[0][2] == 1, str(hits))
        check("button released after the click", device.buttons == 0, str(device.button_events[events_before:]))
        check("a quick click is one MOUSE_CLICK, not press and release",
              len(device.clicks) == clicks_before + 1, str(device.button_events[events_before:]))

        clicks_before, events_before = len(device.clicks), len(device.button_events)
        page.mouse.click(tx, ty, button="right")
        wait_for(lambda: any(b == 2 for _, _, b in landed(clicks_before, events_before)))
        check("right click sends button 2", any(b == 2 for _, _, b in landed(clicks_before, events_before)))

        tally_live = page.evaluate("document.querySelector('#tally').dataset.live")
        check("tally line shows while the screen has focus", tally_live == "true", tally_live)

        mark = len(device.key_events)
        page.keyboard.press("a")
        wait_for(lambda: len(device.key_events) >= mark + 2)
        events = device.key_events[mark:]
        check("key a: press then release", events == [("press", 4), ("release", 4)], str(events))

        mark = len(device.key_events)
        page.keyboard.down("Shift")
        page.keyboard.press("KeyB")
        page.keyboard.up("Shift")
        wait_for(lambda: len(device.key_events) >= mark + 4)
        events = device.key_events[mark:]
        check("Shift+B: modifier, key, then release in reverse",
              events == [("press", 0xE1), ("press", 5), ("release", 5), ("release", 0xE1)], str(events))

        mark = len(device.key_events)
        page.keyboard.down("ControlLeft")
        page.keyboard.down("AltRight")
        page.keyboard.press("Digit0")
        page.keyboard.up("ControlLeft")
        page.keyboard.up("AltRight")
        wait_for(lambda: len(device.key_events) >= mark + 4)
        page.wait_for_timeout(100)
        events = device.key_events[mark:]
        check("AltGr (fake Ctrl + right Alt) sends right Alt only",
              ("press", 0xE0) not in events and ("press", 0xE6) in events and ("press", 0x27) in events, str(events))

        mark = len(device.key_events)
        page.keyboard.down("Control")
        page.wait_for_timeout(60)
        page.keyboard.press("c")
        page.keyboard.up("Control")
        wait_for(lambda: len(device.key_events) >= mark + 4)
        events = device.key_events[mark:]
        check("Ctrl+C keeps Ctrl (not mistaken for AltGr)",
              ("press", 0xE0) in events and ("press", 6) in events
              and events.index(("press", 0xE0)) < events.index(("press", 6)), str(events))

        wh_before = len(device.wheel)
        page.mouse.move(cx, cy)
        page.mouse.wheel(0, 300)
        wait_for(lambda: len(device.wheel) > wh_before)
        total = sum(device.wheel[wh_before:])
        check("wheel down 3 notches sends -3", total == -3, str(total))

        mark = len(device.key_events)
        page.click("#cadBtn")
        wait_for(lambda: ("press", 0x4C) in device.key_events[mark:])
        events = device.key_events[mark:]
        check("Ctrl+Alt+Del button", ("press", 0xE0) in events and ("press", 0xE2) in events
              and ("press", 0x4C) in events and events.index(("press", 0x4C)) > events.index(("press", 0xE2)),
              str(events))
        wait_for(lambda: not device.keys)
        check("Ctrl+Alt+Del is released again", device.keys == set(), str(device.keys))

        page.click("#keysBtn")
        page.wait_for_selector("#keysMenu:not([hidden])")
        page.screenshot(path=str(args.out / "04_keys_menu.png"))
        page.keyboard.press("Escape")

        page.click("#viewBtn")
        page.wait_for_selector("#viewMenu:not([hidden])")
        page.screenshot(path=str(args.out / "05_view_menu.png"))
        page.click('#viewMenu [data-value="native"]')
        page.wait_for_timeout(150)
        scale = page.evaluate("document.querySelector('#stage').dataset.scale")
        check("View > Original size applies", scale == "native", scale)
        page.click("#viewBtn")
        page.click('#viewMenu [data-value="fit"]')

        # type text
        mark = len(device.key_events)
        page.click("#typeBtn")
        page.wait_for_selector("#typeDialog[open]")
        page.fill("#typeText", "Hi")
        page.select_option("#typeLayout", "us")
        page.screenshot(path=str(args.out / "06_type_dialog.png"))
        page.click("#typeGo")
        wait_for(lambda: len(device.key_events) >= mark + 6)
        events = device.key_events[mark:mark + 6]
        check("Type text 'Hi' (US)",
              events == [("press", 0xE1), ("press", 0x0B), ("release", 0x0B), ("release", 0xE1),
                         ("press", 0x0C), ("release", 0x0C)], str(events))

        mark = len(device.key_events)
        page.click("#typeBtn")
        page.fill("#typeText", "aé^")
        page.select_option("#typeLayout", "fr")
        page.click("#typeGo")
        wait_for(lambda: len(device.key_events) >= mark + 8)
        events = device.key_events[mark:mark + 8]
        check("Type text 'aé^' (French AZERTY)",
              events == [("press", 0x14), ("release", 0x14), ("press", 0x1F), ("release", 0x1F),
                         ("press", 0xE6), ("press", 0x26), ("release", 0x26), ("release", 0xE6)], str(events))

        page.click("#statsBtn")
        page.wait_for_timeout(1200)
        page.screenshot(path=str(args.out / "03_session.png"))
        details = page.inner_text("#details")
        check("Details panel shows the link", "Reply time" in details and "Connected" in details, details[:200])
        page.click("#statsBtn")

        page.click("#settingsBtn")
        page.wait_for_selector("#settingsDialog[open]")
        page.wait_for_timeout(300)
        page.screenshot(path=str(args.out / "07_settings.png"))
        rows = page.inner_text("#mapTable")
        check("Settings lists the command map",
              all(token in rows for token in ("key_press", "0x10", "0x11", "0x20", "0x21", "0xFF")), rows)
        page.keyboard.press("Escape")

        page.click("#fullBtn")
        page.wait_for_timeout(400)
        fs = page.evaluate("!!document.fullscreenElement")
        check("Full screen engages", fs)
        page.wait_for_timeout(2600)
        tucked = page.evaluate("document.querySelector('#toolbar').dataset.tucked")
        check("toolbar tucks away in full screen", tucked == "true", tucked)
        page.screenshot(path=str(args.out / "08_fullscreen.png"))
        page.evaluate("document.exitFullscreen()")
        page.wait_for_timeout(300)

        # emergency stop
        page.click("#stopBtn")
        check("STOP reaches the ESP32", wait_for(lambda: device.commands("stop")))
        check("STOP latches the board and releases everything",
              device.killed and device.keys == set() and device.buttons == 0)
        mark = len(device.key_events)
        page.keyboard.press("x")
        page.wait_for_function("document.querySelector('#tbLink').dataset.state === 'killed'", timeout=5000)
        check("kill switch state shows in the toolbar", True)
        check("a latched board ignores the key", device.key_events[mark:] == [], str(device.key_events[mark:]))
        page.wait_for_timeout(300)
        page.screenshot(path=str(args.out / "09_after_stop.png"))
        device.reset()  # press the board's reset button

        # release on window blur
        before = device.release_all_count
        page.keyboard.down("Shift")
        page.evaluate("window.dispatchEvent(new Event('blur'))")
        check("window blur releases held keys", wait_for(lambda: device.release_all_count > before))
        page.keyboard.up("Shift")

        # unverified map: keyboard and mouse stay off and the home screen says why
        page.click("#endBtn")
        page.wait_for_selector("#home:not([hidden])")
        unverified = tmp / "unverified_map.json"
        unverified.write_text(json.dumps(dict(json.loads(MAP.read_text(encoding="utf-8")), verified=False)),
                              encoding="utf-8")
        token = page.evaluate("document.querySelector('meta[name=kvm-token]').content")
        page.evaluate("""async ([token, path]) => {
          await fetch('/api/config', {method: 'POST', headers: {'X-KVM-Token': token, 'Content-Type': 'application/json'},
            body: JSON.stringify({link: {map_file: path}})});
        }""", [token, str(unverified)])
        page.reload()
        page.wait_for_selector("#homeNote:not([hidden])", timeout=8000)
        note = page.inner_text("#homeNoteText")
        check("unconfirmed map: home explains keyboard and mouse are off", "Keyboard and mouse are off" in note, note)
        page.wait_for_selector('#previewBox[data-state="live"]', timeout=15000)
        page.screenshot(path=str(args.out / "10_home_map_unconfirmed.png"))
        count = len(device.commands())
        page.click("#connectBtn")
        page.keyboard.press("a")
        page.wait_for_timeout(400)
        hid_after = [n for n, _ in device.commands()[count:] if n not in ("ping",)]
        check("unconfirmed map sends no keys", hid_after == [], str(hid_after))
        page.set_viewport_size({"width": 760, "height": 560})
        page.wait_for_timeout(200)
        page.screenshot(path=str(args.out / "11_session_narrow.png"))

        real_errors = [e for e in errors if "favicon" not in e]
        check("no console errors", not real_errors, "; ".join(real_errors[:5]))
        check("the fake board saw no protocol misuse", device.violations == [], str(device.violations))
        browser.close()

    app.quit()
    udp.stop()
    shutil.rmtree(tmp, ignore_errors=True)
    failed = [c for c in CHECKS if not c[1]]
    print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed. Screenshots: {args.out}")
    return 1 if failed else 0


@unittest.skipIf(sync_playwright is None, SKIP_REASON)
class BrowserEndToEnd(unittest.TestCase):
    """Runs the whole browser session; skipped (not failed) where Playwright is missing."""

    def test_session(self):
        self.assertEqual(main([]), 0, [c for c in CHECKS if not c[1]])


if __name__ == "__main__":
    sys.exit(main())
