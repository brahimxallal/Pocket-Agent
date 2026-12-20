# Typing secret placeholders

Named-secret expansion belongs at the final typing boundary. The startup allowlist controls which names may resolve. Full autonomy can send an allowlisted value to the selected field without human review. Consult the [current control contract](../../AGENTS.md) and the [typing implementation](../../agent_kit/typing_secrets.py).

Date: 2026-11-08. Status: implemented and verified with fake/synthetic tests (see [tasks.md](tasks.md), T01–T18 complete; later extended with POSIX `FileCredentialResolver` / `--typing-secret-dir` on Termux; real Windows store/hardware acceptance pending). Historical authoring-stage notes below are preserved as recorded on 2026-11-08.
Feature directory: `specs/typing-secret-placeholders`.

## Overview and authority

Compact MCP `act(type_text)` accepts a template containing named secret
placeholders. The local operator approves the template, secret names and credential
versions. Only after single-use approval consumption and exact-frame revalidation
does the compact process resolve the values and pass the resulting text to the
existing typing path. Values never enter approval records or action diagnostics.

This document encodes the lead's seven decisions. Its basis is the
[constitution](../../.specify/memory/constitution.md),
[workflow](../../docs/spec-kit.md), [MCP guide](../../docs/agentic-mcp.md), and
[upgrade map section 2d](../../docs/research/upgrade-map-2026-11-08.md).
Authoring stops after tasks; Claude reviews the artifacts before implementation.
Only this directory and `.specify/feature.json` may change during authoring.
No app, server, background service, capture, input, download, network, real
credential-store access or credential-file read is authorized by this task.

Non-goals: placeholder expansion in REST, Python-client calls, granular MCP,
browser-use or wireless; creating/writing/listing/enumerating secrets; a creation
UI; clipboard typing; escaping; recursive expansion; screenshot masking; automatic
approval; automatic retry; changing the five-tool catalogue or public act fields.
The skipped-character leak fix is deliberately shared by all core typing callers.

## User scenarios

1. **P1: Approve a named reference.** An operator starts compact MCP with the
   explicit allowed name `demo-login`. An agent proposes
   `{"action":"type_text","text":"{{secret:demo-login}}","observation_id":"EXACT_OBSERVATION_ID"}`.
   Review shows the template, name and version, never the value; no input is sent.
2. **P1: Send exactly once.** After local approval and identical-frame recapture,
   a fake resolver returns the same version and a supported invented value.
   Exactly one fake typing call occurs with the expanded text and fresh observation.
3. **P1: Reject changed intent or state.** A malformed/disallowed reference cannot
   create an approval. A missing/rotated credential, changed frame, invalid layout
   expansion or interruption cannot send any part of the template or secret.
4. **P1: Reconcile uncertainty privately.** An uncertain typing result preserves
   request/ticket identity and forbids replay without exposing backend text. A
   later status lookup does not reveal skipped characters or resolved text.
5. **P2: Understand visible-field exposure.** The result and operator guide warn
   that post-action screenshots and OCR may reveal the value in an unmasked field.
   The feature does not mask images or certify the field as a password field.

## Functional requirements

### FR-01: Exact bounded grammar

Recognize `{{secret:NAME}}` only in compact `act` with `action="type_text"`.
`NAME` must match `[a-z0-9][a-z0-9_-]{0,31}` exactly, without case folding or
normalization. At most four placeholder occurrences are allowed, including repeats
of the same name. Every occurrence of the exact prefix `{{secret:` must start a
valid complete placeholder; otherwise reject the entire action before requesting
approval or consulting the resolver. Validate the whole template first, including
mixed valid/invalid references and a fifth occurrence. No escaping syntax exists:
a preceding backslash does not suppress recognition. Other text remains literal.
Do not rescan inserted values for placeholders. Plain text without the prefix
retains existing typing behavior and makes zero resolver calls.

### FR-02: Explicit operator allowlist, off by default

