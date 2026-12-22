"""Write the gate node's settings as an NVS CSV for ESP-IDF's nvs_partition_gen.py.

    python make_settings.py --ssid HOME --url wss://192.168.1.10:8790/ --host-cert node-link.crt > settings.csv
    python $IDF_PATH/components/nvs_flash/nvs_partition_generator/nvs_partition_gen.py generate settings.csv nvs.bin 0x6000
    esptool.py --chip esp32c3 write_flash 0x9000 nvs.bin

The Wi-Fi password, the WebSocket token and the approval key come from environment
variables, never from the command line, so they stay out of shell history:

    WIFI_PASS          the Wi-Fi password (empty for an open network)
    POCKET_GATE_TOKEN  bearer token the host checks; made up and printed once if unset
    POCKET_GATE_KEY    approval key, 64 hex characters (32 bytes); made up and printed once if unset

The link is wss:// with the host's certificate pinned: --host-cert is the PEM that
tools/make_host_cert.py made (the host serves it with its key). A plain ws:// URL is refused
unless --allow-plain is given; then approvals and the token cross the LAN in the clear.

Give the host the same token and key. Anything printed goes to stderr, never into the CSV
on stdout. Delete settings.csv and nvs.bin once the board is flashed: they hold the secrets.
"""
import argparse
import base64
import csv
import hashlib
import os
import re
import secrets
import sys

# Pins a SuperMini brings out; 18/19 are USB and 11-17 the flash.
PINS = set(range(0, 11)) | {20, 21}
BOARDS = {"proto": (8, 9), "new": (6, 7)}   # (SDA, SCL)


def pin(text: str) -> int:
    p = int(text)
    if p not in PINS:
        raise argparse.ArgumentTypeError(f"GPIO{p} can't be used on a C3 SuperMini (18/19 are USB, 11-17 flash)")
    return p


PEM_BEGIN = "-----BEGIN CERTIFICATE-----"
PEM_END = "-----END CERTIFICATE-----"


def read_cert(path: str) -> tuple[str, str]:
    """Check the file is one PEM certificate the node can hold; return it and its SHA-256."""
    with open(path, encoding="ascii") as f:
        text = f.read()
    if text.count(PEM_BEGIN) != 1 or text.count(PEM_END) != 1 or "PRIVATE KEY" in text:
        raise ValueError(f"{path} must hold exactly one certificate and no key")
    if len(text.encode()) >= 4000:
        raise ValueError("the certificate is too big for an NVS string (4000 bytes)")
    body = text.split(PEM_BEGIN, 1)[1].split(PEM_END, 1)[0]
    der = base64.b64decode("".join(body.split()), validate=True)
    return text, hashlib.sha256(der).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ssid", required=True)
    ap.add_argument("--pass-env", default="WIFI_PASS")
    ap.add_argument("--url", required=True, help="host WebSocket URL, wss://host:port/ (ws:// needs --allow-plain)")
    ap.add_argument("--host-cert", help="the host's node-link certificate (PEM), pinned for wss://")
    ap.add_argument("--allow-plain", action="store_true",
                    help="accept a ws:// URL: the token and every approval then cross the network unencrypted")
    ap.add_argument("--hostname", default="pocket-gate")
    ap.add_argument("--board", choices=sorted(BOARDS), default="proto",
                    help="proto: OLED on SDA=8/SCL=9; new: SDA=6/SCL=7")
    ap.add_argument("--sda", type=pin, help="overrides --board")
    ap.add_argument("--scl", type=pin, help="overrides --board")
    ap.add_argument("--button", type=pin, default=3)
    ap.add_argument("--led", type=int, default=-1, help="status LED pin, active low (-1: none; 8 on boards with the OLED on 6/7)")
    ap.add_argument("--oled-addr", type=lambda t: int(t, 0), default=0x3C, choices=[0x3C, 0x3D])
    ap.add_argument("--flip", action="store_true", help="turn the picture upside down")
    a = ap.parse_args()

    sda, scl = BOARDS[a.board]
    sda = a.sda if a.sda is not None else sda
    scl = a.scl if a.scl is not None else scl
    used = [sda, scl, a.button]
    if len(set(used)) != 3:
        print("SDA, SCL and the button need three different pins", file=sys.stderr)
        return 2
    led = 255 if a.led < 0 else a.led
    if led != 255 and (led not in PINS or led in used):
        print(f"LED pin {a.led} is not free", file=sys.stderr)
        return 2
    if not re.match(r"^wss?://[\x21-\x7e]+$", a.url) or len(a.url) > 127:
        print("--url must start with ws:// or wss:// and be under 128 characters", file=sys.stderr)
        return 2
    host_cert = fingerprint = None
    if a.url.startswith("wss://"):
        if not a.host_cert:
            print("wss:// needs --host-cert (make one with tools/make_host_cert.py)", file=sys.stderr)
            return 2
        try:
            host_cert, fingerprint = read_cert(a.host_cert)
        except (OSError, ValueError) as e:
            print(f"--host-cert: {e}", file=sys.stderr)
            return 2
    elif not a.allow_plain:
        print("ws:// is refused: use wss:// with --host-cert, or add --allow-plain on a network you trust",
              file=sys.stderr)
        return 2
    if len(a.ssid.encode()) > 32:
        print("the SSID is longer than 32 bytes", file=sys.stderr)
        return 2

    password = os.environ.get(a.pass_env)
    if password is None:
        print(f"set {a.pass_env} first (empty for an open network)", file=sys.stderr)
        return 2
    if len(password.encode()) > 64:
        print("the Wi-Fi password is longer than 64 bytes", file=sys.stderr)
        return 2

    token = os.environ.get("POCKET_GATE_TOKEN") or secrets.token_hex(32)
    if not re.match(r"^[\x21-\x7e]{32,96}$", token):
        print("POCKET_GATE_TOKEN must be 32 to 96 printable characters with no spaces", file=sys.stderr)
        return 2
    key = os.environ.get("POCKET_GATE_KEY") or secrets.token_hex(32)
    if not re.match(r"^[0-9a-fA-F]{64}$", key):
        print("POCKET_GATE_KEY must be 64 hex characters (32 bytes)", file=sys.stderr)
        return 2

    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(["key", "type", "encoding", "value"])
    w.writerow(["pocket", "namespace", "", ""])
    for k, v in (("ssid", a.ssid), ("pass", password), ("url", a.url), ("token", token), ("hostname", a.hostname)):
        w.writerow([k, "data", "string", v])
    w.writerow(["appr_key", "data", "hex2bin", key.lower()])
    if host_cert:   # nvs_partition_gen reads the file itself, as the S3 tool does for its cert
        w.writerow(["host_cert", "file", "string", os.path.abspath(a.host_cert)])
    for k, v in (("sda", sda), ("scl", scl), ("button", a.button), ("led", led), ("oled_addr", a.oled_addr),
                 ("flip", int(a.flip)), ("allow_plain", int(a.allow_plain))):
        w.writerow([k, "data", "u8", v])
    if fingerprint:
        print(f"pinned host certificate SHA-256: {fingerprint}", file=sys.stderr)
    if "POCKET_GATE_TOKEN" not in os.environ:
        print(f"POCKET_GATE_TOKEN={token}", file=sys.stderr)
    if "POCKET_GATE_KEY" not in os.environ:
        print(f"POCKET_GATE_KEY={key}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
