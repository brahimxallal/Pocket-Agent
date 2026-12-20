"""Invented templates and fake native tables only; never access the real store."""

import ctypes
import socket
import traceback
from types import SimpleNamespace

import pytest

from agent_kit import typing_secrets as secrets


@pytest.fixture(autouse=True)
def forbid_live_dependencies(monkeypatch):
    from agent_kit import kvm_client, perception, retrieval
    from kvm import agent, config, link

    def forbidden(*args, **kwargs):
        pytest.fail("live credentials, network and runtime collaborators are forbidden")

    for name in ("WinDLL", "CDLL", "OleDLL", "PyDLL"):
        monkeypatch.setattr(ctypes, name, forbidden, raising=False)
    for name in ("windll", "cdll", "oledll", "pydll"):
        monkeypatch.setattr(ctypes, name, None, raising=False)
    for name in ("socket", "getaddrinfo", "create_connection"):
        monkeypatch.setattr(socket, name, forbidden)
    for cls in (kvm_client.LocalKVMClient, perception.PerceptionEngine,
                retrieval.RetrievalService, agent.AgentService, config.Config, link.Link):
        monkeypatch.setattr(cls, "__init__", forbidden)


class FakeResolver:
    def __init__(self):
        self.calls = []

    def version(self, name):
        self.calls.append(("version", name))
        return "fedcba9876543210"

    def resolve(self, name):
        pytest.fail("parsing and metadata binding must not resolve a value")


@pytest.mark.parametrize("name", ["a", "0", "a" * 32, "0_a-z"])
def test_exact_valid_names(name):
    allowed = secrets.validate_secret_names([name, name])
    assert allowed == frozenset([name])
    assert isinstance(allowed, frozenset)
    template = secrets.parse_template("{{secret:" + name + "}}", allowed)
    assert template.names == (name,)
    assert template.occurrence_count == 1


@pytest.mark.parametrize("name", ["", "a" * 33, "A", "_a", "-a", "a b", "a\n",
                                      "a.b", "é", "a:b", "a}", None, 1])
def test_startup_names_are_not_normalized(name):
    with pytest.raises(secrets.SecretError) as error:
        secrets.validate_secret_names(["good", name])
    assert error.value.code == "typing_secret_invalid_template"
    assert str(error.value) == "Invalid secret template or name."


@pytest.mark.parametrize("text", ["", "literal", "{{Secret:a}}", "{secret:a}", "{{secret", "{{secretX:a}}"])
def test_literals_make_no_resolver_calls(text):
    resolver = FakeResolver()
    template = secrets.parse_template(text)
    assert template.names == ()
    assert template.occurrence_count == 0
    assert secrets.bind_references(template, resolver) == []
    assert template.substitute({}) == text
    assert resolver.calls == []


@pytest.mark.parametrize("bad", ["{{secret:", "{{secret:a", "{{secret:a}", "{{secret:}}",
    "{{secret:A}}", "{{secret:_a}}", "{{secret:-a}}", "{{secret:a b}}", "{{secret:a\n}}",
    "{{secret:a.b}}", "{{secret:é}}", "{{secret:" + "a" * 33 + "}}",
    "{{secret:{{secret:a}}", "{{secret:a{{secret:b}}"])
@pytest.mark.parametrize("prefix", ["", "{{secret:a}}"])
def test_every_malformed_prefix_rejects_before_any_lookup(bad, prefix):
    resolver = FakeResolver()
    with pytest.raises(secrets.SecretError) as error:
        template = secrets.parse_template(prefix + bad, frozenset(["a", "b"]))
        secrets.bind_references(template, resolver)
    assert error.value.code == "typing_secret_invalid_template"
    assert resolver.calls == []


@pytest.mark.parametrize("allowed", [frozenset(), frozenset(["a", "b", "c"])])
def test_all_names_checked_before_metadata(allowed):
    resolver = FakeResolver()
    with pytest.raises(secrets.SecretError) as error:
        template = secrets.parse_template("{{secret:a}}{{secret:b}}{{secret:c}}{{secret:d}}", allowed)
        secrets.bind_references(template, resolver)
    assert error.value.code == "typing_secret_not_allowed"
    assert resolver.calls == []


