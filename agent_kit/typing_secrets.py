"""Bounded secret templates and a lazy, read-only credential resolver."""

from contextlib import contextmanager
import ctypes
from dataclasses import dataclass, field
import re
import sys
from typing import Protocol


_NAME = r"[a-z0-9][a-z0-9_-]{0,31}"
_REFERENCE = re.compile(r"\{\{secret:(" + _NAME + r")\}\}")
_MESSAGES = {
    "typing_secret_invalid_template": "Invalid secret template or name.",
    "typing_secret_not_allowed": "Secret reference is not allowed.",
    "typing_secret_unavailable": "Secret is unavailable.",
    "typing_secret_changed": "Secret changed since approval; request fresh approval.",
    "typing_secret_layout_unsupported": "Secret typing requires a supported layout.",
    "typing_secret_expansion_invalid": "Secret typing expansion is invalid.",
    "typing_secret_input_unconfirmed": "Input outcome is unconfirmed; inspect request/ticket status and never replay.",
}
OBSERVATION_WARNING = {"code": "secret_may_appear_in_observation",
    "message": "An unmasked target field can expose the secret in post-action screenshots and OCR."}


class SecretError(ValueError):
    """A static, value-free secret handling error."""

    def __init__(self, code="typing_secret_unavailable"):
        self.code = code if code in _MESSAGES else "typing_secret_unavailable"
        super().__init__(_MESSAGES[self.code])


@dataclass(frozen=True)
class SecretTemplate:
    text: str = field(repr=False)
    spans: tuple[tuple[int, int, str], ...] = field(repr=False)
    names: tuple[str, ...]

    @property
    def occurrence_count(self):
        return len(self.spans)

    def substitute(self, values):
        """Replace original spans once; inserted text is never parsed or retained."""
        parts = []
        end = 0
        for start, stop, name in self.spans:
            parts.extend((self.text[end:start], values[name]))
            end = stop
        parts.append(self.text[end:])
        return "".join(parts)


def validate_secret_names(names):
    validated = set()
    for name in names:
        if not isinstance(name, str) or re.fullmatch(_NAME, name) is None:
            raise SecretError("typing_secret_invalid_template")
        validated.add(name)
    return frozenset(validated)


def parse_template(text, allowed_names=frozenset()):
    if not isinstance(text, str) or len(text) > 10000:
        raise SecretError("typing_secret_invalid_template")
    spans = []
    offset = 0
    while (start := text.find("{{secret:", offset)) >= 0:
        match = _REFERENCE.match(text, start)
        if match is None or len(spans) == 4:
            raise SecretError("typing_secret_invalid_template")
        spans.append((start, match.end(), match.group(1)))
        offset = match.end()
    names = tuple(sorted({name for _, _, name in spans}))
    if any(name not in allowed_names for name in names):
        raise SecretError("typing_secret_not_allowed")
    return SecretTemplate(text, tuple(spans), names)


def bind_references(template, resolver):
    """Read metadata only, after the entire template and allowlist passed."""
    references = []
    for name in template.names:
        version = None
        try:
            version = resolver.version(name)
        except Exception:
            pass
        if not isinstance(version, str) or re.fullmatch(r"[0-9a-f]{16}", version) is None:
            raise SecretError()
        references.append({"name": name, "last_written": version})
    return references


def reference_versions(template, references):
    """Validate server-held metadata without consulting the credential store."""
    if not isinstance(references, list) or len(references) != len(template.names):
        raise SecretError()
    versions = {}
    for name, ref in zip(template.names, references):
        if (not isinstance(ref, dict) or set(ref) != {"name", "last_written"}
                or ref["name"] != name or not isinstance(ref["last_written"], str)
                or re.fullmatch(r"[0-9a-f]{16}", ref["last_written"]) is None):
            raise SecretError()
        versions[name] = ref["last_written"]
    return versions


def resolve_template(template, references, resolver):
    versions = reference_versions(template, references)
    values = {}
    for name in template.names:
        snapshot = None
        try:
            snapshot = resolver.resolve(name)
        except Exception:
            pass
        if not isinstance(snapshot, SecretSnapshot) or not isinstance(snapshot.value, str):
            raise SecretError()
        if snapshot.version != versions[name]:
            raise SecretError("typing_secret_changed")
        values[name] = snapshot.value
    return template.substitute(values)


def validate_expanded_text(text, layout, status):
    from kvm.keys import text_to_steps

    if layout not in ("us", "fr"):
        raise SecretError("typing_secret_layout_unsupported")
    limits = status.get("limits") if isinstance(status, dict) else None
    limit = limits.get("max_text_chars") if isinstance(limits, dict) else None
    if (type(limit) is not int or limit <= 0 or not isinstance(text, str)
            or not 1 <= len(text) <= min(10000, limit)):
        raise SecretError("typing_secret_expansion_invalid")
    if text_to_steps(text, layout)[1]:
        raise SecretError("typing_secret_expansion_invalid")
    return text


