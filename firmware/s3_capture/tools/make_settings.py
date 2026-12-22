"""Write the board's settings as an NVS CSV for ESP-IDF's nvs_partition_gen.py.

    python make_settings.py --ssid HOME --pass-env WIFI_PASS --cert board.crt --key board.key > settings.csv
    python $IDF_PATH/components/nvs_flash/nvs_partition_generator/nvs_partition_gen.py generate settings.csv nvs.bin 0x6000
    esptool.py write_flash 0x9000 nvs.bin

The Wi-Fi password and the token come from environment variables, never from
the command line, so they stay out of shell history. The token is printed once
on stderr for the host's POCKET_BOARD_TOKEN.

Capture profile (--profile, default 720p):
    vga     any UVC dongle, the mode in --width/--height/--fps (the V3 default before)
    720p    the MS2109 "D7" dongle (345f:2109) through its RAM hook, 1280x720, about 8 FPS
    1080p   the same hook at 1920x1080, about 4-7 FPS depending on the screen
A dongle that isn't the D7 falls back to the vga settings. --d7-usb-fps and --d7-raster
override the hook's timing (0 keeps the profile's default: 10/10 for 720p, 10/2 for 1080p).
"""
import argparse
import csv
import os
import secrets
import sys

PROFILES = {"vga": 0, "720p": 1, "1080p": 2}   # NVS key "profile", u8


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ssid", required=True)
    ap.add_argument("--pass-env", default="WIFI_PASS")
    ap.add_argument("--hostname", default="pocket-capture")
    ap.add_argument("--cert", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=480)
    ap.add_argument("--fps", type=int, default=20)
    ap.add_argument("--max-fps", type=int, default=20)
    ap.add_argument("--profile", choices=list(PROFILES), default="720p")
    ap.add_argument("--d7-usb-fps", type=int, choices=[0, 5, 10, 15, 20], default=0)
    ap.add_argument("--d7-raster", type=int, choices=[0, 2, 5, 10, 15, 20], default=0)
    a = ap.parse_args()
    password = os.environ.get(a.pass_env)
    if password is None:
        print(f"set {a.pass_env} first", file=sys.stderr)
        return 2
    token = os.environ.get("POCKET_BOARD_TOKEN") or secrets.token_hex(32)
    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(["key", "type", "encoding", "value"])
    w.writerow(["pv2", "namespace", "", ""])
    for key, value in (("ssid", a.ssid), ("pass", password), ("token", token), ("hostname", a.hostname)):
        w.writerow([key, "data", "string", value])
    w.writerow(["cert", "file", "string", os.path.abspath(a.cert)])
    w.writerow(["key", "file", "string", os.path.abspath(a.key)])
    for key, enc, value in (("width", "u16", a.width), ("height", "u16", a.height), ("fps", "u8", a.fps),
                            ("max_fps", "u8", a.max_fps), ("profile", "u8", PROFILES[a.profile]),
                            ("d7_fps", "u8", a.d7_usb_fps), ("d7_raster", "u8", a.d7_raster)):
        w.writerow([key, "data", enc, value])
    if "POCKET_BOARD_TOKEN" not in os.environ:
        print(f"POCKET_BOARD_TOKEN={token}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
