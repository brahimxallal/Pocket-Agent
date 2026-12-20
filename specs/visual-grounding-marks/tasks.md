# Visual grounding marks: tasks

Keep grounding evaluation separate from input-delivery and application-success checks. The [client tests](../../tests/test_grounding_client.py) exercise the provider boundary, while the [observation tests](../../tests/test_observations.py) cover the evidence used to bind an action.

Date: 2026-11-08. Status: phases A/B implemented and verified (T01–T18); awaiting phase B lead review. Feature acceptance is pending.
Inputs: [spec.md](spec.md), [plan.md](plan.md), constitution v1.0.0.

The lead approved these artifacts before code was written (T01 record below).
Checked tasks have execution evidence below; T18 stops at lead review, not acceptance. Keep the
finalized staging reference read-only. Use synthetic images, injected OCR, fake transports, fake clocks and
fake LocalKVM clients only. No real model, server, capture, HID, network, model
download, background service or external agent is part of task execution.

For every RED/GREEN pair: add the named behavioral tests, run them and record a
failure caused by the missing contract (not missing dependencies), then implement
only that slice and rerun the same tests. Missing pytest/Pillow is a blocker to
the implementation verification gate, not a passing or meaningful RED result.
Use the existing offline agentic environment when available; do not install it
under this task's hard limits. No parallel agent work is requested.

## Phase 1: Setup and review

- [x] [T01] Record the lead's review of `specs/visual-grounding-marks/spec.md` and `specs/visual-grounding-marks/plan.md`: confirm Holo resize limits, explicit timeout/expiry/capacity/partial-success defaults, and the finalized read-only staging client revision plus its required attribution. Keep the eight supplied design decisions intact. Depends: none.
- [x] [T02] Inventory offline pytest/Pillow tooling and run the existing fake baseline in `tests/test_perception.py`, `tests/test_agentic_server.py`, `tests/test_action_safety.py` and `tests/test_mcp_v2.py`; exclude `test_installed_rapidocr_reads_synthetic_text_with_network_connections_blocked`. First inspect selected tests for socket/listener and startup side effects; mock every runtime collaborator and use synthetic temporary stores. Record the exact command/results in `specs/visual-grounding-marks/tasks.md`, with missing tools and skips distinct from failures. Depends: T01.

## Phase 2: Foundational client and mark contracts

- [x] [T03] RED: create `tests/test_grounding_client.py` with fail-on-use HTTP/DNS/socket guards and injected transport tests for config defaults/partial-invalid state, timeout `(0,30]`, 1/200/201-character target bounds, loopback/path/port validation, localhost pinning, no proxies/redirects, one POST/no retry, bounded completion reads, strict Qwen/Holo one-point parsing and sanitized exceptions. Cover duplicate keys, nonfinite/bool/string coordinates, multiple choices/points, tool calls, incomplete output and Qwen 0/1000 plus Holo fractional/exclusive edges. Assert original-to-model rounding and no retained `raw_reply`. Covers AC-04, AC-05, AC-06, AC-07, AC-13. Depends: T02.
- [x] [T04] GREEN: port the finalized client into `agent_kit/grounding_client.py` and preserve its reviewed attribution in `agent_kit/grounding-NOTICE.md`. Implement only the configuration, bounded parser/request and injectable safe transport contracts from T03; preserve existing offline dependencies, remove raw-reply retention, make error text static and add no model/service startup. Use screenshot dimensions as original dimensions even for crops. Rerun `tests/test_grounding_client.py` and record actual results. Depends: T03.
- [x] [T05] RED: extend `tests/test_perception.py` for explicit `ocr_text`/`visual_point` variants, mutually exclusive box/point shapes, integer finite in-bounds points, query/provenance/uncertainty metadata, unchanged OCR IDs/boxes/confidence, distinct numbered point overlay at corners and a one-pixel frame, unchanged source-byte SHA-256, and metadata-free unannotated PNG preparation. Cover 0/199/200 OCR marks without dropping OCR, and use only injected detector output. Covers AC-02, AC-03, AC-13. Depends: T04.
- [x] [T06] GREEN: update `agent_kit/perception.py` with the smallest explicit mark-kind and bounded decode/render additions that satisfy T05. Keep OCR `Detection` separate from grounding, preserve existing OCR metadata, and append at most one point without fabricated bbox/confidence. Share source decoding only as needed; retain the original source digest. Rerun `tests/test_perception.py` excluding its real RapidOCR test and the client tests. Depends: T05.

## Phase 3: P1 find a target without changing OCR

