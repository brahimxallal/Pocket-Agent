"""The gate node's answer MAC, so the host can be checked against the firmware.

    mac = HMAC-SHA256(key = 32-byte approval key,
                      msg = "pocket-v3/answer|" + id + "|" + ("yes" if ok else "no") + "|" + digest)
    digest = first 16 hex of SHA-256(code + "\n" + line + "\n" + why), over the ask's text as sent

as lowercase hex. Run it with no arguments to print the known-answer vectors (the same
ones the firmware checks at boot when CONFIG_GATE_HMAC_SELFTEST is on). With --key-env
NAME --id ID --ok/--no it prints the MAC for one answer, reading the key (64 hex chars)
from that environment variable so it stays out of shell history.
"""
import argparse
import hashlib
import hmac
import os
import re
import sys

ID_RE = re.compile(r"^[0-9a-fA-F]{16}$")


def ask_digest(code: str, line: str, why: str) -> str:
    return hashlib.sha256(f"{code}\n{line}\n{why}".encode()).hexdigest()[:16]


def answer_mac(key: bytes, ask_id: str, ok: bool, digest: str) -> str:
    if len(key) != 32:
        raise ValueError("the approval key is 32 bytes")
    if not ID_RE.match(ask_id):
        raise ValueError("an ask id is 16 hex characters")
    msg = f"pocket-v3/answer|{ask_id}|{'yes' if ok else 'no'}|{digest}".encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def answer_ok(key: bytes, ask_id: str, ok: bool, digest: str, mac: str) -> bool:
    """What the host should run on every answer: constant-time compare."""
    return hmac.compare_digest(answer_mac(key, ask_id, ok, digest), mac)


KEYS = [bytes(range(32)), b"\xff" * 32]
VECTORS = [
    (0, "0123456789abcdef", True, ask_digest("7F3A", "press ctrl+w", "closes a window or app")),
    (0, "0123456789abcdef", False, ask_digest("7F3A", "press ctrl+w", "closes a window or app")),
    (1, "fedcba9876543210", True, ask_digest("00AB", "click 512 300", "")),
    (1, "00000000000000ff", False, ask_digest("ZZ99", "type <5 characters>", "x")),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key-env", help="environment variable holding the 64-hex approval key")
    ap.add_argument("--id")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--ok", dest="ok", action="store_true", default=True)
    g.add_argument("--no", dest="ok", action="store_false")
    ap.add_argument("--digest", help="the ask's 16-hex text digest")
    ap.add_argument("--c", action="store_true", help="print the vectors as C for main/gate_mac_vectors.inc")
    a = ap.parse_args()
    if a.key_env:
        key = bytes.fromhex(os.environ.get(a.key_env, ""))
        print(answer_mac(key, a.id or "", a.ok, a.digest or ""))
        return 0
    for k, ask_id, ok, digest in VECTORS:
        mac = answer_mac(KEYS[k], ask_id, ok, digest)
        if a.c:
            print(f'    {{{k}, "{ask_id}", {"true" if ok else "false"}, "{digest}", "{mac}"}},')
        else:
            print(f"key k{k}  id {ask_id}  {'yes' if ok else 'no '}  digest {digest}  {mac}")
    if not a.c:
        print("k0 = bytes 0x00..0x1f, k1 = 32 x 0xff")
    return 0


if __name__ == "__main__":
    sys.exit(main())
