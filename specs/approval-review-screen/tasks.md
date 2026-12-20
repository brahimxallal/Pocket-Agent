# Approval review screen: tasks

The [review test suite](../../tests/test_approval_review.py) supplies repeatable evidence for the rendering and integrity checks. The unchecked acceptance items below retain their original status. Startup policy for the current reviewed path is in the [MCP guide](../../docs/agentic-mcp.md).

Date: 2026-11-08. Status: T01-T17 execution complete; integration diff awaits lead review.
Inputs: [spec.md](spec.md), [plan.md](plan.md), constitution v1.0.0.

The storage-phase authorization and evidence below are historical. The current
lead assignment authorizes T02 and T07-T17, following approved T06 review.
The separate authoring baseline is not feature acceptance. Implementation is
limited to the seven plan files, the three explicitly authorized renderer copies,
and this task record (11 files total).
Do not start another agent, app, server, background service, real browser, model,
screen capture or HID transport; do not use the network or read credentials/runtime
data. Use generated images, fake OCR/clients/clocks/openers and temporary local DBs.

For each RED/GREEN pair, first add and run the named behavioral tests and record a
failure due to the missing behavior. Missing dependencies and bad fixtures are
blockers, not RED evidence. Only then implement that slice, run its tests again and
record the actual GREEN result. Keep tests independent of helper implementation.
Use the specified existing agentic Python; no downloads or environment changes.

## Phase 1: Setup and lead review

- [x] [T01] Record the lead's review of `specs/approval-review-screen/spec.md` and `specs/approval-review-screen/plan.md` here. Resolve early removal of the new preview bundle at approve versus consume, the storage/view bounds, foreground/idle/crash cleanup limits, and generic renderer revision/attribution or local-renderer fallback. Confirm loop detection then secret placeholders precede this feature's `_prepare`/`_act` edit. No implementation or runtime operation is authorized by this task. Depends: none.

  Lead review (2026-11-08): **approved as written**. Delete the image and preview
  geometry immediately when pending becomes approved, rejected or expired; keep
  canonical action geometry until consumption under the existing policy. Approved
  caps: 24 MiB/image, 64 KiB metadata, 128 MiB retained images; foreground viewing
  defaults to 60 seconds, at most 120, polling every 0.25 seconds. Idle databases,
  forced termination and browser copies cannot have guaranteed timed erasure.
  The lead will supply a reviewed public MIT renderer in a later phase, or a local
  fallback will be used. Loop detection then secret placeholders must merge before
  T02/T07/T08 reconciliation and server edits. The explicit phase assignment
  authorizes T03-T06 before deferred T02; `agentic_server.py` stays untouched.
- [x] [T02] Reconcile the final tracked `agent_kit/agentic_server.py` and `agent_kit/action_safety.py` with the plan's inventory after predecessor merges. Inspect only relevant test seams and run the offline baseline in `tests/test_action_safety.py` and `tests/test_agentic_server.py` using the command below; preserve prior guard/resolver ordering. Record the real result here. If the expected seams or file scope differ materially, return the plan to the lead instead of silently expanding it. Depends: T01.

## Phase 2: Foundational immutable bundle and storage

- [x] [T03] RED: extend `tests/test_action_safety.py` and create `tests/test_approval_review.py` with generated PNG/JPEG images, fake clocks and network/browser/capture fail-on-use guards. Add `test_review_schema_migration`, `test_review_bundle_bounds`, `test_review_aggregate_capacity_is_transactional`, `test_review_tampering_refused` and `test_review_validation`. Cover twice-run/concurrent old-schema migration; legacy caller compatibility and missing-bundle refusal; exact source bytes/hash; canonical action/frame/target/reason/expiry links; caller mutation after insertion; unsupported/corrupt/mismatched images; finite geometry; per-field/row/aggregate exact-limit and limit+1 boundaries; atomic no-partial-row failures. Exercise large limits through injected smaller caps or pure validation boundaries, not giant screenshots. Record the meaningful failures. Covers AC-01, AC-04, AC-05, AC-07. Depends: T02.
- [x] [T04] GREEN: in `agent_kit/action_safety.py`, update `ApprovalStore.__init__`, `_record`, `request`, `inspect` and add `_migrate_review_schema`, `review`, `review_status`; add `ReviewError`, `build_review_bundle`, `validate_review_bundle`, `_validate_review_image` and `_validate_overlay` in new `agent_kit/approval_review.py`. Implement the two nullable bounded fields, explicit INSERT columns, metadata-only ordinary reads, immutable validated bundle and transactional aggregate capacity. Keep optional no-image legacy callers text-reviewable. Do not add renderer, browser or decision behavior yet. Rerun T03 tests in `tests/test_action_safety.py` and `tests/test_approval_review.py`, plus existing `tests/test_agentic_server.py`; record results. Depends: T03.
- [x] [T05] RED: extend `tests/test_action_safety.py` with `test_review_lifecycle_scrubs`, `test_expired_operation_commits_scrub` and `test_show_omits_review_bytes`. Parameterize pending/approved/consumed/rejected/expired records, expiry boundaries, failed expired approve/consume, digest mismatch, two-store consumption and opportunistic request cleanup. Assert the lead-reviewed approved-state policy, image/review metadata NULL after required transitions, unchanged action/reason lifecycle and preserved ID/digest/status/expiry. Verify normal inspection/show excludes BLOB/base64/HTML, closes connections, and expired failures do not roll back required scrubbing. Covers AC-06, AC-13, AC-14. Depends: T04.
- [x] [T06] GREEN: implement `_scrub_expired` and required lifecycle changes in `ApprovalStore.request`, `inspect`, `review`, `review_status`, `approve`, `reject` and `consume` in `agent_kit/action_safety.py`. Commit expiry cleanup before reporting errors and scrub new fields in the same successful decision transactions. Preserve digest checking, pending-only approval, single-use consumption and current row aging; keep status polls image-free. Rerun `tests/test_action_safety.py`, `tests/test_approval_review.py` and `tests/test_agentic_server.py`; record results. Depends: T05.