- [x] [T07] RED: extend `tests/test_agentic_server.py` and `tests/test_mcp_v2.py` for `observe.find`, unchanged five-tool catalogue/act schema/granular surface, Unicode/whitespace/length validation before capture, and zero inference without find. Verify one fresh capture feeds OCR and fake grounding with unannotated pixels and identical observation/crop binding; test disabled, partial-invalid and full-capacity fallbacks preserving OCR/risk flags. Mock startup client, approval store, stdio serve and grounding transport to prove the four local options wire only compact MCP, invalid settings do not abort OCR, and startup sends nothing. Covers AC-01, AC-02, AC-03, AC-05. Depends: T06.
- [x] [T08] GREEN: wire `agent_kit/grounding_client.py` into `agent_kit/agentic_server.py` and `agent_kit/mcp_server.py`. Add only optional compact `find` and the four local startup settings; keep endpoint/model absent by default. Update compact instructions/observe description to distinguish OCR candidates from optional model guesses. Strip find before capture-option validation/cache, preserve normal OCR, append one point or the structured grounding error, and never infer on automatic recaptures. Keep all external collaborators injectable. Rerun the T07 tests plus `tests/test_grounding_client.py` and synthetic perception tests. Depends: T07.

## Phase 4: P1 timeout, expiry and interruption recovery

- [x] [T09] RED: extend `tests/test_grounding_client.py` and `tests/test_agentic_server.py` with fake-clock/fake-I/O tests for 20 s default timeout, remaining-lifetime cap, slow connection/headers/body, timeout during parse/overlay, response cleanup and no retries. Test 2 s OCR + 20 s inference leaves 8 s; 25 s OCR caps inference at 5 s; at 29.999/30/30.001 s observation timing never resets. Late output, expired cache entries and expiry during approval/recapture cannot dispatch. Add event-controlled Pause/release/cancel/generation invalidation while fake inference is blocked, with bounded joins and no services; results must not repopulate the cache. Assert timeout/malformed/unavailable errors return OCR and sanitized distinct codes, whereas control/capture errors keep current fail-closed behavior. Covers AC-07, AC-08, AC-09, AC-11. Depends: T08.
- [x] [T10] GREEN: implement total request deadline/cancellation/resource cleanup in `agent_kit/grounding_client.py` and original receipt-time accounting, expiry-at-30 checks, fallback/error precedence and generation-safe cache publication in `agent_kit/agentic_server.py`. Keep locks out of inference and priority controls responsive. Do not add an unbounded/orphaned worker or background service. Recheck lifetime before dispatch after review/recapture; never transfer approval to a fresh observation to extend it. Rerun T09 tests and compact regressions. Depends: T09.

## Phase 5: P1 review and act on a model guess

- [x] [T11] RED: extend `tests/test_agentic_server.py` and `tests/test_action_safety.py` for FR-04's full-frame/crop/one-pixel numeric examples, direct visual `Screenshot.to_norm(x,y)` with no OCR `-0.5`, unchanged OCR resolution, all pointer actions and mixed OCR/visual drag endpoints. Verify pending requests send zero input; canonical review and captured CLI `show` include kind/model/family/endpoint/query/point/guess labels; edits to every bound field reject the digest. Use temporary synthetic SQLite stores. Test single-use/expired approval, exact-byte recapture, changed bytes/crop/size/epoch/source, execution-observation rebinding, no grounding during approval/recapture/post-action observation, unknown outcomes without replay and unverified application success. Covers AC-04, AC-10, AC-11, AC-12. Depends: T10.
- [x] [T12] GREEN: change target resolution and server-generated `target_review` in `agent_kit/agentic_server.py` so visual indices use existing `Screenshot.to_norm` directly and approval hashes the immutable model-guess details. Preserve the public act schema and existing dispatch/recapture/approval lifecycle. Change `agent_kit/action_safety.py` only if T11 demonstrates that current escaped JSON `show` output cannot display required fields; otherwise its code stays unchanged. Rerun T11 tests and observation/approval regressions. Depends: T11.

## Phase 6: P2 Holo evaluation image preparation

- [x] [T13] RED: extend `tests/test_grounding_client.py`, `tests/test_perception.py` and `tests/test_agentic_server.py` for the reviewed Pillow smart-resize contract. Cover odd/non-square/tiny source images, the documented `200x100 -> 196x112` and `1x1 -> 56x56` examples, dimension/area/byte caps, impossible extreme ratios, no crop/padding, exact sent dimensions divisible by 28, crop reverse-mapping, one rounding step and unchanged Qwen dimensions. Use pure dimension tests for large cases to avoid huge allocations and small synthetic PNGs for pixel checks. Verify the sent image contains no overlay or metadata, and size/preparation failures preserve OCR. Covers AC-02, AC-04, AC-07, AC-14. Depends: T12.
- [x] [T14] GREEN: add reviewed Holo-only smart-resize in `agent_kit/grounding_client.py`, using the existing bounded Pillow decoding seam in `agent_kit/perception.py`. Keep original/sent dimensions explicit; reverse-scale to screenshot indices once before crop-to-screen mapping. Respect the 30 s budget during preprocessing and preserve Qwen behavior. Add no dependency or model-download path. Rerun all T13 tests and the Qwen client tests. Depends: T13.

