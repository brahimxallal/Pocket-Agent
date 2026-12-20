"""Pure S3 sequence logic, using synthetic packets and injected device callbacks."""
from pathlib import Path
import shutil
import subprocess
import struct
import zlib

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def firmware(tmp_path_factory):
    compiler = shutil.which("g++")
    assert compiler is not None, "Native C++ compiler required for this track"
    binary = tmp_path_factory.mktemp("wireless-sequence") / "test.exe"
    result = subprocess.run(
        [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror",
         "-I", str(ROOT / "firmware/esp32s3_capture/src"),
         "-I", str(ROOT / "firmware/wireless_common"),
         str(ROOT / "tests/wireless_sequence.cpp"), "-o", str(binary)],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return binary


def test_all_conformance_vectors(firmware):
    result = subprocess.run(
        [str(firmware), "vectors", str(ROOT / "tests/conformance/sequence_vectors.txt")],
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("case", [
    "player_done", "player_failed", "player_release_failed", "player_cancel",
    "player_gates", "player_identity", "player_zero_delay", "player_lease",
])
def test_player(firmware, case):
    result = subprocess.run([str(firmware), case], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("case", ["uart_retry", "uart_ack", "uart_negative_ack", "uart_probe", "uart_stop_guard"])
def test_uart_policy(firmware, case):
    result = subprocess.run([str(firmware), case], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr


def test_frame_history_and_input_barrier(firmware):
    result = subprocess.run([str(firmware), "frames"], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("case", ["retained_after_failure", "baud_probe", "baud_fallback",
                                 "baud_keep", "baud_release_boot", "baud_disabled", "baud_usb_failure",
                                 "baud_release_session_mismatch"])
def test_review_fixes(firmware, case):
    result = subprocess.run([str(firmware), case], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr


def test_validation_order_and_bounds(firmware, tmp_path):
    from wireless_kvm.sequence_wire import WireStep, encode_sequence, validate_sequence

    neutral = bytes(12)
    good = encode_sequence("00" * 16, 1, [WireStep(2, neutral)])
    cases = [(False, b""), (False, good[:35]), (False, good + bytes(16 * 1024))]

    def changed(body, offset, value, crc=True):
        body = bytearray(body)
        body[offset] = value
        if crc:
            body[-4:] = struct.pack(">I", zlib.crc32(body[:-4]))
        return bytes(body)

    cases += [
        (False, changed(changed(good, 0, 0), -1, 42, False)),  # magic before CRC
        (False, changed(good, 26, 1, False)),  # CRC before header
        (False, changed(changed(good, 26, 1), 25, 0)),  # header before count
        (False, changed(changed(good, 25, 0), 32, 0)),  # count before step
        (False, encode_sequence("00" * 16, 0xffffffff, [WireStep(2, neutral)] * 1024)),
    ]
    held = bytes([0, 0, 4]) + bytes(9)
    two = encode_sequence("00" * 16, 1, [WireStep(2, held, 1000), WireStep(2, neutral)])
    two = changed(two, 35, 233)  # 1001 ms: hold gap
    cases += [(False, two), (False, changed(two, 48, 0))]  # later bad step wins
    absolute = encode_sequence("00" * 16, 1, [WireStep(4, neutral, 1001)])
    cases += [(False, absolute), (True, absolute)]
    vectors = tmp_path / "extended.txt"
    lines = []
    # An empty hex field cannot be represented in the vector text format.
    for index, (held_before, body) in enumerate(cases):
        if body:
            expected = validate_sequence(body, initially_held=held_before).code
            lines.append(f"extended_{index} {int(held_before)} {body.hex()} {expected}")
    vectors.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    result = subprocess.run([str(firmware), "vectors", str(vectors)], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr
