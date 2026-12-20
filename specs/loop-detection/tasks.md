# Compact MCP loop detection: tasks

The completed checklist documents the original detector. For a regression involving repeated input, include the action result and the frame evidence. An unchanged screen alone leaves the effect of an input unknown. [Action safety checks](../../tests/test_action_safety.py) · [Stop and resume contract](../../AGENTS.md)

Date: 2026-11-08. Status: T01-T16 implemented and verified; awaiting Claude diff review.
Inputs: [spec.md](spec.md), [plan.md](plan.md), constitution v1.0.0.

Claude approved the artifacts as written and assigned T01-T16 on 2026-11-08.
Implementation stops for Claude's diff review after T16; no commit or acceptance.

Every RED/GREEN pair must first add the named behavioral tests, run them and record
failures caused by the missing behavior, then implement only that slice and rerun
the same tests. Missing tools/dependencies or collection failures are blockers,
not meaningful RED. If a regression case already passes, retain it and state that
fact without making an unnecessary change. Record commands/counts in this file.

Use synthetic images, fake clients/clocks, injected perception/grounding and fresh
temporary approval stores. Retain the fail-on-network fixture. No app, listening
server, background service, model download, real capture/input, network, runtime
data/credential access, extra agent or implementation of adjacent features.

Implementation edit allowlist: `agent_kit/agentic_server.py`,
`tests/test_agentic_server.py`, `docs/agentic-mcp.md`, plus execution evidence in
this feature directory. The production-function inventory is in plan.md. Baseline
test files `tests/test_action_safety.py` and `tests/test_perception.py` remain read-only.

## Phase 1: Setup and review

- [x] [T01] Record Claude's review of `specs/loop-detection/spec.md` and `specs/loop-detection/plan.md`, including incomplete-frame entries, explicit-observe delivery, inclusive 120 s window, viewport resets, hash collision limits and the exact three-file implementation scope. Confirm that loop detection lands before secret placeholders and the approval review screen. No code before this review. Depends: none.

  Lead review: **approved as written**. Missing post-action frames record unavailable
  evidence and break the run; next observe is the next successful, actionable explicit
  observe; viewport changes reset comparisons; exactly 120 seconds is inclusive.
  Average-hash collisions remain documented limitations. Scope is the three listed
  implementation files plus this execution record. Loop detection precedes secret
  placeholders and the approval review screen. Warnings remain advisory: no retry,
  blocking or dispatch changes. Supplied cleanup command overrides old PowerShell
  cleanup prose below. Global skills are policy-inaccessible; supplied Karpathy rules
  and the accessible local speckit-implement skill apply.
- [x] [T02] Inspect selected test dependencies for offline/fake-only execution and rerun the focused baseline in `tests/test_agentic_server.py`, `tests/test_action_safety.py`, `tests/test_perception.py` with the installed-RapidOCR test deselected, using the command below. Record real results in `specs/loop-detection/tasks.md`; preserve existing work and do not install anything. Depends: T01.

## Phase 2: Foundational identity and frame contracts

- [x] [T03] RED: add `test_loop_constants`, `test_loop_semantic_key`, `test_loop_quantized_targets` and `test_loop_text_hmac` in `tests/test_agentic_server.py`. Parameterize all seven actions, explicit/omitted defaults, scroll direction/amount/optional target, exact key names, layouts, fresh IDs, OCR/visual kinds and mixed drags in both directions. Assert 1/500 bins at 0, 1, 0.2509, 0.251 and 0.2511; vary both endpoints independently; verify original dispatched coordinates stay unrounded. Use fixed synthetic HMAC keys and Unicode text to prove exact UTF-8 equality, text/key separation and no raw-string retention. Covers AC-03, AC-04, AC-12 and named constants. Depends: T02.
- [x] [T04] GREEN: add constants, private per-process random HMAC key, `_quantize_loop_point` and `_semantic_action_key` in `agent_kit/agentic_server.py`. Use validated args/points/mark kind, never approval command hashes/IDs or model/OCR labels. Leave `_prepare`, public schemas and dispatch coordinates unchanged. Rerun T03 tests in `tests/test_agentic_server.py` and record the real result. Depends: T03.
- [x] [T05] RED: add `patterned_shot`, `test_loop_frame_hash`, `test_loop_source_bytes_and_overlay`, `test_loop_frame_limits_and_cleanup` in `tests/test_agentic_server.py`. Test known 16x16 halves (`ff00`/`00ff` repeated 16 times), uniform-image collision, moved patterns, distinct PNG encodings/metadata with identical decoded pixels and different source SHA-256, unannotated source selection, malformed/oversized bindings and image cleanup. Explicitly test a same-perceptual/different-source pre-send frame still refuses input. No big allocations; use invalid declared geometry for limit cases. Covers AC-05, AC-13, AC-14. Depends: T04.
- [x] [T06] GREEN: add private fingerprint records and `_frame_fingerprint` in `agent_kit/agentic_server.py`, using `perception._decode_source` unchanged, grayscale/LANCZOS/row-major MSB-first average hash and exact original SHA-256. Release image buffers and represent expected decode failures as unavailable evidence. Keep perceptual logic out of existing exact-byte approval checks. Rerun T05 tests in `tests/test_agentic_server.py` plus the focused regression baseline. Depends: T05.