## Phase 7: Privacy, compatibility and documentation

- [x] [T15] RED: extend `tests/test_grounding_client.py`, `tests/test_perception.py`, `tests/test_agentic_server.py` and `tests/test_action_safety.py` with synthetic adversarial OCR and benign model/query labels to prove OCR risk flags cannot be replaced or cleared. Check raw image/reply sentinels are absent from stdout/stderr/logs, reprs, exceptions and approval records; query/provenance/point remain reviewable and are scrubbed on terminal approval states under existing policy. Test invalid URL/private-looking error text cannot leak, and default/failed grounding cannot access network or input. Covers AC-06, AC-07, AC-10, AC-13. Depends: T14.
- [x] [T16] GREEN: make only the corrections exposed by T15 in `agent_kit/grounding_client.py`, `agent_kit/perception.py`, `agent_kit/agentic_server.py` or, if required, `agent_kit/action_safety.py`. Keep screening over OCR marks by kind, avoid logging model bodies, preserve existing approval retention semantics, and rerun T15 plus the complete focused fake suite. If a test already passed, record that evidence rather than making an unnecessary change. Depends: T15.
- [x] [T17] Document the resulting contract in `docs/agentic-mcp.md`: optional find and partial errors, uncertainty labels, operator-only local configuration, 20 s timeout within 30 s lifetime, Holo evaluation-only license/resize contract, local llama.cpp server responsibility, loopback/downstream privacy limits, no downloads/retries/fallback/logging, and unchanged approval/recapture/action flow. Review against AC-15; label any real-server/model/hardware behavior unverified. Depends: T16.
- [x] [T18] Run the focused fake tests in `tests/test_grounding_client.py`, `tests/test_perception.py`, `tests/test_agentic_server.py`, `tests/test_action_safety.py` and `tests/test_mcp_v2.py` with the real RapidOCR test excluded, then configured offline Ruff checks on changed Python files. Review `specs/visual-grounding-marks/spec.md` AC-01 through AC-15 against results and `docs/agentic-mcp.md`; inspect the diff for out-of-scope interface changes or runtime artifacts. Record exact commands, pass/fail/skip counts and limitations in `specs/visual-grounding-marks/tasks.md`. Stop at lead review; no live smoke test, server startup or model evaluation. Depends: T17.

## Requirement coverage

| Spec requirement | Implementation tasks | Acceptance criteria |
| --- | --- | --- |
| FR-01 compact schema | T07, T08 | AC-01 |
| FR-02 observation binding | T03 through T08, T13, T14 | AC-02, AC-07 |
| FR-03 mark kinds/capacity | T05 through T08 | AC-03 |
| FR-04 coordinates | T03, T04, T11, T12, T13, T14 | AC-04 |
| FR-05 local configuration | T03, T04, T07, T08, T15, T16 | AC-05, AC-06 |
| FR-06 partial success/errors | T07 through T10, T13 through T16 | AC-07 |
| FR-07 timing/interruptions | T09, T10, T11, T12 | AC-08, AC-09, AC-11 |
| FR-08 approval/dispatch | T11, T12, T15, T16 | AC-10, AC-11, AC-12 |
| FR-09 screening/privacy | T03 through T08, T15, T16, T17 | AC-06, AC-13, AC-15 |
| FR-10 Pillow/Holo | T13, T14, T17 | AC-14, AC-15 |

Dependencies are sequential as listed; each GREEN task depends on its RED task.
T18 is the implementation verification gate, not evidence produced by generating
this checklist. No task is pre-checked merely because existing tests already cover
part of it.

## Authoring verification record

The authoring run attempted:

```powershell
py -3.14 -B -m pytest tests/test_perception.py tests/test_agentic_server.py tests/test_action_safety.py -q -p no:cacheprovider -k 'not installed_rapidocr'
```

Actual result: exit 1 before collection, zero tests executed;
`C:\Python314\python.exe: No module named pytest`. The documented agentic Python
executable is absent in this clone. No dependency installation was attempted.
This is an environment limitation, not a failing implementation assertion.

Separately executed existing synthetic baseline:

```powershell
py -3.14 -B -m unittest -q tests.test_observations.ObservationTests.test_fresh_capture_does_not_reuse_pre_action_image tests.test_observations.ObservationTests.test_observation_geometry_bound_to_exported_crop tests.test_observations.ObservationTests.test_changed_control_or_source_rejects_old_observation
```

Actual result: exit 0, `Ran 3 tests in 0.006s`, `OK` (3 passed, no failures).
These tests use an in-memory relay/link and temporary synthetic configuration;
they do not start a server, capture a real screen or send HID input.

