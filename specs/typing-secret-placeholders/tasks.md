# Typing secret placeholders: tasks

The original checks cover placeholder validation and redaction. [Phone-store tests](../../tests/test_phone_secrets.py) and [file-store tests](../../tests/test_file_secrets.py) cover the later Termux path. The operator’s narrowly scoped credential-display rule is recorded in [AGENTS.md](../../AGENTS.md).

Date: 2026-11-08. Status: T11-T18 complete with fake-only verification; ready for Claude review.
Inputs: [spec.md](spec.md), [plan.md](plan.md), constitution v1.0.0.

## Lead review fixes

Review of `74a0bb4`: no secret leak or approval bypass found. Current assignment
requires preserving static approval/state errors instead of misclassifying them
as secret availability, reporting known no-input failures without phantom request
IDs, and neutral lookup errors with only whitelisted unknown/not-found status.
Only the two named source files, their two test files and this record may change.
No agents, credential access, network, app/services, capture or input are authorized.
Constitution reread; supplied minimal-change rules still apply (global skills are
policy-blocked). Added fake-only tests before production changes.

RED (before source edits):
```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=line -rN
```
Exit 1: **36 failed, 463 passed in 10.82s**. Real contract failures: lost original
ToolError/SafetyError messages or missing structured early failures; unknown/done
status and phantom reconciliation IDs before dispatch; lookup errors incorrectly
using typing-secret/dispatch semantics. No collection, import or tool failures.

Implementation: `public_action_error` now reserves typing-secret codes for actual
`SecretError`, preserves static ToolError/SafetyError text under
`approval_or_state_changed`, and uses neutral static fallback codes for other
errors. Before dispatch it drops all reconciliation IDs and reports failed,
outcome-known, unacknowledged input. Attempted dispatch still preserves safe IDs
and uncertainty. `_typing_review` maps scrubbed terminal rows to the existing
approval-state messages. A thin `_act` wrapper handles safe errors from early
checks consistently; the existing dispatch body is `_act_checked` without control/
approval/loop changes. `_inspect` lookup failures use neutral `lookup_failed`,
no dispatch-attempt field, unknown input outcome, and only typed `not_found` or
`unknown` backend status; free-form messages and nested details remain excluded.

Focused GREEN:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short -rN
```
Exit 0: **499 passed in 11.33s**. Pending/consumed/expired/rejected/mismatched
approval, changed screen, observation expiry before/after consumption and control
changes before/after resolution all retain their precise static state message and
neutral code. Actual missing/rotated/invalid-expansion errors retain secret codes.
Predispatch cases are known failures with no IDs; attempted-delivery errors retain
safe reconciliation identity/uncertainty. Lookup status tests include malicious
strings/nested values and invalid status types, without any private diagnostic echo.

Final requested regression (all five feature files and full keyboard file,
including local Node/Python keyboard parity; no network or listening services):
```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_typing_privacy.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_keys.py -q -p no:cacheprovider --basetemp=.pt-tmp
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/agentic_server.py agent_kit/typing_secrets.py tests/test_agentic_server.py tests/test_typing_secrets.py
git diff --check
```
Pytest exit 0: **621 passed, 6 subtests passed in 12.74s**.
Ruff exit 0: **All checks passed!** `git diff --check` exit 0, no whitespace errors.
Only the two named sources, their two test files and this record are changed;
the existing approval authorization, frame revalidation and loop tests stay green.
No credentials, real store, network, capture, input, services or additional agents
were used; no commit created. No implementation blocker remains.

Cleanup uses only the mandated sandbox Python command after verifying `.pt-tmp`
resolves to this workspace's direct child without reparse attributes:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
```
Cleanup exit 0; subsequent independent check: **`.pt-tmp absent`**. No untracked
scratch artifacts remain. Ready for lead review; no commit or additional work.

The lead approved the artifacts as written and assigned T01-T10 on 2026-11-08.
The authoring baseline below is evidence about existing behavior only. The current
assignment authorizes T11-T18 and the deferred compact integration in `agent_kit/agentic_server.py`. T09/T10
checkmarks cover the assigned startup/helper scope only, not the deferred compact
proposal/approval integration. See the implementation record below.
No agents are to be started. Preserve the final loop-detection changes and leave
approval-screen work to its assigned feature.

For each RED/GREEN pair, add the named tests, run them and record a meaningful
contract failure, then implement only that slice and rerun the same tests. Missing
imports/dependencies are blockers, not meaningful RED evidence. If an assertion
already passes, record that and avoid changing correct code. Use only invented
strings/images, fake clocks/resolvers/native APIs/clients and temporary synthetic
SQLite databases. No real credential-store read, token/credential file access,
capture, HID, listener, app/service startup, download or network is permitted.