## Phase 3: P1 recognize repeated no progress without replay

- [x] [T07] RED: add `loop_clock`, `approved_loop_action`, `test_loop_third_repeat_warns`, `test_loop_window_boundary`, `test_loop_run_breaks`, `test_loop_legitimate_scroll_and_keys`, `test_loop_history_capacity` in `tests/test_agentic_server.py`. Extend only the plan-listed FakeClient methods as necessary, preserving default fixtures. Test 0/30/60/90 s counts, 0/60/120 versus 120.001, different actions, changed patterns, missing fingerprints, fresh approvals within each 30 s observation lifetime and 40 rapid acts retaining the newest 32. Confirm proposals/observe do not increment, per-server independence, aged pruning and exact input/capture call counts. Covers AC-01, AC-02, AC-06, AC-11, AC-13. Depends: T06.
- [x] [T08] GREEN: add bounded per-server history/run/context state in `AgenticMcpServer.__init__`, `_loop_repeat_count`, `_record_loop_entry`, `_break_loop_run` and `_loop_warning` in `agent_kit/agentic_server.py`. Wire confirmed before/after evidence through `_act` and the private third return value from `_capture`; update `_observe` to unpack it. Use existing captures only, preserve acknowledgement/replay fields and existing dispatch branches. Do not reset on ordinary act `_generation` increments. Rerun T07 tests in `tests/test_agentic_server.py` and the focused baseline. Depends: T07.

## Phase 4: P1 explicit observe and human review

- [x] [T09] RED: add `test_loop_next_observe_once`, `test_loop_pending_warning_lifecycle`, `test_loop_approval_reason` and `test_loop_warning_is_advisory` in `tests/test_agentic_server.py`. Cover one-shot explicit observe (with/without fake find), automatic post-observation not consuming it, failed/expired observe, newer counts replacing older pending warnings, time expiry, changed action and consumed observe warning followed by another identical proposal. Verify original OCR risks plus reason exactly once, escaped local CLI show of the synthetic reason, unchanged approval action/digest, no retroactive mutation of an issued approval and fourth approved input dispatched exactly once. Covers AC-07, AC-08, AC-13, AC-14. Depends: T08.
- [x] [T10] GREEN: finish `_observe` pending-warning publication and `_act` proposal-reason integration in `agent_kit/agentic_server.py`. Recompute current qualifying count, clear only after successful actionable explicit observation, preserve existing risk reasons and release locks before approval-store operations. Return only the static warning shape. No `action_safety.py`, CLI/UI, approval-schema or public MCP-schema edit. Rerun T09 tests in `tests/test_agentic_server.py` and approval regressions. Depends: T09.

## Phase 5: P1 interrupted control and uncertain outcomes