An in-memory Python check against existing `Screenshot.to_norm` passed nine
full-frame/crop/one-pixel numeric cases and five invalid-point rejection cases.
Document checks passed: three Markdown artifacts, valid active-feature JSON,
balanced code fences, valid local links, no trailing whitespace, ten numbered
requirements, fifteen acceptance criteria, eighteen unchecked tasks in dependency
order and seven RED/GREEN pairs. `git diff --check` exited 0; separate whitespace
checks included the new untracked Markdown files.

Only the three feature Markdown files appear as untracked work; the newly written
`.specify/feature.json` is ignored by the existing `.specify/.gitignore` rule.
No application, test or managed-skill source was edited. These checks establish
artifact consistency and limited existing behavior, not implementation or passage
of the future feature acceptance suite. No scratch files were retained.

## Phase A execution record (2026-11-08)

### T01 — lead review

Claude approved all eight encoded design decisions; timeout `(0,30]` with a
20-second default; expiry at `>=30` seconds; capacity failure without dropping
OCR; partial-success grounding metadata; and pixel-index-centre conversion,
including the worked examples checked by the lead. Holo evaluation defaults are
factor 28, minimum area 3,136 pixels, maximum area 1,003,520 pixels, bicubic.

Final read-only reference: commit `73b8f59` in the `grounding` worktree,
`staging/grounding/grounding_client.py`, `test_grounding_client.py`, and `NOTICE.md`.
The lead reported 26 passing reference tests. Port the native Qwen `point_2d`
format, single bare/json fence handling and Holo multiple-of-28 validation;
remove raw-reply retention and preserve attribution in
`agent_kit/grounding-NOTICE.md`. No T11-or-later work is authorized in this phase.

The global Karpathy/other `.codex` skills are inaccessible under the read policy;
the supplied minimal-change instructions and accessible TDD/verification skills
are applied. No credentials, runtime settings, logs or recordings are read.

### T02 — offline tooling and baseline

Verified Python 3.12.10, pytest 9.0.3, Pillow 13.0.0, RapidOCR installed. Selected
tests use injected OCR, fake clients, temporary SQLite/corpus stores and bounded
in-process stdio threads; no selected test opens a listener or starts the app.
The imported adapter helper's listener tests are not selected. The installed
RapidOCR test is deliberately deselected. Reference HEAD verified as
`73b8f59c193c13e62b0f6cee155ff7d3baff1379` using a command-local Git safe.directory.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_perception.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr'
```

Exit 0: `105 passed, 1 deselected in 1.73s`. No missing tooling or skips.

### T03 — RED client contract

Ported the 26 synthetic reference tests, replacing raw-reply assertions with
no-retention assertions, and added config/timeout/query/error/size contracts plus
fail-on-use HTTP, DNS and socket guards.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Exit 1: `26 failed, 22 errors in 0.92s`. Every failure/setup assertion reports
`grounding client contract is missing`; the application module does not yet
exist. Tooling was verified in T02. No missing dependency or collection failure.

### T04 — GREEN client port

Ported the verified reference with its MIT attribution, native strict parsers,
no raw-reply retention, disabled/partial-invalid configuration, canonical endpoint
provenance, bounded target/timeout and static transport/response errors.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Exit 0: `47 passed, 233 subtests passed in 0.23s`.

### T05 — RED perception contracts

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_perception.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr' --tb=short
```

Exit 1: `21 failed, 37 passed, 1 deselected in 0.62s`. Failures identify missing
mark kinds, append/overlay validation and clean unannotated PNG preparation.

### T06 — GREEN perception

Explicit immutable kinds separate OCR boxes/confidence from visual indices and
provenance. A bounded shared decoder prepares clean PNGs from source pixels;
visual overlay appends one point without changing OCR IDs or the source digest.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_perception.py tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr' --tb=short
```

Exit 0: `105 passed, 1 deselected, 5 warnings, 233 subtests passed in 0.48s`.
The five warnings were the new test's deprecated Pillow getdata call; replaced
with getpixel iteration (compatible with existing Pillow versions).

### T07 — RED compact observe/startup

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Exit 1: `16 failed, 63 passed in 2.22s`. Missing find schema/wiring, grounding
injection and local CLI options cause the failures. Invalid-find and no-find
compatibility checks already pass. All startup collaborators are mocked; no
stdio server or credential-reading client is constructed by those tests.

### T08 — GREEN compact wiring

Only compact observe gains find; capture options/cache omit it. Grounding uses
one clean source image and returns OCR-preserving structured status. The four
local options construct configuration lazily and leave ordinary OCR available
when invalid. Automatic recaptures still receive capture options only.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_mcp_v2.py tests/test_grounding_client.py tests/test_perception.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr' --tb=short
```

