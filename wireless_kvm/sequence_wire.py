"""Normative reference for the protocol v3 ``POST /sequence`` body.

Pure functions with no I/O. The firmware's native test and the host's fake
device must agree with :func:`validate_sequence` on every line of
``tests/conformance/sequence_vectors.txt``; regenerate that file with
``python -m wireless_kvm.sequence_wire`` after changing this module.
"""
from __future__ import annotations

import struct
import sys
import zlib
from typing import List, NamedTuple, Optional, Sequence, Tuple

MAGIC = b"PKS1"
HEADER_SIZE = 32
STEP_SIZE = 16
TRAILER_SIZE = 4
MAX_STEPS = 1024
MAX_DELAY_MS = 10_000
MAX_HOLD_GAP_MS = 1_000
MAX_TOTAL_MS = 60_000
NOMINAL_REPORT_MS = 20
OP_REPORT = 2
OP_ABSOLUTE = 4
CODES = ("ok", "bad_length", "bad_magic", "bad_crc", "bad_header", "bad_count",
         "bad_step", "hold_gap", "too_long")
NEUTRAL = bytes(12)


class WireStep(NamedTuple):
    op: int
    report: bytes
    delay_ms: int = 0


class Decoded(NamedTuple):
    code: str
    session: str = ""
    seq: int = 0
    steps: Tuple[WireStep, ...] = ()


def valid_report(data: bytes) -> bool:
    """Mirror of ``wireless::valid_report`` (keyboard 8 bytes, buttons, dx, dy, wheel)."""
    if len(data) != 12 or data[1] or data[8] & ~7 or 128 in data[9:12]:
        return False
    keys = [key for key in data[2:8] if key]
    return all(4 <= key <= 0x73 for key in keys) and len(keys) == len(set(keys))


def valid_absolute(data: bytes) -> bool:
    """Mirror of ``wireless::valid_absolute`` (x, y big-endian 0..32767, zero padding)."""
    return len(data) == 12 and not data[0] & 0x80 and not data[2] & 0x80 and not any(data[4:])


def holds_input(data: bytes) -> bool:
    """True when a relative report leaves a modifier, key or button down."""
    return bool(data[0] or data[8] or any(data[2:8]))


def nominal_ms(steps: Sequence[WireStep]) -> int:
    return sum(step.delay_ms for step in steps) + NOMINAL_REPORT_MS * len(steps)


def _step_error(step: WireStep, flags: int = 0) -> bool:
    if flags or not 0 <= step.delay_ms <= MAX_DELAY_MS:
        return True
    if step.op == OP_REPORT:
        return not valid_report(step.report)
    if step.op == OP_ABSOLUTE:
        return not valid_absolute(step.report)
    return True


def _timing_code(steps: Sequence[WireStep], initially_held: bool) -> str:
    held = initially_held
    for step in steps:
        if step.op == OP_REPORT:
            held = holds_input(step.report)
        if held and step.delay_ms > MAX_HOLD_GAP_MS:
            return "hold_gap"
    return "too_long" if nominal_ms(steps) > MAX_TOTAL_MS else "ok"


def _pack(session: bytes, seq: int, count: int, flags: int, reserved: int,
          steps: bytes, magic: bytes = MAGIC) -> bytes:
    head = magic + session + struct.pack(">IHHI", seq, count, flags, reserved)
    return head + steps + struct.pack(">I", zlib.crc32(head + steps))


def _pack_step(step: WireStep, flags: int = 0) -> bytes:
    return struct.pack(">BBH", step.op, flags, step.delay_ms) + step.report


def encode_sequence(session: str, seq: int, steps: Sequence[WireStep], *,
                    initially_held: bool = False) -> bytes:
    """Encode a body the device accepts; raise ValueError(code) instead of sending a bad one."""
    if len(session) != 32 or any(c not in "0123456789abcdef" for c in session):
        raise ValueError("bad_header")
    if type(seq) is not int or not 1 <= seq <= 0xFFFFFFFF:
        raise ValueError("bad_header")
    steps = tuple(steps)
    if not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError("bad_count")
    for step in steps:
        if (type(step.op) is not int or type(step.delay_ms) is not int
                or not isinstance(step.report, bytes) or _step_error(step)):
            raise ValueError("bad_step")
    code = _timing_code(steps, initially_held)
    if code != "ok":
        raise ValueError(code)
    return _pack(bytes.fromhex(session), seq, len(steps), 0, 0,
                 b"".join(_pack_step(step) for step in steps))


def validate_sequence(body: bytes, *, initially_held: bool = False) -> Decoded:
    """Classify a received body. Session, sequence and capability checks are the server's."""
    payload = len(body) - HEADER_SIZE - TRAILER_SIZE
    if payload < STEP_SIZE or payload % STEP_SIZE or payload > MAX_STEPS * STEP_SIZE:
        return Decoded("bad_length")
    if body[:4] != MAGIC:
        return Decoded("bad_magic")
    if zlib.crc32(body[:-TRAILER_SIZE]) != struct.unpack(">I", body[-TRAILER_SIZE:])[0]:
        return Decoded("bad_crc")
    seq, count, flags, reserved = struct.unpack(">IHHI", body[20:HEADER_SIZE])
    if flags or reserved or not seq:
        return Decoded("bad_header")
    if count != payload // STEP_SIZE:
        return Decoded("bad_count")
    steps: List[WireStep] = []
    for offset in range(HEADER_SIZE, HEADER_SIZE + payload, STEP_SIZE):
        op, step_flags, delay = struct.unpack(">BBH", body[offset:offset + 4])
        step = WireStep(op, body[offset + 4:offset + STEP_SIZE], delay)
        if _step_error(step, step_flags):
            return Decoded("bad_step")
        steps.append(step)
    code = _timing_code(steps, initially_held)
    if code != "ok":
        return Decoded(code)
    return Decoded("ok", body[4:20].hex(), seq, tuple(steps))


def _keys(*usages: int, mods: int = 0, buttons: int = 0, dx: int = 0) -> bytes:
    keys = bytes(usages) + bytes(6 - len(usages))
    return bytes([mods, 0]) + keys + bytes([buttons, dx & 0xFF, 0, 0])


def _absolute(x: int, y: int) -> bytes:
    return struct.pack(">HH8x", x, y)


