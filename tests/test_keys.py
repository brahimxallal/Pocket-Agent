"""kvm.keys: key names, combos, and text -> steps parity with ui/hid.js."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kvm import keys as K  # noqa: E402


class ComboTests(unittest.TestCase):
    def test_common_combos(self):
        self.assertEqual(K.parse_combo("ctrl+c"), (K.LCTRL, [0x06]))
        self.assertEqual(K.parse_combo("Control+Shift+Escape"), (K.LCTRL | K.LSHIFT, [0x29]))
        self.assertEqual(K.parse_combo("win+r"), (K.LGUI, [0x15]))
        self.assertEqual(K.parse_combo("alt+f4"), (K.LALT, [0x3D]))
        self.assertEqual(K.parse_combo("ctrl+alt+delete"), (K.LCTRL | K.LALT, [0x4C]))
        self.assertEqual(K.parse_combo("altgr+e"), (K.RALT, [0x08]))
        self.assertEqual(K.parse_combo("shift"), (K.LSHIFT, []))

    def test_dom_codes_and_playwright_names(self):
        self.assertEqual(K.parse_combo("KeyA"), (0, [0x04]))
        self.assertEqual(K.parse_combo("Digit1"), (0, [0x1E]))
        self.assertEqual(K.parse_combo("ArrowUp"), (0, [0x52]))
        self.assertEqual(K.parse_combo("Meta+ArrowDown"), (K.LGUI, [0x51]))
        self.assertEqual(K.parse_combo("ControlRight"), (K.RCTRL, []))
        self.assertEqual(K.parse_combo("page_down"), (0, [0x4E]))
        self.assertEqual(K.parse_combo("PageUp"), (0, [0x4B]))
        self.assertEqual(K.parse_combo("num7"), (0, [0x5F]))
        self.assertEqual(K.parse_combo("F13"), (0, [0x68]))

    def test_characters_use_us_positions(self):
        self.assertEqual(K.parse_combo("?"), (K.LSHIFT, [0x38]))
        self.assertEqual(K.parse_combo("ctrl++"), (K.LCTRL | K.LSHIFT, [0x2E]))
        self.assertEqual(K.parse_combo("+"), (K.LSHIFT, [0x2E]))
        self.assertEqual(K.parse_combo("-"), (0, [0x2D]))

    def test_sequences(self):
        self.assertEqual(K.parse_keys("ctrl+c ctrl+v"), [(K.LCTRL, [0x06]), (K.LCTRL, [0x19])])
        self.assertEqual(K.parse_keys(["enter", "tab"]), [(0, [0x28]), (0, [0x2B])])

    def test_errors_name_the_bad_part(self):
        with self.assertRaises(K.KeyNameError) as ctx:
            K.parse_combo("ctrl+bogus")
        self.assertIn("bogus", str(ctx.exception))
        for bad in ("", "ctrl+", "a+b+c+d+e+f+g"):
            with self.assertRaises(K.KeyNameError):
                K.parse_combo(bad)
        with self.assertRaises(K.KeyNameError):
            K.parse_keys(42)  # type: ignore[arg-type]

    def test_combo_name(self):
        self.assertEqual(K.combo_name(K.LCTRL | K.LALT, [0x4C]), "ctrl+alt+delete")
        self.assertEqual(K.combo_name(0, []), "(none)")


class TextTests(unittest.TestCase):
    def test_us_text(self):
        steps, skipped, typed = K.text_to_steps("Hi!\n", "us", "fast")
        self.assertEqual(typed, 4)
        self.assertEqual(skipped, [])
        presses = steps[::2]
        self.assertEqual(presses, [(K.LSHIFT, [0x0B], 6), (0, [0x0C], 6), (K.LSHIFT, [0x1E], 6), (0, [0x28], 6)])
        self.assertTrue(all(step == (0, [], 4) for step in steps[1::2]))

    def test_fr_dead_keys_and_skips(self):
        steps, skipped, typed = K.text_to_steps("â€✓", "fr", "normal")
        self.assertEqual(typed, 2)
        self.assertEqual(skipped, ["✓"])
        presses = steps[::2]
        self.assertEqual(presses[0], (0, [0x2F], 14))      # circumflex dead key
        self.assertEqual(presses[1], (0, [0x14], 14))      # then 'a' on the Q key
        self.assertEqual(presses[2], (K.RALT, [0x08], 14))  # € = AltGr+E

    def test_crlf_normalised(self):
        steps, _, typed = K.text_to_steps("a\r\nb\rc", "us")
        self.assertEqual(typed, 5)
        self.assertEqual([s[1] for s in steps[::2]], [[0x04], [0x28], [0x05], [0x28], [0x06]])


@unittest.skipIf(shutil.which("node") is None, "node is not installed")
class ParityWithHidJs(unittest.TestCase):
    """The Python port must produce exactly the steps of ui/hid.js."""

    SAMPLES = [
        ["Hello, World! 123 @#$%^&*()_+-=[]{}\\|;:'\",.<>/?`~\n\tend", "us", "normal"],
        ["Bonjour à tous : ça coûte 5 € — été, où, naïve, Ñandú, ¨~`²µ§°£¤", "fr", "fast"],
        ["Mixed ✓ ünïcödé → skipped", "us", "careful"],
        ["azerty AZERTY qwerty QWERTY mM!?;.:/", "fr", "normal"],
        ["", "us", "normal"],
        ["unknown layout", "de", "weird"],
    ]

    def test_same_steps_as_hid_js(self):
        script = (
            "const fs=require('fs'),vm=require('vm');"
            "const ctx={};ctx.globalThis=ctx;vm.createContext(ctx);"
            "vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);"
            "const S=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));"
            "process.stdout.write(JSON.stringify(S.map(([t,l,s])=>ctx.LKVM_HID.textToSteps(t,l,s))));"
        )
        with tempfile.TemporaryDirectory() as tmp:
            samples = Path(tmp) / "samples.json"
            samples.write_text(json.dumps(self.SAMPLES), encoding="utf-8")
            out = subprocess.run(["node", "-e", script, str(ROOT / "ui" / "hid.js"), str(samples)],
                                 capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
        expected = json.loads(out.stdout)
        for (text, layout, speed), js in zip(self.SAMPLES, expected):
            steps, skipped, typed = K.text_to_steps(text, layout, speed)
            with self.subTest(text=text, layout=layout):
                self.assertEqual([[m, k, h] for m, k, h in steps], js["steps"])
                self.assertEqual(skipped, js["skipped"])
                self.assertEqual(typed, js["chars"])


if __name__ == "__main__":
    unittest.main()


def test_layout_combo_resolver_keeps_legacy_and_us_behavior():
    combos = list(K._NAMES) + list(K.USAGE) + list(K.MOD) + ["ctrl+" + c for c in K.LAYOUTS["us"] if c.strip()]
    for combo in combos:
        try:
            expected = K.parse_combo(combo)
        except ValueError:
            continue
        assert K.parse_combo_for_layout(combo, "us") == expected
    assert K.parse_combo("ctrl+a") == (1, [4])
    assert K.parse_combo_for_layout("ctrl+a", "fr") == (1, [0x14])


def test_layout_combo_resolver_treats_letter_names_case_insensitively():
    # Legacy parse_combo reads ctrl+A as Ctrl+a (no Shift); the layout resolver must agree.
    assert K.parse_combo("ctrl+A") == K.parse_combo("ctrl+a")
    for letter in "aqzwm":
        assert (K.parse_combo_for_layout("ctrl+" + letter.upper(), "fr")
                == K.parse_combo_for_layout("ctrl+" + letter, "fr"))