Add repeatable compact startup option `--typing-secret NAME`. Its default is the
empty list; no environment discovery, store enumeration or tool argument can add
names. Validate startup names using FR-01; deduplicate valid repeats. Reject an
unlisted placeholder before approval and before reading any credential metadata.
Check all names before any lookup. Use an immutable set for the process lifetime.
Granular MCP never constructs a resolver or expands placeholders. Proposed default:
explicit `--typing-secret` with granular mode is a startup configuration error,
preventing an operator from mistaking that interface for protected typing.

### FR-03: Read-only injectable Windows store

Use Windows Credential Manager generic credentials with exact target
`LocalKVM/secret/NAME`. The operator creates them outside the app with Windows
Credential Manager UI or `cmdkey`; no development/test command invokes either.
Implement a small standard-library `ctypes` reader using `advapi32.CredReadW`
with generic type and `CredFree`. Do not implement write/list/enumerate APIs,
filesystem/environment fallback, providers, discovery or credential caching.
Expose separate metadata-version and value-resolution operations through an
injectable resolver. Production loading is lazy; disabled use reads nothing.
Every successful native read frees its allocation exactly once, including failures
while decoding. Errors and object representations exclude credential material.
Tests inject fake resolvers; native-reader tests inject a fake function table and
must never load/call real credential APIs.

### FR-04: Approval binds template, identities and versions

The canonical action contains the unchanged template text, deterministic distinct
names and each name's exact credential `LastWritten` version. Obtain metadata
only after grammar/allowlist validation, before creating the approval. Missing or
unavailable metadata produces no approval and no input. The metadata operation
does not decode/copy the credential value into Python; `CredReadW` necessarily
returns a native credential structure, which is freed immediately.

The approval CLI's escaped JSON shows references and versions, never values. Do
not include value hashes, value lengths, resolved text or secret-derived layout
diagnostics in approval payloads. Existing payload-size limits, 120-second default
TTL, single-use consumption and terminal/expiry scrubbing continue. Scrubbing is
not a promise of forensic erasure or idle-file cleanup.

On execution, recover the originally bound versions from the approval record;
never replace them with live versions. Reconstruct the expected command from the
current submitted template/arguments and observation plus those server-recorded
references, then use existing exact-digest consumption. A caller cannot provide
or override reference/version fields. Changing template, name, layout or
observation cannot reuse an approval. A fresh proposal is required after rotation.

### FR-05: Resolve at the final typing seam

The required order is approval consumption, exact-frame revalidation, credential
resolution/version comparison, whole-text validation, existing typing call. Read
each distinct credential once at execution; compare `LastWritten` and decode its
value from that same read. Repeated references use that single in-memory snapshot.
Any missing credential, changed version or resolver failure fails closed and
dispatches zero input, including literal prefixes and other valid references.
The attempted approval remains consumed. No fallback to literal placeholders,
partial typing, automatic new approval or retry is allowed.

Keep original 30-second observation lifetime, epoch/source/geometry equality,
fresh execution observation binding, busy guard, Pause/release/cancel behavior and
unknown-outcome handling. Recheck lifetime and interruption after resolution and
immediately before dispatch. Do not hold the mark/control lock during credential
I/O. A slow read cannot revive an expired observation or block priority controls.

### FR-06: Validate all expanded text without exposing characters

Validate the complete expansion, including literals, against the effective `us`
or `fr` target layout before any typing call. Reuse core keyboard mapping and CRLF
normalization, including dead-key behavior. Any unsupported character rejects the
whole action with a static error that reveals no character, substring, code point
or character-specific position. Plain-text typing retains current skip behavior,
with count-only diagnostics under FR-08.

Proposed defaults for lead review: bind the effective layout at proposal (explicit
argument, otherwise the already available status `typing.default_layout`), and
send it explicitly after approval. Missing/invalid default metadata fails closed
for secret templates. Bound input templates to the existing 10,000 code points;
bound nonempty expanded text to `min(10000, status.limits.max_text_chars)` from
current execution status, rejecting invalid/missing limits. Backend limits still
apply and may reject a subsequent configuration change. Never truncate values.