- [x] [T11] RED: add `test_loop_control_resets`, `test_loop_external_context_resets`, `test_loop_late_completion_discarded`, `test_loop_uncertain_delivery`, `test_loop_failed_post_capture` in `tests/test_agentic_server.py`. Parameterize pause/resume/release/cancel, epoch/source transitions from already-available status/capture, missing status source generation, viewport changes and cancellation notification. Block fake decode/capture using events with bounded joins, reset then unblock, and assert no old entries/warnings reappear. Verify routine act generations retain history. Test confirmation predicate with omitted optional fields, explicit false flags, pending/failed/unknown and uncertain client exceptions; later status cannot add entries. Confirmed capture failure gets one incomplete entry, acknowledgement preserved, no retries; expired/byte-changed/rejected/consumed approvals add none. Covers AC-02, AC-06, AC-09, AC-10, AC-13, AC-14. Depends: T10.
- [x] [T12] GREEN: add `_reset_loop_tracking`/`_sync_loop_context` and integrate them into `_invalidate`, `_capture`, `_act`, `_inspect` in `agent_kit/agentic_server.py`; complete `_break_loop_run` and publication-generation/context checks. Preserve all existing control/error/dispatch responses and cancellation latch. Missing status fields are unknown, not transitions; invalidation errors clear history without becoming retries. Never hold the mark lock across image/client/SQLite work. Keep `_control`, `cancel`, `handle` unchanged. Rerun T11 tests, the existing `test_stop_does_not_wait_for_approval_database` and the focused baseline. Depends: T11.

## Phase 6: Privacy, compatibility and polish

- [x] [T13] RED: add `test_loop_private_state_retention`, `test_loop_outputs_and_store_contain_no_fingerprints`, `test_loop_compact_contract_unchanged` in `tests/test_agentic_server.py`. Use synthetic text/image/ID sentinels; inspect only detector-owned state, captured stdout/stderr/DEBUG logs and new temporary stores. Prove no raw text/images/IDs or command/mark/shot references in entries, no HMAC secret/digest/fingerprint added to public output or approval payload/reasons, no persistence beyond the intended static reason, and no new file outside temporary fixture stores. Account for existing legitimate proposed text and source SHA-256 in the baseline approval contract rather than banning them. Snapshot existing five-tool schemas, preserve application-success/replay semantics and zero unintended network/input. Covers AC-03, AC-11, AC-12, AC-13. Depends: T12.
- [x] [T14] GREEN: make only fixes demonstrated by T13 in `agent_kit/agentic_server.py`, within the plan-listed functions. Do not modify store retention, logging infrastructure, schemas or unrelated files; record already-passing privacy assertions without unnecessary code changes. Rerun T13 in `tests/test_agentic_server.py` and the full focused baseline. Depends: T13.
- [x] [T15] Update `docs/agentic-mcp.md` and the static `INSTRUCTIONS` text in `agent_kit/agentic_server.py` with the tested warning/reason contract, three/120/32 limits, quantized semantic comparison, private in-memory HMAC/fingerprints, one-shot explicit observe, resets and failure handling. Explain advisory-only behavior, unchanged approvals/byte recapture and collision/animation/delayed-render limitations. Review against AC-15; no claim of live accuracy or physical success. Depends: T14.
- [x] [T16] Run the complete focused fake suite and configured offline Ruff checks for `agent_kit/agentic_server.py` and `tests/test_agentic_server.py`; run `git diff --check` and inspect the allowlisted diff. Review AC-01..AC-15 against real results and `docs/agentic-mcp.md`. Record exact commands/counts, any deviations and the final function inventory in `specs/loop-detection/tasks.md`. Remove only resolved workspace `.pt-tmp` using plain PowerShell; report any cleanup block. Stop at Claude's review, without accepting the feature, committing, starting services or touching the next feature. Depends: T15.

## Coverage and ordering

| Spec requirements | Tasks | Acceptance criteria |
| --- | --- | --- |
| FR-01 compact advisory/no dispatch change | T07-T14, T16 | AC-01, AC-10, AC-13, AC-14 |
| FR-02 semantic identity/private text | T03-T04, T13-T14 | AC-03, AC-04, AC-12 |
| FR-03 perceptual and exact frame evidence | T05-T08, T11-T12 | AC-05, AC-06, AC-13, AC-14 |
| FR-04 confirmed-only bounded history | T07-T08, T11-T14 | AC-02, AC-10, AC-11, AC-12 |
| FR-05 threshold/window/consecutive behavior | T03-T04, T07-T08, T11-T12 | AC-01, AC-02, AC-06, AC-11 |
| FR-06 act/observe/reviewer warning | T09-T10, T13-T16 | AC-07, AC-08, AC-13, AC-15 |
| FR-07 resets/concurrency | T11-T12, T16 | AC-09, AC-10, AC-14 |
| FR-08 privacy/docs/limits | T03-T06, T13-T16 | AC-05, AC-12, AC-15 |