## Phase 3: P1 exact observation and target handoff

- [x] [T07] RED: extend `tests/test_agentic_server.py` using `FakeClient`, `setup` and `configure_grounding`, adding `test_proposal_retains_exact_review_source`, `test_review_targets_are_digest_bound`, `test_review_frame_is_digest_bound`, `test_review_bundle_failure_has_no_input` and `test_review_request_interruption_scrubs`. Cover original PNG/JPEG versus annotated output, OCR-only/visual-only/mixed and both-kind drags, all existing pointer action kinds, empty-overlay key/type/untargeted scroll, exact cropped image geometry and immutable query/provenance. Assert first proposal has zero additional capture/inference/input; every bound target/frame mutation changes/rejects digest; invalid/oversized bundles create no approval; pause/expiry during request rejects and scrubs a newly inserted bundle. Reconcile placeholder/loop regressions from predecessor features without reading a real secret or adding a resolver. Covers AC-01, AC-02, AC-13, AC-14. Depends: T06 and predecessor feature merges.
- [x] [T08] GREEN: change only `AgenticMcpServer._prepare` and the first-proposal branch of `_act` in `agent_kit/agentic_server.py`. Emit complete selected mark metadata for OCR as well as visual targets and the bounded `review_frame`; pass original `shot.data` to `ApprovalStore.request`. Preserve `(command, points)`, normalized coordinates, existing locks/guard order, capture cache shape, public action schema, lifetime/stop checks, consumption, recapture, dispatch and no-replay behavior. Do not resolve placeholders for review. Rerun T07 tests in `tests/test_agentic_server.py` plus `tests/test_action_safety.py` and `tests/test_approval_review.py`; record results. Depends: T07.

## Phase 4: P1 pure inert HTML renderer

- [x] [T09] RED: add `test_renderer_contract`, `test_renderer_geometry`, `test_renderer_text_and_csp` and `test_renderer_is_pure` in `tests/test_approval_review.py`. Assert the exact `(image_bytes, overlay_geometry, texts) -> str` contract against the chosen renderer; parse HTML/SVG rather than snapshot entire markup. Check exact-byte embedded PNG/JPEG, image/overlay aspect ratio/viewBox, FR-02 and AC-03 numeric box/point/drag examples, one-pixel/edge/coincident targets, empty-overlay label, both distinct digests, expiry/action/reasons and prominent fixed trust/model-guess labels. Inject quotes, tags, closing-SVG/script strings, fake URLs, control/bidi characters and query/OCR text. Verify strict early CSP, no executable/remote-resource/form/refresh/decision elements, no raw label attributes and zero filesystem/network/clock/browser/secret calls. Covers AC-03, AC-08, AC-09, AC-13. Depends: T08.
- [x] [T10] GREEN: implement `render_review_html`, `_overlay_svg` and `_escape_text` in `agent_kit/approval_review.py`, or adapt the lead-reviewed generic renderer to that exact pure boundary without adding dependencies or dynamic loading. Use validated numeric geometry, original bytes, static CSS/SVG and escaped text; preserve source coordinates and trust warnings. Never import LocalKVM/secret clients or mix rendering with file lifecycle. If port attribution adds a file, obtain lead scope revision first. Rerun `tests/test_approval_review.py`, `tests/test_action_safety.py` and `tests/test_agentic_server.py`; record results and chosen renderer revision/local implementation. Depends: T09.

## Phase 5: P1 local review command and bounded file lifecycle

- [x] [T11] RED: add `test_review_cli_routing` in `tests/test_action_safety.py`; add `test_review_permissions_before_write`, `test_review_opener_and_no_open`, `test_review_deadlines_and_states`, `test_review_cleanup_failures` and `test_review_stale_cleanup` in `tests/test_approval_review.py`. Use fake opener/clock/sleep/status and local temporary directories only. Test defaults/invalid timeout and command flags, old CLI compatibility, printed/flushed path, file-only opener, zero opener calls for no-open, privacy-before-write ordering and Windows/POSIX permission failure contracts. Cover symlink/junction/path escape refusal, pending-to-approved/rejected/consumed/expired/missing states, publication races, DB errors, timeout boundary and wall rollback, Ctrl+C, render/open failure, deletion failure reporting and narrowly scoped stale recovery. Assert removal by the next simulated 0.25-second poll, no approval-state change on view timeout, no unrelated/live/link-target removal, no unexpected payload files and no image data in messages. Covers AC-04, AC-07, AC-10, AC-11, AC-12, AC-13. Depends: T10.
- [x] [T12] GREEN: add review routing/flags in `agent_kit/action_safety.py:main`; implement `review_approval`, `_private_review_directory`, `_restrict_review_permissions`, `_cleanup_review_directory` and `_prune_stale_reviews` in `agent_kit/approval_review.py`. Keep the renderer pure and driver foreground-only, with injected collaborators and a fixed monotonic deadline capped by expiry. Apply/verify private permissions before exclusive file creation, recheck status before publication, open only the generated file URI or use no-open, release DB connections between polls, and clean up in `finally`. No listener, script fetching, background thread/service or browser decision endpoint. Preserve static sanitized errors; report cleanup failure truthfully. Rerun `tests/test_approval_review.py`, `tests/test_action_safety.py` and `tests/test_agentic_server.py`; record results. Depends: T11.

## Phase 6: P1 integrated privacy and control regression

