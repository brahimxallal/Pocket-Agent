"""Bench test for the stock MacroSilicon D7: can its VGA slot emit HD over Full Speed?

Windows only. Requires hidapi, numpy, opencv-python, and an FFmpeg executable with
DirectShow. Normal operation reads the hardware. --trial enables a reversible
RAM-only experiment after verifying USB speed, stock EEPROM and table contents.
No EDID, EEPROM or firmware image is written. Pixel data stays in memory.

References:
https://github.com/BertoldVdb/ms-tools
https://github.com/NKTKLN/ms2109-d7-1024x600/blob/main/docs/reverse-engineering.md
"""

import argparse
import contextlib
import ctypes
from ctypes import wintypes
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import time

STOCK_HASH = "22e7e445b14043fe0796a51791634769296111c6565d27847798ab8f55936417"
VID, PID = 0x345F, 0x2109
VGA_SLOT, HD_SLOT = 10, 5  # zero-based indices of known factory timing records
TABLES = ((0xC575, 6, 1, 4), (0xC5B7, 6, 1, 4), (0xC60C, 21, 0, 21))


def usb_link():
    """Read actual speed and active streaming pipe size from the Windows hub."""
    command = """
$d = @(Get-PnpDevice -PresentOnly | Where-Object {$_.InstanceId -match '^USB\\\\VID_345F&PID_2109\\\\'})
if ($d.Count -ne 1) { throw 'Expected exactly one physical dongle' }
$p = Get-PnpDeviceProperty -InstanceId $d[0].InstanceId -KeyName DEVPKEY_Device_Parent,DEVPKEY_Device_LocationInfo
@{parent=$p[0].Data;location=$p[1].Data} | ConvertTo-Json -Compress
"""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        capture_output=True,
        text=True,
        check=True,
    )
    device = json.loads(result.stdout)
    match = re.search(r"Port_#(\d+)", str(device.get("location") or ""))
    if match is None:
        raise RuntimeError("Cannot determine USB hub port number from device location")
    port = int(match[1])
    hub = (
        "\\\\?\\"
        + device["parent"].replace("\\", "#")
        + "#{f18a0e88-c30c-11d0-8815-00a0c906bed8}"
    )
    win = ctypes.WinDLL("kernel32", use_last_error=True)
    win.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    win.CreateFileW.restype = wintypes.HANDLE
    win.DeviceIoControl.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    win.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = win.CreateFileW(hub, 0, 3, None, 3, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        buf = ctypes.create_string_buffer(4096)
        struct.pack_into("<I", buf, 0, port)
        returned = wintypes.DWORD()
        if not win.DeviceIoControl(
            handle, 0x220448, buf, len(buf), buf, len(buf), ctypes.byref(returned), None
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        if returned.value < 24 or struct.unpack_from("<HH", buf.raw, 12) != (VID, PID):
            raise RuntimeError("USB port identity changed")
        # USB_NODE_CONNECTION_INFORMATION_EX and USB_PIPE_INFO use byte packing.
        pipes = buf.raw[35 : returned.value]
        packets = [
            int.from_bytes(pipes[i + 4 : i + 6], "little")
            for i in range(0, len(pipes) - 10, 11)
            if pipes[i : i + 3] == b"\x07\x05\x83"
        ]
        return {"speed_enum": buf.raw[23], "video_pipe_packet_sizes": packets}
    finally:
        win.CloseHandle(handle)


class Dongle:
    def __init__(self):
        import hid

        matches = [d for d in hid.enumerate(VID, PID) if d.get("usage_page") == 0xFF00]
        if len(matches) != 1:
            raise RuntimeError("Expected exactly one D7 vendor HID interface")
        self.dev = hid.device()
        self.dev.open_path(matches[0]["path"])

    def read(self, address, length, *, eeprom=False):
        opcode, step = (0xE5, 5) if eeprom else (0xB5, 1)
        data = bytearray()
        for pos in range(address, address + length, step):
            header = bytes((0, opcode, pos >> 8, pos & 255))
            self.dev.send_feature_report(header + bytes(5))
            reply = bytes(self.dev.get_feature_report(0, 9))
            if len(reply) != 9 or reply[:4] != header:
                raise RuntimeError(f"Readback mismatch at {pos:04x}")
            data.extend(reply[4 : 4 + min(step, address + length - pos)])
        return bytes(data)

    def write_trial_field(self, address, value):
        allowed = {
            (base + VGA_SLOT * stride + offset, n) for base, stride, offset, n in TABLES
        }
        if (address, len(value)) not in allowed:
            raise ValueError("Address outside trial fields")
        for pos, byte in enumerate(value, address):
            self.dev.send_feature_report(
                bytes((0, 0xB6, pos >> 8, pos & 255, byte, 0, 0, 0, 0))
            )
        if self.read(address, len(value)) != value:
            raise RuntimeError(f"RAM verification failed at {address:04x}")


def trial_fields(dongle):
    changes = []
    for base, stride, offset, length in TABLES:
        src = dongle.read(base + HD_SLOT * stride, stride)
        old = dongle.read(base + VGA_SLOT * stride, stride)
        wh_offset = 5 if stride == 21 else 1
        if struct.unpack_from(">HH", src, wh_offset) != (
            1280,
            720,
        ) or struct.unpack_from(">HH", old, wh_offset) != (640, 480):
            raise RuntimeError("VGA/HD table layout does not match this experiment")
        expected_ids = (7, 7) if stride == 21 else (HD_SLOT + 1, VGA_SLOT + 1)
        if (src[0], old[0]) != expected_ids:
            raise RuntimeError("Unexpected factory record IDs")
        addr = base + VGA_SLOT * stride + offset
        changes.append(
            (addr, old[offset : offset + length], src[offset : offset + length])
        )
    return changes


def raw_capture(ffmpeg, count=8, *, size="640x480", fps=5, observe=None, sample=None):
    """Copy original MJPEG packets from the verified USB device and decode locally."""
    import cv2
    import numpy as np

    listing = subprocess.run(
        [ffmpeg, "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
        capture_output=True,
        timeout=12,
    ).stderr.decode(errors="replace")
    paths = [
        x
        for x in re.findall(r'Alternative name "([^"]+)"', listing)
        if "vid_345f&pid_2109&mi_00" in x.lower()
    ]
    if len(paths) != 1:
        raise RuntimeError("Cannot select the exact D7 video interface")
    cmd = [
        ffmpeg,
        "-nostdin",
        "-loglevel",
        "error",
        "-f",
        "dshow",
        "-probesize",
        "32",
        "-analyzeduration",
        "0",
        "-video_size",
        size,
        "-framerate",
        str(fps),
        "-vcodec",
        "mjpeg",
        "-i",
        "video=" + paths[0],
        "-map",
        "0:v:0",
        "-an",
        "-c:v",
        "copy",
        "-frames:v",
        str(count),
        "-f",
        "mjpeg",
        "-flush_packets",
        "1",
        "pipe:1",
    ]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            if observe:
                time.sleep(2)
                observe()
            try:
                packets, _ = proc.communicate(timeout=12)
                timed_out = False
            except subprocess.TimeoutExpired:
                proc.kill()
                packets, _ = proc.communicate()
                timed_out = True
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
    if proc.returncode and not timed_out:
        raise RuntimeError(f"DirectShow stream failed (exit {proc.returncode})")
    dims = []
    for data in re.findall(b"\xff\xd8.*?\xff\xd9", packets, re.S):
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise RuntimeError("Invalid JPEG from capture device")
        if sample is not None and not dims:
            sample.write_bytes(data)
        dims.append([frame.shape[1], frame.shape[0], len(data)])
    if len(dims) != count and not timed_out:
        raise RuntimeError(f"Expected {count} complete JPEGs, received {len(dims)}")
    return dims


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", action="store_true")
    parser.add_argument(
        "--descriptor-trial",
        action="store_true",
        help="Also patch D7 Full Speed descriptor RAM during the hook trial",
    )
    parser.add_argument(
        "--hook-trial",
        action="store_true",
        help="Test the volatile Full Speed mode-setup hook",
    )
    parser.add_argument(
        "--backup",
        action="store_true",
        help="Save the twice-verified stock EEPROM locally",
    )
    parser.add_argument(
        "--save-sample",
        action="store_true",
        help="Explicitly write one trial JPEG sample to wireless.private/d7-hd-experiment/trial-packet.jpg (off by default)",
    )
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    if args.descriptor_trial:
        args.hook_trial = True
    speed = usb_link()["speed_enum"]
    dongle = Dongle()
    try:
        rev = dongle.read(0xF800, 3)
        if rev != bytes.fromhex("d7109a"):
            raise RuntimeError("Unknown chip revision")
        factory = dongle.read(0, 2048, eeprom=True)
        if hashlib.sha256(factory).hexdigest() != STOCK_HASH or factory != dongle.read(
            0, 2048, eeprom=True
        ):
            raise RuntimeError("Stock EEPROM fingerprint or repeat read mismatch")
        private = Path(__file__).resolve().parents[1] / "wireless.private"
        backup = private / "d7-hd-experiment" / "factory-eeprom.bin"
        if args.backup and not backup.exists():
            if not private.is_dir():
                raise RuntimeError("Expected the project's private directory")
            backup.parent.mkdir(exist_ok=True)
            with backup.open("xb") as output:
                output.write(factory)
        if not backup.is_file() or backup.read_bytes() != factory:
            raise RuntimeError("Verified local factory backup required")
        fields = trial_fields(dongle)
        report = {
            "revision": rev.hex("."),
            "speed_enum": speed,
            "eeprom_verified": True,
        }
        if args.trial or args.hook_trial:
            if speed != 1:
                raise RuntimeError("Test requires a verified 12 Mbit/s Full Speed link")

            def observe(stage):
                report[stage + "_raster"] = {
                    label: struct.unpack(">HH", dongle.read(address, 4))
                    for label, address in (
                        ("input", 0xC71F),
                        ("output", 0xC703),
                        ("scaled", 0xC714),
                    )
                }
                if args.hook_trial and stage == "trial":
                    from .d7_hd_hook import MARKER

                    report["hook_executed"] = dongle.read(MARKER, 1) == b"\x01"
                report[stage + "_link"] = usb_link()
                report[stage + "_raster_fps"] = (
                    int.from_bytes(dongle.read(0xC709, 2), "big") / 100
                )

            report["baseline"] = raw_capture(
                args.ffmpeg,
                fps=10 if args.hook_trial else 5,
                observe=lambda: observe("baseline"),
            )
            if len(report["baseline"]) != 8 or any(
                f[:2] != [640, 480] for f in report["baseline"]
            ):
                raise RuntimeError("Unexpected baseline dimensions")
            touched = []
            try:
                if args.hook_trial:
                    from .d7_hd_hook import active_hook

                    hook = active_hook(dongle, update_descriptor=args.descriptor_trial)
                else:
                    hook = contextlib.nullcontext()
                    for addr, old, new in fields:
                        touched.append((addr, old))
                        dongle.write_trial_field(addr, new)
                with hook:
                    report["trial"] = raw_capture(
                        args.ffmpeg,
                        observe=lambda: observe("trial"),
                        sample=(backup.parent / "trial-packet.jpg") if args.save_sample else None,
                    )
            except (RuntimeError, subprocess.TimeoutExpired) as exc:
                report["trial_error"] = type(exc).__name__
                report["trial"] = []
            finally:
                failures = []
                for addr, original in reversed(touched):
                    try:
                        dongle.write_trial_field(addr, original)
                    except OSError:
                        failures.append(addr)
                    except RuntimeError:
                        failures.append(addr)
                if failures:
                    raise RuntimeError(
                        "Disconnect USB power to restore RAM before any further test"
                    )
            report["recovery"] = raw_capture(
                args.ffmpeg, fps=10 if args.hook_trial else 5
            )
            report["restored_VGA"] = len(report["recovery"]) == 8 and all(
                f[:2] == [640, 480] for f in report["recovery"]
            )
            report["all_trial_JPEGs_720p"] = bool(report["trial"]) and all(
                f[:2] == [1280, 720] for f in report["trial"]
            )
            name = (
                "active-hook-trial.json" if args.hook_trial else "vga-slot-trial.json"
            )
            if args.descriptor_trial:
                name = "descriptor-hook-trial.json"
            (backup.parent / name).write_text(json.dumps(report, indent=2))
        print(json.dumps(report))
    finally:
        dongle.dev.close()


if __name__ == "__main__":
    main()
