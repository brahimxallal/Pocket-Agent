"""Synthetic TLS S3 stand-in. Never opens capture devices or emits HID input."""
import io
import json
import secrets
import shutil
import ssl
import subprocess
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


@contextmanager
def fake_device(directory):
    from PIL import Image, ImageDraw
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    openssl = shutil.which("openssl") or "C:/Program Files/Git/usr/bin/openssl.exe"
    cert, key, tokenfile = directory/"cert.pem", directory/"key.pem", directory/"token"
    subprocess.run([openssl, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "1",
                    "-subj", "/CN=synthetic-kvm", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
    token = secrets.token_hex(32)
    tokenfile.write_text(token)
    image = Image.new("RGB", (1280, 720))
    draw = ImageDraw.Draw(image)
    for y in range(0, 720, 16):
        for x in range(0, 1280, 16):
            draw.rectangle((x, y, x+15, y+15), fill=((x*7+y)%256, (x+y*9)%256, (x*3+y*5)%256))
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=85)
    jpeg = output.getvalue()
    state = {"session": "", "seq": 0, "reports": [], "fail_ack": False, "boot": "b"*32, "start": time.monotonic(), "stale": False}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *_):
            pass

        def respond(self, code, body, mime="application/json", headers=None):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, str(v))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Authorization") != "Bearer "+token:
                return self.respond(401, {})
            if self.path == "/status":
                return self.respond(200, {"boot_id": state["boot"], "control_connected": bool(state["session"]), "video": {"streaming": True}})
            if self.path.startswith("/frame"):
                query = parse_qs(urlsplit(self.path).query)
                after = int(query.get("after", ["0"])[0])
                if query.get("boot", [""])[0] != state["boot"]:
                    after = 0
                deadline = time.monotonic()+0.45
                while int((time.monotonic()-state["start"])*10)+1 <= after and time.monotonic() < deadline:
                    time.sleep(.005)
                frame = int((time.monotonic()-state["start"])*10)+1
                return self.respond(200, jpeg, "image/jpeg", {"X-Frame-Age-Ms": 900 if state["stale"] else 2,
                    "X-Frame-Id": frame, "X-Boot-Id": state["boot"]})
            self.respond(404, {})

        def do_POST(self):
            if self.headers.get("Authorization") != "Bearer "+token:
                return self.respond(401, {})
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            if self.path == "/connect":
                state["session"], state["seq"] = secrets.token_hex(16), 0
                return self.respond(200, {"session": state["session"], "watchdog_ms": 1500})
            if self.path == "/release":
                state["released"] = True
                return self.respond(200, {"ok": True})
            if self.path == "/command":
                if body["session"] != state["session"] or body["seq"] != state["seq"]+1:
                    return self.respond(409, {})
                state["seq"] = body["seq"]
                state["reports"].append(body["report"])
                if state["fail_ack"]:
                    self.close_connection = True
                    return
                return self.respond(200, {"ok": True, "seq": body["seq"]})
            self.respond(404, {})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"https://127.0.0.1:{server.server_port}", tokenfile, cert, state, len(jpeg)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