- [x] [T13] RED: extend the existing behavioral groups in `tests/test_agentic_server.py`, `tests/test_action_safety.py` and `tests/test_approval_review.py` for an entire fake proposal -> local review -> separate approve -> exact-byte recapture -> one acknowledged input lifecycle, plus reject/changed-frame/expired/uncertain outcomes. Add review-concurrent-stop and approve-between-render-and-open cases using bounded event-controlled test threads, never services. Assert image/HTML sentinels do not reach generic show/MCP/errors/logs, synthetic placeholder values are never resolved, no extra capture/grounding occurs, observation expiry remains at 30 seconds, changed frame consumes without input, uncertain outcomes never replay and application success remains unverified. Record meaningful failures for newly required behavior; pre-existing regression passes remain regression evidence, not RED claims. Covers AC-01, AC-06, AC-07, AC-11, AC-13, AC-14. Depends: T12.
- [x] [T14] GREEN: address only demonstrated T13 gaps in the already enumerated functions of `agent_kit/action_safety.py`, `agent_kit/approval_review.py` and, only if the handoff needs correction, `_prepare`/`_act` in `agent_kit/agentic_server.py`. Preserve predecessor loop/secret behavior, avoid new dispatch branches and keep the inventory fixed. If T13 reveals no new gap, record that no production edit was needed. Run all three relevant test files and record results. Depends: T13.

## Phase 7: Documentation, final verification and review

- [x] [T15] Update only the approval/review/retention sections of `docs/agentic-mcp.md` after behavior passes. Replace the obsolete no-images-in-approval-records statement. Document `review`, no-open/timeout flags, private DB and screenshot-bearing HTML, exact-image/model-guess warnings, separate decision terminal, legacy-row failure, original observation lifetime, early image scrubbing policy, activity-driven idle expiry, crash/manual cleanup, browser-copy limits and no network/web approval. Check each statement against `tests/test_action_safety.py`, `tests/test_approval_review.py` and `tests/test_agentic_server.py` evidence; do not claim real-browser/hardware verification or zero retention. Covers AC-15. Depends: T14.
- [x] [T16] Run the complete relevant synthetic suite in `tests/test_action_safety.py`, `tests/test_agentic_server.py` and `tests/test_approval_review.py` with the existing interpreter, no pytest cache and `.pt-tmp` as below. Record exact pass/fail/skip counts, exit code and limits here; do not broaden to tests that use real servers/models. Review all seven changed files against FR-01 through FR-08, verify no unrelated edits/credentials/artifacts, then remove only the checked `.pt-tmp` using the sandbox cleanup command below. Report anything left, without escalation. Depends: T15.
- [x] [T17] Provide the lead the implementation diff, shared-function inventory, AC-01 through AC-15 evidence and resolved/open decisions in `specs/approval-review-screen/tasks.md`; stop at lead review. Keep incomplete acceptance items unchecked and distinguish tested synthetic behavior from unverified browser/OS/hardware operation. Do not start or deploy anything as a smoke test. Depends: T16.

## Acceptance-to-task trace

| Acceptance | Primary tests/tasks |
| --- | --- |
| AC-01, AC-02 | T03/T04 storage; T07/T08 proposal binding; T13/T14 integrated lifecycle |
| AC-03 | T09/T10 pure overlay geometry |
| AC-04, AC-05 | T03/T04 migration/bounds; T11/T12 CLI compatibility |
| AC-06 | T05/T06 scrubbing; T13/T14 integrated lifecycle |
| AC-07 | T03/T04 tamper validation; T11/T12 publication/errors; T13/T14 races |
| AC-08, AC-09 | T09/T10 HTML, trust labels, escaping, CSP and purity |
| AC-10, AC-11, AC-12 | T11/T12 private file lifecycle; T13/T14 concurrent review checks |
| AC-13, AC-14 | T05 through T14 privacy/legacy/control regressions |
| AC-15 | T15 operator documentation; T16/T17 verification and lead review |

## Offline commands and authoring evidence

Before implementation, review selected tests for side effects. Baseline inspected
here: `tests/test_action_safety.py` uses synthetic temporary SQLite stores;
`tests/test_agentic_server.py` uses synthetic Pillow images, fake clients/grounding,
an autouse socket/DNS guard and in-memory stdio fixtures. Test-scoped bounded
threads exercise interruptions; they are not services or network listeners.

Baseline command executed during authoring on 2026-11-08:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp
```

Real result: **140 passed in 3.29s**, **exit code 0**, no failures/skips reported.
This verifies the existing baseline only. No feature test or implementation code
was written or run during authoring; all implementation tasks remain unchecked.

Future complete relevant command, after the new test file exists:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_agentic_server.py tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp
```

Cleanup: `.pt-tmp` did not exist before the authoring baseline; its resolved path
was checked to be inside this checkout and not a reparse point. The PowerShell
removal attempt was declined by the lead. The lead then explicitly supplied this
sandbox-only command, which was executed successfully with exit code 0:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
```

Subsequent `Test-Path -LiteralPath '.pt-tmp'` returned **False**. No temporary test
directory remains. If future cleanup cannot remove it within the sandbox, leave
it and report that fact; do not request escalation.

Authoring delivery is exactly `spec.md`, `plan.md`, `tasks.md` under this feature
directory plus `.specify/feature.json` pointing here. The lead's remaining questions
are in the spec's final section. No disagreement with the six fixed decisions;
the approved-state retention interpretation and cleanup limitations are explicit
review items rather than silently changed requirements.

Final authoring checks passed (exit code 0): exactly three feature artifacts,
correct feature pointer, 17 ordered unique unchecked tasks, all 15 acceptance IDs
mapped, valid local Markdown links, and absent `.pt-tmp`. `git diff --check` passed
and tracked-file diff was empty. Git reports only the new feature directory;
`.specify/feature.json` exists with the correct content and is ignored by the
repository's existing rules. No implementation or unrelated tracked file changed.


## Storage phase execution evidence (2026-11-08)

T01 decisions above are the lead's explicit review. Only T01/T03-T06 are assigned.
Commands below run with `PYTHONDONTWRITEBYTECODE=1` and
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`; all data is synthetic and all DBs are temporary.