def test_occurrences_include_repeats_and_names_are_distinct_and_sorted():
    resolver = FakeResolver()
    template = secrets.parse_template("{{secret:z}}{{secret:a}}{{secret:z}}{{secret:a}}", frozenset(["a", "z"]))
    assert template.names == ("a", "z")
    assert template.occurrence_count == 4
    assert secrets.bind_references(template, resolver) == [
        {"name": "a", "last_written": "fedcba9876543210"},
        {"name": "z", "last_written": "fedcba9876543210"},
    ]
    assert resolver.calls == [("version", "a"), ("version", "z")]
    assert template.substitute({"a": "A", "z": "Z"}) == "ZAZA"


@pytest.mark.parametrize("text", ["{{secret:a}}" * 5,
    "{{secret:a}}{{secret:b}}{{secret:c}}{{secret:d}}{{secret:e}}"])
def test_fifth_occurrence_rejects_before_lookup(text):
    resolver = FakeResolver()
    with pytest.raises(secrets.SecretError) as error:
        template = secrets.parse_template(text, frozenset("abcde"))
        secrets.bind_references(template, resolver)
    assert error.value.code == "typing_secret_invalid_template"
    assert resolver.calls == []


def test_no_escape_and_no_recursive_substitution_or_retention():
    template = secrets.parse_template(r"prefix\{{secret:a}}{{secret:b}}suffix", frozenset(["a", "b"]))
    original = repr(template)
    assert template.substitute({"a": "{{secret:b}}", "b": "invented-value"}) == (
        "prefix\\{{secret:b}}invented-valuesuffix")
    assert repr(template) == original
    assert "invented-value" not in repr(template)
    assert "prefix" not in repr(template)


@pytest.mark.parametrize("reference", ["", "{{secret:a}}"])
def test_template_length_boundary(reference):
    text = "x" * (10000 - len(reference)) + reference
    assert secrets.parse_template(text, frozenset(["a"])).text == text
    with pytest.raises(secrets.SecretError) as error:
        secrets.parse_template(text + "x", frozenset(["a"]))
    assert error.value.code == "typing_secret_invalid_template"


def test_errors_never_interpolate_untrusted_material():
    error = secrets.SecretError("invented-private-sentinel")
    assert "invented-private-sentinel" not in str(error) + repr(error)


class FakeFunction:
    def __init__(self, call):
        self.call = call

    def __call__(self, *args):
        return self.call(*args)


class FakeNative:
    """Only reads/frees exist; allocations belong to this fake, never Windows."""

    def __init__(self, blob=None, *, succeeds=True, null_record=False):
        self.blob = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob) if blob else None
        self.record = secrets._CREDENTIALW()
        self.record.Type = 1
        self.record.TargetName = "LocalKVM/secret/demo-login"
        self.record.LastWritten.dwHighDateTime = 0xFEDCBA98
        self.record.LastWritten.dwLowDateTime = 0x76543210
        self.record.CredentialBlobSize = len(blob) if blob else 0
        self.record.CredentialBlob = ctypes.cast(self.blob, ctypes.POINTER(ctypes.c_ubyte))
        self.calls = []
        self.frees = []

        def read(target, kind, flags, output):
            self.calls.append((target, kind, flags))
            if succeeds and not null_record:
                ctypes.cast(output, ctypes.POINTER(ctypes.POINTER(secrets._CREDENTIALW)))[0] = ctypes.pointer(self.record)
            return succeeds

        def free(pointer):
            self.frees.append(ctypes.cast(pointer, ctypes.c_void_p).value)

        self.api = SimpleNamespace(CredReadW=FakeFunction(read), CredFree=FakeFunction(free))


def assert_static_failure(callback, code="typing_secret_unavailable"):
    with pytest.raises(secrets.SecretError) as error:
        callback()
    assert error.value.code == code
    assert str(error.value) == secrets._MESSAGES[code]
    assert error.value.__cause__ is None
    assert error.value.__context__ is None
    assert "invented-private-sentinel" not in "".join(traceback.format_exception(error.value))


def test_reader_is_lazy_when_disabled():
    assert secrets.validate_secret_names([]) == frozenset()
    assert "value" not in repr(secrets.WindowsCredentialResolver())
    assert secrets.bind_references(secrets.parse_template("literal"), secrets.WindowsCredentialResolver()) == []


