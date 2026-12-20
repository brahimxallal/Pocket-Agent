"""Foreground, authenticated JSON-RPC POST transport for the existing MCP handler.

This is a bounded HTTP adapter, not a TLS server or a public deployment service.
The handler owns control locking and request semantics. No call is retried here.
"""

import argparse
import hmac
import ipaddress
import json
import os
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


PROTOCOL_VERSION = "2026-07-28"
MAX_BODY_BYTES = 1024 * 1024
REQUEST_TIMEOUT = 10
LINGER_BYTES = 64 * 1024
LINGER_SECONDS = 0.5
MAX_EXTRA_HOSTS = 8
MAX_CONCURRENT_REQUESTS = 16
_DNS_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")


def _read_token(token):
    try:
        with Path(token).open("rb") as stream:
            raw = stream.read(4097)
        value = raw.decode("ascii").strip()
    except (OSError, ValueError, TypeError, UnicodeError):
        raise ValueError("HTTP bearer token file cannot be read as ASCII") from None
    if len(raw) > 4096 or len(value) < 32 or any(ord(char) < 33 or ord(char) > 126 for char in value):
        raise ValueError("HTTP bearer token must contain at least 32 printable ASCII characters without spaces")
    return value.encode("ascii")


def _reject_constant(value):
    raise ValueError("non-JSON number")