Exit 0: `184 passed, 1 deselected, 233 subtests passed in 2.03s`.

### T09 — RED lifetime, deadline and interruption contracts

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Exit 1: `29 failed, 108 passed, 228 subtests passed in 3.16s`. Failures demonstrate
missing clock/deadline/cancellation contracts, expiry at exactly 30 seconds,
late preprocessing/overlay, approval/recapture expiry and epoch/source/request
cancellation cache invalidation. Existing Pause/release/generation checks pass.
The default-transport tests now assert observable HTTP behavior through a fake
byte socket rather than urllib handler construction, enabling total-deadline
verification of connection, sending, headers and body without real I/O.

### T10 — GREEN deadline, expiry and interruption handling

Lead review of phase A commit `39f9189` (Claude, supplied 2026-11-08): approved
the `http.client` transport over deadline-checked nonblocking sockets, observe.find
wiring, deadline/expiry handling, interruption-safe caching and act lifetime
checks. Lead-machine full suite: `1890 passed, 2 environment skips`, no regressions
(reported by the lead, not rerun here). For T16, narrow `_ground`'s broad
`ValueError` catch if simple; for T14, update the client module docstring when
Holo smart-resize is added. Phase B is authorized through T18's lead-review gate;
feature acceptance remains pending.

Total-deadline I/O uses stdlib http.client over a synchronous nonblocking socket,
with 50 ms readiness polls for cancellation, bounded reads and finally-based
cleanup. This replaces the reference urllib opener because an idle read timeout
cannot bound slow headers/body and cannot poll invalidation. No worker, service,
retry, proxy, DNS lookup or redirect is added. Injected transports are trusted
code responsible for honoring the supplied remaining-time budget; late injected
results are discarded. TLS tests use a fake context/socket only.

Initial T09 rerun: exit 0, `137 passed, 228 subtests passed in 2.10s`.
Additional publication-edge and nondefault-partial-config assertions went RED:
exit 1, `3 failed, 140 passed, 228 subtests passed in 2.01s`. TLS/fragmented-body
checks already passed. The same command after corrections returned exit 0,
`143 passed, 228 subtests passed in 2.27s`:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Ruff then found one unused PIL.Image import left by the shared-decoder extraction;
removed it. Final focused suite and lint results follow below.

Final focused verification (after the remaining-time assertion was made robust
against real request-preparation time):

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py tests/test_perception.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr'
```

Exit 0: `240 passed, 1 deselected, 228 subtests passed in 2.69s`. The only
deselection is the installed RapidOCR test; no skipped tests or missing tooling.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/grounding_client.py agent_kit/perception.py agent_kit/agentic_server.py agent_kit/mcp_server.py tests/test_grounding_client.py tests/test_perception.py tests/test_agentic_server.py tests/test_mcp_v2.py
```

Exit 0: `All checks passed!`. `git diff --check` also exited 0. Checks used only
synthetic images, injected OCR, fake I/O/clocks/clients and temporary local stores.
`.pt-tmp` was removed after verification; no model/server/app, real capture, HID,
network, credentials or additional agents were used. No source files outside the
T01–T10 named set were changed.

Deviation: the safe transport is stdlib http.client/nonblocking sockets instead
of the reference urllib opener, required to enforce the reviewed whole-request
and cancellation contract without orphaned workers. Matching tests assert the
wire behavior and resource cleanup. The required global `.codex` skills could
not be read under policy; supplied Karpathy rules and accessible TDD/verification
skills were applied. No scope/design deviation or dependency addition.

Open questions: none for phase A. Real server/model/TLS/hardware behavior remains
unverified. Visual target resolution/review/approval (T11–T12), Holo smart-resize
(T13–T14), further privacy coverage and operator docs (T15–T18) remain unchecked;
no work on those tasks was started. Await Claude's diff review.

## Phase B execution record (2026-11-08)

Scope: T11–T18 in order, synthetic/offline only. Phase A's review is recorded
under T10 above. No app, server, model, download, real capture, HID, network or
additional agent was used. Only task-named files were changed. No credentials,
runtime settings, recordings or existing runtime logs/stores were read. SQLite
reads in the tests are of newly created synthetic temporary approval stores.

### T11 — RED visual review and action contracts

Added FR-04 full-frame/crop/corner/one-pixel examples, direct pixel-centre targeting,
all pointer actions and both mixed-drag directions. Added canonical review and
captured escaped CLI show, individual digest-field mutations, pending/expired/
single-use approvals, changed-byte/crop/image-size/screen-size/epoch/source
recapture, execution rebinding, no automatic re-grounding, unknown outcomes and
unverified application success checks.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Exit 1: `23 failed, 104 passed in 4.46s`. All 23 failures reached the OCR-only
resolver attempting to unpack a visual mark's absent bbox. Existing store digest
binding tests already passed. No collection/tooling failures.

### T12 — GREEN visual resolution and immutable review

Visual points call `Screenshot.to_norm(*mark.point)` directly. The canonical
action includes immutable mark metadata in `target_review`, with both endpoints
for mixed drags and normalized coordinates in the existing `resolved_points`.
OCR-only canonical actions/coordinates are unchanged. Live settings cannot rewrite
stored mark provenance. Existing CLI escaped JSON is sufficient; production
`action_safety.py` is unchanged.

Same exact T11 command: exit 0, `127 passed in 3.36s`.

### T13 — RED bounded Holo preparation

Added pure dimension cases (including large inputs without allocations), reviewed
examples, ties-up rounding, dimension/area/byte limits, extreme-ratio rejection,
whole-image bicubic pixel comparisons, stripped metadata, unchanged Qwen geometry,
original/sent dimensions, fractional one-rounding conversion, crop mapping and
preparation failures/deadlines preserving OCR with zero transport/input.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py tests/test_perception.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr' --tb=line
```

Exit 1: `35 failed, 226 passed, 1 deselected, 228 subtests passed in 3.11s`.
Failures show missing smart-resize/size-aware preparation, unsanitized preparation
errors and missing direct-client metadata stripping. Existing OCR fallback checks
for byte/ratio failures already passed. The real RapidOCR test was deselected.

### T14 — GREEN Holo smart-resize

Added pure `holo_image_size` with reviewed factor 28, area 3,136–1,003,520,
ties-up/floor/ceil rules and source/output bounds. `GroundingClient.ground` uses
the shared bounded Pillow decoder/PNG encoder with optional bicubic whole-image
resize, explicit original/sent geometry and a deadline retained across preparation
and transport. Qwen keeps its dimensions. The low-level prepared-image
`ground_element`/`build_request` contract remains intact, including its reference
tests. Updated the module docstring per lead note 2. No dependency was added.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py tests/test_perception.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr' --tb=short
```

First rerun: exit 1, `1 failed, 260 passed, 1 deselected, 228 subtests passed in 3.30s`.
The test incorrectly expected `.49 * 200 / 196` to round to 0; it is exactly `.5`
and correctly rounds to 1. Corrected the expected value (also tests the 201-wide
case), without changing production rounding. Same command then returned exit 0:
`261 passed, 1 deselected, 228 subtests passed in 3.45s`.

### T15 — RED privacy and exception distinction

Added adversarial OCR with benign query/model labels across successful, malformed,
unavailable, disabled and invalid-URL grounding. Check risk flags/approval reasons,
no unintended network/input, no raw image/reply/invalid-URL material in diagnostics,
reprs, exceptions, stdout/stderr, logs or SQLite approval records; keep required
review metadata and scrub it on consume/reject/expiry under existing policy.
Added a programming-ValueError regression for lead note 1.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py tests/test_perception.py tests/test_agentic_server.py tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr' --tb=short
```

Exit 1: `1 failed, 300 passed, 1 deselected, 228 subtests passed in 4.70s`.
The only failure shows `_ground` disguising a programming ValueError as partial
success. All newly added privacy/retention tests already passed; no additional
privacy implementation changes were needed.

### T16 — GREEN narrow expected errors

Removed only the broad ValueError catch in `_ground`, retaining GroundingError
and PerceptionError. This applies lead note 1. OCR screening remains by kind;
there is no new logging or retention policy. Final privacy checks also capture
DEBUG-level logging (strengthened assertions, no additional production changes).

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py tests/test_perception.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr' --tb=short
```

Exit 0: `327 passed, 1 deselected, 228 subtests passed in 4.74s`.

### T17 — operator documentation

Updated `docs/agentic-mcp.md` with optional find/partial errors, mark uncertainty,
the four operator-only options, default-off behavior, 20-second total budget within
the original 30-second lifetime, Holo evaluation-only license scope and exact
resize limits, local llama.cpp server responsibility, loopback/downstream privacy,
no downloads/retries/fallback/image/reply logging, retained approval cleanup policy,
and unchanged action/recapture flow. Real server/model/TLS/hardware accuracy and
model quality are explicitly unverified. No research/network request was made;
license/processor scope follows the approved feature artifacts.

### T18 — final verification; stopped at lead review

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py tests/test_perception.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr'
```

Final result after all Python edits (including DEBUG log capture): exit 0,
`327 passed, 1 deselected, 228 subtests passed in 3.84s`. Zero failures, errors,
skips or warnings. The single deselection is the real installed RapidOCR test.
An earlier identical T18 command, before the stronger log-capture assertions,
returned `327 passed, 1 deselected, 228 subtests passed in 4.85s`.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/grounding_client.py agent_kit/perception.py agent_kit/agentic_server.py tests/test_grounding_client.py tests/test_perception.py tests/test_agentic_server.py tests/test_action_safety.py
```