The dependency chain is deliberately sequential because all behavior changes
share `agent_kit/agentic_server.py`. Do not mark tasks complete just because this
checklist exists. This plan requests no parallel agents. The next two features
must rebase on the reviewed loop-detection result, especially `_act` and the private
`_capture` return contract; they are not tasks here.

## Verification commands for later implementation

Run each named RED/GREEN test group using `-k` as needed; all new tests use the
`test_loop_` prefix. Use the full baseline command at the stated regression gates:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_'
```

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_perception.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr'
```

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/agentic_server.py tests/test_agentic_server.py
```

No dependency downloads are allowed. If tooling is missing, report the actual
failure and stop that gate. Existing `test_installed_rapidocr_reads_synthetic_text_with_network_connections_blocked`
is intentionally deselected; no real OCR/model initialization is required.

## Authoring verification record

Before authoring, `.pt-tmp` did not exist. Existing test code uses synthetic Pillow
frames, injected OCR/grounding, fake clients, bounded in-process test threads and
temporary SQLite stores; the compact suite's autouse fixture forbids network.

Executed the full baseline command above using exactly the required external
agentic interpreter, `-B`, `-p no:cacheprovider` and `--basetemp=.pt-tmp`.
Actual result: **exit 0; 206 passed, 1 deselected in 4.15s**. No failures or errors.
The single deselection is installed RapidOCR. No new feature tests or code were
written; these are existing baseline results, not loop-detection verification.

The three local Spec Kit skills were read and applied in order, with the
constitution read before each stage. The supplied feature directory was used in
`.specify/feature.json`. Global `.codex` skills remain policy-inaccessible; no
prohibited-path read or escalation was attempted. No disagreement with the lead's
decisions; the defaults/questions in spec.md await review.

Final authoring checks: exit 0 for the local artifact validator: three nonempty
artifacts, eight functional requirements, 15 acceptance criteria, 16 sequential
unchecked tasks, correct feature pointer, valid local links, balanced code fences,
no trailing whitespace and no conflict markers. `git diff --check` exited 0;
`git diff --name-only` was empty. Git status lists only the three new feature
Markdown files. `.specify/feature.json` is ignored by the existing repository
rules and was separately validated as pointing to `specs/loop-detection`.
Git reported an inaccessible global ignore file; no additional access was sought.

The plain PowerShell cleanup attempt was declined/interrupted by the lead and
was not counted as successful. Following the lead's explicit follow-up, the
resolved `.pt-tmp` target was rechecked inside this workspace and confirmed not
to be a reparse point; this supplied command then ran without escalation:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
```

Actual result: exit 0. A separate `Test-Path -LiteralPath .pt-tmp` returned
`False`, and the artifact validator also confirmed it absent. No scratch remains.
No application/source/test implementation files were edited. Stop after tasks;
Claude's artifact review and all future implementation checks remain outstanding.

## Implementation execution record

All commands below ran in the feature workspace with the specified installed
interpreter; no downloads, network, app, hardware or credential access. Commands
use `-B`, disable pytest caching and confine temporary stores to `.pt-tmp`.

T02 dependency inspection: synthetic Pillow frames, injected perception/grounding,
fake clients, temporary SQLite stores and autouse network prohibition. Installed
RapidOCR excluded. Baseline command (also used at later regression gates):

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_perception.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr'
```

T02: exit 0, `206 passed, 1 deselected in 3.79s`.

T03/T04 command:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_' --tb=short
```

RED: exit 1, `16 failed, 111 deselected in 1.11s`; missing detector constants,
semantic/quantization helpers and process HMAC key, with successful collection.
First GREEN run: `2 failed, 14 passed, 111 deselected in 0.58s`: the synthetic
visual target happened to lie exactly on a 1/500 bin. Corrected the test viewport
to 1001x501 to exercise unrounded dispatch (no production change for that issue).

Final T04 GREEN: exit 0, `16 passed, 111 deselected in 0.44s`.

T05/T06 command:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_frame or test_loop_source' --tb=short
```

RED: exit 1, `13 failed, 127 deselected in 1.15s`, missing fingerprint helper.
First GREEN attempt: `2 failed, 11 passed, 127 deselected, 10 warnings in 0.60s`;
baseline `2 failed, 233 passed, 1 deselected, 10 warnings in 3.89s`. The tests
exposed that Pillow context exit does not close derived pixel buffers. Fixed with
explicit `contextlib.closing`; used grayscale `tobytes()` instead of deprecated
`getdata()`. Expected decoder failures retain only source SHA-256.

T06 final GREEN: exit 0, `13 passed, 127 deselected in 0.51s`.
Focused baseline: exit 0, `235 passed, 1 deselected in 3.89s`.

T07/T08 command:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_third or test_loop_window or test_loop_run or test_loop_legitimate or test_loop_history' --tb=short
```