T03 RED (before production edits):

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Footer: `58 failed, 29 passed, 4 errors in 1.94s`; exit 1. The four errors
were assertions in a fixture detecting the absent new validation module; moved
those assertions into test bodies, without changing production code, then ran:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=no
```

Footer: `62 failed, 29 passed in 1.67s`; exit 1. Missing behavior: old schema
has no `review_image`; `request` rejects the new `review_image` keyword; review
validation/API and capacity constants do not exist. No missing tool or third-party
dependency: pytest/Pillow ran, including generated images and all old store tests.


T04 GREEN:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_approval_review.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Footer: `202 passed in 4.54s`; exit 0; no failures/skips. Includes concurrent
old-schema migration and aggregate-capacity races, exact-byte PNG/JPEG snapshots,
small injected cap boundaries, independent tampering and legacy-server regressions.
The validation module mirrors the existing perception image limits without
importing its capture/client dependencies; Pillow is imported only for image checks.
No renderer, CLI review command, server integration or decision changes in T04.


T05 RED (after T04 GREEN, before lifecycle edits):

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'review_lifecycle_scrubs or expired_operation_commits_scrub or show_omits_review_bytes' --tb=short
```

Footer: `24 failed, 4 passed, 52 deselected in 1.88s`; exit 1. Required
transitions retain image/metadata; failed expired operations leave payloads;
opportunistic request cannot reclaim the expired image budget. The four passes
are pending-state/privacy regression evidence, not new RED behavior. No tool,
fixture or dependency failure occurred. Raw SQL assertions precede follow-up
store calls so a later inspect cannot hide rollback of required scrubbing.


T06 GREEN, first lifecycle run:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_approval_review.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Footer: `230 passed in 5.27s`; exit 0; no failures/skips. Required cleanup is
committed on failed decisions, invalid/missing IDs, invalid actions and full-store
requests. Successful approve/reject/consume scrub their required fields atomically.
Ordinary SELECTs exclude image/metadata, polls also exclude action/reasons, and
connections close after successful and rejected lookups. Concurrent consumption
remains single-use; pending-only approval, digest matching and row aging remain.

Final T06 review identified corrupt SQLite expiry/status types needing sanitized
refusal. Added six corrupt-record cases before the fix; also made the image cap
boundary test update the source hash (so hash mismatch cannot mask the cap) and
made the CLI-show test use a fake clock. Targeted RED:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'review_tampering_refused or review_bundle_bounds_exact_limit_and_over or show_omits_review_bytes' --tb=short
```

Footer: `3 failed, 21 passed, 62 deselected in 0.89s`; exit 1. Text expiry caused
TypeError; status polling accepted infinite expiry and unknown status. Malformed
JSON was already refused. Added bounded type/state checks to review/status only.

Final T06 GREEN (same complete relevant command):

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_approval_review.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/action_safety.py agent_kit/approval_review.py tests/test_action_safety.py tests/test_approval_review.py
```

Footers: `236 passed in 5.25s` (pytest exit 0, no failures/skips), and
`All checks passed!` (Ruff exit 0). Ruff also passed before the final corrupt-record
extension. No environment changes/downloads or live operations were required.

### Storage-phase handoff

Changed files are exactly `agent_kit/action_safety.py`, new
`agent_kit/approval_review.py`, `tests/test_action_safety.py`, new
`tests/test_approval_review.py`, and this task record. Shared-function inventory:
`ApprovalStore.__init__`, `_record`, `request`, `inspect`, `approve`, `reject`,
`consume`; new `_migrate_review_schema`, `_scrub_expired`, `review`, `review_status`.
New validation module contains only `ReviewError`, `build_review_bundle`,
`validate_review_bundle`, `_validate_review_image`, `_validate_overlay` and caps.
`main`, `_encode_action`, `_connect`, `_now`, `_id`, `screen_risk_flags` are unchanged.
No renderer, browser/file-lifecycle driver or server handoff is implemented here.

Storage evidence covers the assigned portions of AC-01/04/05/06/07/13/14; this is
not completion of the integrated feature or of its remaining acceptance criteria.
All tests use synthetic evidence, temporary DBs and fake clients/guards. No real
browser, Windows credential store, capture, HID or network was used. No new
provider/data route, agent, service, dependency or global configuration was added.

Scope/sequencing deviation: only the lead-directed T02 deferral; T03's original
T02 dependency was explicitly waived for isolated storage work. Extra corrupt-row
RED/GREEN checks remain within T03/T06's existing tamper/status scope. No open
storage questions. Renderer supply, server reconciliation and later tasks remain
for the lead's subsequent phases; T02 and T07 onward are unchecked.

Retention limits: expired payloads are scrubbed only on store activity; no idle
DB timed-erasure guarantee. Logical SQLite scrubbing does not guarantee erasure
from journals/backups. Later HTML cleanup cannot guarantee erasure after forced
termination or from browser copies. No such behavior was implemented or claimed.


