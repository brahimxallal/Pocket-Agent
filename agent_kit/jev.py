"""Optional TypeSafe perception client. Answers never authorize device input."""
from __future__ import annotations

import base64
import http.client
import io
import json
import math
import os
import socket
import ssl
import stat
import threading
import time
import uuid
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from .jev_types import MAX_QUESTIONS, MAX_TEXT, Answers, Box, Choice, JevError, Question

DEFAULT_URL = "https://api.typesafe.ai/v1/systemone"
_MAX_RESPONSE = 1024 * 1024
_MAX_BODY = 32 * 1024 * 1024
_MAX_KEY_FILE_BYTES = 16 * 1024
_BREAKER_FAILURES = {"timeout", "unavailable", "overloaded", "rate_limited", "bad_response"}


def _number(value, *, roundoff=False):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError("invalid fraction")
    if roundoff and -1e-9 < value < 1 + 1e-9:
        return float(min(1, max(0, value)))
    if not 0 <= value <= 1:
        raise ValueError("invalid fraction")
    return float(value)


def _http_transport(method, url, headers, body, timeout_s):
    parsed = urlsplit(url)
    if parsed.scheme == "https":
        connection = http.client.HTTPSConnection(parsed.hostname, parsed.port,
            timeout=timeout_s, context=ssl.create_default_context())
    else:  # Only the constructor's explicit test-only loopback option permits HTTP.
        connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=timeout_s)
    try:
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        data = response.read(_MAX_RESPONSE)
        if 200 <= response.status < 300 and (
                len(data) > _MAX_RESPONSE or (len(data) == _MAX_RESPONSE and response.read(1))):
            raise JevError("bad_response")
        return response.status, data
    finally:
        connection.close()