## Phase 1: Setup and lead review

- [x] [T01] Obtain and record Claude's review of `specs/typing-secret-placeholders/spec.md` and `specs/typing-secret-placeholders/plan.md`. Keep all seven fixed decisions. Confirm UTF-16LE/blob cap, lossless FILETIME format, repeated-reference semantics, effective-layout/expansion defaults, granular flag rejection and compact lookup projection. Confirm final loop detection -> this feature -> approval screen sequence and the function/file inventory. Do not access the real store to answer provisioning questions. Depends: none.
- [x] [T02] Re-read `.specify/memory/constitution.md` and inspect the final shared seams in `agent_kit/agentic_server.py`. Review test side effects and run the offline baseline in `tests/test_agentic_server.py`, `tests/test_action_safety.py`, `tests/test_mcp_v2.py` and pure `tests/test_keys.py::TextTests` using the provided interpreter, `-B`, `-p no:cacheprovider` and `--basetemp=.pt-tmp`. Record exact results in this file. Do not run the listener-based API/adapter suites or install tools. Depends: T01.

## Phase 2: Foundational syntax, resolver and shared privacy fix

- [x] [T03] RED: create `tests/test_typing_secrets.py` with fail-on-use native credential/DLL, socket/DNS and runtime collaborator guards. Test exact grammar/name boundaries, every malformed-prefix case, mixed valid/invalid input, four/five occurrences including repeats, adjacent references, no backslash escape, zero resolver calls for literals, all-names allowlist checking before any lookup, deterministic distinct names and one-pass expansion of invented placeholder-like values. Include 10,000-character template bounds. Covers AC-01, AC-02, AC-05. Depends: T02.
- [x] [T04] GREEN: add only parser/allowlist/template pieces in `agent_kit/typing_secrets.py`: `SecretError`, `SecretTemplate`, `validate_secret_names`, `parse_template`, and pure span substitution needed for T03. Keep values out of repr/error text and add no I/O or persistence. Rerun `tests/test_typing_secrets.py`; record results. Depends: T03.
- [x] [T05] RED: extend `tests/test_typing_secrets.py` with fake resolver and fake advapi32 tables. Cover exact generic target/type/flags, fixed-width structures and lossless high/low FILETIME, lazy disabled behavior, version-only reads without blob decode/copy, one read/snapshot for version+value, free-on-success/decode-failure exactly once, missing/access-denied/unsupported-platform cases, odd/zero/oversized/null blobs and strict UTF-16LE/NUL/BOM handling. Assert no real DLL/API load, no write/list/enumerate operation and static errors/value-free reprs. Covers AC-03, AC-09. Depends: T04.
- [x] [T06] GREEN: implement `SecretSnapshot`, `SecretResolver` and `WindowsCredentialResolver.__init__`, `._api`, `._read`, `.version`, `.resolve` plus private ctypes structures in `agent_kit/typing_secrets.py`. Use an ownership context manager, injected fake table, exact LastWritten metadata and unconditional CredFree after successful reads. Rerun `tests/test_typing_secrets.py`. No credential creation/probing, fallback store, new package or production API invocation in tests. Depends: T05.
- [x] [T07] RED: create `tests/test_typing_privacy.py` with constructor-free AgentService fixtures and in-memory Ticket/fake-link/publish collaborators. Reproduce the skipped-character leak through `_compile_one`, `_compile`, result/ticket/request serialization and event handling using invented repeated unsupported characters. Assert count semantics and unchanged steps. Add fake client/granular/browser-use result checks needed to prove the same core fix protects callers, without StubTestCase/listeners or the real service constructor. Run pure `tests/test_keys.py::TextTests` as mapping regression. Covers AC-09, AC-10. Depends: T06.
- [x] [T08] GREEN: change only the type branch of `kvm/agent.py:AgentService._compile_one` to report a labelled count of distinct skipped characters. Preserve `kvm.keys.text_to_steps`' internal return contract and all compiled steps. Rerun `tests/test_typing_privacy.py` and `tests/test_keys.py::TextTests`; audit the named result/error/log paths in the plan. Any additional proven leak outside the planned files is reported to the lead with its failing fake test before expanding scope. Depends: T07.

## Phase 3: P1 configure and review named references