RED: exit 1, `9 failed, 140 deselected in 2.12s`: missing history/run state and
warnings. GREEN: exit 0, `9 passed, 140 deselected in 2.01s`.
Focused baseline: exit 0, `244 passed, 1 deselected in 5.21s`.

T09/T10 command:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_next or test_loop_pending or test_loop_approval or test_loop_warning' --tb=short
```

Initial RED: `9 failed, 3 passed, 149 deselected in 1.69s`. Corrected a test
assumption: terminal approvals scrub reasons as well as actions; the nonmutation
assertion now inspects a separate unconsumed proposal. Repeated RED: exit 1,
`9 failed, 3 passed, 149 deselected in 1.67s`, missing observe warning/review reason.
Three run-break/expiry regressions already passed, so no unnecessary changes there.

T10 intermediate test-only corrections: CLI show opened the temporary store with
real wall time, so the approval fixture now freezes the current wall time separately
from the monotonic clock. Also read reasons through `store.inspect`, matching the
existing contract rather than assuming the proposal summary includes them.
Intermediate targeted footers: `1 failed, 11 passed, 149 deselected in 1.39s`,
then `1 failed, 11 passed, 149 deselected in 1.56s`; corresponding baseline footers
`1 failed, 255 passed, 1 deselected in 6.36s` and `1 failed, 255 passed, 1 deselected in 6.43s`.
Final GREEN: exit 0, `12 passed, 149 deselected in 1.25s`.
Focused baseline: exit 0, `256 passed, 1 deselected in 5.60s`.

T11/T12 commands:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_control or test_loop_external or test_loop_late or test_loop_uncertain or test_loop_failed' --tb=short
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_control or test_loop_external or test_loop_late or test_loop_uncertain or test_loop_failed' --tb=line
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_control or test_loop_external or test_loop_late or test_loop_uncertain or test_loop_failed or test_stop_does_not_wait_for_approval_database' --tb=short
```

Initial RED: `26 failed, 17 passed, 161 deselected in 11.25s`. Corrected new wire
fixtures to use existing `modern` protocol metadata helper (ordinary call fixtures
already worked); reran with `--tb=line`: exit 1, `26 failed, 17 passed, 161 deselected in 4.32s`.
Remaining failures demonstrated missing resets/context synchronization, late warning
suppression and run breaks for uncertain client exceptions. Seventeen regression
cases already passed. GREEN: exit 0, `43 passed, 161 deselected in 3.86s`.
Baseline: exit 0, `299 passed, 1 deselected in 9.11s`.
Additional timing regressions and the priority-stop regression: exit 0,
`49 passed, 160 deselected in 4.43s`; these already passed without further code.

T12 final baseline: exit 0, `304 passed, 1 deselected in 9.21s`.

T13/T14 command:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_private or test_loop_outputs or test_loop_compact' --tb=short
```

T13: exit 0, `3 passed, 209 deselected in 0.82s`. All privacy/compatibility assertions
already passed; no artificial RED failure or unnecessary T14 production edit.
T14 rerun: exit 0, `3 passed, 209 deselected in 0.75s`.
Focused baseline: exit 0, `307 passed, 1 deselected in 8.52s`.
Schema snapshot was independently compared with HEAD's original schema builders.
The first inspection script omitted the observe.find subscript assignment and failed
its comparison; correcting that read-only script yielded an exact match and snapshot
`85af0ce4327b71ffc59ba4ef774168c3ad6f9428b13cdb3ac602ef03a9a37318`.
No schema production changes were needed or made.

T15: documented the tested warning/review contract, 3/120/32 limits, comparison
identity, HMAC/fingerprint privacy, resets, incomplete evidence and heuristic limits
in `docs/agentic-mcp.md` and static `INSTRUCTIONS`. AC-15 reviewed; no live claims.
Initial offline Ruff check exited 0: `All checks passed!`.

T16 final review identified two FR-04/FR-07 edge gaps, fixed test-first inside the
existing allowlist: prune expired history on a slow unconfirmed result's run break;
reset context when a stale explicit capture still reveals a changed source. Added
explicit targeted-scroll and us-versus-fr identity regressions (already passing).

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_uncertain_delivery_prunes_on_break or test_loop_external_context_resets_stale_frame or test_loop_semantic_key' --tb=short
```