Exit 0: `All checks passed!` (also clean on the initial documentation-stage check).
Ruff covered every changed Python file using the existing offline environment.

Acceptance-criteria review against the focused suite and operator documentation:

| Criteria | Evidence and assessment |
| --- | --- |
| AC-01 | Existing compact catalogue/schema/startup tests pass; no MCP schema edits in phase B |
| AC-02 | Unannotated pixel equality and metadata stripping for both families, same capture/crop/digest, Holo sent-image tests pass |
| AC-03 | Existing OCR/point kinds, capacity, IDs, overlays and metadata tests pass; OCR retained |
| AC-04 | FR-04 corners/crops/1-pixel, Qwen endpoints, Holo fractional/exclusive bounds and one-rounding tests pass |
| AC-05 | Existing disabled/partial/invalid configuration, timeout and startup tests pass |
| AC-06 | Existing fake socket/transport guards, loopback/proxy/redirect/URL checks and new diagnostic assertions pass |
| AC-07 | Existing malformed/deadline/fallback tests plus Holo preparation/limit failures pass |
| AC-08 | Existing exact 29.999/30/30.001 timing tests and Holo preprocessing deadline tests pass |
| AC-09 | Existing event-controlled interruption/generation/cancellation publication tests pass |
| AC-10 | New pending visual actions, canonical review/CLI show, every review-field digest mutation and immutable provenance tests pass |
| AC-11 | New exact-byte execution rebinding and changed bytes/crop/image/screen size/epoch/source, expired/single-use approval tests pass |
| AC-12 | All pointer actions, both mixed drag directions and pending/unknown/failed acknowledgement tests pass; application success remains unverified |
| AC-13 | Adversarial OCR risks preserved across success/failure; DEBUG logs/stdout/stderr/reprs/errors/approval records exclude raw material; terminal metadata scrub passes |
| AC-14 | Reviewed example/odd/tiny/large pure geometry, whole-image bicubic comparisons, size/area/byte caps and crop reverse-mapping pass; Qwen dimensions unchanged |
| AC-15 | Operator guide reviewed against FR-05–FR-10; required local setup/privacy/license/timing/approval and unverified-live-behavior limits documented |

Implementation choices/deviations: the configured GroundingClient prepares source
images while the lower-level reference functions continue accepting already prepared
PNGs. The server's initial clean PNG preparation is retained, so configured-client
validation decodes/encodes it again within the existing budget; this keeps both
seams bounded without changing the phase A low-level API. No design/scope change.
The single test expectation correction is described under T14. Global `.codex`
skills are policy-inaccessible; supplied Karpathy rules and accessible TDD and
verification skills were applied. No prohibited path was accessed or escalated.

Open questions: none for implementation. Claude's phase B diff review is pending;
T18 is checked only for the verification/handoff gate. The feature is **not accepted**.
No commit, live smoke test, server startup or model evaluation was performed.

#### Lead review

Claude, 2026-11-08: **Approved.** Reviewed: `target_review` bound into the approval
digest, visual points via `Screenshot.to_norm` without the OCR `-0.5` adjustment,
narrowed exception handling, and Holo smart-resize. The lead checked
`200x100 -> 196x112`, `1x1 -> 56x56`, and `1920x1080 -> 1316x728`.

Full repository suite on the lead machine: **1977 passed, 2 environment skips,
no regressions** (reported by the lead; not rerun here).

Minor and accepted: the source image is decoded twice per find.
Not verified: a real local model server, model accuracy, and the target display
mapping. Merge into the live project waits for the user decision.

## Amendment 2026-11-08: holo2 family

Scope: implement the lead-supplied H Company cookbook contract for optional
`holo2`. Keep `qwen3-vl` as the default and `holo1.5` evaluation-only. Change only
the grounding client/tests, this record, the operator guide and MCP family help.
Use synthetic images and fake transports only; no network, services, capture,
input, credential reads or model downloads/evaluation are authorized.

- [x] H01 RED: pin Holo2 configuration, exact cookbook prompt/schema, embedded
  unresized PNG and both disabled-thinking template options.
- [x] H02 GREEN: accept the family and build its exact request without changing
  Qwen/Holo1.5 requests or defaults.
- [x] H03 RED: pin one integer x/y object normalized to inclusive 0..1000,
  original-image mapping, strict rejection, optional fence and exactly one
  leading thinking block.
- [x] H04 GREEN: implement the family-specific parser and preserve strict parsing
  for existing families.
- [x] H05: verify configured-client image preparation, metadata/privacy,
  loopback-only transport and deadlines with synthetic/fake regressions. Record
  existing passing behavior without unnecessary production changes.
- [x] H06: document the recommended Holo2-4B model/settings and alternatives;
  run focused tests and Ruff, inspect the diff and remove `.pt-tmp`.