- [x] [T09] (assigned startup/helper scope only) RED: extend `tests/test_mcp_v2.py`, `tests/test_agentic_server.py` and `tests/test_action_safety.py` for repeatable startup names, empty default, validation/deduplication, granular flag rejection and zero eager credential access. Mock LocalKVMClient, ApprovalStore, resolver construction and serve before main. Prove the five tools/act schema are unchanged. With fake version metadata, assert invalid/unlisted names create no approval/read/input; proposal performs no value resolution; canonical template, names, versions and effective layout are digest-bound; CLI escaped JSON contains metadata/warning but no invented value. Test consume/reject/expiry scrub payloads under existing policy. Covers AC-02, AC-04, AC-09. Depends: T08.
- [x] [T10] (assigned startup/helper scope only) GREEN: wire startup in `agent_kit/mcp_server.py:main`; inject the immutable allowlist/resolver in `agent_kit/agentic_server.py:AgenticMcpServer.__init__`; add narrow parsing/preparation and `._typing_review`, backed by `agent_kit/typing_secrets.py:bind_references`. Preserve the submitted text and add canonical `typing_secret_refs`/`typing_secret_layout`. Recover approved metadata via inspect and retain consume as the sole authorization decision. Add static warning reasons. Avoid approval schema/storage changes; alter `agent_kit/action_safety.py:main` only if T09 proves required metadata cannot be displayed. Rerun T09 tests and parser/native-reader tests. Depends: T09.

## Phase 4: P1 resolve only at the existing final typing seam

- [x] [T11] RED: extend `tests/test_agentic_server.py` and `tests/test_typing_secrets.py` for exact consume -> frame check -> resolution -> validation -> one type-call ordering. Verify zero value reads for proposal, unapproved/expired/reused/different payload approvals and changed frame/source/epoch/crop/dimensions. Test missing/rotated first or fourth reference, repeated-name single-read snapshots, no recursive expansion, supported US/FR/dead-key/CRLF text, unsupported literal/secret characters, full expansion caps at boundary/+1, malformed/missing status layout/limits and default-layout drift after approval. Require zero partial input, consumed attempted approvals and no refreshed versions or automatic retry. Covers AC-04 through AC-08. Depends: T10.
- [x] [T12] GREEN: implement `resolve_template` and `validate_expanded_text` in `agent_kit/typing_secrets.py`, and `._resolve_typing_text` plus the narrow type-branch changes in `agent_kit/agentic_server.py:AgenticMcpServer._act`. Use one coherent read per name, compare original LastWritten, enforce complete expansion/layout checks via existing keyboard mapping, pass pinned layout explicitly, and recheck lifetime/control after resolution. Do not mutate args/canonical text, add another dispatch path, retain values or resolve before frame revalidation. Rerun T11 and approval/core privacy regressions. Depends: T11.

## Phase 5: P1 private diagnostics and P2 visible-field warning

- [x] [T13] RED: extend `tests/test_typing_secrets.py`, `tests/test_typing_privacy.py`, `tests/test_agentic_server.py` and `tests/test_action_safety.py` with invented secret sentinels in resolver exceptions, native decode failures, backend error code/message/body/detail/nested result fields and later ticket/request responses. Capture stdout/stderr/logs/CLI/approval rows and reprs; require no action/diagnostic value leakage while preserving typed safe IDs, acknowledgement, outcome uncertainty and no replay. Test warning presence on proposal, early observation/approval failures, resolution/layout failures, uncertain input and failed post-capture. A synthetic unmasked post-image/OCR intentionally contains the invented value and must retain the warning without masking/filtering. Covers AC-09, AC-11, AC-12. Depends: T12.
- [x] [T14] GREEN: implement typed outcome/error projection in `agent_kit/typing_secrets.py:public_action_result`/`public_action_error`; contain value-bearing failures within compact `_act`/`_inspect` before generic MCP handlers. Add warning-only compact `call_tool` handling for early failures, update `INSTRUCTIONS`/`COMPACT_SPECS`, and keep confirmed input's ordinary post-observation. Sanitize post-capture errors without discarding acknowledgement. Never use secret-substring replacement, cache values or expand generic MCP/REST/browser-use/wireless behavior. Rerun T13 and focused typing/approval/core regressions. Depends: T13.

## Phase 6: P1 interruptions and integration regressions

- [x] [T15] RED: extend `tests/test_agentic_server.py` and `tests/test_typing_secrets.py` with fake-clock 29.999/30/30.001-second cases and event-controlled Pause/release/cancel during metadata and value reads. Require responsive priority controls, no mark-lock held across I/O, no late dispatch/cache resurrection and no reused approval. Cover races between inspect and reject/consume/expiry, same-value/different-version rejection, multiple references rotating between proposal and dispatch, unknown delivery followed by safe status reconciliation, no resolver calls for non-secret/grounding actions, and preservation of the finalized loop guard using template/reference identity only. Use bounded joined test threads; no workers/services survive tests. Covers AC-05 through AC-09, AC-11, AC-12. Depends: T14.
- [x] [T16] GREEN: make only corrections exposed by T15 within `agent_kit/typing_secrets.py` and the already listed `AgenticMcpServer` functions in `agent_kit/agentic_server.py`. Keep existing lifetime/generation/busy/loop behavior, prompt control handling and no replay. If tests already pass, record that instead of refactoring. Rerun T15 and the complete focused fake suite. Depends: T15.

## Phase 7: Documentation and verification gate

- [x] [T17] Update `docs/agentic-mcp.md` against FR-01 through FR-10 and AC-13: grammar/four-occurrence rule, explicit `--typing-secret` opt-in, operator-created generic target naming/encoding, no app write/list/enumeration, names/versions in CLI approval, rotated/missing failures, pinned layout/length limits, local plaintext typing transport, diagnostic boundaries, unknown-outcome reconciliation and unmasked screenshot/OCR warning. Use invented examples; do not run cmdkey/UI or promise zero retention, zeroization or real-store interoperability. Record final implementation file/function deltas and any unverified limits in `specs/typing-secret-placeholders/tasks.md`. Depends: T16.
- [x] [T18] Run `tests/test_typing_secrets.py`, `tests/test_typing_privacy.py`, `tests/test_agentic_server.py`, `tests/test_action_safety.py`, `tests/test_mcp_v2.py` and `tests/test_keys.py::TextTests` offline with the prescribed interpreter/flags; run configured offline lint on changed Python files if available, without downloads. Map real results to AC-01 through AC-13, inspect scope/diff for secrets/runtime artifacts and shared-function churn, then record exact commands/counts/limitations in this file. Verify `.pt-tmp` resolves inside this workspace and remove it with a plain sandbox PowerShell command; if approval is needed, leave/report it. Stop for Claude review. No live smoke test or acceptance claim about real credentials/hardware. Depends: T17.

## Requirement coverage

| Requirement | Tasks | Acceptance criteria |
| --- | --- | --- |
| FR-01 grammar | T03, T04, T09, T10 | AC-01, AC-02, AC-05 |
| FR-02 allowlist | T03, T04, T09, T10 | AC-02 |
| FR-03 read-only reader | T05, T06, T15, T16 | AC-03, AC-09 |
| FR-04 approval binding | T09, T10, T11, T12, T15, T16 | AC-04, AC-06, AC-07, AC-09 |
| FR-05 delayed resolution | T11, T12, T15, T16 | AC-05, AC-06, AC-07, AC-11 |
| FR-06 validation | T11, T12, T13, T14 | AC-08, AC-09 |
| FR-07 output privacy | T07, T08, T13, T14, T15, T16 | AC-09, AC-11 |
| FR-08 shared fix/audit | T07, T08, T13, T14 | AC-09, AC-10 |
| FR-09 observation warning | T09, T10, T13, T14, T17 | AC-11, AC-12, AC-13 |
| FR-10 synthetic verification | T02 through T18 | AC-01 through AC-13 |

Dependencies are sequential as listed, with seven RED/GREEN pairs. T01 is a lead
review gate required by this assignment. T18 is a future implementation verification
gate; generating this document does not satisfy it.

## Implementation record: assigned T01-T10 phase

Lead review under T10 (2026-11-08): **approved**. Current T11-T18 assignment
includes deferred compact wiring on top of the merged loop guard, native target
case comparison, a real resolver/exception/result sentinel test for CLI/rows,
and removal of the temporary startup capability guard with real-server startup
coverage. No additional agent, live store, service or network is authorized.

## Implementation record: assigned T11-T18 phase

Read constitution/spec/plan/tasks and accessible `.agents/skills/speckit-implement`.
Global `.codex` skills remain policy-blocked; applied the supplied minimal-change
Karpathy rules directly. Baseline is clean. All pytest commands below run with
`$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'`, `-B`, `-p no:cacheprovider` and
`--basetemp=.pt-tmp`, using the assigned interpreter; no tools are installed.

Baseline command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_typing_privacy.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_keys.py::TextTests -q -p no:cacheprovider --basetemp=.pt-tmp
```
Exit 0: **438 passed in 9.25s**, including the merged loop tests.

T11 RED command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short -rN
```
Exit 1: **65 failed, 332 passed in 12.07s**. Missing callable behavior was asserted
without import failures; integrated failures demonstrated literal placeholder
dispatch, missing metadata/layout pinning and invalid expansions being sent.
Some preexisting frame/approval protections already passed. Also added the lead's
case-insensitive native target identity regression, which failed before correction.

T12 GREEN command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_typing_privacy.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short -rN
```
Exit 0: **503 passed in 10.29s**. Intermediate run: 22 failed, 469 passed,
12 errors in 18.96s due to an over-specific new assertion helper and a startup
fixture variable typo; corrected those tests, preserving the static error contract.
Finished deferred T09/T10 compact metadata injection/reconstruction. Added pure
`reference_versions` shape validation shared by review and resolution. Loop keys
extend template HMAC identity with original reference metadata/pinned layout;
expanded text never enters keys. Removed startup capability guard and replaced its
test with real `AgenticMcpServer` plus fake client/store/resolver/serve coverage.

T13 RED command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_typing_privacy.py tests/test_agentic_server.py tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=line -rN
```
Exit 1: **42 failed, 467 passed in 11.10s**. Failures reproduced backend code/body/
message/detail/nested result and later lookup disclosure, absent projections and
absent warnings. Resolver/native static error containment already passed. Replaced
the vacuous CLI sentinel assertion with resolver/exception/result end-to-end tests
that inspect escaped CLI output, actual SQLite rows/bytes and logs.

T14 GREEN command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_typing_privacy.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_keys.py::TextTests -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short -rN
```
Exit 0: **550 passed in 11.19s**. Intermediate: 2 failed, 548 passed in 11.51s;
fixed the synthetic image's dimensions and updated the loop catalogue snapshot
for the explicitly required act-description change (public schemas unchanged).
Typed projections keep context-sourced request IDs, bounded integer ticket IDs,
known statuses and booleans; arbitrary text/nested fields are dropped. Secret
exceptions are contained before generic handlers. Post-capture failures preserve
acknowledgement with static diagnostics. Warning-only `call_tool` augmentation
covers early errors and keeps normal, deliberately unmasked image/OCR output.

T15 contract run:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short -rN
```
Exit 0: **463 passed in 11.50s**. New contracts already pass: exact 29.999/30/
30.001-second metadata/value boundaries, joined event-controlled Pause/release/
cancel, reject/consume/expiry between inspect and consume, original-version
rotation at first/fourth or between snapshots, no caching/replay, safe later status,
non-secret/grounding zero resolver calls and template/reference-only loop identity.
No artificial RED failure was introduced; T16 explicitly permits already-correct
behavior to be recorded without refactoring. Every test thread is bounded/joined.

T16: no production correction needed for T15. Complete focused fake suite and Ruff:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_typing_privacy.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_keys.py::TextTests -q -p no:cacheprovider --basetemp=.pt-tmp
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/typing_secrets.py agent_kit/agentic_server.py agent_kit/mcp_server.py tests/test_typing_secrets.py tests/test_typing_privacy.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py
```
Exit 0: **578 passed in 12.66s**. Ruff exit 0: **All checks passed!**

T17: updated `docs/agentic-mcp.md` with grammar/opt-in, exact provisioning case and
blob policy, metadata-only review, consumption/frame/resolution order, rotation,
layout/caps, plaintext local transport, typed diagnostic boundary, no replay and
the unmasked screenshot/OCR warning. No interoperability/zero-retention claim.

Final function/file deltas for review: `typing_secrets.py` adds `reference_versions`,
`resolve_template`, `validate_expanded_text`, `public_action_result`,
`public_action_error`, static messages/warning; `_read` compares native targets
case-insensitively. `agentic_server.py` changes only constructor, `call_tool`, `_act`,
`_inspect`, instructions/act description; adds `_typing_review` and
`_resolve_typing_text`. The existing loop identity helper stays untouched; `_act`
extends its template key with reference metadata. `mcp_server.main` removes only
the temporary capability guard. Five named test files extend synthetic contracts;
docs/tasks record operator boundaries/evidence. No approval-store/core compiler/
schema/dependency change. Remaining limits: real Windows credential provisioning,
UI/cmdkey encoding and physical input are deliberately unverified. Safe compact
ticket/request projection intentionally omits arbitrary backend detail for all
compact lookups. Screenshot/OCR disclosure remains deliberate and warned.

T18 review found an older-protocol warning response could say `ok=true` alongside
`isError=true`: the base handler omits structured content on that protocol and the
warning wrapper constructed it before applying the compact error flag. Added a
test, observed RED **1 failed in 0.79s** (after fixing an initial helper-shape
mistake: 1 failed in 1.02s), then moved the existing error-flag check before warning
augmentation and reused existing structured data. No protocol scheduler/schema
change. Also made the ordering trace explicitly instrument validation.
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py::test_secret_warning_outcome_is_consistent_on_older_protocol -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short -rN
```
GREEN: exit 0, **1 passed in 0.65s**.