RED: exit 1, `2 failed, 9 passed, 205 deselected in 0.92s`.
GREEN: exit 0, `11 passed, 205 deselected in 0.87s`. Only `_break_loop_run` and
`_capture` needed the demonstrated fixes. No new production seam or scope expansion.

### Final T16 verification

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_perception.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/agentic_server.py tests/test_agentic_server.py
git diff --check
```

All exited 0. Output footers, respectively:

- `311 passed, 1 deselected in 8.77s` (installed RapidOCR intentionally excluded).
- `105 passed, 111 deselected in 6.80s` (new loop tests only).
- `All checks passed!`
- No whitespace errors; only Git's informational LF-to-CRLF notices.

Read-only AST comparison against `git show HEAD:agent_kit/agentic_server.py`
confirmed the exact planned function inventory and unchanged dispatch and
confirmation predicate. Comparison with `HEAD:tests/test_agentic_server.py`
confirmed every original top-level test/helper unchanged. The first two audit
attempts used Windows' default subprocess decoding and falsely differed on an
existing Unicode fixture; explicit UTF-8 decoding fixed the audit, with no source
change. Final audit exited 0:

```text
PASS: four-file allowlist; existing test functions unchanged; approved production inventory only.
Modified methods: __init__, _act, _capture, _inspect, _invalidate, _observe
Added methods: _break_loop_run, _loop_repeat_count, _record_loop_entry, _reset_loop_tracking, _sync_loop_context
Modified fake methods: __init__, _input, click, screenshot, status, type_text
PASS: control/cancel/handle/prepare/result/ground, confirmation predicate and dispatch AST unchanged.
```

Final module additions: six named `LOOP_*` constants, private process
`_LOOP_HMAC_KEY`, immutable `_LoopFrame`/`_LoopEntry`, `_quantize_loop_point`,
`_semantic_action_key`, `_frame_fingerprint`, `_loop_warning`; updated static
`INSTRUCTIONS`. `_capture` privately returns `(data, image, loop_frame)`;
`loop_frame` is `(fingerprint, context, reset_revision, generation)`. No public
schema, `_marked` tuple, approval action/digest, store or dependency change.

Acceptance review against the final fake-only results:

| Criteria | Verified evidence |
| --- | --- |
| AC-01 | Third/fourth repeats warn with counts 3/4 and exactly one dispatch each. |
| AC-02 | Inclusive 120 s, 120.001 exclusion, run breaks, proposal/observe neutrality. |
| AC-03 | All seven actions, defaults, exact keys/layouts, target kinds, fresh IDs and ordered drag endpoints. |
| AC-04 | Ties-up bins and full-precision mixed OCR/visual drag dispatch in both directions. |
| AC-05 | Known 256-bit patterns, uniform collision, source/overlay distinction, equivalent PNG encodings. |
| AC-06 | Changing scroll/key patterns do not warn; incomplete evidence/viewport transitions break comparisons. |
| AC-07 | One-shot explicit observe/find, failed/expired observation retention, replacement/recount/expiry. |
| AC-08 | Static review reason once plus original risks; CLI show, consumed warning and unmodified issued approvals. |
| AC-09 | Controls, cancellation notification, epoch/source/viewport resets; event-blocked work cannot restore history. |
| AC-10 | Confirmation predicate preserved, uncertain/failed/pending outcomes and client exceptions break runs; status adds none. |
| AC-11 | Forty actions retain newest 32, access/run-break pruning, independent server history. |
| AC-12 | Exact UTF-8 HMAC/key separation; bounded immutable detector state; temporary-store/output/log privacy. |
| AC-13 | HEAD schema snapshot, exact-byte recapture, approval binding and unchanged capture/input counts/dispatch. |
| AC-14 | Decoder byte/dimension/area limits, closed buffers, before-hash expiry, late publication and preserved acknowledgement. |
| AC-15 | Guide and INSTRUCTIONS explain tested contract, private bounded evidence, resets, advisory nature and limits. |

Deviations: cleanup follows the user's exact Python command instead of old plan
PowerShell prose. T13 assertions already passed, as the task explicitly permits;
T14 made no artificial code change. Test fixture/audit-script corrections and two
final test-first edge fixes are recorded above. Global `.codex` skills were not
read due to policy; no escalation, agents, network, downloads, background service,
real capture/input, runtime-data or credential-store access. No commit or feature
acceptance. Open questions: none; Claude's diff review remains the next step.

Cleanup target resolved to the workspace `.pt-tmp` and was verified not to be a
reparse point. Executed the user-supplied command without escalation:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
Test-Path -LiteralPath .pt-tmp
```

