"""Volatile mode-setup hook for the fingerprinted D7 used by d7_hd_trial."""

from contextlib import contextmanager
import time

ENTRY = 0xCC00
BODY = 0xD06E  # only the high byte of the factory LJMP 0xCD6E has to change
MARKER = 0xD0F8
HD_TIMING = 0xC60C + 5 * 21


class RestoreFailed(OSError):
    """USB power must be cycled before another test."""


def hook_bytes(record):
    """8051 hook. Request 2 fps in the D7 raster's hundredths-of-Hz field."""
    if len(record) != 21 or record[0] != 7 or record[5:9] != bytes.fromhex("050002d0"):
        raise ValueError("Expected the D7 factory 1280x720 timing record")
    code = bytearray.fromhex("c0 d0 bf 16 00 30 0e 00 c0 e0 c0 82 c0 83")
    # PUSH PSW; unless event 0x16 and Full Speed, tail-call the stock handler.
    # The D7 ROM at 0x37ed tests the same bit before forcing VGA.
    raster = record[:11] + (200).to_bytes(2, "big") + record[13:]
    for dest, data in ((0xC6FE, raster), (MARKER, b"\1")):
        code.extend((0x90, dest >> 8, dest & 255))  # MOV DPTR,#dest
        for byte in data:
            code.extend((0x74, byte, 0xF0, 0xA3))  # MOV A,#byte; MOVX @DPTR,A; INC DPTR
    code.extend(bytes.fromhex("d0 83 d0 82 d0 e0"))
    tail = len(code)
    code[4] = tail - 5
    code[7] = tail - 8
    code.extend(bytes.fromhex("d0 d0 02 cd 6e"))
    if BODY + len(code) > MARKER or max(code[4], code[7]) > 127:
        raise ValueError("Hook exceeds its scratch region or branch range")
    return bytes(code)


@contextmanager
def active_hook(dongle, *, update_descriptor=False):
    if dongle.read(ENTRY, 3) != bytes.fromhex("02cd6e"):
        raise RuntimeError("Expected original D7 hook entry; power-cycle before retry")
    body = hook_bytes(dongle.read(HD_TIMING, 21))
    originals = {BODY: dongle.read(BODY, len(body)), MARKER: dongle.read(MARKER, 1)}
    allowed = {BODY: len(body), MARKER: 1, ENTRY + 1: 1}
    descriptor = {}
    if update_descriptor:
        # The stock ROM copies the Full Speed configuration to RAM at 0xc03d.
        slot = 0xC0AC
        frame = dongle.read(slot, 42)
        if frame != bytes.fromhex(
            "2a240701008002e00100b80b000000b80b006009002a2c0a000420a107002a2c0a0040420f0080841e00"
        ):
            raise RuntimeError("Full Speed RAM descriptor fingerprint mismatch")
        descriptor = {
            slot + 5: bytes.fromhex("0005d002"),
            slot + 17: (1280 * 720 * 2).to_bytes(4, "little"),
        }
        for addr, data in descriptor.items():
            originals[addr] = dongle.read(addr, len(data))
            allowed[addr] = len(data)

    def write(address, data):
        if allowed.get(address) != len(data):
            raise ValueError("Write exceeds this hook's RAM fields")
        for pos, value in enumerate(data, address):
            dongle.dev.send_feature_report(
                bytes((0, 0xB6, pos >> 8, pos & 255, value, 0, 0, 0, 0))
            )
        if dongle.read(address, len(data)) != data:
            raise RuntimeError("RAM hook readback failed")

    try:
        write(BODY, body)
        write(MARKER, b"\0")
        for addr, data in descriptor.items():
            write(addr, data)
        write(ENTRY + 1, b"\xd0")  # Atomic detour only after the whole body verifies.
        yield
    finally:
        try:
            write(ENTRY + 1, b"\xcd")
            time.sleep(0.1)
            for addr, old in originals.items():
                write(addr, old)
        except (OSError, RuntimeError) as exc:
            raise RestoreFailed(
                "Power-cycle USB to restore factory runtime state"
            ) from exc
