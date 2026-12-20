"""Reference checks for the protocol v3 sequence body; synthetic bytes only."""
from pathlib import Path

import pytest

from wireless_kvm import sequence_wire as wire

VECTORS = Path(__file__).resolve().parent / "conformance" / "sequence_vectors.txt"
SESSION = "00112233445566778899aabbccddeeff"
KEY_A = wire.WireStep(wire.OP_REPORT, bytes([0, 0, 4]) + bytes(9))
NEUTRAL = wire.WireStep(wire.OP_REPORT, wire.NEUTRAL)


def test_checked_in_vectors_are_current() -> None:
    assert VECTORS.read_text(encoding="ascii") == wire.render_vectors()


@pytest.mark.parametrize("name,held,body,code", wire.conformance_vectors(),
                         ids=[vector[0] for vector in wire.conformance_vectors()])
def test_vector(name: str, held: bool, body: bytes, code: str) -> None:
    assert code in wire.CODES
    assert wire.validate_sequence(body, initially_held=held).code == code


def test_every_code_has_a_vector() -> None:
    assert {vector[3] for vector in wire.conformance_vectors()} == set(wire.CODES)


def test_round_trip_preserves_session_sequence_and_steps() -> None:
    steps = (wire.WireStep(wire.OP_ABSOLUTE, bytes([0x40, 0, 0x20, 0]) + bytes(8), 30),
             wire.WireStep(wire.OP_REPORT, bytes(8) + bytes([1, 0, 0, 0]), 12), NEUTRAL)
    body = wire.encode_sequence(SESSION, 0xFFFFFFFF, steps)
    assert len(body) == wire.HEADER_SIZE + 3 * wire.STEP_SIZE + wire.TRAILER_SIZE
    assert wire.validate_sequence(body) == wire.Decoded("ok", SESSION, 0xFFFFFFFF, steps)


@pytest.mark.parametrize("session,seq,steps,code", [
    ("zz" * 16, 1, (KEY_A,), "bad_header"),
    (SESSION[:-1], 1, (KEY_A,), "bad_header"),
    (SESSION, 0, (KEY_A,), "bad_header"),
    (SESSION, 2 ** 32, (KEY_A,), "bad_header"),
    (SESSION, True, (KEY_A,), "bad_header"),
    (SESSION, 1, (), "bad_count"),
    (SESSION, 1, (NEUTRAL,) * (wire.MAX_STEPS + 1), "bad_count"),
    (SESSION, 1, (wire.WireStep(3, wire.NEUTRAL),), "bad_step"),
    (SESSION, 1, (wire.WireStep(wire.OP_REPORT, bytes(11)),), "bad_step"),
    (SESSION, 1, (wire.WireStep(wire.OP_REPORT, wire.NEUTRAL, -1),), "bad_step"),
    (SESSION, 1, (wire.WireStep(wire.OP_REPORT, wire.NEUTRAL, 1.5),), "bad_step"),
    (SESSION, 1, (wire.WireStep(wire.OP_REPORT, KEY_A.report, wire.MAX_HOLD_GAP_MS + 1),), "hold_gap"),
    (SESSION, 1, (wire.WireStep(wire.OP_REPORT, wire.NEUTRAL, wire.MAX_DELAY_MS),) * 6, "too_long"),
])
def test_encoder_refuses_what_the_device_would_reject(session, seq, steps, code) -> None:
    with pytest.raises(ValueError, match=code):
        wire.encode_sequence(session, seq, steps)


def test_initially_held_state_applies_to_leading_absolute_steps() -> None:
    step = wire.WireStep(wire.OP_ABSOLUTE, bytes(12), wire.MAX_HOLD_GAP_MS + 1)
    assert wire.validate_sequence(wire.encode_sequence(SESSION, 1, (step,))).code == "ok"
    with pytest.raises(ValueError, match="hold_gap"):
        wire.encode_sequence(SESSION, 1, (step,), initially_held=True)


def test_maximum_size_body_is_accepted() -> None:
    body = wire.encode_sequence(SESSION, 9, (NEUTRAL,) * wire.MAX_STEPS)
    assert wire.validate_sequence(body).code == "ok"
    assert wire.validate_sequence(body + bytes(wire.STEP_SIZE)).code == "bad_length"