Result: exit 0; `False`. No generated scratch remains. T01-T16 are implemented
and verified for Claude's review; this does not accept or commit the feature.

## Lead review fixes

Lead review of `bff1dd5`: approved with three fixes. Applied test-first in the
approved server/test files; updated behavior text in `docs/agentic-mcp.md`.
No unrelated scope, services, hardware, network, credential reads or agents.

1. Text identity now uses `encode('utf-8', 'surrogatepass')`. A synthetic lone
   surrogate proposal returns the original `approval_required` response and exact
   proposed text; no input is sent and the HMAC remains private.
2. `_capture` appends its immutable `_LoopFrame` to the private `_marked` entry.
   `_act` reuses that cached before-frame after exact source-byte/geometry
   revalidation, removing the perceptual computation before dispatch. Automatic
   post-action capture still computes its frame and can supply the next action's
   cached before-frame. Private cache entries are now `(shot, perception,
   captured_at, risks, options, fingerprint)`; the private `_capture` return is
   unchanged. This supersedes the initial T16 five-field cache inventory above.
3. The two feature-added capture-error handlers reset detector state under
   `_marks_lock` via `_reset_loop_tracking`, instead of calling `_invalidate`.
   Inspection of `bff1dd5^` confirmed neither handler previously invalidated.
   Original control, grounding/status invalidation, cancellation latching,
   dispatch and error responses are preserved. Parameterized tests cover all
   three codes on observe and pre-send recapture, including `stale_observation`
   on observe and `stale_control` before dispatch.

Exact RED/GREEN commands and real output footers:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_text_hmac' --tb=short
```

RED exit 1: `1 failed, 1 passed, 215 deselected in 0.62s`. The surrogate proposal
had no structured approval response because UTF-8 encoding rejected it.
GREEN exit 0: `2 passed, 215 deselected in 0.62s`.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_cached_before_frame or test_loop_late_completion_discarded or test_loop_failed_post_capture' --tb=short
```

RED exit 1: `4 failed, 17 passed, 197 deselected in 2.28s`. Tests exposed the extra
pre-dispatch fingerprint call and replacement of unavailable approved-frame evidence.
GREEN exit 0: `21 passed, 197 deselected in 1.98s`. Updated existing timing/race
fixtures to block pre-send capture instead of the removed pre-send decoder, and
inject before-frame decode failure during the observation that owns that frame.
The event sequence proves only observation/after-frame hashes, with unchanged
capture/input counts, including acting directly on the prior post-action observation.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'test_loop_capture_error_resets_detector_only' --tb=short
```

RED exit 1: `6 failed, 218 deselected in 1.30s`, each from the extra generation
increment caused by full invalidation. GREEN exit 0:
`6 passed, 218 deselected in 0.91s`. Tests also assert original error payloads,
approval consumption, mark-cache behavior, cancellation latch, and no dispatch/retry.

Final requested regression and lint commands:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_mcp_v2.py tests/test_action_observe.py -q -p no:cacheprovider --basetemp=.pt-tmp
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/agentic_server.py tests/test_agentic_server.py
git diff --check
```

All exited 0. Actual footers: `289 passed in 8.45s`; `All checks passed!`;
no whitespace errors (Git emitted only LF-to-CRLF notices).
Reviewed the diff: production edits are confined to `_semantic_action_key`,
`_capture` and `_act`; after-frame hashing, dispatch branches, confirmation
predicate and existing full-invalidation sites are unchanged. No deviation from
the three review requests. No open questions or commit.

Cleanup: resolved workspace `.pt-tmp`, checked it was not a reparse point, then ran:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
Test-Path -LiteralPath .pt-tmp
```

Exit 0; `False`. All three lead review fixes are implemented and verified; ready
for the lead's diff review. No generated scratch remains.