Cleanup verified the absolute `.pt-tmp` target inside this checkout was a normal
directory, not a reparse point. Executed the lead-supplied command:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
Test-Path -LiteralPath '.pt-tmp'
```

Exit 0; `Test-Path` returned `False`. No scratch artifacts remain. Final scope
and whitespace checks use `git diff --check`, `git diff --stat`, `git status
--short` and an exact checked-task assertion; the two new Python files remain
untracked for lead review (no staging or commit performed).

Final check results: `git diff --check` exit 0 with no output; ordinary
`git status --short` exit 0 lists only the five assigned files; the server,
server tests, spec and plan have no diff (`git diff --exit-code --
agent_kit/agentic_server.py tests/test_agentic_server.py
specs/approval-review-screen/spec.md specs/approval-review-screen/plan.md`, exit 0).
The checked-task assertion passed for exactly T01/T03/T04/T05/T06. An optional
`git -c core.excludesFile=NUL status --short` attempt failed because this Git
rejects NUL as an excludes file; ordinary status succeeded, with only its existing
global-ignore permission warning. No configuration or permissions were changed.


## Assigned integration phase (2026-11-08)

Lead review under T06: **approved**. Current assignment is T02 and T07-T17.
The lead expands the file inventory by `agent_kit/overlay_review.py`,
`agent_kit/overlay-review-NOTICE.md`, and `tests/test_overlay_review.py`.
Public renderer SHA-256 verified before copying:
`a08acff0203850509acfad35a4a0e62e734df00ab6dd7606fc0bd156ff68088a`.
No other scope expansion. T15 includes restart of running MCP servers after
upgrade and refusal to run an older checkout against a migrated database.

T02 reconciliation: loop detection and secret typing are merged. The predecessor
moved the proposal branch from `_act` to `_act_checked`, keeping `_act` as a
secret-safe error wrapper. The handoff edit follows that same first-proposal
branch; it does not change the wrapper, typing resolver or dispatch. `_prepare`
still returns `(command, points)` and the cache retains its six-field shape.
This naming adjustment is the only seam deviation; no merge markers found.

All integration commands use `PYTHONDONTWRITEBYTECODE=1` and
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, the assigned interpreter, `-B`,
`-p no:cacheprovider --basetemp=.pt-tmp`, and synthetic fixtures only.

T02 baseline command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```
Footer: `432 passed in 12.64s`; exit 0; no skips/failures.

T07 RED command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'proposal_retains_exact_review_source or review_targets_are_digest_bound or review_frame_is_digest_bound or review_bundle_failure_has_no_input or review_request_interruption_scrubs' --tb=no
```
Footer: `32 failed, 5 passed, 334 deselected in 1.46s`; exit 1.
Absent review evidence/frame binding and invalid-bundle rejection caused failures.
Five mutation checks already passed; they are regression evidence. The first run
(`--tb=short`, same selection) was `32 failed, 5 passed, 334 deselected in 4.06s`;
its proposal assertion mistakenly treated normal approval-required as success.
Corrected before the RED rerun. Subsequent GREEN runs corrected key's fixture
(string keys) and absent structuredContent handling, and reconciled the obsolete
predecessor assertion that no raw bytes enter SQLite. No dependency/tool issue.

T08 GREEN command (also used for later complete relevant runs):
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```
Footer: `508 passed in 15.19s`; exit 0; no skips. Earlier reconciliation runs:
`11 failed, 497 passed in 15.10s`, then `5 failed, 503 passed in 15.04s` (exit 1;
the latter was only a test-variable typo, fixed). Production changes are complete
selected mark metadata, digest-bound frame and exact `shot.data` request handoff.
No additional capture/grounding, resolver or dispatch changes.

T09 RED command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp -k renderer --tb=no
```
Footer: `10 failed, 39 deselected in 0.40s`; exit 1. All failures explicitly
assert the missing pure renderer; valid image/store fixtures and dependencies ran.
T10 in progress: copy supplied renderer byte-for-byte and tests with import only;
license text copied to the explicitly authorized notice file. Adapter maps only
validated bundle fields; generic module remains unchanged.

T10 GREEN command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_approval_review.py tests/test_action_safety.py tests/test_agentic_server.py tests/test_overlay_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```
Footer: `539 passed in 15.25s`; exit 0; no skips. First run was
`3 failed, 536 passed in 15.65s` (exit 1): warning capitalization and a test
expecting a control tag rather than the already-visible JSON control escape.
Adjusted warning and accepted visible JSON control escaping. Renderer 0.1.0 is
unchanged at the approved hash; upstream tests differ only in the import.
Adapter splits complete long text into bounded note entries without truncation;
coincident drag endpoints remain visible with an explicit no-direction note.
The renderer's default-src none denies scripts/connect/object by inheritance.
No HTML surgery, dynamic imports, extra dependencies or secret resolution.

T11 RED command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'review_cli_routing or review_permissions or review_opener or review_deadlines or review_cleanup or review_stale' --tb=no
```
Footer: `33 failed, 7 passed, 147 deselected in 1.07s`; exit 1.
Missing foreground driver, permissions/cleanup functions and CLI review routing;
seven invalid-argument rejections already passed under the old parser. No missing
third-party dependency or runtime service. T12 in progress.

T12 GREEN commands:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'review_cli_routing or review_permissions or review_opener or review_deadlines or review_cleanup or review_stale' --tb=short
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_approval_review.py tests/test_action_safety.py tests/test_agentic_server.py tests/test_overlay_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/action_safety.py agent_kit/approval_review.py agent_kit/agentic_server.py agent_kit/overlay_review.py tests/test_action_safety.py tests/test_approval_review.py tests/test_agentic_server.py tests/test_overlay_review.py
```
Footers: `40 passed, 147 deselected in 0.97s`; `579 passed in 15.88s`;
`All checks passed!`; all exit 0, no skips. Routing tests now create a temporary
existing database, matching the required missing-store refusal; permission fixture
allows inspection of existing stale directories. No production workaround for fixtures.
Windows implementation uses process identity/owner SID and protected verified
current-user/SYSTEM DACLs only, never the credential store. Tests replace those
APIs. Foreground views lock their HTML beyond EOF on Windows (advisory flock on
POSIX) so recovery skips live views without blocking browser reads. No background
worker, external listener, process launch, real browser or OS ACL validation run.
T13 integrated/race tests next; native OS/browser enforcement remains unverified.