def test_win32_structures_use_fixed_width_fields_and_pointer_alignment():
    assert ctypes.sizeof(secrets._FILETIME) == 8
    assert secrets._FILETIME.dwHighDateTime.offset == 4
    fields = dict(secrets._CREDENTIALW._fields_)
    for name in ("Flags", "Type", "CredentialBlobSize", "Persist", "AttributeCount"):
        assert ctypes.sizeof(fields[name]) == 4
    width = ctypes.sizeof(ctypes.c_void_p)
    assert secrets._CREDENTIALW.TargetName.offset == 8
    assert secrets._CREDENTIALW.LastWritten.offset == 8 + 2 * width
    assert ctypes.sizeof(secrets._CREDENTIALW) == (80 if width == 8 else 52)


def test_read_exact_target_flags_signatures_and_one_snapshot():
    fake = FakeNative("invented-private-sentinel".encode("utf-16-le"))
    resolver = secrets.WindowsCredentialResolver(api=fake.api)
    result = resolver.resolve("demo-login")
    assert result.value == "invented-private-sentinel"
    assert result.version == "fedcba9876543210"
    assert fake.calls == [("LocalKVM/secret/demo-login", 1, 0)]
    assert fake.frees == [ctypes.addressof(fake.record)]
    assert "invented-private-sentinel" not in repr(result) + repr(resolver)
    assert fake.api.CredReadW.argtypes == [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.POINTER(ctypes.POINTER(secrets._CREDENTIALW))]
    assert fake.api.CredReadW.restype is ctypes.c_int32
    assert fake.api.CredFree.argtypes == [ctypes.c_void_p]
    assert fake.api.CredFree.restype is None


@pytest.mark.parametrize("blob", [b"", b"x", b"\x00\xd8", b"x" * 2562])
def test_version_never_copies_or_decodes_any_blob(monkeypatch, blob):
    fake = FakeNative(blob)

    def forbidden(*args):
        pytest.fail("metadata must never copy or decode a blob")

    monkeypatch.setattr(ctypes, "string_at", forbidden)
    monkeypatch.setattr(ctypes, "wstring_at", forbidden)
    assert secrets.WindowsCredentialResolver(api=fake.api).version("demo-login") == "fedcba9876543210"
    assert fake.frees == [ctypes.addressof(fake.record)]


def test_versions_preserve_zero_high_and_low_bits():
    fake = FakeNative()
    resolver = secrets.WindowsCredentialResolver(api=fake.api)
    for high, low, expected in [(0, 1, "0000000000000001"), (1, 0, "0000000100000000"),
                                (0xFFFFFFFF, 0xFFFFFFFF, "ffffffffffffffff")]:
        fake.record.LastWritten.dwHighDateTime = high
        fake.record.LastWritten.dwLowDateTime = low
        assert resolver.version("demo-login") == expected
    assert len(fake.calls) == len(fake.frees) == 3


@pytest.mark.parametrize("value", ["a", "invented-value", "é🙂", "a" * 1280, "{{secret:other}}"])
def test_strict_utf16_valid_blob_boundaries(value):
    fake = FakeNative(value.encode("utf-16-le"))
    assert secrets.WindowsCredentialResolver(api=fake.api).resolve("demo-login").value == value
    assert len(fake.frees) == 1


@pytest.mark.parametrize("blob", [b"", b"x", b"x" * 2562, b"\x00\xd8", b"\x00\xdc",
    "\ufeffx".encode("utf-16-le"), b"\xfe\xff\x00x", "a\0b".encode("utf-16-le"),
    "a\0".encode("utf-16-le"), "\0".encode("utf-16-le")])
def test_bad_blobs_fail_statically_and_free_exactly_once(blob):
    fake = FakeNative(blob)
    assert_static_failure(lambda: secrets.WindowsCredentialResolver(api=fake.api).resolve("demo-login"))
    assert fake.frees == [ctypes.addressof(fake.record)]


def test_null_blob_pointer_is_rejected_before_copy(monkeypatch):
    fake = FakeNative()
    fake.record.CredentialBlobSize = 2
    monkeypatch.setattr(ctypes, "string_at", lambda *args: pytest.fail("null pointer must not be copied"))
    assert_static_failure(lambda: secrets.WindowsCredentialResolver(api=fake.api).resolve("demo-login"))
    assert len(fake.frees) == 1


@pytest.mark.parametrize("field,value", [("Type", 2), ("TargetName", "wrong-target"), ("TargetName", None)])
@pytest.mark.parametrize("operation", ["version", "resolve"])
def test_returned_identity_must_match_and_always_frees(field, value, operation):
    fake = FakeNative(b"a\0")
    setattr(fake.record, field, value)
    assert_static_failure(lambda: getattr(secrets.WindowsCredentialResolver(api=fake.api), operation)("demo-login"))
    assert len(fake.frees) == 1


