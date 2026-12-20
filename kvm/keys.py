"""Key names, key combos and text -> key steps for the agent API.

The tables mirror ui/hid.js exactly (DOM KeyboardEvent.code -> USB HID usage, page 0x07; the US
and French AZERTY text layouts with dead keys), so text typed by an agent and text typed from the
viewer's "Type text" dialog produce the same key steps.

A step is (mods, [usages], hold_ms): a full keyboard report held for hold_ms.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple, Union

Step = Tuple[int, List[int], int]

# ---- DOM code -> HID usage (hid.js USAGE) ------------------------------------------------------
USAGE: Dict[str, int] = {
    "Enter": 0x28, "Escape": 0x29, "Backspace": 0x2A, "Tab": 0x2B, "Space": 0x2C, "Minus": 0x2D,
    "Equal": 0x2E, "BracketLeft": 0x2F, "BracketRight": 0x30, "Backslash": 0x31, "IntlHash": 0x32,
    "Semicolon": 0x33, "Quote": 0x34, "Backquote": 0x35, "Comma": 0x36, "Period": 0x37,
    "Slash": 0x38, "CapsLock": 0x39, "PrintScreen": 0x46, "ScrollLock": 0x47, "Pause": 0x48,
    "Insert": 0x49, "Home": 0x4A, "PageUp": 0x4B, "Delete": 0x4C, "End": 0x4D, "PageDown": 0x4E,
    "ArrowRight": 0x4F, "ArrowLeft": 0x50, "ArrowDown": 0x51, "ArrowUp": 0x52, "NumLock": 0x53,
    "NumpadDivide": 0x54, "NumpadMultiply": 0x55, "NumpadSubtract": 0x56, "NumpadAdd": 0x57,
    "NumpadEnter": 0x58, "Numpad0": 0x62, "NumpadDecimal": 0x63, "IntlBackslash": 0x64,
    "ContextMenu": 0x65, "Power": 0x66, "NumpadEqual": 0x67, "Help": 0x75, "NumpadComma": 0x85,
    "IntlRo": 0x87, "KanaMode": 0x88, "IntlYen": 0x89, "Convert": 0x8A, "NonConvert": 0x8B,
    "Lang1": 0x90, "Lang2": 0x91,
}
for _i in range(26):
    USAGE["Key" + chr(65 + _i)] = 0x04 + _i
for _i in range(1, 10):
    USAGE[f"Digit{_i}"] = 0x1E + _i - 1
USAGE["Digit0"] = 0x27
for _i in range(1, 13):
    USAGE[f"F{_i}"] = 0x3A + _i - 1
for _i in range(13, 25):
    USAGE[f"F{_i}"] = 0x68 + _i - 13
for _i in range(1, 10):
    USAGE[f"Numpad{_i}"] = 0x59 + _i - 1

MOD: Dict[str, int] = {
    "ControlLeft": 0x01, "ShiftLeft": 0x02, "AltLeft": 0x04, "MetaLeft": 0x08,
    "ControlRight": 0x10, "ShiftRight": 0x20, "AltRight": 0x40, "MetaRight": 0x80,
}
LCTRL, LSHIFT, LALT, LGUI, RCTRL, RSHIFT, RALT, RGUI = 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80

# ---- friendly key names -> DOM code (lower-case keys) -------------------------------------------
_NAMES: Dict[str, str] = {
    # modifiers
    "ctrl": "ControlLeft", "control": "ControlLeft", "ctl": "ControlLeft", "lctrl": "ControlLeft",
    "lcontrol": "ControlLeft", "rctrl": "ControlRight", "rcontrol": "ControlRight",
    "shift": "ShiftLeft", "lshift": "ShiftLeft", "rshift": "ShiftRight",
    "alt": "AltLeft", "lalt": "AltLeft", "option": "AltLeft", "opt": "AltLeft",
    "altgr": "AltRight", "ralt": "AltRight", "altgraph": "AltRight",
    "win": "MetaLeft", "windows": "MetaLeft", "meta": "MetaLeft", "cmd": "MetaLeft",
    "command": "MetaLeft", "super": "MetaLeft", "gui": "MetaLeft", "os": "MetaLeft",
    "lwin": "MetaLeft", "lmeta": "MetaLeft", "start": "MetaLeft",
    "rwin": "MetaRight", "rmeta": "MetaRight", "rcmd": "MetaRight",
    # editing and navigation
    "enter": "Enter", "return": "Enter", "esc": "Escape", "escape": "Escape", "tab": "Tab",
    "space": "Space", "spacebar": "Space", "backspace": "Backspace", "back": "Backspace",
    "bksp": "Backspace", "delete": "Delete", "del": "Delete", "insert": "Insert", "ins": "Insert",
    "home": "Home", "end": "End", "pageup": "PageUp", "pgup": "PageUp", "prior": "PageUp",
    "pagedown": "PageDown", "pgdn": "PageDown", "pgdown": "PageDown", "next": "PageDown",
    "up": "ArrowUp", "arrowup": "ArrowUp", "down": "ArrowDown", "arrowdown": "ArrowDown",
    "left": "ArrowLeft", "arrowleft": "ArrowLeft", "right": "ArrowRight", "arrowright": "ArrowRight",
    "capslock": "CapsLock", "caps": "CapsLock", "printscreen": "PrintScreen", "prtsc": "PrintScreen",
    "prtscn": "PrintScreen", "print": "PrintScreen", "snapshot": "PrintScreen",
    "scrolllock": "ScrollLock", "pause": "Pause", "break": "Pause", "numlock": "NumLock",
    "menu": "ContextMenu", "apps": "ContextMenu", "contextmenu": "ContextMenu",
    "application": "ContextMenu",
    # punctuation by name (US key positions)
    "minus": "Minus", "dash": "Minus", "hyphen": "Minus", "equal": "Equal", "equals": "Equal",
    "bracketleft": "BracketLeft", "lbracket": "BracketLeft", "bracketright": "BracketRight",
    "rbracket": "BracketRight", "backslash": "Backslash", "semicolon": "Semicolon",
    "quote": "Quote", "apostrophe": "Quote", "backquote": "Backquote", "backtick": "Backquote",
    "grave": "Backquote", "comma": "Comma", "period": "Period", "dot": "Period", "slash": "Slash",
    "intlbackslash": "IntlBackslash", "intlro": "IntlRo", "intlyen": "IntlYen",
    "intlhash": "IntlHash",
    # numpad
    "numenter": "NumpadEnter", "numpadenter": "NumpadEnter", "numadd": "NumpadAdd",
    "numplus": "NumpadAdd", "numpadadd": "NumpadAdd", "numsubtract": "NumpadSubtract",
    "numminus": "NumpadSubtract", "numpadsubtract": "NumpadSubtract",
    "nummultiply": "NumpadMultiply", "numstar": "NumpadMultiply",
    "numpadmultiply": "NumpadMultiply", "numdivide": "NumpadDivide", "numslash": "NumpadDivide",
    "numpaddivide": "NumpadDivide", "numdecimal": "NumpadDecimal", "numdot": "NumpadDecimal",
    "numpaddecimal": "NumpadDecimal",
}
for _i in range(26):
    _NAMES[chr(97 + _i)] = "Key" + chr(65 + _i)
for _i in range(10):
    _NAMES[str(_i)] = f"Digit{_i}"
    _NAMES[f"num{_i}"] = f"Numpad{_i}"
    _NAMES[f"numpad{_i}"] = f"Numpad{_i}"
for _i in range(1, 25):
    _NAMES[f"f{_i}"] = f"F{_i}"
_CODES_LOWER: Dict[str, str] = {code.lower(): code for code in list(USAGE) + list(MOD)}
_CODES_LOWER.update({"osleft": "MetaLeft", "osright": "MetaRight"})


# ---- text layouts (hid.js LAYOUTS) --------------------------------------------------------------
Entry = Tuple[str, int, int]                       # (code, shift, altgr)
Layout = Dict[str, Union[Entry, Tuple[Entry, Entry]]]  # a 2-tuple of entries = dead key + letter


def _base(layout: Dict) -> Dict:
    for i in range(26):
        lower = chr(97 + i)
        layout.setdefault(lower, ("Key" + lower.upper(), 0, 0))
        layout.setdefault(lower.upper(), ("Key" + lower.upper(), 1, 0))
    layout[" "] = ("Space", 0, 0)
    layout["\n"] = ("Enter", 0, 0)
    layout["\t"] = ("Tab", 0, 0)
    return layout


def _us() -> Dict:
    us: Dict = _base({})
    for i, c in enumerate("1234567890"):
        us[c] = (f"Digit{c}", 0, 0)
        us["!@#$%^&*()"[i]] = (f"Digit{c}", 1, 0)
    for a, b, code in (("-", "_", "Minus"), ("=", "+", "Equal"), ("[", "{", "BracketLeft"),
                       ("]", "}", "BracketRight"), ("\\", "|", "Backslash"), (";", ":", "Semicolon"),
                       ("'", '"', "Quote"), ("`", "~", "Backquote"), (",", "<", "Comma"),
                       (".", ">", "Period"), ("/", "?", "Slash")):
        us[a] = (code, 0, 0)
        us[b] = (code, 1, 0)
    return us


def _fr() -> Dict:
    fr: Dict = {}
    letters = {"a": "KeyQ", "z": "KeyW", "q": "KeyA", "w": "KeyZ", "m": "Semicolon"}
    for i in range(26):
        c = chr(97 + i)
        code = letters.get(c, "Key" + c.upper())
        fr[c] = (code, 0, 0)
        fr[c.upper()] = (code, 1, 0)
    _base(fr)
    row = [("&", "1", None), ("é", "2", "~"), ('"', "3", "#"), ("'", "4", "{"), ("(", "5", "["),
           ("-", "6", "|"), ("è", "7", "`"), ("_", "8", "\\"), ("ç", "9", "^"), ("à", "0", "@")]
    for i, (plain, shifted, altgr) in enumerate(row):
        code = f"Digit{(i + 1) % 10}"
        fr[plain] = (code, 0, 0)
        fr[shifted] = (code, 1, 0)
        if altgr and altgr not in ("~", "`"):  # ~ and ` are dead keys
            fr[altgr] = (code, 0, 1)
    fr.update({
        ")": ("Minus", 0, 0), "°": ("Minus", 1, 0), "]": ("Minus", 0, 1),
        "=": ("Equal", 0, 0), "+": ("Equal", 1, 0), "}": ("Equal", 0, 1),
        "$": ("BracketRight", 0, 0), "£": ("BracketRight", 1, 0), "¤": ("BracketRight", 0, 1),
        "ù": ("Quote", 0, 0), "%": ("Quote", 1, 0),
        "*": ("Backslash", 0, 0), "µ": ("Backslash", 1, 0),
        "<": ("IntlBackslash", 0, 0), ">": ("IntlBackslash", 1, 0),
        ",": ("KeyM", 0, 0), "?": ("KeyM", 1, 0),
        ";": ("Comma", 0, 0), ".": ("Comma", 1, 0),
        ":": ("Period", 0, 0), "/": ("Period", 1, 0),
        "!": ("Slash", 0, 0), "§": ("Slash", 1, 0),
        "²": ("Backquote", 0, 0), "€": ("KeyE", 0, 1),
    })
    dead = {"circ": ("BracketLeft", 0, 0), "trema": ("BracketLeft", 1, 0),
            "tilde": ("Digit2", 0, 1), "grave": ("Digit7", 0, 1)}
    fr_dead = {
        "¨": ("trema", " "), "~": ("tilde", " "), "`": ("grave", " "),
        "â": ("circ", "a"), "ê": ("circ", "e"), "î": ("circ", "i"), "ô": ("circ", "o"), "û": ("circ", "u"),
        "Â": ("circ", "A"), "Ê": ("circ", "E"), "Î": ("circ", "I"), "Ô": ("circ", "O"), "Û": ("circ", "U"),
        "ä": ("trema", "a"), "ë": ("trema", "e"), "ï": ("trema", "i"), "ö": ("trema", "o"),
        "ü": ("trema", "u"), "ÿ": ("trema", "y"), "Ä": ("trema", "A"), "Ë": ("trema", "E"),
        "Ï": ("trema", "I"), "Ö": ("trema", "O"), "Ü": ("trema", "U"), "ã": ("tilde", "a"),
        "õ": ("tilde", "o"), "ñ": ("tilde", "n"), "Ã": ("tilde", "A"), "Õ": ("tilde", "O"),
        "Ñ": ("tilde", "N"), "ì": ("grave", "i"), "ò": ("grave", "o"), "À": ("grave", "A"),
        "È": ("grave", "E"), "Ì": ("grave", "I"), "Ò": ("grave", "O"), "Ù": ("grave", "U"),
    }
    for ch, (accent, letter) in fr_dead.items():
        fr[ch] = (dead[accent], fr[letter])
    return fr


LAYOUTS: Dict[str, Dict] = {"us": _us(), "fr": _fr()}
SPEEDS: Dict[str, Tuple[int, int]] = {"fast": (6, 4), "normal": (14, 10), "careful": (35, 25)}


class KeyNameError(ValueError):
    """A key name or combo cannot be understood; the message names the bad part."""


def _press_of(entry: Entry) -> Tuple[int, int]:
    code, shift, altgr = entry
    return (LSHIFT if shift else 0) | (RALT if altgr else 0), USAGE[code]


def text_to_steps(text: str, layout: str = "us", speed: str = "normal") -> Tuple[List[Step], List[str], int]:
    """Text -> (steps, skipped characters, number of characters typed). Same as hid.js textToSteps."""
    table = LAYOUTS.get(layout, LAYOUTS["us"])
    hold, gap = SPEEDS.get(speed, SPEEDS["normal"])
    steps: List[Step] = []
    skipped: List[str] = []
    typed = 0
    for ch in re.sub(r"\r\n?", "\n", text):
        entry = table.get(ch)
        if entry is None:
            if ch not in skipped:
                skipped.append(ch)
            continue
        presses = [entry] if isinstance(entry[0], str) else [entry[0], entry[1]]
        for part in presses:
            mods, usage = _press_of(part)  # type: ignore[arg-type]
            steps.append((mods, [usage], hold))
            steps.append((0, [], gap))
        typed += 1
    return steps, skipped, typed


def resolve_key(token: str) -> Tuple[int, int]:
    """One key name -> (modifier bits, usage); exactly one of them is non-zero."""
    raw = token.strip()
    if not raw:
        raise KeyNameError("empty key name")
    lower = raw.lower()
    code = _NAMES.get(lower) or _CODES_LOWER.get(lower)
    if code is None and len(lower) > 1:
        squeezed = lower.replace("_", "").replace("-", "").replace(" ", "")
        code = _NAMES.get(squeezed) or _CODES_LOWER.get(squeezed)
    if code is None and len(raw) == 1:
        entry = LAYOUTS["us"].get(raw)  # a printable character at its US position (+ Shift)
        if entry is not None and isinstance(entry[0], str):
            mods, usage = _press_of(entry)  # type: ignore[arg-type]
            return mods, usage
    if code is None:
        raise KeyNameError(f"unknown key name {token!r}")
    if code in MOD:
        return MOD[code], 0
    return 0, USAGE[code]


def parse_combo(combo: str) -> Tuple[int, List[int]]:
    """'ctrl+shift+esc' -> (mods, [usages]). '+' alone or at the end means the '+' key."""
    text = combo.strip()
    if not text:
        raise KeyNameError("empty key combo")
    parts: List[str] = []
    for piece in re.split(r"(?<=[^+])\+", text):
        parts.append(piece)
    mods = 0
    keys: List[int] = []
    for part in parts:
        part = part.strip()
        if not part:
            raise KeyNameError(f"bad key combo {combo!r}")
        bits, usage = resolve_key(part)
        mods |= bits
        if usage and usage not in keys:
            keys.append(usage)
    if len(keys) > 6:
        raise KeyNameError("a combo can hold at most 6 non-modifier keys")
    return mods, keys


def parse_keys(spec: Union[str, Sequence[str]]) -> List[Tuple[int, List[int]]]:
    """A combo, a space-separated sequence of combos, or a list of combos -> list of (mods, keys)."""
    if isinstance(spec, str):
        items = [s for s in spec.split() if s] if " " in spec.strip() else [spec]
    elif isinstance(spec, (list, tuple)):
        items = list(spec)
    else:
        raise KeyNameError("keys must be a string or a list of strings")
    if not items:
        raise KeyNameError("no keys given")
    out = []
    for item in items:
        if not isinstance(item, str):
            raise KeyNameError("keys must be a string or a list of strings")
        out.append(parse_combo(item))
    return out


def combo_name(mods: int, keys: Sequence[int]) -> str:
    """Readable name of a report, for logs and results ('ctrl+shift+0x29')."""
    names = [n for n, bit in (("ctrl", LCTRL), ("shift", LSHIFT), ("alt", LALT), ("win", LGUI),
                              ("rctrl", RCTRL), ("rshift", RSHIFT), ("altgr", RALT), ("rwin", RGUI))
             if mods & bit]
    reverse = {usage: code for code, usage in USAGE.items()}
    for usage in keys:
        code: Optional[str] = reverse.get(usage)
        names.append(code.replace("Key", "").replace("Digit", "").lower() if code else f"0x{usage:02X}")
    return "+".join(names) or "(none)"


def parse_combo_for_layout(combo: str, layout: str) -> Tuple[int, List[int]]:
    """Resolve unmodified target characters; preserve legacy named/shifted keys."""
    if layout == "us":
        return parse_combo(combo)
    table = LAYOUTS[layout]
    parts = re.split(r"(?<=[^+])\+", combo.strip())
    for index, part in enumerate(parts):
        raw = part.strip()
        # Key names are case-insensitive (ctrl+A is Ctrl+a), as in parse_combo.
        entry = table.get(raw.lower()) if len(raw) == 1 else None
        if entry is not None and isinstance(entry[0], str) and entry[1:] == (0, 0):
            parts[index] = entry[0]
    return parse_combo("+".join(parts))
