"""Local provisioning only. Creates private files; never flashes or contacts a device."""
import argparse
import ast
import getpass
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def _c_string(value: str) -> str:
    """Escape a Python string as a C/C++ string literal without JSON \\uXXXX escapes."""
    out = ['"']
    prev_q = False
    for ch in value:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif ch == "?" and prev_q:
            out.append("\\?")
        elif code < 0x20 or code == 0x7F:
            out.append(f"\\{code:03o}")
        else:
            out.append(ch)
        prev_q = ch == "?"
    out.append('"')
    return "".join(out)


def _write_private(path: Path, text: str, *, encoding="utf-8", user=None):
    """Create a secret-bearing file with restrictive permissions BEFORE writing bytes."""
    data = text.encode(encoding)
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    fd = os.open(path, flags, 0o600)
    try:
        if os.name == "nt":
            os.close(fd)
            fd = None
            owner = user or getpass.getuser()
            subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{owner}:F", "SYSTEM:F"],
                check=True, capture_output=True,
            )
            with open(path, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        else:
            try:
                handle = os.fdopen(fd, "wb")
            except BaseException:
                os.close(fd)
                fd = None
                raise
            fd = None
            with handle:
                if hasattr(os, "fchmod"):
                    os.fchmod(handle.fileno(), 0o600)
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
    except BaseException:
        if fd is not None:
            os.close(fd)
        path.unlink(missing_ok=True)
        raise


def _generate_cert(openssl: str, address: str, cert: Path, key: Path):
    base = [
        openssl, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
        "-nodes", "-days", "3650", "-subj", "/CN=wireless-kvm",
    ]
    with_ca = [*base, "-addext", "basicConstraints=critical,CA:TRUE",
               "-addext", f"subjectAltName=IP:{address}", "-keyout", str(key), "-out", str(cert)]
    result = subprocess.run(with_ca, check=False, capture_output=True)
    if result.returncode == 0:
        return
    stderr = result.stderr.decode("utf-8", "replace").lower()
    if "basicconstraints" in stderr or "addext" in stderr:
        fallback = [*base, "-addext", f"subjectAltName=IP:{address}", "-keyout", str(key), "-out", str(cert)]
        subprocess.run(fallback, check=True, capture_output=True)
        return
    raise subprocess.CalledProcessError(result.returncode, with_ca, result.stdout, result.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device-ip", required=True, help="Reserved S3 IPv4 address, included in TLS certificate")
    parser.add_argument("--reuse-hid-settings", action="store_true", help="Read Wi-Fi/static-IP macros locally from the original private HID header; never print them")
    args = parser.parse_args()
    address = str(ipaddress.IPv4Address(args.device_ip))
    destination = ROOT / "wireless.private"
    header = ROOT / "firmware/esp32s3_capture/src/settings.local.h"
    if destination.exists() or header.exists():
        parser.error("Private provisioning already exists; preserve it. No overwrite performed.")
    openssl = shutil.which("openssl")
    if not openssl and os.name == "nt":
        candidate = Path("C:/Program Files/Git/usr/bin/openssl.exe")
        if candidate.is_file():
            openssl = str(candidate)
    if not openssl:
        parser.error("OpenSSL is required for local TLS certificate generation")
    values = {}
    if args.reuse_hid_settings:
        text = (ROOT / "firmware/esp32s3_hid/include/wifi_config.local.h").read_text(encoding="utf-8-sig")
        for name, literal in re.findall(r'^\s*#define\s+(WIFI_\w+)\s+("(?:[^"\\]|\\.)*")', text, re.M):
            values[name] = ast.literal_eval(literal)
    ssid = values.get("WIFI_SSID") or getpass.getpass("Wi-Fi SSID (hidden): ")
    password = values.get("WIFI_PASS") or getpass.getpass("Wi-Fi password (hidden): ")
    if "\0" in ssid or "\0" in password or not 1 <= len(ssid.encode()) <= 32 or not 8 <= len(password.encode()) <= 63:
        parser.error("Expected SSID up to 32 bytes and WPA passphrase of 8..63 bytes")
    static_ip = values.get("WIFI_STATIC_IP", "")
    if static_ip and static_ip != address:
        parser.error("Existing static IP differs from --device-ip; reconcile the address before provisioning")
    user = getpass.getuser() if os.name == "nt" else None
    old_umask = os.umask(0o077) if os.name != "nt" else None
    try:
        destination.mkdir(mode=0o700)
        if os.name == "nt":
            subprocess.run(["icacls", str(destination), "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F", "SYSTEM:(OI)(CI)F"], check=True, capture_output=True)
        cert, key = destination / "device-cert.pem", destination / "device-key.pem"
        _generate_cert(openssl, address, cert, key)
        if os.name != "nt":
            key.chmod(0o600)
            cert.chmod(0o600)
        token = secrets.token_hex(32)
        _write_private(destination / "device-token", token + "\n", encoding="ascii", user=user)
        settings = {"WK_SSID": ssid, "WK_PASSWORD": password, "WK_TOKEN": token,
                    "WK_CERT": cert.read_text(), "WK_KEY": key.read_text(),
                    "WK_IP": static_ip, "WK_GATEWAY": values.get("WIFI_GATEWAY", ""),
                    "WK_NETMASK": values.get("WIFI_NETMASK", "")}
        header_text = ("// PRIVATE: credentials and TLS key. Do not publish source or built firmware.\n"
                       + "\n".join(f"#define {name} {_c_string(value)}" for name, value in settings.items()) + "\n")
        _write_private(header, header_text, encoding="utf-8", user=user)
        config = {"mcpServers": {"wireless-kvm": {"command": sys_executable(), "args": [str(ROOT / "wireless_kvm/mcp.py"), "--url", f"https://{address}", "--token-file", str(destination / "device-token"), "--ca-file", str(cert)]}}}
        _write_private(destination / "mcp-client.json", json.dumps(config, indent=2), encoding="utf-8", user=user)
        launch = config["mcpServers"]["wireless-kvm"]
        toml = "[mcp_servers.wireless-kvm]\ncommand = " + json.dumps(launch["command"]) + "\nargs = " + json.dumps(launch["args"]) + "\nstartup_timeout_sec = 10\ntool_timeout_sec = 120\nenabled = false\n"
        _write_private(destination / "codex-mcp.toml", toml, encoding="utf-8", user=user)
    finally:
        if old_umask is not None:
            os.umask(old_umask)
    print("Private provisioning and MCP configuration created locally. Nothing was flashed or connected.")


def sys_executable():
    import sys
    return sys.executable


if __name__ == "__main__":
    main()
