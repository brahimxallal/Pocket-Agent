# Typing secret placeholders: implementation plan

For a platform change, follow the placeholder through the [typing boundary](../../agent_kit/typing_secrets.py) and the [phone file-backed store](../../agent_kit/file_secrets.py). Run the [typing tests](../../tests/test_typing_secrets.py) with fake values.

Date: 2026-11-08. Status: implemented and verified with fake/synthetic tests (see [tasks.md](tasks.md), T01–T18 complete; later extended with POSIX `FileCredentialResolver` / `--typing-secret-dir` on Termux; real Windows store/hardware acceptance pending). Historical pre-implementation authoring notes below are preserved as recorded on 2026-11-08.
Inputs: [spec.md](spec.md), constitution v1.0.0, upgrade map section 2d.

## Technical context and constitution check

The compact adapter is `AgenticMcpServer`; the common startup is
`agent_kit/mcp_server.py:main`. ApprovalStore already hashes canonical JSON,
provides local JSON review and atomically consumes/scrubs an approval. Core
`AgentService._compile_one` uses `kvm.keys.text_to_steps` and puts compilation
detail in a Ticket. No new package, dependency upgrade, database migration,
provider, service, filesystem secret source or background worker is necessary.
The agentic environment uses Python 3.12; do not change core runtime compatibility.

Constitution gates: small compact-only expansion, preserved observation/approval
contract, disabled-by-default read-only store access, fake-only tests, no secret
reads during development, no implementation during this authoring task. Global
`.codex` skill files are blocked by this sandbox; their supplied minimal-change
rules are applied, and accessible project specify/plan/tasks skills are used.
No external research was performed because network access is forbidden.

## Verified seams and risks

| Existing seam | Consequence for this feature |
| --- | --- |
| `ACT_SCHEMA` accepts text up to 10,000 code points and optional us/fr layout. | Parse within text; add no public act argument or tool. |
| `_prepare` copies submitted fields except approval ID; `_act` calls it for proposal and execution. | Never re-fetch versions in execution preparation; recover the approved references separately. |
| `_act` reads status, consumes approval, invalidates marks, recaptures exact source bytes, then calls `client.type_text`. | Preserve that order and add resolution only at the final type branch. |
| `ApprovalStore.inspect` returns original action; `consume` verifies digest transactionally and then scrubs it. | Inspect can recover version metadata before consume; inspect alone grants no authority. |
| Core `status` exposes top-level `typing.default_layout` and `limits.max_text_chars`. | Reuse the existing status call; do not read runtime settings files. |
| Core `text_to_steps` normalizes CRLF and deduplicates unsupported characters. | Reuse its mapping, validate all text before send and label skipped counts as distinct. |
| Core `_compile_one` currently embeds skipped characters in detail; Tickets retain that detail. | Fix the source for every core caller, including later ticket/request inspection. |
| `LocalKVMClient._error_from` and `_json` can retain raw backend messages/bodies; generic MCP handlers echo them. | Sanitize secret-path exceptions/results before they reach generic handlers. |
| Compact `_inspect` currently passes ticket/request bodies through. | Use a bounded safe outcome projection there; keep ordinary status metadata intact. |
| Browser-use/granular typing labels use counts; wireless already fails on unsupported characters with static text. | Audit/test existing paths; do not introduce placeholder expansion there. |

## Complete expected implementation change surface

Names below are the proposed functions to add or modify, so the lead can sequence
overlapping work. Helpers may be folded together if that reduces code while
preserving contracts; record any renamed/new function before review.