class JevClient:
    """One key read, bounded requests, strict typed answers and an in-memory breaker."""

    def __init__(self, key_file, *, url=DEFAULT_URL, model="jev-latest", timeout_ms=2500,
                 multipart=False, transport=None, clock=time.monotonic, sleep=time.sleep,
                 allow_insecure_loopback=False):
        try:
            parsed = urlsplit(url)
            host = parsed.hostname or ""
            port = parsed.port
            https = parsed.scheme == "https" and "." in host and not host.startswith(".") and not host.endswith(".")
            loopback = allow_insecure_loopback and parsed.scheme == "http" and host == "127.0.0.1" and port is not None
            valid = (https or loopback) and not (parsed.username or parsed.password or parsed.fragment)
            valid = valid and not any(c.isspace() or ord(c) < 33 for c in url)
        except (TypeError, ValueError):
            valid = False
        if not valid:
            raise ValueError("invalid Jev endpoint") from None
        if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, (int, float)) or not 500 <= timeout_ms <= 10000:
            raise ValueError("timeout_ms must be from 500 to 10000")
        if multipart:
            raise ValueError("multipart upload is not implemented")
        if not isinstance(model, str) or not model.strip() or len(model) > MAX_TEXT:
            raise ValueError("invalid Jev model")
        try:
            key_path = Path(key_file)
            before = key_path.lstat()
            reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            if (stat.S_ISLNK(before.st_mode)
                    or bool(getattr(before, "st_file_attributes", 0) & reparse)
                    or not stat.S_ISREG(before.st_mode)
                    or before.st_size > _MAX_KEY_FILE_BYTES):
                raise JevError("disabled")
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(key_path, flags), "rb") as stream:
                opened = os.fstat(stream.fileno())
                if (not stat.S_ISREG(opened.st_mode)
                        or (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino)):
                    raise JevError("disabled")
                raw_key = stream.read(_MAX_KEY_FILE_BYTES + 1)
            if len(raw_key) > _MAX_KEY_FILE_BYTES:
                raise JevError("disabled")
            contents = raw_key.decode("utf-8-sig")
        except JevError:
            raise
        except (OSError, UnicodeError, ValueError, TypeError):
            raise JevError("disabled") from None
        lines = [line.strip() for line in contents.splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
        if len(lines) == 1 and "=" not in lines[0]:
            key = lines[0]
        else:
            values = [value.strip() for line in lines
                      for name, separator, value in [line.partition("=")]
                      if separator and name.strip() == "TYPESAFE_API_KEY"]
            key = values[0] if len(values) == 1 else ""
            if len(key) >= 2 and key[0] in "\"'" and key[-1] == key[0]:
                key = key[1:-1].strip()
        if not key:
            raise JevError("disabled", "Jev key not set")
        if len(key) > 512 or any(not 32 <= ord(c) <= 126 for c in key):
            raise JevError("disabled")
        self._key = key
        self._url = url
        self._host_label = "official" if host == "api.typesafe.ai" else "custom"
        self._model = model
        self._timeout_s = timeout_ms / 1000
        self._transport = transport if transport is not None else _http_transport
        self._clock, self._sleep = clock, sleep
        self._lock = threading.Lock()
        self._failures = Counter()
        self._requests = 0
        self._recent = []
        self._until = None
        self._cooldown = 120
        self._probing = False
        self._unauthorized = False
        self._generation = 0
        self._last_latency = None
        self._last_model = None

    def status(self):
        with self._lock:
            state = ("unauthorized" if self._unauthorized else "probe" if self._probing
                     else "open" if self._until is not None else "closed")
            return {"enabled": True, "url_host": self._host_label, "breaker": state,
                    "seconds_until_probe": None if self._unauthorized else
                        max(0, self._until - self._clock()) if self._until is not None else 0,
                    "requests": self._requests, "failures": dict(self._failures),
                    "last_latency_ms": self._last_latency, "last_model": self._last_model}

    def _admit(self):
        with self._lock:
            if self._unauthorized or (self._until is not None and
                    (self._probing or self._clock() < self._until)):
                raise JevError("circuit_open")
            probe = self._until is not None
            if probe:
                self._probing = True
            return self._generation, probe

    def _record(self, generation, probe, code=None):
        # Breaker rule ported from onehumanbeing/esp32-iphone-agent, Breaker.swift (MIT).
        with self._lock:
            if code == "unauthorized":
                self._unauthorized = True
                self._probing = False
                self._generation += 1
            if generation != self._generation or self._unauthorized:
                return  # An older in-flight request must not undo a newer open/latch.
            now = self._clock()
            if code is None:
                self._recent.clear()
                self._until, self._probing, self._cooldown = None, False, 120
                if probe:
                    self._generation += 1
            elif code in _BREAKER_FAILURES:
                if probe:
                    self._cooldown = min(600, self._cooldown * 2)
                    self._until = now + self._cooldown
                    self._probing = False
                    self._generation += 1
                else:
                    self._recent = [t for t in self._recent if now - t <= 60] + [now]
                    if len(self._recent) >= 3:
                        self._recent.clear()
                        self._until = now + self._cooldown
                        self._generation += 1
            elif probe:
                self._probing = False  # Caller error: release the probe, without counting it.

    def ask(self, image, questions, *, crop=None, state_text=None):
        if not isinstance(questions, Mapping) or not 1 <= len(questions) <= MAX_QUESTIONS:
            raise ValueError("invalid question count")
        questions = dict(questions)
        for name, question in questions.items():
            if not isinstance(name, str) or not name.isidentifier() or len(name) > 64:
                raise ValueError("invalid question name")
            if not isinstance(question, Question) or len(question.criteria) > 255:
                raise ValueError("invalid question")
        if state_text is not None and (not isinstance(state_text, str) or len(state_text) > MAX_TEXT):
            raise ValueError("invalid state text")
        encoded, region = self._prepare(image, crop)
        asset_key = "img-" + uuid.uuid4().hex
        state = {"screen": asset_key}
        if state_text is not None:
            state["context"] = state_text
        payload = {"model": self._model, "state": state, "questions": {},
                   "assets": {asset_key: {"type": "image", "format": "jpg",
                                          "data_base64": base64.b64encode(encoded).decode("ascii")}}}
        for name, question in questions.items():
            item = {"type": question.kind, "instructions": question.instructions}
            if question.kind == "choice":
                item["criteria"] = dict(question.criteria)
            payload["questions"][name] = item
        body = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        if len(body) > _MAX_BODY:
            raise ValueError("Jev request is too large")
        generation, probe = self._admit()
        recorded = False
        try:
            result = self._request(body, questions, region, image.size)
            self._record(generation, probe)
            recorded = True
            return result
        except JevError as exc:
            self._record(generation, probe, exc.code)
            recorded = True
            raise
        finally:
            if probe and not recorded:
                with self._lock:
                    if generation == self._generation:
                        self._probing = False

    @staticmethod
    def _prepare(image, crop):
        if not isinstance(image, Image.Image) or min(image.size) < 1:
            raise ValueError("image must be a nonempty PIL image")
        width, height = image.size
        if crop is None:
            crop = (0, 0, width, height)
        if not isinstance(crop, (tuple, list)) or len(crop) != 4 or any(type(v) is not int for v in crop):
            raise ValueError("invalid crop")
        x, y, w, h = crop
        if x < 0 or y < 0 or w < 1 or h < 1 or x+w > width or y+h > height:
            raise ValueError("crop is outside image")
        lower, upper = 280 / min(w, h), 1568 / max(w, h)
        if lower > upper:
            raise ValueError("image aspect ratio cannot meet Jev limits")
        scale = min(upper, max(lower, 1))
        size = (max(280, min(1568, round(w*scale))), max(280, min(1568, round(h*scale))))
        prepared = image.crop((x, y, x+w, y+h)).convert("RGB")
        if prepared.size != size:
            prepared = prepared.resize(size, Image.Resampling.LANCZOS)
        # Rebuild pixels to discard EXIF/ICC/comments from the source before encoding.
        clean = Image.new("RGB", prepared.size)
        clean.paste(prepared)
        output = io.BytesIO()
        clean.save(output, format="JPEG", quality=85, progressive=False)
        return output.getvalue(), crop

    def _request(self, body, questions, crop, full_size):
        headers = {"Authorization": "Bearer " + self._key, "Content-Type": "application/json",
                   "TypeSafe-Danger-Zone-Images": "true"}
        # One retry/200 ms ported from onehumanbeing/esp32-iphone-agent, JevTypeSafe.swift (MIT).
        for attempt in range(2):
            start = self._clock()
            with self._lock:
                self._requests += 1
            try:
                status, raw = self._transport("POST", self._url, dict(headers), body, self._timeout_s)
                latency = (self._clock() - start) * 1000
                code = {400: "bad_request", 413: "bad_request", 415: "bad_request", 422: "bad_request",
                        401: "unauthorized", 429: "rate_limited", 503: "overloaded", 529: "overloaded"}.get(status)
                if code is None and not 200 <= status < 300:
                    code = "unavailable" if status >= 500 else "bad_request"
                if code:
                    raise JevError(code)
                result = self._decode(raw, questions, crop, full_size, latency)
                if self._key in result.model:
                    raise JevError("bad_response")
            except (socket.timeout, TimeoutError):
                code = "timeout"
            except (OSError, http.client.HTTPException):
                code = "unavailable"
            except JevError as exc:
                code = exc.code
            else:
                with self._lock:
                    self._last_latency, self._last_model = latency, result.model
                return result
            with self._lock:
                self._failures[code] += 1
            if attempt == 0 and code in {"rate_limited", "overloaded"}:
                self._sleep(0.2)
                continue
            raise JevError(code) from None

    @staticmethod
    def _decode(raw, questions, crop, full_size, latency):
        try:
            if not isinstance(raw, bytes) or len(raw) > _MAX_RESPONSE:
                raise ValueError("invalid response size")
            data = json.loads(raw)
            model, answers, usage = data["model"], data["answers"], data["usage"]
            if not isinstance(model, str) or not isinstance(answers, dict) or set(answers) != set(questions):
                raise ValueError("invalid envelope")
            if any(type(usage[k]) is not int or usage[k] < 0 for k in ("input_tokens", "output_tokens")):
                raise ValueError("invalid usage")
            choices, nouls, boxes = {}, {}, {}
            x, y, w, h = crop
            width, height = full_size
            for name, question in questions.items():
                answer = answers[name]
                if answer["type"] != question.kind:
                    raise ValueError("wrong answer kind")
                if question.kind == "noul":
                    nouls[name] = _number(answer["noul"])
                elif question.kind == "choice":
                    probabilities = answer["probabilities"]
                    if not isinstance(probabilities, dict) or set(probabilities) != {k for k, _ in question.criteria}:
                        raise ValueError("invalid choices")
                    probabilities = {k: _number(v) for k, v in probabilities.items()}
                    selected = answer["choice"]
                    if abs(sum(probabilities.values()) - 1) > 0.02 or probabilities[selected] < max(probabilities.values()) - 1e-6:
                        raise ValueError("invalid choice probabilities")
                    choices[name] = Choice(selected, probabilities, _number(answer["confidence"]))
                else:
                    edges = answer["box"]
                    left, top, right, bottom = (_number(edges[k], roundoff=True) for k in ("left", "top", "right", "bottom"))
                    boxes[name] = Box(_number((x + left*w)/width, roundoff=True),
                        _number((y + top*h)/height, roundoff=True),
                        _number((x + right*w)/width, roundoff=True),
                        _number((y + bottom*h)/height, roundoff=True), _number(answer["confidence"]))
            return Answers(choices=choices, nouls=nouls, boxes=boxes, model=model, latency_ms=latency)
        except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
            raise JevError("bad_response") from None
