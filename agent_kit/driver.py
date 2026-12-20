"""Small, synchronous OpenAI-compatible tool driver; no provider SDK required.

No requests are retried. Messages and credentials are held in memory, never logged.
Use an injected MCP server for tests or to retain a custom/engine catalogue.
"""

import argparse
import copy
import http.client
import ipaddress
import json
import math
import os
import sys
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit


PRESETS = {
    "deepseek": {"endpoint": "https://api.deepseek.com", "model": "deepseek-chat",
                 "vision": False, "api_key_env": "DEEPSEEK_API_KEY"},
    "venice": {"endpoint": "https://api.venice.ai/api/v1", "model": "llama-3.3-70b",
               "vision": False, "api_key_env": "VENICE_API_KEY"},
    "openai": {"endpoint": "https://api.openai.com/v1", "model": "gpt-4.1-mini",
               "vision": True, "api_key_env": "OPENAI_API_KEY"},
    "openrouter": {"endpoint": "https://openrouter.ai/api/v1", "model": "openai/gpt-4.1-mini",
                   "vision": True, "api_key_env": "OPENROUTER_API_KEY"},
    "local": {"endpoint": "http://127.0.0.1:8080/v1", "model": "local-model",
              "vision": False, "api_key_env": "LOCAL_LLM_API_KEY"},
}
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_TOKENS = 4096
ESTIMATED_IMAGE_TOKENS = 4096


def validate_endpoint(endpoint, allow_data_route=None):
    """Validate a base URL before any provider request or device construction."""
    try:
        parts = urlsplit(endpoint)
        host = parts.hostname
        port = parts.port
        if (parts.scheme not in ("http", "https") or not host or parts.username is not None
                or parts.password is not None or parts.query or parts.fragment
                or any(ord(char) <= 32 for char in endpoint)
                or "%" in host
                or (port is not None and port < 1)):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("endpoint must be an HTTP(S) base URL without credentials, query or fragment") from None
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host.lower() == "localhost"
    if not loopback:
        if parts.scheme != "https":
            raise ValueError("non-loopback endpoints require https://")
        if allow_data_route != host:
            raise ValueError("screen text would leave the machine; supply --allow-data-route matching the endpoint host")
    elif host.lower() == "localhost":
        netloc = "127.0.0.1" + (":{}".format(port) if port is not None else "")
        parts = parts._replace(netloc=netloc)
    return parts


def _reject_constant(value):
    raise ValueError("non-JSON number")


def _error_result(text):
    return {"content": [{"type": "text", "text": text}], "isError": True}


class DriverError(Exception):
    """A sanitized failure safe to show without exposing provider or tool payloads."""