class _HttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def __init__(self, server_address, RequestHandlerClass, bind_and_activate=True):
        self._conn_slots = threading.BoundedSemaphore(MAX_CONCURRENT_REQUESTS)
        super().__init__(server_address, RequestHandlerClass, bind_and_activate=bind_and_activate)

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, client_address):
        if not self._conn_slots.acquire(blocking=False):
            payload = b'{"error":"Too many concurrent requests"}'
            header = (
                "HTTP/1.1 503 Service Unavailable\r\n"
                "Content-Type: application/json\r\n"
                f"Content-Length: {len(payload)}\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii")
            try:
                request.settimeout(0.1)
                request.sendall(header + payload)
                request.shutdown(socket.SHUT_WR)
                request.recv(4096)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._conn_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._conn_slots.release()

    def handle_error(self, request, client_address):
        # The base class prints exception tracebacks. They can contain payloads
        # or credentials supplied by a client or by a custom MCP implementation.
        pass


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PocketMCP"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(REQUEST_TIMEOUT)
        self._body_read = False

    def log_message(self, *args):
        # Do not log paths, headers, bodies, tool responses or bearer tokens.
        pass

    def _respond(self, status, response=None, *, body=None):
        if body is None and response is not None:
            body = json.dumps(response, ensure_ascii=False).encode("utf-8")
        payload = b"" if body is None else body
        self.close_connection = True
        self.send_response(status)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.send_header("MCP-Protocol-Version", PROTOCOL_VERSION)
        if status == 401:
            self.send_header("WWW-Authenticate", "Bearer")
        if status == 405:
            self.send_header("Allow", "POST")
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def _refuse(self, status, message):
        self._respond(status, {"error": message})
        if not self._body_read:
            self._linger_close()

    def _linger_close(self):
        # Closing with unread TCP input can reset the connection on Windows and
        # discard the refusal. Send it first, half-close, then discard only a
        # bounded amount of pending input. Never parse or dispatch drained data.
        deadline = time.monotonic() + LINGER_SECONDS
        remaining = LINGER_BYTES
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            while remaining:
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    break
                self.connection.settimeout(timeout)
                chunk = self.rfile.read1(min(8192, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            pass  # A disconnected/timed-out peer requires no further draining.

    def _single(self, name):
        values = self.headers.get_all(name, [])
        return values[0] if len(values) == 1 else None

    def _dispatch_mcp(self, message):
        mcp = self.server.mcp_server
        has_id = "id" in message
        raw_id = message.get("id")
        valid_id = raw_id if isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool) else None
        is_action = has_id and callable(getattr(mcp, "is_action_request", None)) and mcp.is_action_request(message)
        is_read = (not is_action) and has_id and callable(getattr(mcp, "is_read_request", None)) and mcp.is_read_request(message)
        slot = None
        if is_action:
            if not self.server.action_slot.acquire(blocking=False):
                return {"jsonrpc": "2.0", "id": valid_id,
                        "error": {"code": -32600,
                                  "message": "Another action is still executing; inspect its request/ticket"}}
            slot = self.server.action_slot
            state_lock = getattr(mcp, "_state_lock", None)
            if state_lock is not None:
                with state_lock:
                    mcp.active_request = valid_id
            elif hasattr(mcp, "active_request"):
                mcp.active_request = valid_id
        elif is_read:
            if not self.server.read_slot.acquire(blocking=False):
                return {"jsonrpc": "2.0", "id": valid_id,
                        "error": {"code": -32600, "message": "Another read is still executing"}}
            slot = self.server.read_slot
        try:
            return mcp.handle(message)
        finally:
            if is_action:
                state_lock = getattr(mcp, "_state_lock", None)
                if state_lock is not None:
                    with state_lock:
                        mcp.active_request = None
                elif hasattr(mcp, "active_request"):
                    mcp.active_request = None
            if slot is not None:
                slot.release()

    def do_POST(self):
        if self.path != "/mcp":
            self._refuse(404, "Use POST /mcp")
            return
        host = self._single("Host")
        if host is None or host.lower() not in self.server.allowed_hosts:
            self._refuse(403, "Host refused")
            return
        origins = self.headers.get_all("Origin", [])
        if len(origins) > 1 or (origins and origins[0] not in self.server.allowed_origins):
            self._refuse(403, "Origin refused")
            return
        authorization = self._single("Authorization")
        if (not authorization or not authorization.startswith("Bearer ")
                or not hmac.compare_digest(authorization[7:].encode("utf-8"), self.server.bearer_token)):
            self._refuse(401, "Bearer authentication required")
            return
        if self.headers.get_all("Transfer-Encoding", []):
            self._refuse(400, "Transfer-Encoding is unsupported; use Content-Length")
            return
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            self._refuse(411, "Content-Length required")
            return
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
            self._refuse(400, "Invalid Content-Length")
            return
        # Bound the decimal's length before converting arbitrarily large ints.
        if len(lengths[0]) > 10:
            self._refuse(413, "Request body exceeds the limit")
            return
        length = int(lengths[0])
        if length > MAX_BODY_BYTES:
            self._refuse(413, "Request body exceeds the limit")
            return
        content_type = self._single("Content-Type")
        if content_type is None or content_type.split(";", 1)[0].strip().lower() != "application/json":
            self._refuse(415, "Content-Type must be application/json")
            return
        try:
            raw = self.rfile.read(length)
            self._body_read = True
        except (TimeoutError, OSError):
            self._refuse(408, "Request body timed out")
            return
        if len(raw) != length:
            self._refuse(400, "Incomplete request body")
            return
        try:
            message = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
            if not isinstance(message, dict):
                raise ValueError
        except (ValueError, UnicodeError, RecursionError):
            self._refuse(400, "Request body must be one JSON object")
            return
        try:
            response = self._dispatch_mcp(message)
            # Serialize before sending headers; a bad custom handler result is
            # a single failure response and never a reason to run it again.
            body = None if response is None else json.dumps(response, ensure_ascii=False).encode("utf-8")
        except Exception:
            self._refuse(500, "MCP handler failed; outcome may be unknown; no retry attempted")
            return
        self._respond(204 if body is None else 200, body=body)

    def _unsupported(self):
        self._refuse(405, "Use POST /mcp")

    do_GET = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _unsupported


def _extra_authority(value):
    """Validate one operator-named Host: a DNS name or IP literal, never a port."""
    refusal = ValueError("allow-host must be a host name or IP literal without port, scheme or wildcard")
    if not isinstance(value, str) or not value.isascii():
        raise refusal
    text = value.lower()
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        if not 1 <= len(text) <= 253 or not all(_DNS_LABEL.fullmatch(label) for label in text.split(".")):
            raise refusal from None
        return text
    if address.is_unspecified or getattr(address, "scope_id", None):
        raise refusal
    return "[{}]".format(address) if address.version == 6 else str(address)


def create_http_server(server, *, bind="127.0.0.1", port, token, allow_hosts=()):
    """Bind a listener without starting it. ``token`` is a token-file path.

    Host/Origin allowlists contain only the literal bind address and actual port,
    plus ``localhost`` for the standard loopback addresses. An explicit private
    address is preferable to a wildcard bind for direct remote clients.

    ``allow_hosts`` names further hosts accepted on the listening port, for a
    private-network daemon or proxy on this machine that forwards to loopback.
    It widens the Host/Origin check only; it never changes the bind address.
    """
    bearer_token = _read_token(token)
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("port must be an integer in 0..65535")
    if not isinstance(allow_hosts, (list, tuple)) or len(allow_hosts) > MAX_EXTRA_HOSTS:
        raise ValueError("allow-host takes at most {} separate values".format(MAX_EXTRA_HOSTS))
    extra_hosts = [_extra_authority(value) for value in allow_hosts]
    try:
        address = ipaddress.ip_address(bind) if bind != "localhost" else ipaddress.ip_address("127.0.0.1")
    except ValueError:
        raise ValueError("bind must be a literal IP address or localhost") from None
    if address.is_unspecified or address.is_multicast or getattr(address, "scope_id", None):
        raise ValueError("bind must be a specific loopback or private IP address, not a wildcard")
    server_type = _HttpServer
    if address.version == 6:
        class IPv6Server(_HttpServer):
            address_family = socket.AF_INET6
        server_type = IPv6Server
    listener = server_type((str(address), port), _Handler)
    authority = "[{}]".format(address) if address.version == 6 else str(address)
    listener.allowed_hosts = {authority + ":" + str(listener.server_port)}
    if str(address) in ("127.0.0.1", "::1"):
        listener.allowed_hosts.add("localhost:" + str(listener.server_port))
    listener.allowed_hosts.update(host + ":" + str(listener.server_port) for host in extra_hosts)
    listener.allowed_origins = {scheme + "://" + host for scheme in ("http", "https")
                                for host in listener.allowed_hosts}
    listener.bearer_token = bearer_token
    listener.mcp_server = server
    listener.action_slot = threading.Lock()
    listener.read_slot = threading.Lock()
    return listener


def _cancel_server(server):
    cancel = getattr(server, "cancel", None)
    if callable(cancel):
        try:
            cancel()
        except Exception:
            pass


def serve(server, *, bind="127.0.0.1", port, token):
    """Serve in the current thread until interrupted; never daemonize or retry."""
    with create_http_server(server, bind=bind, port=port, token=token) as listener:
        try:
            listener.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            _cancel_server(server)


def main(argv=None, *, server=None):
    from agent_kit.driver import add_server_arguments, create_server

    parser = argparse.ArgumentParser(description="Foreground authenticated MCP POST /mcp server (no TLS).")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--http-token-file", required=True)
    parser.add_argument("--allow-host", action="append", default=[], metavar="HOST",
                        help="extra Host name or IP literal accepted on the listening port (repeatable); "
                             "for a private-network daemon or proxy that forwards to this loopback listener")
    add_server_arguments(parser)
    opts = parser.parse_args(argv)
    owned = server is None
    try:
        # Validate authentication and bind before constructing a device client.
        with create_http_server(server, bind=opts.bind, port=opts.port, token=opts.http_token_file,
                                allow_hosts=opts.allow_host) as listener:
            if server is None:
                server = create_server(opts)
            listener.mcp_server = server
            listener.serve_forever()
        return 0
    except KeyboardInterrupt:
        return 130
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError:
        print("HTTP server startup or transport failed; check bind and local paths.", file=sys.stderr)
        return 2
    finally:
        if server is not None:
            _cancel_server(server)
            if owned:
                client = getattr(server, "client", None)
                close = getattr(client, "close", None)
                if callable(close):
                    close()


if __name__ == "__main__":
    sys.exit(main())