| File | Functions/symbols expected to change |
| --- | --- |
| `agent_kit/typing_secrets.py` (new) | `SecretError`; `SecretTemplate`; `SecretSnapshot` with value excluded from repr; `SecretResolver.version(name)` and `.resolve(name)` protocol; `validate_secret_names`, `parse_template`, `bind_references`, `resolve_template`, `validate_expanded_text`, `public_action_result`, `public_action_error`; `WindowsCredentialResolver.__init__`, `._api`, `._read`, `.version`, `.resolve`; private `FILETIME`/`CREDENTIALW` ctypes structures and bounds/warning constants. |
| `agent_kit/agentic_server.py` | `AgenticMcpServer.__init__`, `.call_tool`, `._prepare`, `._act`, `._inspect`; new small `._typing_review` and `._resolve_typing_text` helpers; compact instructions/act description in `INSTRUCTIONS`/`COMPACT_SPECS`. Public `ACT_SCHEMA` stays structurally unchanged. |
| `agent_kit/mcp_server.py` | `main` only: repeatable flag, validation, lazy compact dependency wiring. No changes to `McpServer.call_tool`, granular `_type_text`, protocol scheduler or `serve`. |
| `kvm/agent.py` | `AgentService._compile_one` type branch only: replace skipped-character interpolation with labelled count. |
| `docs/agentic-mcp.md` | Startup option table, secret-typing section, approval/verification/privacy wording. |
| `tests/test_typing_secrets.py` (new) | Pure parser/allowlist/expansion/layout/projection tests, fake resolver, injected native API ownership and error tests. |
| `tests/test_typing_privacy.py` (new) | Constructor-free core compilation/Ticket/result/event privacy fixtures; in-memory client/adapter tests without listeners or credential files. |
| `tests/test_agentic_server.py` | Existing FakeClient/setup plus fake resolver and status metadata; integrated proposal/approval/revalidation/type, warning, lifecycle and concurrency tests. |
| `tests/test_action_safety.py` | Synthetic canonical reference/digest, CLI output, terminal/expiry scrubbing tests. |
| `tests/test_mcp_v2.py` | Mocked startup opt-in/default-off/granular configuration tests and unchanged public schema. |
| `specs/typing-secret-placeholders/tasks.md` | Future execution evidence/checkmarks after authorized implementation. |

Conditional scope: `agent_kit/action_safety.py:main` only if tests show its current
escaped JSON cannot display the required reference/version/warning data. Current
inspection indicates no change is needed. Keep `ApprovalStore.request`, `.inspect`,
`.consume`, `.reject`, `.approve` and `_encode_action` unchanged unless a separately
reviewed defect is demonstrated. No new approval columns or secret cache.

Read/audit or test without planned source edits: `agent_kit/kvm_client.py`
(`type_text`, `_act`, `_request`, `_error_from`, `_json`, `LocalKVMError.describe`),
`agent_kit/mcp_server.py` (`call_tool`, `_type_text`, `_ack`),
`agent_kit/browser_use_tools.py` (nested `kvm_type` and result/error
helpers), `kvm/agent.py` (`_compile`, `_result`, `ticket`, `request`,
`_on_ticket_end`), `kvm/link.py` (`Ticket.set_detail`, `Ticket.as_dict`),
`kvm/server.py` (`Handler._agent_request`, `._agent_post`, `._agent_get`,
`.log_message`), `kvm/keys.py` (`text_to_steps`), and wireless type compilation in
`wireless_kvm/bridge.py`. Preserve `tests/test_keys.py` as a compiler regression.
If this audit proves another value leak, show the failing fake test and request a
lead scope decision before adding files/functions to implementation work.

## Narrow integration with adjacent features

The requested sequence is loop detection -> secret placeholders -> approval review
screen. Re-read the final loop-detection changes before implementing this plan.
Keep `_act`'s control/lifetime/loop checks and exact-byte recapture in place; add
secret metadata where canonical typing intent is built and resolution only in the
existing type branch. Never feed expanded text into a loop key, history, diagnostic
record, canonical action or approval digest. Use template plus bound references
when the loop design needs action identity. Preserve its chosen rule about
attempts versus dispatched actions; do not silently change loop semantics.

Avoid moving or rewriting `_act`, changing grounding/mark code, introducing another
dispatch path, or adding a separate approval store. Use small helpers to contain
this change. Approval screen work consumes existing template/reference JSON and
must never call a resolver. Existing CLI JSON should need no change.

## Data model and native reader

`SecretTemplate` holds literal segments/placeholder spans, occurrence count and
sorted distinct names, with no values. `parse_template` scans every exact prefix
and validates all occurrences and the four-occurrence limit before any I/O.
Validate every name against the immutable operator set before metadata lookup.
Expansion substitutes original spans once; value text is never reparsed.

Resolver contract:

- `version(name)` returns only a lossless LastWritten version. Production calls
  `CredReadW`, reads the FILETIME fields and frees the native allocation without
  copying/decoding the blob. This is metadata access, not template expansion.
