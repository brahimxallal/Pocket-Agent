"""Pure Pocket Script parser, CALL expansion and whole-program validation.

No code here captures, executes input or evaluates text as Python/shell code.
Statements and their nested values are frozen. Source lines are one-based in
the file that defined the statement (including a called workflow's header).
``expand(program, library.load, params)`` must precede execution. Its canonical
JSON omits diagnostic source lines but binds every expanded semantic value.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import hashlib
import json
import math
import re
from typing import Callable, Mapping

from kvm import keys
from .jev_types import MAX_TEXT
from .perception import MAX_TEXT_CHARS

MAX_STATEMENTS = 400
MAX_LINE = 2000
MAX_DEPTH = 4
MIN_REGION_SPAN = 1e-9
_SEE_TARGET_OVERHEAD = len("The red crosshair is inside the clickable area of ")
MAX_SEE_TARGET = MAX_TEXT - _SEE_TARGET_OVERHEAD
MAX_SEE_CONDITION = MAX_TEXT
# A full-width OCR line may be a prefix of a longer label.
MAX_RECEIPT_LITERAL = MAX_TEXT_CHARS - 1
WORKFLOW_NAME = re.compile(r"[a-z0-9_.-]{1,48}\Z")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
PROFILES = ("robotic", "normal", "human")
TARGET_OSES = ("windows", "linux", "macos", "android", "ios", "unknown")
REGIONS = ("top", "bottom", "left", "right", "center", "topleft", "topright",
           "bottomleft", "bottomright")
Region = str | tuple[float, float, float, float]


def valid_region(region: object) -> bool:
    """Return True iff region is a named region or a non-degenerate fractional 4-tuple."""
    if isinstance(region, str):
        return region in REGIONS
    if not isinstance(region, tuple) or len(region) != 4:
        return False
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
           for v in region):
        return False
    x, y, w, h = region
    return (0 <= x <= 1 and 0 <= y <= 1
            and w >= MIN_REGION_SPAN and h >= MIN_REGION_SPAN
            and x + w <= 1 and y + h <= 1
            and x + w > x and y + h > y)


class ScriptError(ValueError):
    """A stable machine-readable code and source line, without script contents.

    Library errors have line 0 until expansion attaches the CALL's line.
    """

    def __init__(self, code: str, line: int, message: str = ""):
        self.code = code
        self.line = line
        super().__init__(f"{code} at line {line}" + (f": {message}" if message else ""))


def valid_workflow_name(name: str) -> bool:
    return (isinstance(name, str) and WORKFLOW_NAME.fullmatch(name) is not None
            and name not in (".", ".."))


@dataclass(frozen=True)
class Statement:
    line: int


@dataclass(frozen=True)
class Key(Statement):
    combos: tuple[str, ...]
    repeat: int = 1


@dataclass(frozen=True)
class Hold(Statement):
    combo: str


@dataclass(frozen=True)
class Release(Statement):
    combo: str | None = None


@dataclass(frozen=True)
class Type(Statement):
    text: str
    newline: bool = False


@dataclass(frozen=True)
class Wait(Statement):
    ms: int


@dataclass(frozen=True)
class Target:
    kind: str  # text, see, point, here
    patterns: tuple[str, ...] = ()  # alternatives already separated; escaped | stays literal
    nth: int | None = None  # None retains the engine's ambiguity check
    region: Region | None = None
    point: tuple[float, float] | None = None


@dataclass(frozen=True)
class Pointer(Statement):
    verb: str
    target: Target
    end: Target | None = None


@dataclass(frozen=True)
class Scroll(Statement):
    direction: str
    count: int
    target: Target | None = None


@dataclass(frozen=True)
class Condition:
    kind: str  # text, exact, not, see, change, stable, receipt
    patterns: tuple[str, ...] = ()
    region: Region | None = None


@dataclass(frozen=True, kw_only=True)
class ReceiptCondition(Condition):
    context: str
    context_region: Region


@dataclass(frozen=True)
class Expect(Statement):
    condition: Condition
    within: int = 3000
    on_failure: str = "stop"


@dataclass(frozen=True)
class Read(Statement):
    name: str
    region: Region | None = None


@dataclass(frozen=True)
class Profile(Statement):
    name: str


@dataclass(frozen=True)
class Call(Statement):
    name: str
    params: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Require(Statement):
    kind: str
    values: tuple[str, ...]


@dataclass(frozen=True)
class Program:
    statements: tuple[Statement, ...]
    expanded: bool = False


@dataclass(frozen=True)
class _Token:
    value: str
    quoted: bool = False
    patterns: tuple[str, ...] = ()
    prefix: str = ""  # only CALL name="value" allows a prefix


def _secret(text: str, line: int) -> None:
    if "{{secret:" in text.casefold():
        raise ScriptError("secret_refused", line)


def _quoted(text: str, index: int, line: int) -> tuple[_Token, int]:
    index += 1
    parts = [""]
    while index < len(text):
        ch = text[index]
        index += 1
        if ch == '"':
            return _Token("|".join(parts), True, tuple(parts)), index
        if ch == "\\":
            if index == len(text) or text[index] not in ('"', "\\", "|"):
                raise ScriptError("syntax", line, "invalid quoted escape")
            parts[-1] += text[index]
            index += 1
        elif ch == "|":
            parts.append("")
        else:
            parts[-1] += ch
    raise ScriptError("syntax", line, "unterminated quoted literal")


def _tokens(text: str, line: int) -> list[_Token]:
    result = []
    index = 0
    while index < len(text):
        if text[index].isspace():
            index += 1
            continue
        start = index
        while index < len(text) and not text[index].isspace() and text[index] != '"':
            index += 1
        prefix = text[start:index]
        if index < len(text) and text[index] == '"':
            if prefix and not (prefix.endswith("=") and IDENTIFIER.fullmatch(prefix[:-1])):
                raise ScriptError("syntax", line)
            token, index = _quoted(text, index, line)
            if index < len(text) and not text[index].isspace():
                raise ScriptError("syntax", line, "literal needs a separator")
            result.append(replace(token, prefix=prefix))
        else:
            result.append(_Token(prefix))
    return result


class _Cursor:
    def __init__(self, tokens: list[_Token], line: int):
        self.tokens = tokens
        self.index = 0
        self.line = line

    def pop(self) -> _Token:
        if self.index >= len(self.tokens):
            raise ScriptError("syntax", self.line, "missing token")
        token = self.tokens[self.index]
        self.index += 1
        return token

    def word(self) -> str:
        token = self.pop()
        if token.quoted:
            raise ScriptError("syntax", self.line)
        return token.value

    def take(self, word: str) -> bool:
        if self.index < len(self.tokens):
            token = self.tokens[self.index]
            if not token.quoted and token.value.casefold() == word.casefold():
                self.index += 1
                return True
        return False

    def need(self, word: str) -> None:
        if not self.take(word):
            raise ScriptError("syntax", self.line, f"expected {word}")

    def done(self) -> None:
        if self.index != len(self.tokens):
            raise ScriptError("syntax", self.line, "extra tokens")


def _integer(value: str, low: int, high: int | None, line: int) -> int:
    if not re.fullmatch(r"[0-9]+", value):
        raise ScriptError("invalid_number", line)
    number = int(value)
    if number < low or (high is not None and number > high):
        raise ScriptError("invalid_number", line)
    return number


def _coordinates(value: str, count: int, line: int) -> tuple[float, ...]:
    parts = value.split(",")
    if len(parts) != count:
        raise ScriptError("syntax", line)
    try:
        numbers = tuple(float(p) for p in parts)
    except ValueError:
        raise ScriptError("invalid_number", line) from None
    if any(not math.isfinite(n) or not 0 <= n <= 1 for n in numbers):
        raise ScriptError("invalid_number", line)
    return numbers


def _region(cursor: _Cursor) -> Region:
    word = cursor.word().casefold()
    if word in REGIONS:
        return word
    try:
        x, y, w, h = _coordinates(word, 4, cursor.line)
    except ScriptError:
        raise ScriptError("invalid_region", cursor.line) from None
    if not valid_region((x, y, w, h)):
        raise ScriptError("invalid_region", cursor.line)
    return x, y, w, h


def _patterns(token: _Token, line: int) -> tuple[str, ...]:
    if not token.quoted or token.prefix or any(not p or not p.strip() for p in token.patterns):
        raise ScriptError("syntax", line, "expected nonempty quoted text")
    return token.patterns


def _single_pattern(cursor: _Cursor, *, max_len: int) -> tuple[str, ...]:
    patterns = _patterns(cursor.pop(), cursor.line)
    if len(patterns) != 1:
        raise ScriptError("syntax", cursor.line, "expected one literal without alternatives")
    if len(patterns[0]) > max_len:
        raise ScriptError("line_too_long", cursor.line)
    return patterns


def _target(cursor: _Cursor) -> Target:
    if cursor.take("SEE"):
        patterns = _single_pattern(cursor, max_len=MAX_SEE_TARGET)
        region = _region(cursor) if cursor.take("IN") else None
        return Target("see", patterns, region=region)
    token = cursor.pop()
    if token.quoted:
        patterns = _patterns(token, cursor.line)
        nth = None
        if cursor.index < len(cursor.tokens):
            next_token = cursor.tokens[cursor.index]
            if not next_token.quoted and next_token.value.startswith("#"):
                cursor.index += 1
                nth = _integer(next_token.value[1:], 1, None, cursor.line)
        region = _region(cursor) if cursor.take("IN") else None
        return Target("text", patterns, nth, region)
    if token.value.casefold() == "here":
        return Target("here")
    if token.value.startswith("@"):
        x, y = _coordinates(token.value[1:], 2, cursor.line)
        return Target("point", point=(x, y))
    raise ScriptError("syntax", cursor.line, "expected target")


def _condition(cursor: _Cursor) -> Condition:
    if cursor.take("RECEIPT"):
        receipt = _single_pattern(cursor, max_len=MAX_RECEIPT_LITERAL)
        cursor.need("IN")
        region = _region(cursor)
        cursor.need("AT")
        context, = _single_pattern(cursor, max_len=MAX_RECEIPT_LITERAL)
        cursor.need("IN")
        return ReceiptCondition("receipt", receipt, region, context=context, context_region=_region(cursor))
    if cursor.take("CHANGE"):
        kind, patterns = "change", ()
    elif cursor.take("STABLE"):
        kind, patterns = "stable", ()
    elif cursor.take("SEE"):
        kind, patterns = "see", _single_pattern(cursor, max_len=MAX_SEE_CONDITION)
    else:
        kind = "text"
        if cursor.take("NOT"):
            kind = "not"
        elif cursor.take("EXACT"):
            kind = "exact"
        patterns = _patterns(cursor.pop(), cursor.line)
    return Condition(kind, patterns, _region(cursor) if cursor.take("IN") else None)


def _statement(verb: str, rest: str, line: int) -> Statement:
    if verb in ("TYPE", "TYPELN", "STRING", "STRINGLN"):
        # Exactly one separator is consumed; remaining spaces belong to the text.
        if not rest.startswith(" ") or len(rest) == 1:
            raise ScriptError("syntax", line, "TYPE needs nonempty text after a space")
        return Type(line, rest[1:], verb in ("TYPELN", "STRINGLN"))
    cursor = _Cursor(_tokens(rest, line), line)
    if verb == "KEY":
        combos = []
        while cursor.index < len(cursor.tokens):
            combos.append(cursor.word().lower())
        repeat = 1
        if combos and re.fullmatch(r"x[0-9]+", combos[-1]):
            repeat = _integer(combos.pop()[1:], 1, 50, line)
        if not combos or any(re.fullmatch(r"x[0-9]+", c) for c in combos):
            raise ScriptError("syntax", line)
        result = Key(line, tuple(combos), repeat)
    elif verb in ("HOLD", "RELEASE"):
        combo = cursor.word().lower() if verb == "HOLD" or cursor.tokens else None
        result = Hold(line, combo) if verb == "HOLD" else Release(line, combo)
    elif verb in ("WAIT", "DELAY"):
        result = Wait(line, _integer(cursor.word(), 0, 30000, line))
    elif verb in ("CLICK", "DCLICK", "RCLICK", "MCLICK", "MOVE", "DRAG"):
        target = _target(cursor)
        end = None
        if verb == "DRAG":
            cursor.need("TO")
            end = _target(cursor)
        result = Pointer(line, verb.lower(), target, end)
    elif verb == "SCROLL":
        direction = cursor.word().lower()
        if direction not in ("up", "down"):
            raise ScriptError("syntax", line)
        count = _integer(cursor.word(), 1, 50, line)
        result = Scroll(line, direction, count, _target(cursor) if cursor.take("AT") else None)
    elif verb == "EXPECT":
        condition = _condition(cursor)
        within = _integer(cursor.word(), 0, 60000, line) if cursor.take("WITHIN") else 3000
        on_failure = cursor.word().lower() if cursor.take("ELSE") else "stop"
        if on_failure not in ("stop", "continue"):
            raise ScriptError("syntax", line)
        result = Expect(line, condition, within, on_failure)
    elif verb == "READ":
        region = _region(cursor) if cursor.take("IN") else None
        cursor.need("AS")
        name = cursor.word()
        if not IDENTIFIER.fullmatch(name):
            raise ScriptError("syntax", line)
        result = Read(line, name, region)
    elif verb == "PROFILE":
        name = cursor.word().lower()
        if name not in PROFILES:
            raise ScriptError("invalid_profile", line)
        result = Profile(line, name)
    elif verb == "REQUIRE":
        kind = cursor.word().lower()
        values = tuple(cursor.word().lower().split("|"))
        allowed = TARGET_OSES if kind == "os" else keys.LAYOUTS if kind == "layout" else ()
        if not allowed or any(v not in allowed for v in values):
            raise ScriptError("invalid_requirement", line)
        result = Require(line, kind, values)
    elif verb == "CALL":
        name = cursor.word()
        if not valid_workflow_name(name):
            raise ScriptError("invalid_workflow_name", line)
        params = {}
        while cursor.index < len(cursor.tokens):
            token = cursor.pop()
            raw = token.prefix + token.value
            key, separator, value = raw.partition("=")
            if (not IDENTIFIER.fullmatch(key) or not separator or not value or key in params
                    or (token.quoted and not token.prefix)):
                raise ScriptError("syntax", line, "expected unique name=value")
            params[key] = value
        result = Call(line, name, tuple(sorted(params.items())))
    else:
        # DuckyScript implicit lines are ONE combination, not a sequence of taps.
        try:
            keys.resolve_key(verb)
        except keys.KeyNameError:
            raise ScriptError("unknown_verb", line) from None
        result = Key(line, ("+".join((verb.lower(), *(t.value.lower() for t in cursor.tokens))),))
        if any(t.quoted for t in cursor.tokens):
            raise ScriptError("syntax", line)
        cursor.index = len(cursor.tokens)
    cursor.done()
    return result


def parse(text: str) -> Program:
    """Parse without performing key/layout validation or resolving CALLs."""
    if not isinstance(text, str):
        raise ScriptError("syntax", 0, "script must be text")
    statements = []
    # Only actual CR/LF line endings delimit statements; Unicode separators are text.
    for line, raw in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        if len(raw) > MAX_LINE:
            raise ScriptError("line_too_long", line)
        _secret(raw, line)
        content = raw.lstrip(" \t")
        if not content or content.startswith("#"):
            continue
        match = re.match(r"([^\s]+)(.*)\Z", content)
        if match is None:
            raise ScriptError("syntax", line)
        verb, rest = match.groups()
        if verb.upper() == "REM":
            continue
        statements.append(_statement(verb.upper(), rest, line))
    return Program(tuple(statements))


def _substitute(text: str, params: Mapping[str, str], line: int) -> str:
    _secret(text, line)
    pieces = []
    index = 0
    while index < len(text):
        if text[index:index + 2] in ("{{", "}}"):
            pieces.append(text[index])
            index += 2
        elif text[index] == "{":
            end = text.find("}", index + 1)
            name = text[index + 1:end] if end != -1 else ""
            if not IDENTIFIER.fullmatch(name):
                raise ScriptError("invalid_parameter", line)
            if name not in params:
                raise ScriptError("missing_parameter", line)
            value = params[name]
            if not isinstance(value, str):
                raise ScriptError("invalid_parameter", line)
            # Insert exactly once. Neither braces, quotes, | nor newlines are parsed again.
            pieces.append(value)
            index = end + 1
        elif text[index] == "}":
            raise ScriptError("invalid_parameter", line)
        else:
            pieces.append(text[index])
            index += 1
    result = "".join(pieces)
    _secret(result, line)
    if not result:
        raise ScriptError("syntax", line, "empty text after substitution")
    if len(result) > MAX_LINE:
        raise ScriptError("line_too_long", line)
    return result


def _bound_patterns(patterns: tuple[str, ...], params: Mapping[str, str], line: int,
                    *, max_len: int | None = None) -> tuple[str, ...]:
    bound = []
    for pattern in patterns:
        value = _substitute(pattern, params, line)
        if not value.strip():
            raise ScriptError("syntax", line, "empty pattern after substitution")
        if max_len is not None and len(value) > max_len:
            raise ScriptError("line_too_long", line)
        bound.append(value)
    return tuple(bound)


def _bound_target(target: Target, params: Mapping[str, str], line: int) -> Target:
    max_len = MAX_SEE_TARGET if target.kind == "see" else None
    return replace(target, patterns=_bound_patterns(target.patterns, params, line, max_len=max_len))


def expand(program: Program, loader: Callable[[str], Program],
           params: Mapping[str, str] | None = None, *,
           _on_call: Callable[[str, Mapping[str, str], int], None] | None = None) -> Program:
    """Resolve CALLs with inherited/explicit parameters, bounded depth and size.

    Loader accepts a validated workflow name, never a script-provided path.
    Already-expanded programs may be reused without substituting their values again.
    """
    if program.expanded:
        if params:
            raise ScriptError("already_expanded", 0)
        return program
    output: list[Statement] = []

    def visit(current: Program, bindings: Mapping[str, str], stack: tuple[str, ...]) -> None:
        for statement in current.statements:
            line = statement.line
            if isinstance(statement, Call):
                if statement.name in stack:
                    raise ScriptError("call_cycle", line)
                if len(stack) >= MAX_DEPTH:
                    raise ScriptError("call_depth", line)
                nested = dict(bindings)
                nested.update((k, _substitute(v, bindings, line)) for k, v in statement.params)
                if _on_call is not None:
                    _on_call(statement.name, nested, line)
                try:
                    child = loader(statement.name)
                except ScriptError as exc:
                    if exc.line == 0:
                        raise ScriptError(exc.code, line) from None
                    raise
                except (KeyError, OSError):
                    raise ScriptError("unknown_workflow", line) from None
                if not isinstance(child, Program) or child.expanded:
                    raise ScriptError("invalid_workflow", line)
                visit(child, nested, (*stack, statement.name))
                continue
            if isinstance(statement, Type):
                statement = replace(statement, text=_substitute(statement.text, bindings, line))
            elif isinstance(statement, Pointer):
                statement = replace(statement, target=_bound_target(statement.target, bindings, line),
                                    end=_bound_target(statement.end, bindings, line)
                                    if statement.end else None)
            elif isinstance(statement, Scroll) and statement.target:
                statement = replace(statement, target=_bound_target(statement.target, bindings, line))
            elif isinstance(statement, Expect):
                condition = statement.condition
                max_len = MAX_SEE_CONDITION if condition.kind == "see" else None
                if isinstance(condition, ReceiptCondition):
                    max_len = MAX_RECEIPT_LITERAL
                    context, = _bound_patterns((condition.context,), bindings, line, max_len=max_len)
                    condition = replace(condition, context=context)
                statement = replace(statement, condition=replace(condition, patterns=_bound_patterns(
                    condition.patterns, bindings, line, max_len=max_len)))
            output.append(statement)
            if len(output) > MAX_STATEMENTS:
                raise ScriptError("statement_limit", line)

    visit(program, params or {}, ())
    return Program(tuple(output), expanded=True)


def prevalidate(program: Program, *, layout: str, target_os: str,
                raw_points: bool, profile_lock: bool, vision_available: bool = False) -> None:
    """Reject the whole program before input. A profile lock forbids PROFILE."""
    first_line = program.statements[0].line if program.statements else 0
    if layout not in keys.LAYOUTS:
        raise ScriptError("invalid_layout", first_line)
    if target_os not in TARGET_OSES:
        raise ScriptError("invalid_target_os", first_line)
    if len(program.statements) > MAX_STATEMENTS:
        raise ScriptError("statement_limit", first_line)
    for statement in program.statements:
        line = statement.line
        if isinstance(statement, Call):
            raise ScriptError("unexpanded_call", line)
        if isinstance(statement, (Key, Hold, Release)):
            combos = statement.combos if isinstance(statement, Key) else (
                (statement.combo,) if statement.combo is not None else ())
            if isinstance(statement, Key):
                _integer(str(statement.repeat), 1, 50, line)
                if not combos:
                    raise ScriptError("syntax", line)
            for combo in combos:
                try:
                    keys.parse_combo_for_layout(combo, layout)
                except keys.KeyNameError:
                    raise ScriptError("invalid_key", line) from None
        elif isinstance(statement, Type):
            _secret(statement.text, line)
            if not statement.text:
                raise ScriptError("syntax", line)
            if len(statement.text) > MAX_LINE:
                raise ScriptError("line_too_long", line)
            _, skipped, _ = keys.text_to_steps(statement.text + ("\n" if statement.newline else ""), layout)
            if skipped:
                raise ScriptError("unsupported_text", line)
        elif isinstance(statement, Wait):
            _integer(str(statement.ms), 0, 30000, line)
        elif isinstance(statement, Expect):
            _integer(str(statement.within), 0, 60000, line)
            if statement.condition.region is not None and not valid_region(statement.condition.region):
                raise ScriptError("invalid_region", line)
        elif isinstance(statement, Read):
            if statement.region is not None and not valid_region(statement.region):
                raise ScriptError("invalid_region", line)
        elif isinstance(statement, Scroll):
            _integer(str(statement.count), 1, 50, line)
        elif isinstance(statement, Profile):
            if statement.name not in PROFILES:
                raise ScriptError("invalid_profile", line)
            if profile_lock:
                raise ScriptError("profile_locked", line)
        elif isinstance(statement, Require):
            actual = target_os if statement.kind == "os" else layout
            if actual not in statement.values:
                raise ScriptError("requirement_failed", line)
        targets = ((statement.target, statement.end) if isinstance(statement, Pointer)
                   else (statement.target,) if isinstance(statement, Scroll) else ())
        for target in targets:
            if target and target.kind == "point" and not raw_points:
                raise ScriptError("raw_points_disabled", line)
            if target:
                if target.region is not None and not valid_region(target.region):
                    raise ScriptError("invalid_region", line)
                if target.kind == "see" and not vision_available:
                    raise ScriptError("vision_unavailable", line)
                for pattern in target.patterns:
                    _secret(pattern, line)
                    if not isinstance(pattern, str) or not pattern.strip():
                        raise ScriptError("syntax", line, "expected nonempty pattern")
                    if target.kind == "see" and len(pattern) > MAX_SEE_TARGET:
                        raise ScriptError("line_too_long", line)
        if isinstance(statement, Expect):
            condition = statement.condition
            if condition.kind == "see" and not vision_available:
                raise ScriptError("vision_unavailable", line)
            patterns = condition.patterns
            if condition.kind == "receipt":
                if (not isinstance(condition, ReceiptCondition) or not isinstance(patterns, tuple)
                        or len(patterns) != 1 or condition.context == patterns[0]):
                    raise ScriptError("syntax", line, "expected a receipt and distinct context")
                if condition.region is None or not valid_region(condition.context_region):
                    raise ScriptError("invalid_region", line)
                patterns = (*patterns, condition.context)
            for pattern in patterns:
                if not isinstance(pattern, str) or not pattern.strip():
                    raise ScriptError("syntax", line, "expected nonempty pattern")
                _secret(pattern, line)
                if ((condition.kind == "see" and len(pattern) > MAX_SEE_CONDITION)
                        or (condition.kind == "receipt" and len(pattern) > MAX_RECEIPT_LITERAL)):
                    raise ScriptError("line_too_long", line)


def canonical(program: Program) -> str:
    """Versioned deterministic JSON for approvals/audit; requires expansion."""
    if not program.expanded or any(isinstance(s, Call) for s in program.statements):
        raise ScriptError("unexpanded_program", 0)
    statements = []
    for statement in program.statements:
        value = asdict(statement)
        value.pop("line")
        statements.append({"op": type(statement).__name__.lower(), **value})
    return json.dumps({"version": 1, "statements": statements}, ensure_ascii=True,
                      sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256(program: Program) -> str:
    return hashlib.sha256(canonical(program).encode("utf-8")).hexdigest()