T13 RED commands:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_approval_review.py tests/test_agentic_server.py tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'review_approve_between or review_expiry_poll or review_stale_cleanup_preserves or review_invalid_bundle or review_cleanup_failures_before or review_integrated or review_concurrent or review_secret_template or review_permissions_windows_fake or review_permissions_posix_verified or review_cli_routing_legacy' --tb=short
```
Footer: `3 failed, 20 passed, 558 deselected in 1.82s`; exit 1.
Meaningful gaps: approval after printed publication still opens browser; expiry
exit misses its final scrub poll; stale recovery changes permissions on unexpected
or empty directories. Integrated acknowledged/reject/changed/expired/uncertain,
stop responsiveness, template-only review and fake DACL checks already pass.
The first smaller selection was `3 failed, 13 passed, 451 deselected in 1.66s`;
one failure was a resolver fixture attribute typo (`events` -> `calls`). After
correction and making callback assertions fail outside production's sanitized
Exception boundary, the same smaller selection was `3 failed, 13 passed, 451
deselected in 1.39s` with all three real gaps exposed. No real credential API,
browser, capture, service or network was used. Additional generic-reparse RED
recorded below. T14 fixes stay in the named review-driver helpers.

Additional T13/T14 RED commands:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'review_permissions_before_write and reparse' --tb=short
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'review_stale_cleanup_failure_is_reported or review_stale_cleanup_refuses_hardlinks' --tb=short
```
Footers: `1 failed, 95 deselected in 0.33s`; `2 failed, 97 deselected in 0.64s`;
both exit 1. Generic reparse points were not refused; stale deletion failure was
silently skipped; hard-linked artifacts were eligible for removal. These are
behavioral failures, not missing tools/dependencies.