- `resolve(name)` returns a short-lived `SecretSnapshot(value, version)` from one
  read, with a value-free repr. `resolve_template` rejects a version mismatch,
  resolves each distinct name at most once and never caches a snapshot across calls.
- `SecretError` carries a known static code/message only. Never attach a native
  record, blob, snapshot, resolved text or raw exception to it.

The reader's `_read` is an ownership context manager shared by version/resolve.
The reader uses fixed-width Win32 field types and pointer-sized fields consistent
with `CREDENTIALW`, not assumptions about ctypes platform `long` width. Supply
explicit `CredReadW` and `CredFree` signatures; generic credential type is 1 and
read flags are 0. The injected fake API table bypasses native DLL loading entirely.
Production `_api` loads advapi32 lazily, on Windows only, and exposes no write or
enumeration operation. Validate a read's returned type/target, pointer and size
before copying. `finally` always calls CredFree once after successful reads.

Proposed blob policy is strict UTF-16LE, even length 2..2560 bytes, no BOM or NUL;
reject decoding failures without formatting the blob. Version is
`(high << 32) | low`, serialized as exactly 16 lowercase hexadecimal digits;
do not use float timestamps, timezone conversion or second-resolution formatting.
These are review defaults; live cmdkey/UI encoding interoperability remains
unverified under the hard prohibition on credential access.

## Canonical command and lifecycle

Keep submitted `text` unchanged. Add only server-generated metadata, for example:

```json
{
  "text": "{{secret:demo-login}}",
  "typing_secret_refs": [{"name":"demo-login","last_written":"0000000000000001"}],
  "typing_secret_layout": "us"
}
```

The example is a fragment of the existing command, which also binds action,
observation, control epoch, source digest and normal target data. Versions are
metadata, never value hashes. Reference order is deterministic. Existing JSON
canonicalization binds the new fields automatically. Add the static visibility
warning to review reasons so the existing CLI can show it without resolving.

Proposal path:

1. Existing argument/observation/control validation; parse the full template and
   check all names. No placeholder means existing behavior and zero resolver work.
2. Retain the full response from the existing client status call. For templates,
   determine/validate effective layout from explicit args or `typing.default_layout`.
3. Fetch metadata versions only. Bind names, versions and effective layout to the
   command; check lifetime/interruption again before `ApprovalStore.request`.
4. Return approval-required plus the static observation-exposure warning. No value
   resolution, keyboard compilation or typing call occurs.

Execution path:

1. Re-parse/re-authorize names and build normal canonical fields from current args
   and the original observation. Inspect the identified approval to recover only
   its typed reference/version metadata and pinned effective layout; validate the
   metadata shape and names against the parsed template. Do not read the store.
2. Reconstruct the expected complete command using those approved fields. Do not
   copy the entire recorded command and trust it instead of comparing caller args.
   `consume` remains the atomic status/expiry/digest arbiter; inspection is not
   authorization and races with reject/consume/expiry fail there.
3. Preserve existing mark invalidation, busy guard, lifetime checks, exact-byte
   recapture, source/epoch/crop/geometry checks and fresh observation context.
4. In the existing type branch, resolve each distinct reference once. Check exact
   versions; build the whole bounded expansion; validate the pinned layout using
   `text_to_steps` without retaining/logging skipped values or compiled steps.
   Use execution status's advertised positive integer max-text limit with a 10,000
   hard cap. Explicit layout is sent so backend default drift cannot change it.
5. Recheck lifetime, generation and cancellation after all resolver/validation
   work; call the existing `client.type_text` once. No retries or fallback. Drop
   snapshot/text references after use; this is not guaranteed memory zeroization.
6. Sanitize the action outcome/error before generic MCP exception handling and
   normal result construction. Keep existing post-action observation on confirmed
   input, plus the warning. A post-capture error is static for secret actions.

Missing/changed credentials and validation failures consume the attempted
approval but send zero input. Failures after the type call begins must retain
uncertainty and a request ID; never claim that a transport exception proves no
physical input. Do not generate a new approval automatically.

## Diagnostics, shared leak fix and observation exception