T18 final fresh verification (after all Python changes):
```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_typing_privacy.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_keys.py::TextTests -q -p no:cacheprovider --basetemp=.pt-tmp
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/typing_secrets.py agent_kit/agentic_server.py agent_kit/mcp_server.py tests/test_typing_secrets.py tests/test_typing_privacy.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py
git diff --check
```
Pytest exit 0: **579 passed in 12.47s**; no failures/skips. Ruff exit 0:
**All checks passed!** `git diff --check`: exit 0, no whitespace errors. Ruff is
already installed; no pyproject.toml/ruff.toml/.ruff.toml is present
at this root. Branch verified as `feat/typing-secret-placeholders`.

| Acceptance | Evidence in the final 579-pass fake suite / guide review |
| --- | --- |
| AC-01 | Exact parser/name/occurrence tests and integrated pre-lookup rejection. |
| AC-02 | Allowlist validation before reads, lazy/off startup, granular rejection, unchanged five tools/act fields. |
| AC-03 | Injected read/free ABI, ownership, version-only blob avoidance, static failures and case-insensitive native identity. |
| AC-04 | Metadata-only proposal, exact canonical metadata/digest/CLI, explicit/default layout binding and drift. |
| AC-05 | Instrumented consume/frame/resolve/validate/type ordering, repeated-name snapshots and one-pass substitution. |
| AC-06 | First/fourth missing/rotated references, between-read rotation, consumed approvals, zero partial input/refresh/retry. |
| AC-07 | Frame/epoch/source/geometry failures, terminal/racing approvals, exact lifetime boundaries and joined priority-control threads. |
| AC-08 | US/FR/dead-key/CRLF mapping, invalid literal/value rejection, cap/cap+1 and malformed limits/layout. |
| AC-09 | Real invented sentinel through resolver/errors/results, CLI/SQLite/log/repr privacy and cache-independent later diagnostic projections. |
| AC-10 | Existing constructor-free core Ticket/request/event/granular/browser-use regressions plus pure TextTests; steps unchanged. |
| AC-11 | Safe request/ticket identity, uncertain delivery reconciliation/no replay, preserved post-failure acknowledgement and warnings on all paths. |
| AC-12 | Synthetic visible post-image/OCR deliberately retains the value plus warning; non-secret/grounding zero secret reads. |
| AC-13 | Guide review covers opt-in/grammar/case/encoding/read-only store, rotation, limits/layout, plaintext/diagnostic boundaries and visible exposure. |

Scope review: only the ten named implementation/test/doc/task files changed.
`agentic_server.py` churn is confined to the planned seams; finalized loop helpers,
constants and scheduler remain intact. The catalogue snapshot update accounts only
for the required act-description addition. Existing core skipped-count fix is
unchanged. No credential/runtime file was read or added, and the only generated
untracked path before cleanup is `.pt-tmp` containing synthetic test artifacts.
No network, capture, HID, app/listener/service startup, external review/dispatch,
download or commit occurred. T15 already passed, and the older-protocol correction
was added test-first during final review; these are the only sequence deviations.

Cleanup: the current lead's exact Python command overrides T18's authoring-time
PowerShell cleanup wording. Verify the resolved direct-child path and absence of
reparse attributes, run this inside the sandbox, then confirm absence:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
```
Cleanup exit 0; a separate check returned **`.pt-tmp absent`**. The direct-child
path/reparse check also exited 0. No scratch files remain. No real-store/
provisioning/hardware acceptance is claimed. Stop here for Claude's diff review;
no open implementation blocker. Remaining open verification is the explicitly
unperformed real provisioning/encoding/hardware interoperability.

## Historical phase-1 execution evidence

T01: Claude's lead review is **approved as written**. All seven decisions are
retained. Confirmed strict, nonempty UTF-16LE without BOM/NUL, 2,560-byte cap,
16-digit lowercase lossless FILETIME, sorted distinct names with repeats counting
toward four, proposal-pinned layout and explicit dispatch layout, bounded expansion,
granular flag rejection, conservative compact ticket/request projection, and
loop detection -> this feature -> approval review screen integration order.
No real store/provisioning was inspected.

Scope correction from the current assignment: do not edit `agentic_server.py`.
T09/T10 compact proposal/approval integration depends on that deferred merge;
startup and standalone helper coverage are in scope here. The inspected `_act`
has existing lifetime/generation/approval/recapture checks but no finalized loop
guard yet. Reinspect it when that merge lands. T11 onward remains unstarted.

T02: reread constitution v1.0.0 and the shared seams. Baseline tests use synthetic
clients, temporary SQLite, in-memory streams and bounded joined protocol threads;
no listener/API suites were run. Global `.codex` skill paths are policy-blocked;
followed supplied Karpathy rules and the accessible project implementation skill.

All commands below run at the workspace root with
`$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'`. No dependency installation or network.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_keys.py::TextTests -q -p no:cacheprovider --basetemp=.pt-tmp
```

T02 baseline: exit 0, **169 passed in 3.55s**.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

T03 RED: exit 1, **60 failed in 0.75s**. Minimal callable stubs in the new module
raised `NotImplementedError` for missing parser/allowlist/binding behavior; the
error-privacy assertion also failed. No missing import/tool/fixture failure.
The stubs are the only production scaffolding added in RED so the tests can
exercise missing behavior rather than fail collection.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py -q -p no:cacheprovider --basetemp=.pt-tmp
```