T14 GREEN commands:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_agentic_server.py tests/test_approval_review.py tests/test_overlay_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/action_safety.py agent_kit/approval_review.py agent_kit/agentic_server.py agent_kit/overlay_review.py tests/test_action_safety.py tests/test_approval_review.py tests/test_agentic_server.py tests/test_overlay_review.py
```
Footers: `606 passed in 16.91s`; `All checks passed!`; both exit 0, no skips.
Earlier T14 run before the two final recovery tests: `604 passed in 16.14s`,
Ruff `All checks passed!`, exit 0. Fixes confined to `review_approval`,
`_private_review_directory`, `_cleanup_review_directory`, `_prune_stale_reviews`:
recheck after printing, final expiry status poll, recognize layouts before touching
permissions, skip live locks/empty/unrecognized/link artifacts, refuse reparse and
hard links, propagate recognized stale deletion failures with their local path.
No additional production server, storage, resolver, loop or dispatch changes.
Callbacks now rethrow assertions as pytest failures so sanitized production
exceptions cannot mask failed checks. Native DACL success/owner/mismatch/failure
and POSIX mode verification use fakes; the filesystem lock/hardlink tests use only
temporary synthetic files. Native permission enforcement is not claimed.

T15 documentation complete in approval/review/retention sections only. Statements
checked against the suite: exact source and immutable targets, separate decisions,
legacy refusal, original observation expiry, pending-only evidence, static renderer,
privacy before write, capped foreground polling, narrow recovery and cleanup errors.
The lead's T06 low finding is applied: restart any running MCP server after upgrade
and never run an older checkout against the migrated approval database. Explicitly
documents idle/crash/browser-copy limits and unverified native ACL/browser/hardware.
An optional read of root `pyproject.toml` found no such file (exit 1); configured
Ruff execution above succeeded, no tool/environment change was made.


## Final T16 verification and T17 lead handoff

Final assigned-suite commands (same environment flags described above):
```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_agentic_server.py tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_overlay_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/action_safety.py agent_kit/approval_review.py agent_kit/agentic_server.py agent_kit/overlay_review.py tests/test_action_safety.py tests/test_approval_review.py tests/test_agentic_server.py tests/test_overlay_review.py
```
Real footers: `585 passed in 16.93s`; `21 passed in 0.17s`;
`All checks passed!`. All exit 0; **606 total passed, 0 failed, 0 skipped**.
The copied upstream suite ran separately against the same assigned interpreter;
no tests that start real servers/models were added to the run.

Review against FR-01 through FR-08: exact cached bytes handed off once outside
marks locks; complete target/frame metadata digest-bound; existing transactional
storage/migration/caps preserved; pending-only payload cleanup preserved; review
routing and refusal/decision separation tested; unchanged pure MIT renderer via
thin adapter; private foreground artifact and recovery lifecycle tested; original
30-second observation, loop guard, secret-resolution ordering and no-replay tests
all remain green. No unrelated production function was edited.

An exact scope assertion verified the 11 authorized files below, unchanged source
renderer hash, byte-identical license and test copy with only the import changed.
Its footer was `Scope verified: exactly 11 authorized files; renderer/license/test
copy verified; cleanup target is inside checkout and is not a link.`; exit 0.
`git diff --check` produced no output. The public renderer hash remains
`a08acff0203850509acfad35a4a0e62e734df00ab6dd7606fc0bd156ff68088a`.
No credential/runtime files were read. No network, capture, remote input, browser,
app/service, dependency installation, external provider, agent dispatch, staging
or commit was used.

### Implementation/shared-function inventory

- `agent_kit/agentic_server.py`: `_prepare` now includes all selected mark metadata
  and `review_frame`; the first-proposal branch of `_act_checked` passes `shot.data`.
  `_act` remains the predecessor's unchanged secret-safe wrapper. Capture cache,
  guard ordering, normalized points, recapture, dispatch and no-replay are unchanged.
- `agent_kit/action_safety.py`: `main` adds review routing/options and refuses
  missing database paths. Storage-phase store methods are unchanged in this phase.
- `agent_kit/approval_review.py`: new pure `render_review_html` adapter and foreground
  `review_approval`, `_private_review_directory`, `_restrict_review_permissions`,
  `_cleanup_review_directory`, `_prune_stale_reviews`. No new renderer-specific
  `_overlay_svg`/`_escape_text` helpers: the reviewed renderer supplies geometry and
  escaping. No capture/client/secret-resolver imports were added.
- `agent_kit/overlay_review.py`, `agent_kit/overlay-review-NOTICE.md`,
  `tests/test_overlay_review.py`: explicit lead scope expansion; unmodified MIT
  module, exact MIT license and upstream tests adjusted only at the import.
- `tests/test_action_safety.py`, `tests/test_agentic_server.py`,
  `tests/test_approval_review.py`: synthetic contracts described above. One obsolete
  predecessor DB-image assertion is reconciled; its ordinary-output privacy checks
  remain intact. No real-secret or real-device fixture was introduced.
- `docs/agentic-mcp.md`: approval/review/retention sections only.
- This `tasks.md`: progress, RED/GREEN commands, actual outcomes and handoff.

### Acceptance evidence

| Acceptance | Verified synthetic evidence |
| --- | --- |
| AC-01 | `test_proposal_retains_exact_review_source` PNG/JPEG; original bytes differ from annotated response; one capture/grounding only; integrated lifecycle |
| AC-02 | Same group covers OCR/visual/mixed/both-kind drags and every pointer action; empty key/type/scroll; target/frame digest mutations |
| AC-03 | `test_renderer_geometry` exact 100x50 crop example; point/box/drag centres, 1x1/edges/coincident/empty overlays |
| AC-04 | Existing migration/legacy tests plus `test_review_cli_routing_legacy_and_missing_are_sanitized`; no fabricated image |
| AC-05 | Existing exact/over-limit, row/aggregate transactional/racing store tests; new compact bundle refusal with no insertion/input |
| AC-06 | Existing lifecycle and failed-expiry scrub tests; integrated separate approve/reject; raw-SQL final-expiry-poll assertion |
| AC-07 | Existing independent tamper/link checks; invalid bundle no artifacts; approval publication rechecks and integrated changed frame |
| AC-08 | Parsed PNG/JPEG exact-byte data image, both digests/expiry/action/reasons, fixed trust/guess labels, hostile text and complete long template |
| AC-09 | Parsed early CSP with default-src none; no scripts/remote resources/forms/decisions; fail-on-use renderer I/O/clock guards; upstream renderer tests |
| AC-10 | File-only fake opener/no-open; permission-before-write assertion; fake verified DACL/owner/mismatch/failure and POSIX modes; unsafe paths refused |
| AC-11 | Fake clock transitions/deadlines/rollback/expiry/Ctrl+C/error/open failure; 0.25-second maximum simulated poll; publication race; stop thread |
| AC-12 | Current/stale deletion failure nonzero with remaining path; owned old artifact recovery; locked/live/unexpected/empty/link/hardlink preservation |
| AC-13 | Store/show/MCP/log/error privacy regressions; no HTML/image bytes in generic paths; template/reference-only rendering without resolution |
| AC-14 | All predecessor loop and secret tests pass; original 30-second expiry, exact recapture, single use, stop responsiveness, changed/uncertain no-replay |
| AC-15 | Operator guide reflects tested commands/retention and explicit restart/older-checkout warning; native/browser/hardware limits stated |

Resolved decisions/deviations: explicit renderer/notice/test inventory expansion;
predecessor proposal seam renamed `_act_checked`; upstream renderer handles escaping
and rounds display geometry as its reviewed implementation specifies (server marks
are screenshot-pixel coordinates); coincident endpoints get two targets plus an
explicit no-direction note. Complete large action/target text is chunked without
truncation to meet the renderer's 4000-character field limit. Additional recovery
RED/GREEN cases remain within assigned privacy/control acceptance. No plan/spec
or other files were changed. No open implementation questions for this phase.

Limits and remaining review:
- [ ] Lead review/approval of the integration diff (this delivery stops here).
- [ ] Real browser/native OS ACL/hardware validation, outside this synthetic phase.
  No such operation is authorized or claimed here. POSIX verification uses fakes
  on this Windows host; Windows security API calls use fakes, never credentials.

Private files can survive forced termination; browser copies and SQLite journals/
backups are outside logical cleanup guarantees. Same-user filesystem access is
not an isolation boundary. Stale recovery deliberately leaves inaccessible/live,
unrecognized and empty directories for operator inspection rather than deleting
arbitrary contents. Timing assumes returning synchronous collaborators, not hard
real-time scheduling. There is no zero-retention claim.


T16 cleanup: verified absolute `.pt-tmp` stayed inside this checkout and was neither
a symlink nor junction before running the exact lead-supplied command:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
Test-Path -LiteralPath '.pt-tmp'
```
Exit 0; footer `False`. No test scratch directory remains. Final `git diff --check`
exit 0 with no output. Merge-marker search in the reconciled server/store returned
no matches (rg exit 1 means no matches). Git status lists exactly the 11 authorized
files: eight modified tracked files plus three new renderer/license/test copies.
Git's pre-existing global-ignore permission warning remains; no configuration was
read or changed. No staging/commit or additional runtime check was performed.


## Lead review fixes