Use `public_action_result`/`public_action_error` as small pure projections, not
secret-substring scrubbers. Allow known booleans, bounded numeric counts/ticket
IDs, known status/code enums and request identity that matches locally supplied
context. Drop arbitrary nested fields, free-form `detail`, echoed text and raw
error bodies. Static recovery explains whether dispatch was attempted. Preserve
`outcome_known`, `input_acknowledged`, request/ticket identity and replay prohibition.
Do not discard useful uncertainty in order to redact an error. Reject/sanitize
invalidly typed fields rather than stringify them.

Apply the projection to secret typing and to compact ticket/request lookups in
`_inspect`, including their errors. Lookups may occur after a restart or unknown
outcome; safety must not depend on a remembered secret-value cache. Ordinary
`status()` remains unchanged. This intentionally removes arbitrary backend detail
from compact ticket/request diagnostics; the lead should review that compatibility
tradeoff. Non-secret action dispatch otherwise retains current behavior.

At the core source, change only skipped detail to a labelled count of distinct
unsupported characters. Keep typed count and steps intact for all callers.
Confirm later Ticket serialization, core request/ticket results, event publishing,
granular/browser-use output and wireless validation cannot restore those values.
Use constructor-free AgentService fixtures and fake config/link objects: never
instantiate the normal service constructor, which initializes token handling.

All synthetic secret sentinels must be absent from action metadata, logs, errors,
reprs and approval storage. The post-action image/OCR is the explicit exception:
an unmasked field can reveal its rendered value, and returned observations retain
that content. Test this intentionally with an invented visible value and the
warning; do not write a contradictory test requiring complete tool-response
redaction. No screenshot masking or OCR filtering is planned.

## Errors and review defaults

Use static error categories such as `typing_secret_invalid_template`,
`typing_secret_not_allowed`, `typing_secret_unavailable`,
`typing_secret_changed`, `typing_secret_layout_unsupported`,
`typing_secret_expansion_invalid` and `typing_secret_input_unconfirmed`.
The first two occur before any secret lookup/approval. Resolver errors expose
neither target names nor OS/blob details. Names remain available in approval review.
Existing approval/observation/control error meanings remain intact. For every
recognized secret-template result, preserve `secret_may_appear_in_observation`
even when a later operation fails; malformed input never reveals a value.
Use a small warning-only addition to compact `call_tool` so early observation,
approval and other failures also retain the warning in text/structured output.
This wrapper must not read credentials or attempt to sanitize after values have
already reached the generic handler; value-bearing exceptions are contained earlier.

Review before code: UTF-16LE/blob cap and LastWritten representation; layout pinning
and expansion cap; granular option rejection; safe compact lookup projection; and
the finalized loop-detection integration order. No disagreement with the seven
fixed lead decisions. Do not resolve open provisioning questions by reading a real
store or downloading documentation during this task.

## Test-first verification strategy

Every behavior slice starts with named failing fake tests, followed by minimal
implementation and the same tests passing. An import/dependency failure is not a
meaningful RED result. Existing passing behavior needs no artificial breakage.
Add guards in the new test modules for native credential loading/access, sockets,
DNS and live collaborator construction. Inject fake advapi32 rather than patching
only CredReadW after a real DLL was loaded. Do not probe the real store on Windows.

Use `tests/test_typing_secrets.py`, `tests/test_typing_privacy.py`,
`tests/test_agentic_server.py`, `tests/test_action_safety.py`,
`tests/test_mcp_v2.py` and `tests/test_keys.py::TextTests`. Check fake-call ordering,
zero calls on rejection, exception/log/SQLite sentinels, timing/interruption,
no replay and synthetic visible-field warnings. Preserve grounding regressions.
Full `test_agent_api.py`, `test_agent_kit.py` and adapter safety suites start local
servers; do not run them under this task's no-server/no-network rule. Recreate
needed assertions with in-memory fixtures in `test_typing_privacy.py`.

Authoring baseline uses only the provided Python executable, `-B`, pytest's
`-p no:cacheprovider` and `--basetemp=.pt-tmp`, with third-party plugin autoload
disabled. The exact executed command/result is recorded in [tasks.md](tasks.md).
Future implementation also runs configured offline lint checks on changed Python
files if already available; missing tools are reported, never downloaded.
Finish with scope/whitespace/artifact consistency checks and sandbox-local cleanup
of `.pt-tmp` after verifying its resolved path. No live-store/physical-typing or
Windows-provisioning correctness claim follows from these fake checks.
