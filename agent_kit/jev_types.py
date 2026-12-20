"""Shared contract for the optional Jev perception tier (spec: specs/jev-router).

Jev (TypeSafe System One) answers typed questions about one image: a choice
among named options, a yes/no probability (noul) or one box. Its answers are
untrusted perception, exactly like OCR marks: they never authorize input and
never replace observation binding, approvals, epochs, Pause or release.

The client (agent_kit/jev.py), the engine and the autopilot import only this
module, so they can be built and tested independently. Standard library only.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Protocol

ERROR_CODES = ("disabled", "unauthorized", "bad_request", "rate_limited", "overloaded",
               "timeout", "unavailable", "bad_response", "circuit_open")
KINDS = ("choice", "noul", "box")
MAX_QUESTIONS = 32
MAX_TEXT = 2000


class JevError(Exception):
    """A failed or refused Jev request. ``code`` is one of ERROR_CODES.

    The message never contains the key, the image, the answers or a URL.
    """

    def __init__(self, code: str, message: str = ""):
        if code not in ERROR_CODES:
            raise ValueError("unknown Jev error code")
        super().__init__(message or code)
        self.code = code


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise ValueError(f"{name} must be nonempty text of at most {MAX_TEXT} characters")
    return value


@dataclass(frozen=True)
class Question:
    """One typed question. ``criteria`` keeps choice options in send order.

    Jev leans toward the first option, so callers put the abstaining option
    ("other", "none") first: the bias then falls on the safe side.
    """

    kind: str
    instructions: str
    criteria: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError("kind must be choice, noul or box")
        _text(self.instructions, "instructions")
        if self.kind == "choice":
            ids = [key for key, _ in self.criteria]
            if len(ids) < 2 or len(set(ids)) != len(ids):
                raise ValueError("a choice needs at least two distinct options")
            for key, description in self.criteria:
                _text(key, "option id")
                _text(description, "option description")
        elif self.criteria:
            raise ValueError("only a choice has criteria")


def choice(instructions: str, criteria: Mapping[str, str] | Sequence[tuple[str, str]]) -> Question:
    items = tuple(criteria.items()) if isinstance(criteria, Mapping) else tuple(criteria)
    return Question("choice", instructions, items)


def noul(instructions: str) -> Question:
    return Question("noul", instructions)


def box(instructions: str) -> Question:
    return Question("box", instructions)


def _fraction(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 <= value <= 1:
        raise ValueError(f"{name} must be a finite number from 0 to 1")
    return float(value)


@dataclass(frozen=True)
class Box:
    """Edges as fractions of the FULL frame (origin top-left), whatever crop was sent."""

    left: float
    top: float
    right: float
    bottom: float
    confidence: float

    def __post_init__(self):
        for name in ("left", "top", "right", "bottom", "confidence"):
            _fraction(getattr(self, name), name)
        if not (self.left < self.right and self.top < self.bottom):
            raise ValueError("box edges must satisfy left < right and top < bottom")

    @property
    def center(self) -> tuple[float, float]:
        return ((self.left + self.right) / 2, (self.top + self.bottom) / 2)

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top


@dataclass(frozen=True)
class Choice:
    choice: str
    probabilities: Mapping[str, float]
    confidence: float

    def __post_init__(self):
        _fraction(self.confidence, "confidence")
        if self.choice not in self.probabilities:
            raise ValueError("the chosen option needs a probability")
        for value in self.probabilities.values():
            _fraction(value, "probability")
        object.__setattr__(self, "probabilities", MappingProxyType(dict(self.probabilities)))

    @property
    def probability(self) -> float:
        return self.probabilities[self.choice]


@dataclass(frozen=True)
class Answers:
    """Validated answers of one request, keyed by the caller's question names."""

    choices: Mapping[str, Choice] = field(default_factory=dict)
    nouls: Mapping[str, float] = field(default_factory=dict)
    boxes: Mapping[str, Box] = field(default_factory=dict)
    model: str = ""
    latency_ms: float = 0.0

    def __post_init__(self):
        for value in self.nouls.values():
            _fraction(value, "noul")
        for name in ("choices", "nouls", "boxes"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))


class Asker(Protocol):
    """What the engine and the autopilot need from a Jev client.

    ``image`` is a decoded RGB PIL image of the full captured frame. ``crop`` is
    an optional pixel ROI (x, y, width, height) of that frame: only the crop is
    sent, and every returned Box is mapped back to full-frame fractions.
    ``state_text`` is optional context text (never a secret). Raises JevError.
    """

    def ask(self, image: Any, questions: Mapping[str, Question], *,
            crop: tuple[int, int, int, int] | None = None,
            state_text: str | None = None) -> Answers: ...


@dataclass(frozen=True)
class Thresholds:
    """Acceptance thresholds. Startup configuration only; never set by tools or screen text.

    Defaults follow the reference implementation (MIT, onehumanbeing/esp32-iphone-agent,
    JevTypeSafe.swift) where it has one, plus the gates this project adds.
    """

    see_pass: float = 0.85      # SEE checkpoint passes at or above this noul
    see_fail: float = 0.15      # at or below: a definite "not visible" for this frame
    presence: float = 0.85      # target must be present before its box is used
    verify: float = 0.85        # Jev must confirm a marked click point at or above this noul
                                # (measured 2026-11-13: 0 of 60 wrong points passed at 0.85)
    tap: float = 0.55           # box confidence (and click step) floor; allowed 0.50..0.90
    tap_no_change_raise: float = 0.10  # added to ``tap`` right after an action that changed nothing
    operation: float = 0.70     # floor for every non-click autopilot operation
    step: float = 0.60          # floor for the chosen plan step (the reference has none)
    several: float = 0.50       # "several" matches at or above: refuse as ambiguous
    small_box: float = 0.03     # width or height below this fraction triggers a crop refinement
    max_box_area: float = 0.25  # a target box larger than this fraction of the frame is refused
    repeat_radius: float = 0.03  # a click within this distance of one of the last
    repeat_window: int = 4       # ``repeat_window`` clicks is refused

    def __post_init__(self):
        for name in ("see_pass", "see_fail", "presence", "verify", "tap", "tap_no_change_raise", "operation",
                     "step", "several", "small_box", "max_box_area", "repeat_radius"):
            _fraction(getattr(self, name), name)
        if not 0.5 <= self.tap <= 0.9:
            raise ValueError("tap must be from 0.50 to 0.90")
        if not self.see_fail < self.see_pass:
            raise ValueError("see_fail must be below see_pass")
        if type(self.repeat_window) is not int or not 1 <= self.repeat_window <= 16:
            raise ValueError("repeat_window must be 1..16")