@pytest.mark.parametrize("native_error", [1168, 5])
def test_not_found_and_access_denied_are_static_and_do_not_free(monkeypatch, native_error):
    fake = FakeNative(succeeds=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: native_error, raising=False)
    assert_static_failure(lambda: secrets.WindowsCredentialResolver(api=fake.api).resolve("demo-login"))
    assert fake.calls == [("LocalKVM/secret/demo-login", 1, 0)]
    assert fake.frees == []


def test_success_with_null_record_still_frees_once():
    fake = FakeNative(null_record=True)
    assert_static_failure(lambda: secrets.WindowsCredentialResolver(api=fake.api).resolve("demo-login"))
    assert fake.frees == [None]


def test_unsupported_platform_never_loads_dll(monkeypatch):
    import sys
    monkeypatch.setattr(sys, "platform", "linux")
    assert_static_failure(lambda: secrets.WindowsCredentialResolver().version("demo-login"))


def test_reader_rejects_invalid_name_without_native_call():
    fake = FakeNative(b"a\0")
    with pytest.raises(secrets.SecretError):
        secrets.WindowsCredentialResolver(api=fake.api).resolve("../invented-private-sentinel")
    assert fake.calls == fake.frees == []


@pytest.mark.parametrize("stage", ["read", "copy", "free", "metadata"])
def test_injected_exceptions_never_attach_private_details(monkeypatch, stage):
    fake = FakeNative(b"a\0")

    def broken(*args):
        raise RuntimeError("invented-private-sentinel")

    if stage == "read":
        fake.api.CredReadW.call = broken
    elif stage == "copy":
        monkeypatch.setattr(ctypes, "string_at", broken)
    elif stage == "free":
        def broken_free(pointer):
            fake.frees.append(ctypes.cast(pointer, ctypes.c_void_p).value)
            broken()
        fake.api.CredFree.call = broken_free
    else:
        resolver = FakeResolver()
        resolver.version = broken
        template = secrets.parse_template("{{secret:a}}", frozenset(["a"]))
        assert_static_failure(lambda: secrets.bind_references(template, resolver))
        return
    assert_static_failure(lambda: secrets.WindowsCredentialResolver(api=fake.api).resolve("demo-login"))
    assert len(fake.frees) == (0 if stage == "read" else 1)


@pytest.mark.parametrize("version", [None, 1, "1", "F" * 16, "g" * 16, "0" * 17])
def test_binding_rejects_noncanonical_metadata(version):
    resolver = FakeResolver()
    resolver.version = lambda name: version
    template = secrets.parse_template("{{secret:a}}", frozenset(["a"]))
    assert_static_failure(lambda: secrets.bind_references(template, resolver))


def test_native_target_identity_is_case_insensitive():
    fake = FakeNative(b"a\0")
    fake.record.TargetName = "LOCALKVM/SECRET/DEMO-LOGIN"
    assert secrets.WindowsCredentialResolver(api=fake.api).resolve("demo-login").value == "a"
    assert len(fake.frees) == 1


def expansion_function(name):
    function = getattr(secrets, name, None)
    assert callable(function), f"missing {name} behavior"
    return function


def test_resolve_uses_single_snapshot_per_name_and_never_recurses():
    calls = []
    template = secrets.parse_template("{{secret:b}}{{secret:a}}{{secret:b}}", {"a", "b"})
    refs = [{"name": n, "last_written": "0" * 16} for n in template.names]
    def resolve(name):
        calls.append(name)
        return secrets.SecretSnapshot("{{secret:a}}" if name == "b" else "invented", "0" * 16)
    result = expansion_function("resolve_template")(template, refs, SimpleNamespace(resolve=resolve))
    assert result == "{{secret:a}}invented{{secret:a}}"
    assert calls == ["a", "b"]


@pytest.mark.parametrize("fault", ["missing", "rotated", "invalid_snapshot"])
@pytest.mark.parametrize("name", ["a", "d"])
def test_resolution_rejects_first_or_fourth_snapshot(fault, name):
    template = secrets.parse_template("".join("{{secret:" + n + "}}" for n in "abcd"), set("abcd"))
    refs = [{"name": n, "last_written": "0" * 16} for n in template.names]
    def resolve(n):
        if n == name:
            if fault == "missing":
                raise RuntimeError("invented-private-sentinel")
            if fault == "invalid_snapshot":
                return None
            return secrets.SecretSnapshot("same", "1" * 16)
        return secrets.SecretSnapshot("same", "0" * 16)
    function = expansion_function("resolve_template")
    assert_static_failure(lambda: function(template, refs, SimpleNamespace(resolve=resolve)),
                          "typing_secret_changed" if fault == "rotated" else "typing_secret_unavailable")