def public_action_result(result, *, request_id=None, ticket=None):
    """Project typed outcomes only. Never copy free-form text or nested diagnostics."""
    raw = result if isinstance(result, dict) else {}
    public = {"ok": False, "status": "unknown", "outcome_known": False,
              "input_acknowledged": False, "retryable": False, "replay_permitted": False}
    for key in ("ok", "outcome_known", "input_acknowledged", "application_verified"):
        if type(raw.get(key)) is bool:
            public[key] = raw[key]
    if raw.get("status") in ("done", "pending", "failed", "cancelled", "unknown"):
        public["status"] = raw["status"]
    # Request strings come only from local dispatch/lookup context, never backend echoes.
    if isinstance(request_id, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", request_id):
        public["request_id"] = request_id
    candidate = ticket if ticket is not None else raw.get("ticket")
    if type(candidate) is int and 1 <= candidate <= 2147483647:
        public["ticket"] = candidate
    return public


def public_action_error(error, *, request_id=None, ticket=None, dispatched=False):
    """Return static failure text while keeping typed acknowledgement/uncertainty."""
    from .action_safety import SafetyError
    from .kvm_client import LocalKVMError
    from .mcp_server import ToolError

    raw = error.body if dispatched and isinstance(error, LocalKVMError) else {}
    public = public_action_result(raw, request_id=request_id if dispatched else None,
                                  ticket=ticket if dispatched else None)
    state_messages = {
        "no_screen": "Fresh screen capture failed before input; nothing was dispatched.",
        "stale_observation": "The capture source changed before input; observe again after recovery.",
        "stale_control": "Control changed before input; follow the operator's recovery instructions.",
        "offline": "Device communication failed before input; check power and the configured route.",
        "paused": "Control is paused; follow the operator's instructions before continuing.",
    }
    if isinstance(error, SecretError):
        code, message = error.code, _MESSAGES[error.code]
    elif isinstance(error, (ToolError, SafetyError)):
        code, message = "approval_or_state_changed", str(error)
    elif (not dispatched and isinstance(error, LocalKVMError)
          and isinstance(error.code, str) and error.code in state_messages):
        code, message = error.code, state_messages[error.code]
        reason = error.body.get("capture_reason")
        if code == "no_screen" and isinstance(reason, str) and reason in (
                "frame_stale", "frame_reused", "frame_invalid", "capture_timeout", "capture_transport", "capture_failed"):
            public["capture_reason"] = reason
    elif dispatched:
        code, message = "input_unconfirmed", _MESSAGES["typing_secret_input_unconfirmed"]
    else:
        code, message = "action_failed", "Action failed before input was dispatched."
    if not dispatched:
        public.update(status="failed", outcome_known=True, input_acknowledged=False)
    public.update(ok=False, code=code, error=message, dispatch_attempted=dispatched)
    return public


@dataclass(frozen=True)
class SecretSnapshot:
    value: str = field(repr=False)
    version: str


class SecretResolver(Protocol):
    def version(self, name: str) -> str: ...

    def resolve(self, name: str) -> SecretSnapshot: ...


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", ctypes.c_uint32), ("Type", ctypes.c_uint32),
        ("TargetName", ctypes.c_wchar_p), ("Comment", ctypes.c_wchar_p),
        ("LastWritten", _FILETIME), ("CredentialBlobSize", ctypes.c_uint32),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", ctypes.c_uint32), ("AttributeCount", ctypes.c_uint32),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", ctypes.c_wchar_p),
        ("UserName", ctypes.c_wchar_p),
    ]


class WindowsCredentialResolver:
    """Lazy CredReadW/CredFree access. Tests must inject their own function table."""

    def __init__(self, *, api=None):
        self._functions = api

    def _api(self):
        if self._functions is None:
            if sys.platform != "win32":
                raise SecretError()
            self._functions = ctypes.WinDLL("advapi32", use_last_error=True)
        api = self._functions
        api.CredReadW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                 ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))]
        api.CredReadW.restype = ctypes.c_int32
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        return api

    @contextmanager
    def _read(self, name):
        validate_secret_names([name])
        target = "LocalKVM/secret/" + name
        api = self._api()
        pointer = ctypes.POINTER(_CREDENTIALW)()
        if not api.CredReadW(target, 1, 0, ctypes.byref(pointer)):
            raise SecretError()
        try:
            if not pointer:
                raise SecretError()
            credential = pointer.contents
            if credential.Type != 1 or not credential.TargetName or credential.TargetName.lower() != target.lower():
                raise SecretError()
            yield credential
        finally:
            api.CredFree(pointer)

    def version(self, name):
        try:
            with self._read(name) as credential:
                stamp = credential.LastWritten
                return f"{(stamp.dwHighDateTime << 32) | stamp.dwLowDateTime:016x}"
        except Exception:
            pass
        # Raise outside the handler: never retain a decoder/native exception chain.
        raise SecretError()

    def resolve(self, name):
        try:
            with self._read(name) as credential:
                size = credential.CredentialBlobSize
                if size < 2 or size > 2560 or size % 2 or not credential.CredentialBlob:
                    raise SecretError()
                value = ctypes.string_at(credential.CredentialBlob, size).decode("utf-16-le", errors="strict")
                if any(char in value for char in ("\0", "\r", "\n", "\ufeff", "\ufffe")):
                    raise SecretError()
                stamp = credential.LastWritten
                return SecretSnapshot(value, f"{(stamp.dwHighDateTime << 32) | stamp.dwLowDateTime:016x}")
        except Exception:
            pass
        raise SecretError()