T04 GREEN: exit 0, **60 passed in 0.27s**. Pure span substitution is
`SecretTemplate.substitute`; `bind_references` was implemented with this slice to
verify zero lookups before complete grammar/allowlist validation and metadata-only
reads. It never calls `resolve`. Native/DLL/network/runtime-constructor guards
are active. No I/O or value retention was added to template handling.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short -rN
```

T05 RED: exit 1, **36 failed, 69 passed in 1.20s**. Added fixed-width ctypes
declarations, snapshot/protocol and callable reader stubs; failures were missing
version/value-read behavior (`NotImplementedError`), not imports or dependencies.
Existing parser/binding/privacy assertions, lazy construction and ABI declarations
already passed. Tests expose only fake read/free functions; real DLL loaders,
network and runtime constructors are guarded.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py -q -p no:cacheprovider --basetemp=.pt-tmp
```

T06 GREEN: exit 0, **105 passed in 0.37s**. Lazy read-only reader implemented;
ownership context frees every successful native read exactly once. Version-only
reads do not copy/decode blob data; resolution gets value and version from one
allocation. Malformed records/blobs and injected exceptions return static errors
without raw exception chains. No native DLL/API or real store was used.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_privacy.py tests/test_keys.py::TextTests -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short -rN
```

T07 RED: exit 1, **26 failed, 7 passed in 0.64s**. Real assertions reproduced
skipped-character disclosure in `_compile_one`, compiled Ticket serialization,
pending/done/failed/cancelled result/request/ticket bodies, client JSON/error bodies,
granular responses, and fake browser-use result/memory. Event/log paths and
existing supported-text/keyboard mapping checks already passed.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_privacy.py tests/test_keys.py::TextTests -q -p no:cacheprovider --basetemp=.pt-tmp
```

T08 GREEN: exit 0, **33 passed in 0.28s**.
Production change is one line in the type branch; all keyboard steps and
the internal skipped list remain unchanged. Count explicitly means distinct
unsupported characters. Constructor-free service fixtures, in-memory ticket ACKs,
fake client transport and fake browser-use module use no listener/device/worker.

Audit: reviewed the plan's core compile/result/ticket/request/event, Ticket detail,
REST error/result/logging, client JSON/error, granular/browser-use ACK, wireless
type, and approval CLI/storage paths. The core fix removes this skipped-character
source for all callers. Existing generic backend exception/body passthrough remains
the known deferred T13/T14 projection work, not a new scope expansion. Wireless
unsupported-text errors are already static. No additional production file change
is needed for the demonstrated core leak.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_mcp_v2.py tests/test_action_safety.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short -rN
```

T09 RED (assigned scope): exit 1, **10 failed, 177 passed in 4.24s**. Startup
contract failures were the absent flag/validation/granular rejection/dependency
wiring, not tooling. Existing empty/default and granular behavior passed. New
standalone approval digest/escaped CLI/consume/reject/expiry checks already passed,
so `action_safety.py` was not changed. Existing five-tool/schema and compact
regressions passed; `tests/test_agentic_server.py` was not changed.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_mcp_v2.py tests/test_action_safety.py tests/test_agentic_server.py tests/test_typing_secrets.py -q -p no:cacheprovider --basetemp=.pt-tmp
```

T10 GREEN (assigned scope): exit 0, **292 passed in 4.03s**. Repeatable
`--typing-secret NAME` validates/deduplicates into a frozenset, defaults empty,
rejects granular opt-in, and constructs no resolver when disabled. Fake startup
collaborators verify no eager metadata/value reads. Startup's future constructor
keywords are `typing_secret_names` and `secret_resolver`.