@pytest.mark.parametrize("layout,text", [("us", "A!\r\nB"), ("fr", "âêîôûéèà€\r\nb"), ("us", "{{secret:literal}}")])
def test_expanded_keyboard_mapping_supports_dead_keys_and_crlf(layout, text):
    function = expansion_function("validate_expanded_text")
    assert function(text, layout, {"limits": {"max_text_chars": 10000}}) == text


@pytest.mark.parametrize("text,layout,limit", [("", "us", 10), ("a☃", "us", 10),
    ("a", "xx", 10), ("a", None, 10), ("aa", "us", 1), ("a" * 10001, "us", 20000)])
def test_expanded_text_rejects_whole_invalid_input(text, layout, limit):
    function = expansion_function("validate_expanded_text")
    assert_static_failure(lambda: function(text, layout, {"limits": {"max_text_chars": limit}}),
        "typing_secret_layout_unsupported" if layout not in ("us", "fr") else "typing_secret_expansion_invalid")


@pytest.mark.parametrize("status", [{}, {"limits": None}, {"limits": {}}, None] + [
    {"limits": {"max_text_chars": n}} for n in (None, True, 0, -1, 1.5, "100")])
def test_expanded_text_requires_positive_integer_status_limit(status):
    function = expansion_function("validate_expanded_text")
    assert_static_failure(lambda: function("a", "us", status), "typing_secret_expansion_invalid")


@pytest.mark.parametrize("limit", [1, 100, 10000, 20000])
def test_expansion_cap_boundary_and_plus_one(limit):
    function = expansion_function("validate_expanded_text")
    size = min(limit, 10000)
    assert function("a" * size, "us", {"limits": {"max_text_chars": limit}}) == "a" * size
    assert_static_failure(lambda: function("a" * (size + 1), "us", {"limits": {"max_text_chars": limit}}),
                          "typing_secret_expansion_invalid")


@pytest.mark.parametrize("field", ["code", "error", "message", "body", "detail", "results", "request_id", "status"])
def test_public_result_projects_fields_without_echoing_backend_text(field):
    sentinel = "invented-private-sentinel"
    raw = {"ok": True, "status": "done", "ticket": 7, "outcome_known": True,
           "input_acknowledged": True, field: {"nested": sentinel} if field in ("body", "results") else sentinel}
    result = expansion_function("public_action_result")(raw, request_id="local-request")
    assert sentinel not in repr(result)
    assert result["ticket"] == 7 and result["request_id"] == "local-request"
    assert result["input_acknowledged"] is True and result["replay_permitted"] is False


@pytest.mark.parametrize("value", [True, "7", -1, 0, 2147483648, {"nested": "invented-private-sentinel"}])
def test_projection_does_not_stringify_invalid_ticket_ids(value):
    result = expansion_function("public_action_result")({"ticket": value, "ok": "true", "outcome_known": "true"})
    assert "ticket" not in result and result["ok"] is False and result["outcome_known"] is False


def test_public_error_keeps_local_identity_and_unknown_delivery():
    from agent_kit.kvm_client import LocalKVMError
    error = LocalKVMError("invented-private-sentinel", "invented-private-sentinel",
                          body={"ticket": 7, "detail": "invented-private-sentinel", "outcome_known": False})
    result = expansion_function("public_action_error")(error, request_id="local-request", dispatched=True)
    assert "invented-private-sentinel" not in repr(result)
    assert result["request_id"] == "local-request" and result["ticket"] == 7
    assert result["outcome_known"] is False and result["replay_permitted"] is False
    assert result["code"] == "input_unconfirmed" and result["dispatch_attempted"] is True