class Driver:
    """Run one task with a fixed system prompt and the injected server's tools.

    ``max_steps`` limits completion rounds, not HID reports. ``max_tokens`` is
    cumulative provider usage (prompt plus completion); UTF-8 text bytes and a
    fixed image allowance reserve prompt space and account for missing usage.
    These estimates cannot establish exact tokenizer or billing counts.
    ``keep_full`` counts tool results, including associated follow-up images.
    """

    def __init__(self, server, endpoint, model, *, api_key, vision, max_steps,
                 max_tokens, keep_full, allow_data_route=None, timeout=30):
        self.parts = validate_endpoint(endpoint, allow_data_route)
        for name, value, minimum in (("max_steps", max_steps, 1), ("max_tokens", max_tokens, 1),
                                     ("keep_full", keep_full, 0)):
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise ValueError(name + " is outside its allowed range")
        if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive and finite")
        if (not isinstance(api_key, str) or not api_key.strip()
                or any(ord(char) < 32 or ord(char) > 126 for char in api_key)):
            raise ValueError("API key is missing or invalid")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("model must be nonempty")
        self.server = server
        self.model = model
        self.api_key = api_key
        self.vision = bool(vision)
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.keep_full = keep_full
        self.timeout = timeout
        self.tools = [{"type": "function", "function": {
            "name": item["name"], "description": item["description"],
            "parameters": copy.deepcopy(item["inputSchema"])}} for item in server.specs]
        self.schemas = {item["name"]: copy.deepcopy(item["inputSchema"]) for item in server.specs}
        self.system_prompt = server.instructions
        self.messages = []

    def _complete(self, body):
        connection_type = (http.client.HTTPSConnection if self.parts.scheme == "https"
                           else http.client.HTTPConnection)
        connection = connection_type(self.parts.hostname, self.parts.port, timeout=self.timeout)
        path = self.parts.path.rstrip("/") + "/chat/completions"
        try:
            connection.request("POST", path, json.dumps(body, ensure_ascii=False).encode("utf-8"), {
                "Authorization": "Bearer " + self.api_key, "Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                raise DriverError("Completion HTTP {}; stopped without retry.".format(response.status))
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise DriverError("Completion response exceeds the size limit; stopped without retry.")
            try:
                return json.loads(raw, parse_constant=_reject_constant)
            except (ValueError, UnicodeError):
                raise DriverError("Completion returned invalid JSON; stopped without retry.") from None
        except TimeoutError:
            raise DriverError("Completion timed out; stopped without retry.") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise DriverError("Completion connection failed; stopped without retry.") from None
        finally:
            connection.close()

    def _dispatch(self, tool):
        function = tool["function"]
        name = function["name"]
        try:
            arguments = json.loads(function.get("arguments", "{}"), parse_constant=_reject_constant)
            if not isinstance(arguments, dict):
                raise ValueError
        except (ValueError, TypeError):
            return _error_result("Tool arguments must be a valid JSON object.")
        if name not in self.schemas:
            return _error_result("Unknown tool; use the active catalogue.")
        if (not self.vision and name == "observe"
                and "image" in self.schemas[name].get("properties", {})):
            arguments["image"] = False
        try:
            result = self.server.call_tool({"name": name, "arguments": arguments})
        except Exception:
            # A dispatched call may already have sent input. Never replay it or
            # continue a multi-call turn when its outcome is unknown.
            raise DriverError("Tool dispatch failed; outcome may be unknown. No retry was attempted.") from None
        try:
            if not isinstance(result, dict) or not isinstance(result.get("content"), list):
                raise ValueError
            for block in result["content"]:
                if not isinstance(block, dict):
                    raise ValueError
                if block.get("type") == "text" and not isinstance(block.get("text"), str):
                    raise ValueError
                if block.get("type") == "image" and (
                        not isinstance(block.get("data"), str)
                        or not isinstance(block.get("mimeType"), str)
                        or not block["mimeType"].startswith("image/")):
                    raise ValueError
            json.dumps(result, allow_nan=False)
        except (ValueError, TypeError, RecursionError):
            raise DriverError("Tool returned an invalid result; outcome may be unknown. No retry was attempted.") from None
        return result

    def _append_results(self, calls, retained):
        images = []
        failed = False
        for tool in calls:
            if failed:
                result = _error_result("Skipped because an earlier tool call in this turn failed.")
            else:
                result = self._dispatch(tool)
                if result.get("isError", False):
                    failed = True
            text_blocks = [block for block in result["content"] if block.get("type") == "text"]
            structured = result.get("structuredContent")
            if isinstance(structured, dict):
                # Compact MCP mirrors structured results for legacy clients. The
                # driver supplies the same fields once, with distinct warnings kept.
                mirror = {"type": "text", "text": json.dumps(structured, ensure_ascii=True)}
                text_blocks = [block for block in text_blocks if block != mirror]
            payload = dict(result, content=text_blocks)
            message = {"role": "tool", "tool_call_id": tool["id"],
                       "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}
            self.messages.append(message)
            image_blocks = [{"type": "image_url", "image_url": {
                "url": "data:{};base64,{}".format(block["mimeType"], block["data"])}}
                for block in result["content"] if self.vision and block.get("type") == "image"]
            image_message = {"role": "user", "content": image_blocks} if image_blocks else None
            if image_message:
                images.append(image_message)
            retained.append((message, tool["function"]["name"], not result.get("isError", False), image_message))
        # Providers expect every tool reply before any new user message.
        self.messages.extend(images)
        while len(retained) > self.keep_full:
            message, name, ok, image_message = retained.popleft()
            message["content"] = json.dumps({"tool": name, "ok": ok, "omitted": True})
            if image_message is not None:
                self.messages[:] = [item for item in self.messages if item is not image_message]

    @staticmethod
    def _message(response):
        try:
            choice = response["choices"][0]
            message = choice["message"]
            if (choice.get("finish_reason") not in (None, "stop", "tool_calls")
                    or not isinstance(message, dict)):
                raise ValueError
            return message
        except (KeyError, IndexError, TypeError, ValueError):
            raise DriverError("Completion is invalid or truncated; no tools were dispatched.") from None

    @staticmethod
    def _prompt_estimate(body):
        # Base64 length is not an image token count. Budget a fixed allowance
        # instead; the next response's reported usage is authoritative.
        messages = []
        image_count = 0
        for message in body["messages"]:
            content = message.get("content")
            if isinstance(content, list):
                image_count += sum(block.get("type") == "image_url" for block in content)
                content = [block for block in content if block.get("type") != "image_url"]
                message = dict(message, content=content)
            messages.append(message)
        text_bytes = len(json.dumps(dict(body, messages=messages), ensure_ascii=False).encode("utf-8"))
        return text_bytes + image_count * ESTIMATED_IMAGE_TOKENS

    def run(self, prompt):
        """Return a small result dict; never log requests, tool results or keys."""
        steps = tokens = 0
        retained = deque()
        seen_calls = set()
        self.messages = [{"role": "system", "content": self.system_prompt}, {"role": "user", "content": prompt}]

        def outcome(state, text="", error=""):
            return {"ok": state == "done", "state": state, "text": text,
                    "error": error, "steps": steps, "tokens": tokens}

        try:
            for _ in range(self.max_steps):
                body = {"model": self.model, "messages": self.messages, "tools": self.tools}
                prompt_estimate = self._prompt_estimate(body)
                remaining = self.max_tokens - tokens - prompt_estimate
                if remaining <= 0:
                    return outcome("limited", error="Cumulative token limit reached before completion.")
                body["max_tokens"] = min(remaining, MAX_OUTPUT_TOKENS)
                steps += 1
                response = self._complete(body)
                usage = response.get("usage", {}) if isinstance(response, dict) else {}
                used = usage.get("total_tokens") if isinstance(usage, dict) else None
                if used is None and isinstance(usage, dict):
                    counts = [usage.get("prompt_tokens"), usage.get("completion_tokens")]
                    if all(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in counts):
                        used = sum(counts)
                if used is None:
                    used = prompt_estimate + len(json.dumps(response, ensure_ascii=False).encode("utf-8"))
                if isinstance(used, bool) or not isinstance(used, int) or used < 0:
                    raise DriverError("Completion returned invalid token usage; stopped without retry.")
                tokens += used
                if tokens >= self.max_tokens:
                    return outcome("limited", error="Cumulative token limit reached; no further tools dispatched.")
                message = self._message(response)
                calls = message.get("tool_calls")
                if not calls:
                    if not isinstance(message.get("content"), str):
                        raise DriverError("Completion has neither text nor tool calls; stopped without retry.")
                    return outcome("done", text=message["content"])
                if not isinstance(calls, list):
                    raise DriverError("Completion returned malformed tool calls; no tools were dispatched.")
                current_ids = set()
                for tool in calls:
                    if (not isinstance(tool, dict) or not isinstance(tool.get("id"), str) or not tool["id"]
                            or tool.get("type") != "function" or not isinstance(tool.get("function"), dict)
                            or not isinstance(tool["function"].get("name"), str)):
                        raise DriverError("Completion returned malformed tool calls; no tools were dispatched.")
                    if tool["id"] in seen_calls or tool["id"] in current_ids:
                        raise DriverError("Repeated tool call ID refused; no duplicate tools were dispatched.")
                    current_ids.add(tool["id"])
                seen_calls.update(current_ids)
                self.messages.append({"role": "assistant", "content": message.get("content"), "tool_calls": calls})
                self._append_results(calls, retained)
            return outcome("limited", error="Completion step limit reached; no calls were retried.")
        except KeyboardInterrupt:
            cancel = getattr(self.server, "cancel", None)
            if callable(cancel):
                try:
                    cancel()
                except Exception:
                    pass
            return outcome("cancelled", error="Operator interrupt; stopped without retry.")
        except DriverError as exc:
            return outcome("failed", error=str(exc))


def add_server_arguments(parser):
    """Use the same startup catalogue as stdio and HTTP."""
    from agent_kit.mcp_server import add_arguments
    return add_arguments(parser)


def create_server(opts):
    """Use the shared server factory without connecting or resuming."""
    from agent_kit.mcp_server import build_server
    opts = copy.copy(opts)
    opts.approval_db = Path(opts.approval_db) if opts.approval_db else None
    return build_server(opts)


def main(argv=None, *, server=None):
    parser = argparse.ArgumentParser(description="Foreground OpenAI-compatible Pocket Agent driver.")
    parser.add_argument("--preset", choices=PRESETS, default="local")
    parser.add_argument("--endpoint")
    parser.add_argument("--model")
    parser.add_argument("--api-key-env")
    parser.add_argument("--vision", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--allow-data-route", metavar="HOST")
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--max-tokens", type=int, default=32000)
    parser.add_argument("--keep-full", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=30)
    add_server_arguments(parser)
    parser.add_argument("prompt")
    opts = parser.parse_args(argv)
    preset = PRESETS[opts.preset]
    endpoint = opts.endpoint or preset["endpoint"]
    model = opts.model or preset["model"]
    vision = preset["vision"] if opts.vision is None else opts.vision
    api_key = os.environ.get(opts.api_key_env or preset["api_key_env"], "")
    owned = server is None
    try:
        if not api_key.strip():
            raise ValueError("API key environment variable is missing or empty")
        validate_endpoint(endpoint, opts.allow_data_route)
        # Validate all driver settings before constructing any real device client.
        driver = Driver(server or _EmptyServer(), endpoint, model, api_key=api_key, vision=vision,
            max_steps=opts.max_steps, max_tokens=opts.max_tokens, keep_full=opts.keep_full,
            allow_data_route=opts.allow_data_route, timeout=opts.timeout)
        if server is None:
            server = create_server(opts)
            driver = Driver(server, endpoint, model, api_key=api_key, vision=vision,
                max_steps=opts.max_steps, max_tokens=opts.max_tokens, keep_full=opts.keep_full,
                allow_data_route=opts.allow_data_route, timeout=opts.timeout)
        result = driver.run(opts.prompt)
        if result["ok"]:
            print(result["text"])
            return 0
        print(result["error"], file=sys.stderr)
        return 130 if result["state"] == "cancelled" else 1
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError:
        print("Server startup failed; check local device and approval paths.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        cancel = getattr(server, "cancel", None)
        if callable(cancel):
            try:
                cancel()
            except Exception:
                pass
        print("Operator interrupt; stopped without retry.", file=sys.stderr)
        return 130
    finally:
        if owned and server is not None:
            close = getattr(getattr(server, "client", None), "close", None)
            if close:
                close()


class _EmptyServer:
    specs = []
    instructions = ""


if __name__ == "__main__":
    sys.exit(main())