### FR-07: No value-bearing action output or retention

Keep resolved text transient solely for validation and existing local typing
transport. Never put it in canonical commands, approval records, caches, events,
logs, stdout/stderr, reprs, exceptions, action results or diagnostic status results.
Catch resolver/decoder/typing failures before generic MCP handlers can echo raw
exception messages or backend bodies. Project allowed result fields and use
static messages; substring replacement is not sufficient redaction. Preserve
validated request/ticket identity, acknowledgement and uncertain-delivery metadata
so failures remain reconcilable. Never infer that failure means no input once
dispatch has started. No automatic retry, including after a failed post-capture.

Resolution in compact MCP necessarily sends plaintext in memory through the
existing local REST `/type` request and core keyboard compiler. It does not add
REST placeholder support or encrypted input transport. Document that boundary;
do not promise Python string zeroization, protection from process inspection or
zero retention by a hosted client. The deliberate observation exception is FR-09.

### FR-08: Fix and audit every typed-text echo path

Replace core `AgentService._compile_one`'s skipped-character detail with counts
only, for all callers. Proposed exact count meaning: number of distinct unsupported
characters, matching the existing compiler's deduplicated `skipped` list; label it
accordingly. Typed-count reporting may remain. Do not change keyboard steps or
the pure compiler's internal return contract solely for this fix.

Audit core result/ticket/request/event paths, client backend errors, compact and
granular MCP results/errors/logging, browser-use responses, wireless compilation,
and approval request/inspect/show/consume/reject/expiry. Regression tests must prove
that invented secret sentinels and skipped characters are absent from action and
diagnostic surfaces. Review existing code before expanding implementation scope;
list any further proven leak for the lead rather than refactoring unrelated paths.

### FR-09: Visible-field warning and preserved observations

For a recognized secret-template action, include a stable warning in pending
review and execution results, including pre-send errors and uncertain outcomes:
`secret_may_appear_in_observation`, with static text explaining that an unmasked
target field can expose the value in post-action screenshots and OCR. Publish it
before resolution so failures do not silently lose the warning. The approved
template's literal text may itself be private and remains subject to existing
approval handling. Do not mask screenshots, strip OCR, suppress normal post-action
observations or claim to detect masked fields. Acknowledgement remains distinct
from application success. Document the residual disclosure before operator use.

### FR-10: Synthetic-only verification

All acceptance tests use invented strings, synthetic images, fake clients/devices,
fake clocks, fake resolver/native APIs and temporary synthetic approval databases.
Guard against real credential APIs, sockets/DNS, capture/HID and default runtime
files. Startup tests replace client/store/serve collaborators before calling main.
No test performs a real Windows credential-store read, even to check availability.
No live smoke test is required or authorized.

## Measurable acceptance criteria