@pytest.mark.parametrize("kind", ["secret", "tool", "approval", "backend", "unexpected"])
def test_public_error_before_dispatch_preserves_failure_kind_and_known_no_input(kind):
    from agent_kit.action_safety import SafetyError
    from agent_kit.kvm_client import LocalKVMError
    from agent_kit.mcp_server import ToolError

    errors = {
        "secret": secrets.SecretError("typing_secret_changed"),
        "tool": ToolError("screen changed since approval; observe and request a new approval"),
        "approval": SafetyError("action not approved by the operator"),
        "backend": LocalKVMError("invented-private-sentinel", "invented-private-sentinel",
            body={"ticket": 7, "status": "done", "outcome_known": False, "input_acknowledged": True}),
        "unexpected": RuntimeError("invented-private-sentinel"),
    }
    result = secrets.public_action_error(errors[kind], request_id="never-sent", ticket=7, dispatched=False)
    assert result["status"] == "failed" and result["outcome_known"] is True
    assert result["input_acknowledged"] is False and result["dispatch_attempted"] is False
    assert "request_id" not in result and "ticket" not in result
    assert result["replay_permitted"] is False and "invented-private-sentinel" not in repr(result)
    if kind == "secret":
        assert result["code"] == "typing_secret_changed" and result["error"] == str(errors[kind])
    elif kind in ("tool", "approval"):
        assert result["code"] == "approval_or_state_changed" and result["error"] == str(errors[kind])
    else:
        assert result["code"] == "action_failed"


def test_native_decode_error_cannot_echo_blob_in_traceback_or_repr(monkeypatch):
    fake = FakeNative("invented-private-sentinel".encode("utf-16-le") + b"\x00\xd8")
    assert_static_failure(lambda: secrets.WindowsCredentialResolver(api=fake.api).resolve("demo-login"))
    assert len(fake.frees) == 1


@pytest.mark.parametrize("code", ["no_screen", "stale_observation", "stale_control", "offline", "paused"])
def test_pre_dispatch_known_state_error_is_preserved_without_backend_text(code):
    from agent_kit.kvm_client import LocalKVMError
    error = LocalKVMError(code, "invented-private-sentinel", body={
        "capture_reason": "frame_stale", "detail": "invented-private-sentinel"})
    result = secrets.public_action_error(error, dispatched=False)
    assert result["code"] == code
    assert result["outcome_known"] is True and result["dispatch_attempted"] is False
    assert result["replay_permitted"] is False
    assert "invented-private-sentinel" not in repr(result)
    if code == "no_screen":
        assert result.get("capture_reason") == "frame_stale"


def test_pre_dispatch_unknown_capture_reason_is_not_exposed():
    from agent_kit.kvm_client import LocalKVMError
    result = secrets.public_action_error(LocalKVMError("no_screen", "invented-private-sentinel",
        body={"capture_reason": "invented-private-sentinel"}), dispatched=False)
    assert result["code"] == "no_screen"
    assert "capture_reason" not in result
    assert "invented-private-sentinel" not in repr(result)


@pytest.mark.parametrize("code", ["no_screen", "paused", "stale_control", "stale_observation", "offline"])
def test_known_state_error_after_dispatch_still_has_unknown_delivery(code):
    from agent_kit.kvm_client import LocalKVMError
    result = secrets.public_action_error(LocalKVMError(code, "invented-private-sentinel",
        body={"capture_reason": "frame_stale"}), dispatched=True)
    assert result["code"] == "input_unconfirmed"
    assert result["dispatch_attempted"] is True and result["outcome_known"] is False
    assert result["replay_permitted"] is False and "capture_reason" not in result
    assert "invented-private-sentinel" not in repr(result)


@pytest.mark.parametrize("refs", [None, {}, [], [{"name": "a", "last_written": "F" * 16}],
    [{"name": "b", "last_written": "0" * 16}], [{"name": "a", "last_written": "0" * 16, "value": "invented"}],
    [{"name": "a", "last_written": "0" * 16}] * 2])
def test_invalid_approved_metadata_never_resolves(refs):
    template = secrets.parse_template("{{secret:a}}", {"a"})
    resolver = FakeResolver()
    assert_static_failure(lambda: secrets.resolve_template(template, refs, resolver))
    assert resolver.calls == []


def test_resolution_never_caches_and_same_value_different_version_rejects():
    template = secrets.parse_template("{{secret:a}}", {"a"})
    refs = [{"name": "a", "last_written": "0" * 16}]
    calls = []
    def resolve(name):
        calls.append(name)
        return secrets.SecretSnapshot("same-invented-value", "0" * 16 if len(calls) == 1 else "1" * 16)
    resolver = SimpleNamespace(resolve=resolve)
    assert secrets.resolve_template(template, refs, resolver) == "same-invented-value"
    assert_static_failure(lambda: secrets.resolve_template(template, refs, resolver), "typing_secret_changed")
    assert calls == ["a", "a"]