### Initial inspection and baseline

Branch: `feat/holo2-grounding-family`; working tree initially clean. Global
`.codex` skills are policy-inaccessible. Applied the supplied Karpathy rules and
accessible `speckit-implement`, `tdd` and `verify-before-complete` guidance.
The lead's amendment governs its changes to the reviewed older spec/plan.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Exit 0: `95 passed, 228 subtests passed in 0.55s`.

### H01 — RED request/configuration

Added two Holo2 tests before production changes. The request assertion pins the
entire payload, including exact schema repr/whitespace, unchanged target, odd-size
PNG bytes and both false template options. Configuration stays optional/default-off.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp -k holo2 --tb=short
```

Exit 1: `2 failed, 95 deselected in 0.33s`. Request fails with
`ValueError: unsupported model family`; configured Holo2 is disabled with
`grounding_configuration_error`. Both failures are missing behavior, not tooling.

### H02 — GREEN request/configuration

Added only the family allow-list entry, the literal schema representation and
family-specific prompt/template options. Existing-family request behavior stays
unchanged. No resize rule was added for Holo2.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Exit 0: `97 passed, 228 subtests passed in 0.51s`.

### H03 — RED reply contract

Added normalized endpoints/corners/rounding/one-pixel tests, strict shape/type/bounds
cases, both optional fences and newline forms, one leading thinking block and
rejection of additional prose/blocks/fences. Existing families must stay strict.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'holo2 or thinking_block_tolerance' --tb=short
```

Exit 1: `49 failed, 77 passed, 95 deselected in 2.13s`. The 30 normalized-coordinate
and 18 accepted-envelope cases fail because Holo2 still uses the Holo1.5 shape or
has no thinking-block support. One invalid Holo1.5 `action` object is incorrectly
accepted for Holo2. The remaining rejection/request regressions already pass.

### H04 — GREEN reply contract

Added Holo2-only exact x/y keys, integer types and normalized coordinate space.
Strip at most one leading thinking block before the existing strict JSON/fence
parser. Extra prose/blocks/fences stay invalid; Qwen/Holo1.5 behavior is unchanged.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Exit 0: `221 passed, 228 subtests passed in 0.75s`.

### H05 — preserved safety and image preparation

Extended the fake-image/transport regressions to Holo2: original odd/tiny image
dimensions and exact pixels, metadata stripping, unchanged target bounds, sanitized
errors and raw-thinking/reply/image privacy, bounded/incomplete envelopes,
remaining deadlines, cancellation, slow I/O cleanup and numeric-loopback/proxy
behavior. These already pass through the shared implementation; no production
transport, timeout, privacy or image-preparation change was necessary.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
```

Exit 0: `246 passed, 228 subtests passed in 0.75s`.

### H06 — documentation, final verification and cleanup

Updated the operator guide and only the family-list help text in `mcp_server.py`.
Documented Holo2-4B (Apache 2.0), the lead-supplied synthetic benchmark and exact
tested 4 GB llama.cpp settings, slow GPU-memory overflow at 2048 image tokens,
Qwen3-VL-2B as the smaller alternative and Holo1.5 as evaluation-only. Clarified
normalized integer coordinates, original geometry, thinking/fence handling and
preserved default-off, deadline, privacy and loopback contracts.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_grounding_client.py tests/test_perception.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr' --tb=short
```

Exit 0: `591 passed, 1 deselected, 228 subtests passed in 9.87s`.
The deselected case is the real installed RapidOCR test. No failures, errors,
skips or warnings. All image/transport/device inputs in this scope are synthetic
or fake; no real model/server/hardware behavior was exercised.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/grounding_client.py tests/test_grounding_client.py agent_kit/mcp_server.py
git diff --check
```

Both exit 0: Ruff `All checks passed!`; diff check has no output.
Reviewed all changed Python and documentation diffs; changes are confined to the
five authorized files, including the optional MCP help line. Existing-family
requests/parsing, transport, image-preparation and deadline implementations are
preserved. No unrelated edits, dependency changes or generated artifacts remain.

Confirmed `.pt-tmp` resolves inside this workspace, then ran the required cleanup:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
Test-Path -LiteralPath .pt-tmp
```

Cleanup exit 0 with no output; verification exit 0, `False`.

Deviations: no implementation scope changes. Applied the supplied Karpathy rules
because global `.codex` skill files are policy-inaccessible. Existing shared
safety/image-preparation behavior already satisfied H05, so its new regression
cases passed immediately and required no additional production changes. Benchmark,
license and serving settings follow the lead's supplied evidence; no network
research or evaluation was authorized or performed.

Open questions: none for implementation. Stopped for Claude's amendment diff
review; no commit, app/server startup, background services, real capture/input,
credential access, external dispatch or model download occurred.