| ID | Pass condition | Test files |
| --- | --- | --- |
| AC-01 | Names of length 1/32 pass; length 0/33, uppercase, invalid first character, whitespace, missing terminators, mixed malformed/valid and fifth occurrences reject before metadata/request/input; four repeats pass; backslash does not escape. | `tests/test_typing_secrets.py`, `tests/test_agentic_server.py` |
| AC-02 | Empty allowlist and unknown names produce zero resolver/approval/input calls; one unlisted name among four rejects before all lookups; startup validates/deduplicates names; granular never resolves; catalogue and act fields unchanged. | `tests/test_typing_secrets.py`, `tests/test_mcp_v2.py`, `tests/test_agentic_server.py` |
| AC-03 | Fake API receives only exact generic target reads and frees every successful allocation once; metadata does not copy/decode blobs; not-found/access/unsupported-platform/malformed-blob failures are static; no real DLL/API call occurs. | `tests/test_typing_secrets.py` |
| AC-04 | Proposal resolves zero values; canonical JSON and captured CLI show exact template, distinct names and lossless versions; every bound-field edit rejects approval; backend default layout is pinned. | `tests/test_action_safety.py`, `tests/test_agentic_server.py` |
| AC-05 | Fake event trace is consume -> identical-frame check -> resolve -> validate -> one type call; duplicate references read once per distinct name; values containing placeholder-like text are inserted literally. | `tests/test_agentic_server.py`, `tests/test_typing_secrets.py` |
| AC-06 | Missing or changed version at execution, including the last of four references, gives zero type calls and consumed approval; no live metadata refresh replaces the approved version. | `tests/test_agentic_server.py`, `tests/test_action_safety.py` |
| AC-07 | Changed bytes/crop/dimensions/epoch/source, expired/unapproved/reused approvals and pre-resolution interruption give zero value reads/input; elapsed 29.999/30/30.001 seconds and Pause/cancel during fake read never permit late dispatch. | `tests/test_agentic_server.py` |
| AC-08 | Supported US/FR/dead-key/CRLF examples type fully; one unsupported literal or secret character rejects the whole action without identifying it; limits at cap/cap+1 and malformed layout/status metadata behave as specified. | `tests/test_typing_secrets.py`, `tests/test_agentic_server.py` |
| AC-09 | Invented value sentinels are absent from approval JSON/CLI/SQLite, logs, reprs, errors, action results and ticket/request diagnostics, including injected exception/body/detail echoes; terminal and expiry scrubbing remain intact. | `tests/test_typing_secrets.py`, `tests/test_action_safety.py`, `tests/test_agentic_server.py`, `tests/test_typing_privacy.py` |
| AC-10 | Core compile of repeated unsupported characters returns a labelled distinct count, no characters, and unchanged steps; ticket/request/event and ordinary typing callers cannot expose those characters. | `tests/test_typing_privacy.py`, `tests/test_keys.py` |
| AC-11 | Pending/failed/disconnected/unknown fake outcomes preserve safe reconciliation IDs and never replay; a failed post-observation keeps acknowledgement; every recognized secret action carries the warning. | `tests/test_agentic_server.py` |
| AC-12 | Synthetic unmasked post-image/OCR may contain the invented value and is returned with the warning, demonstrating the explicit exception; ordinary non-secret calls perform zero secret lookups and preserve approval/grounding behavior. | `tests/test_agentic_server.py` |
| AC-13 | Guide covers grammar, opt-in allowlist, read-only operator provisioning, version rotation, limits/layout, cleartext local transport, diagnostic redaction, unknown outcome and screenshot/OCR exposure; all examples are invented and no credential creation command is run. | Review `docs/agentic-mcp.md`; supporting tests above |

## Lead review defaults and open questions

No disagreement with the seven supplied decisions. The following are explicit
defaults requiring lead review before implementation, not changes to those decisions:

- Native blob contract: strict UTF-16LE text without BOM or embedded NUL, nonempty,
  even byte length, at most 2,560 bytes. This is a proposed implementation bound,
  not a claim verified against a live credential store or provisioning tool.
- Lossless versions use 16 lowercase hexadecimal digits for the 64-bit FILETIME;
  names are distinct and lexicographically sorted. Repeats count toward four.
- Pin layout from explicit argument or proposal status, and apply the expansion
  limits in FR-06. Confirm these defaults and provisioning encoding documentation.
- Confirm the lead's integration order: loop detection, this feature, then approval
  review screen. Preserve the final loop guard and its single-use/no-replay rules;
  the review screen must display the same template/reference metadata only.
- Confirm conservative compact ticket/request result projection under FR-07;
  arbitrary backend detail text cannot safely remain a pass-through surface.

The hard no-network/no-store rule leaves actual Windows provisioning interoperability
and physical typing unverified. These do not block writing reviewable artifacts.
