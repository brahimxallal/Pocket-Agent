"""Operator launcher: serve the compact wireless agent on the authenticated HTTP MCP endpoint.

Reads the device address and private file paths from ``wireless.private/mcp-client.json``
(as ``video_mode`` does) and prints none of them. Runs in the foreground until Ctrl+C.
The endpoint has no TLS of its own: bind it to loopback, or to a private VPN address
for remote use. Never forward a public port to it.

    python -m wireless_kvm.remote --new-token
    python -m wireless_kvm.remote --layout fr --bind 127.0.0.1 --engine --target-os windows
"""
import argparse
import getpass
import ipaddress
import json
import os
import secrets
import socket
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "wireless.private"
TOKEN = PRIVATE / "http-mcp-token"
_RESERVED_EXTRA = (
    "--http-token-file",
    "--token-file",
    "--ca-file",
    "--backend",
    "--keyboard-layout",
)


def _new_token() -> int:
    if TOKEN.exists():
        print("The HTTP token file already exists; it was not replaced.")
        return 0
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    token_bytes = secrets.token_urlsafe(48).encode("ascii")
    temporary = PRIVATE / (".http-mcp-token-" + uuid.uuid4().hex + ".tmp")
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    fd = os.open(temporary, flags, 0o600)
    try:
        if os.name == "nt":
            os.close(fd)
            fd = None
            user = os.environ.get("USERNAME") or getpass.getuser()
            if not user or any(c in user for c in "\r\n\0"):
                raise RuntimeError("cannot determine owner for token ACL")
            # Current user only, applied while temp file is still empty.
            subprocess.run(["icacls", str(temporary), "/inheritance:r", "/grant:r", f"{user}:F"],
                           check=True, capture_output=True)
            with open(temporary, "wb") as handle:
                handle.write(token_bytes)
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
                handle.write(token_bytes)
                handle.flush()
                os.fsync(handle.fileno())
        if TOKEN.exists():
            print("The HTTP token file already exists; it was not replaced.")
            return 0
        os.replace(temporary, TOKEN)
    finally:
        if fd is not None:
            os.close(fd)
        temporary.unlink(missing_ok=True)
    print(f"Created {TOKEN}. Copy its content to the remote client yourself; it is never printed.")
    return 0


def source_address(peer, *, socket_factory=socket.socket, resolver=socket.getaddrinfo):
    """Ask the routing table with UDP connect; no datagram is sent."""
    for family, kind, protocol, _, destination in resolver(peer, 9, type=socket.SOCK_DGRAM):
        try:
            with socket_factory(family, kind, protocol) as connection:
                connection.connect(destination)
                return connection.getsockname()[0]
        except OSError:
            continue
    raise ValueError("no route to peer")


def _private_bind(bind):
    if bind == "localhost":
        bind = "127.0.0.1"
    address = ipaddress.ip_address(bind)
    networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7")
    if address.is_loopback or any(address in ipaddress.ip_network(network) for network in networks):
        return str(address)
    raise ValueError("unsafe listen address")


def server_arguments(bind: str, port: int, layout: str, extra: list, *, url=None, stdio=False) -> list:
    for item in extra:
        if isinstance(item, str):
            option = item.partition("=")[0]
            if option in _RESERVED_EXTRA or (
                option.startswith("--") and len(option) > 2
                and any(flag.startswith(option) for flag in _RESERVED_EXTRA)
            ):
                raise ValueError(f"reserved option cannot be overridden: {option}")
    configuration = PRIVATE / "mcp-client.json"
    if configuration.exists():
        options = json.loads(configuration.read_text(encoding="utf-8"))
        args = options["mcpServers"]["wireless-kvm"]["args"]
        configured_url, token_file, ca_file = (args[args.index(key) + 1]
                                              for key in ("--url", "--token-file", "--ca-file"))
        url = url or configured_url
    else:
        if not url:
            raise ValueError("--url is required when mcp-client.json is absent")
        token_file, ca_file = str(PRIVATE / "device-token"), str(PRIVATE / "device-cert.pem")
    transport = [] if stdio else ["--bind", bind, "--port", str(port), "--http-token-file", str(TOKEN)]
    return [*transport, "--backend", "wireless", "--url", url, "--token-file", token_file, "--ca-file", ca_file,
            "--keyboard-layout", layout, *extra]


def main(argv=None, *, route_resolver=source_address, serve=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    binding = parser.add_mutually_exclusive_group()
    binding.add_argument("--stdio", action="store_true", help="local MCP client; no HTTP listener or bearer")
    binding.add_argument("--bind", default="127.0.0.1", help="literal private listen address (default loopback)")
    binding.add_argument("--bind-route", metavar="PEER", help="choose the local source address toward PEER")
    parser.add_argument("--url", help="device HTTPS URL (required without mcp-client.json)")
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--layout", choices=["us", "fr"], help="target keyboard layout")
    parser.add_argument("--new-token", action="store_true", help="create the HTTP bearer token file and exit")
    args, extra = parser.parse_known_args(argv)
    if args.new_token:
        return _new_token()
    if not args.layout:
        parser.error("--layout is required")
    if not args.stdio and not TOKEN.exists():
        parser.error("no HTTP token yet: run with --new-token first")
    try:
        bind = None if args.stdio else _private_bind(route_resolver(args.bind_route) if args.bind_route else args.bind)
    except (OSError, ValueError):
        parser.error("cannot select a private route; the endpoint is never bound to a public or wildcard address")
    try:
        arguments = server_arguments(bind, args.port, args.layout, extra, url=args.url, stdio=args.stdio)
    except (OSError, ValueError, KeyError, IndexError):
        if not (PRIVATE / "mcp-client.json").exists() and not args.url:
            parser.error("--url is required when mcp-client.json is absent")
        parser.error("invalid device configuration; check local paths and options")
    if serve is None:
        if args.stdio:
            from agent_kit.mcp_server import main as serve
        else:
            from agent_kit.http_transport import main as serve
    if not args.stdio:
        authority = f"[{bind}]" if ":" in bind else bind
        print(f"Serving MCP on http://{authority}:{args.port}/mcp (Ctrl+C stops it).", file=sys.stderr)
    return serve(arguments)


if __name__ == "__main__":
    sys.exit(main())