The lead's explicit no-edit constraint on `agentic_server.py` requires a temporary
fail-closed startup guard: nonempty opt-in is rejected before client/store/resolver
construction when those constructor parameters are absent. Compatible wiring is
tested with an explicitly injected fake constructor. This checkout therefore
does **not** enable secret typing. The optional clarification received no answer;
the safer fail-closed assumption was used and reported. Remove the capability
guard when the integrated constructor/approval path is reviewed after loop merge.

Deferred T09/T10 remainder (not complete): compact constructor injection,
`_prepare`/`_typing_review`, proposal-pinned effective layout and static warnings,
approval inspection/exact consumption reconstruction, and integrated zero-read/
zero-approval/input tests. Standalone metadata, digest and CLI tests do not claim
those server behaviors are implemented. T11-T18 remain unchecked/unstarted.

Changed functions: new parser/allowlist/binding helpers, `SecretTemplate.substitute`,
snapshot/protocol and ctypes resolver in `agent_kit/typing_secrets.py`;
`mcp_server.main` only; `_compile_one` type branch only. No public schema changes,
other production files, new dependencies, real-store access or hardware testing.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/typing_secrets.py agent_kit/mcp_server.py kvm/agent.py tests/test_typing_secrets.py tests/test_typing_privacy.py tests/test_mcp_v2.py tests/test_action_safety.py
```

Ruff 0.15.9 is already installed; exit 0, **All checks passed!** No download.

Final assigned-phase regression (not the later T18 feature-acceptance gate):

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_typing_secrets.py tests/test_typing_privacy.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_keys.py::TextTests -q -p no:cacheprovider --basetemp=.pt-tmp
```

Exit 0, **325 passed in 4.55s**. The exact Ruff command above was rerun after
the final test-file cleanup: exit 0, **All checks passed!** `git diff --check`
also returned exit 0. Only the eight assigned implementation/test/task-record
files changed; `agentic_server.py`, keyboard mapping and runtime files are untouched.

Validated `.pt-tmp` resolved to this workspace's direct child and was not a reparse
point, then ran the mandated sandbox cleanup without escalation:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
```

Exit 0; subsequent `Test-Path -LiteralPath '.pt-tmp'` was false (`.pt-tmp absent`).
No generated scratch files remain. No network, native credential access, capture,
input, app/service startup or agent dispatch occurred. No commit was created.

Handoff: implement deferred T09/T10 compact integration after the loop-detection
merge using constructor keywords `typing_secret_names` and `secret_resolver` (or
update startup/tests together if the lead chooses different names). Full feature
AC-04/AC-05 through AC-08/AC-11 through AC-13 are not claimed by this phase;
parser/allowlist/native-reader/shared-leak coverage is fake-only. Actual Windows
provisioning interoperability and hardware behavior remain deliberately unverified.

## Authoring verification record

Read the required project documents in order and section 2d of the upgrade map;
used `specs/visual-grounding-marks` for depth and task structure. Loaded accessible
project specify/plan/tasks skills and reread the constitution before each stage.
Global `.codex` skill files were inaccessible under the non-escalatable sandbox
restriction; the supplied minimal-change guidelines were followed directly.

The selected baseline tests were inspected for side effects. Compact tests have
network guards and fake perception/client collaborators. MCP startup tests mock
client/store/serve; stdio tests use in-memory streams/pipes and bounded test threads,
not a listening service. No real credential store or credential file was read.

Executed from the workspace root:

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp
```

Actual result: exit 0, **166 passed in 3.17s**, no failures or skips reported.
This is existing baseline coverage, not secret-placeholder implementation evidence.
No Python source or tests were changed during artifact authoring.

Also executed the pure keyboard baseline:

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_keys.py::TextTests -q -p no:cacheprovider --basetemp=.pt-tmp
```

Actual result: exit 0, **3 passed in 0.06s**, no failures or skips reported.
Combined authoring baseline: **169 passed** across the two runs.

Artifact checks passed: three Markdown files, matching active-feature JSON, valid
local links, balanced code fences, no trailing whitespace, ten requirements,
thirteen acceptance criteria, eighteen sequential unchecked tasks and seven
RED/GREEN pairs. `git diff --check` exited 0. The new Markdown files were checked
separately because they are untracked. `.specify/feature.json` is ignored by the
existing repository rule; it was written and verified without force-adding it.

After the lead declined the original PowerShell removal, the resolved `.pt-tmp`
path was rechecked inside the workspace and confirmed not to be a reparse point.
The lead's replacement command ran inside the sandbox without escalation:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
```

Exit 0; a separate `Test-Path -LiteralPath .pt-tmp` check confirmed the directory
is absent. No scratch files remain. These checks do not mark any implementation
task complete or verify real credential-store/provisioning/hardware behavior.