Lead review of phase 2 commit `582a813`: no critical/high findings. Assigned fixes
are path normalization without link resolution, safe HTML removal despite extra
entries, explicit unpublished-view exit/reason, rendering before directory creation,
and single UTC expiry formatting. Scope: `agent_kit/approval_review.py`,
`tests/test_approval_review.py`, this record, and a minimal operator-doc correction.
No new agents, services, browser, capture, input, credential access or network.

- [x] RED: add/update behavioral tests for the three findings before production edits.
- [x] GREEN: implement fixes and run the four assigned suites plus Ruff; the one out-of-scope assertion conflict is recorded below.
- [x] Verify scope/diff, record real results and remove `.pt-tmp` using Python only.

RED command, with `PYTHONDONTWRITEBYTECODE=1` and
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'path_normalization or short_name or cleanup_extra_entries or unpublished_reason or render_failure_creates or renderer_contract or permissions_before_write or deadlines_and_states_boundaries or approve_between_render or review_stale_cleanup' --tb=short
```
Real footer: `24 failed, 12 passed, 76 deselected in 1.92s`; exit 1.
Failures demonstrate noncanonical path refusal, missing sanitized path reason,
retained screenshots with extra entries, silent success when unpublished, early
private-directory creation, and old timestamp formatting. No missing dependency,
tool or runtime fixture. Short-name expansion uses a fake kernel32 function;
subst-drive resolution uses a fake Path.resolve; all images/DBs/files are synthetic.

Scope question sent while proceeding with authorized work: the existing
`tests/test_agentic_server.py:test_review_concurrent_stop_remains_responsive`
expects `[0]` after rejection during rendering. The requested distinct nonzero
result requires `[2]`. That one-line assertion update is outside the listed files;
leave it untouched unless the lead explicitly authorizes the scope change.


First GREEN check:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_approval_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/approval_review.py tests/test_approval_review.py
```
Footers: `112 passed in 2.06s`; `All checks passed!`; both exit 0.
Implementation normalizes spelling with normpath and expands candidate Windows
8.3 aliases using GetLongPathNameW (no API call for paths without `~`). Creation
and cleanup both use normalized paths; per-component link/junction/reparse checks
remain, without Path.resolve equality. Path errors use static allowlisted reasons.
Only the safe `review.html` is removed, including in stale directories with extras;
unknown entries remain and rmdir failure reports the remaining directory. Renderer
runs before directory creation; unpublished views print one fixed reason and exit 2;
ordinary failures/cleanup failures remain 1, completed published views remain 0.
UTC expiry uses `%Y-%m-%d %H:%M:%S UTC` once. Minimal docs lines reflect new exits
and partial cleanup behavior. The vendored renderer and all unrelated code stay intact.


Combined regression command (same offline environment flags):
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_approval_review.py tests/test_action_safety.py tests/test_agentic_server.py tests/test_overlay_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```
Real footer: `1 failed, 618 passed in 16.93s`; exit 1; zero skips. The sole failure
is the unchanged `test_review_concurrent_stop_remains_responsive` assertion at
`tests/test_agentic_server.py:370`: expected `[0]`, received `[2]` after rejection
during rendering. The worker exits, cleanup succeeds, no opener/input occurs;
the requested exit-code change is the only mismatch. No permission has yet been
received to edit this excluded file, so it remains unchanged. Do not describe the
combined suite as passing.

- [x] Lead authorizes/reconciles the one-line server-test expectation (`[0]` to
  `[2]`), then rerun the combined command. Implementation must keep exit 2.

Final Ruff command on both changed Python files:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/approval_review.py tests/test_approval_review.py
```
Footer: `All checks passed!`; exit 0 (also passed in the first GREEN check).
`git diff --check` produced no output, exit 0. Exact `git diff --exit-code --
tests/test_agentic_server.py agent_kit/action_safety.py agent_kit/agentic_server.py
agent_kit/overlay_review.py tests/test_overlay_review.py` returned exit 0 with no
output: no unapproved file changes or renderer edits. Final modified-file scope
is four authorized paths: review module/tests, minimal docs correction and this
required progress record. Windows short-name/SUBST behavior is tested through
fakes; native Windows path/ACL/browser/hardware behavior is not claimed.


Cleanup: checked `.pt-tmp` is an absolute normal directory inside this checkout,
not a symlink/junction, then ran exactly:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
Test-Path -LiteralPath '.pt-tmp'
```
Exit 0; footer `False`. No scratch remains. No staging, commit, download, service,
network, capture, input, real browser or real credential access was performed.
The out-of-scope assertion update remains pending lead instruction; no further
production work is required for the three findings.


Lead follow-up: explicit approval received to update only the unpublished-view
exit-code assertion in `test_review_concurrent_stop_remains_responsive` from `[0]`
to `[2]`. That assertion does not check output. No other server-test line changed.
The prior combined run already supplied RED evidence for this exact mismatch.
Full regression rerun and cleanup in progress.


Approved follow-up GREEN, with `PYTHONDONTWRITEBYTECODE=1` and
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_approval_review.py tests/test_action_safety.py tests/test_agentic_server.py tests/test_overlay_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/approval_review.py tests/test_approval_review.py tests/test_agentic_server.py
```
Real footers: `619 passed in 16.58s` and `All checks passed!`; both exit 0;
zero failures/skips. The prior failure is resolved by the explicitly authorized
one-line assertion change. Full diff for `tests/test_agentic_server.py` confirms
that `[0]` to `[2]` is its only edit. No production or other test changes were
made during this follow-up; native OS/browser/hardware limits remain unchanged.

Follow-up cleanup used the same exact Python `shutil.rmtree('.pt-tmp',
ignore_errors=True)` command after verifying the target. Exit 0;
`Test-Path -LiteralPath '.pt-tmp'` returned `False`. Final whitespace and scope
checks follow; no commit/staging or live runtime operation is performed.