def conformance_vectors() -> List[Tuple[str, bool, bytes, str]]:
    """(name, initially_held, body, expected code). One fault per failing vector."""
    session = bytes(range(16))
    report = WireStep(OP_REPORT, _keys(0x04))
    neutral = WireStep(OP_REPORT, NEUTRAL)

    def body(steps: Sequence[WireStep], *, seq: int = 7, count: Optional[int] = None,
             flags: int = 0, reserved: int = 0, magic: bytes = MAGIC,
             step_flags: int = 0) -> bytes:
        packed = b"".join(_pack_step(step, step_flags) for step in steps)
        return _pack(session, seq, len(steps) if count is None else count, flags, reserved,
                     packed, magic)

    def bad(data: bytes, delay: int = 0, op: int = OP_REPORT) -> bytes:
        return body([WireStep(op, data, delay)])

    click = [WireStep(OP_ABSOLUTE, _absolute(16384, 16384)),
             WireStep(OP_REPORT, _keys(buttons=1), 12), neutral]
    good = body([report, neutral])
    return [
        ("ok_single_key", False, body([report]), "ok"),
        ("ok_click", False, body(click), "ok"),
        ("ok_rollover", False, body([WireStep(OP_REPORT, _keys(0x0B)),
                                     WireStep(OP_REPORT, _keys(0x0C)), neutral]), "ok"),
        ("ok_shift_chord_wheel", False, body([WireStep(OP_REPORT, _keys(0x04, 0x05, mods=2, buttons=4)),
                                              WireStep(OP_REPORT, _keys(dx=0x81)), neutral]), "ok"),
        ("ok_neutral_max_delay", False, body([WireStep(OP_REPORT, NEUTRAL, MAX_DELAY_MS)]), "ok"),
        ("ok_hold_gap_boundary", False, body([WireStep(OP_REPORT, _keys(0x04), MAX_HOLD_GAP_MS),
                                              neutral]), "ok"),
        ("ok_held_before_absolute", True, bad(_absolute(1, 2), MAX_HOLD_GAP_MS, OP_ABSOLUTE), "ok"),
        ("ok_absolute_max", False, bad(_absolute(32767, 32767), 0, OP_ABSOLUTE), "ok"),
        ("ok_total_boundary", False, body([WireStep(OP_REPORT, NEUTRAL, 9980)] * 6), "ok"),
        ("bad_length_short", False, good[:HEADER_SIZE + TRAILER_SIZE + 15], "bad_length"),
        ("bad_length_fragment", False, good + b"\x00", "bad_length"),
        ("bad_magic", False, body([report], magic=b"PKS2"), "bad_magic"),
        ("bad_crc", False, good[:-1] + bytes([good[-1] ^ 1]), "bad_crc"),
        ("bad_header_flags", False, body([report], flags=1), "bad_header"),
        ("bad_header_reserved", False, body([report], reserved=1), "bad_header"),
        ("bad_header_seq_zero", False, body([report], seq=0), "bad_header"),
        ("bad_count_mismatch", False, body([report], count=2), "bad_count"),
        ("bad_count_zero", False, body([report], count=0), "bad_count"),
        ("bad_step_op", False, bad(NEUTRAL, 0, 3), "bad_step"),
        ("bad_step_flags", False, body([report], step_flags=1), "bad_step"),
        ("bad_step_delay", False, bad(NEUTRAL, MAX_DELAY_MS + 1), "bad_step"),
        ("bad_step_reserved_byte", False, bad(bytes([0, 1]) + bytes(10)), "bad_step"),
        ("bad_step_duplicate_key", False, bad(_keys(0x04, 0x04)), "bad_step"),
        ("bad_step_key_range", False, bad(_keys(0x74)), "bad_step"),
        ("bad_step_key_low", False, bad(_keys(0x03)), "bad_step"),
        ("bad_step_buttons", False, bad(_keys(buttons=8)), "bad_step"),
        ("bad_step_relative_minimum", False, bad(_keys(dx=0x80)), "bad_step"),
        ("bad_step_absolute_high_bit", False, bad(_absolute(0x8000, 0), 0, OP_ABSOLUTE), "bad_step"),
        ("bad_step_absolute_padding", False, bad(_absolute(1, 1)[:11] + b"\x01", 0, OP_ABSOLUTE), "bad_step"),
        ("hold_gap_key", False, bad(_keys(0x04), MAX_HOLD_GAP_MS + 1), "hold_gap"),
        ("hold_gap_modifier", False, bad(_keys(mods=1), MAX_HOLD_GAP_MS + 1), "hold_gap"),
        ("hold_gap_button", False, bad(_keys(buttons=1), MAX_HOLD_GAP_MS + 1), "hold_gap"),
        ("hold_gap_held_before_absolute", True, bad(_absolute(1, 2), MAX_HOLD_GAP_MS + 1, OP_ABSOLUTE),
         "hold_gap"),
        ("too_long", False, body([WireStep(OP_REPORT, NEUTRAL, 9981)] * 6), "too_long"),
    ]


def render_vectors() -> str:
    lines = ["# name initially_held body_hex expected_code",
             "# Generated by: python -m wireless_kvm.sequence_wire"]
    lines += [f"{name} {int(held)} {data.hex()} {code}" for name, held, data, code in conformance_vectors()]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.stdout.buffer.write(render_vectors().encode("ascii"))  # LF on every platform
