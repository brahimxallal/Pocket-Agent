# Jev router implementation tasks

Keep the J5 measurements tied to their recorded image, device and model. The follow-up icon experiment was removed after the phone trial. Check the [retirement record](../pocket-upgrades/retired-icons-20261116.md) before reusing that path. L8 records the completed selection benchmark and the open live SEE workflow and autopilot input checks.

## J1 — client and evaluation (jx-client)

Assumptions: JSON/base64 is the default and only implemented upload format;
multipart is optional and is explicitly refused. Breaker failures count completed
logical asks (after the one allowed retry); request/error counters count individual
HTTP attempts. The shared Question contract requires at least two choice options;
the client additionally enforces the API maximum of 255. No shared types changed.
Only fake keys and synthetic images are used. No API evaluation is authorized or run.

### Test-first evidence

1. Added fake transport/clock/loopback server and client contract tests before
   `agent_kit/jev.py` existed. Command (PowerShell, repository root):

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_jev.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
   ```

   Result: `7 failed, 79 errors in 2.88s` (exit 1), all due to missing
   `agent_kit.jev`; pytest and Pillow were available. Replaced pytest's generated
   IDs for the deliberately oversized response fixture with short IDs to bound output.

2. Implemented the client, then reran the identical client command above.
   Result: `85 passed in 5.30s` (exit 0).

3. Added evaluator contract tests before `wireless_kvm/jev_eval.py` existed:

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_jev_eval.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
   ```

   Result: `9 errors in 0.30s` (exit 1), all due to missing
   `wireless_kvm.jev_eval`. Tests cover mandatory consent flags, aggregate
   arithmetic, redacted output, fake-transport execution, complete label validation
   and deterministic synthetic labels/pixels, including small icons.

4. Implemented the evaluator and reran the identical evaluator command above.
   Result: `9 passed in 1.10s` (exit 0).

5. Initial lint:

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/jev.py tests/fake_typesafe.py tests/test_jev.py wireless_kvm/jev_eval.py tests/test_jev_eval.py
   ```

   Result: `Found 1 error.` (exit 1): E741 on the synthetic label helper's `l`
   variable. Renamed the edges descriptively; no behavior change.

6. Combined J1 and existing agent-kit regression check:

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_jev.py tests/test_jev_eval.py tests/test_agent_kit.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
   ```

   Result: `122 passed, 19 subtests passed in 13.02s` (exit 0). Repeated the
   Ruff command from step 5: `All checks passed!` (exit 0).

7. Self-review added two regression tests before their fixes: bounded error
   bodies must retain HTTP status/retry semantics, and an untrusted model field
   must not echo the key into returned answers/status. The transport test also
   verifies certificate validation, hostname checking, connection closure and
   the 1 MiB read bound, without any socket connection.

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_jev.py -k 'oversized_error_body or echoed_key' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
   ```

   Red result: `2 failed, 85 deselected in 0.46s` (exit 1): oversized 429
   became `bad_response`, and an echoed key in the model was accepted. Fixed by
   applying the size rejection only to successful responses and rejecting a
   model string containing the configured key before returning/storing it.

8. Repeated step 7's exact targeted command after the fixes:
   `2 passed, 85 deselected in 0.37s` (exit 0).

9. Pre-follow-up regression command (same as step 6):

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_jev.py tests/test_jev_eval.py tests/test_agent_kit.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
   ```

   Result: `124 passed, 19 subtests passed in 13.41s` (exit 0).
   This includes all 96 J1 tests and the existing agent-kit regression suite.
   Repeated step 5's exact Ruff command: `All checks passed!` (exit 0).

10. Lead follow-up: accept either one raw non-comment key line, or a
    `TYPESAFE_API_KEY` assignment amid comments/blank lines/unrelated assignments.
    Optional matching quotes are removed. Empty or missing values raise
    `JevError("disabled", "Jev key not set")`. Only synthetic `.txt` fixtures
    were read; no real `.env` or `wireless.private` file was accessed.

    Added tests before implementing the parser:

    ```powershell
    & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_jev.py -k 'key_file_forms or missing_env_key_message' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
    ```

    Initial red: `14 failed, 1 passed, 87 deselected in 0.73s` (exit 1).
    Added a UTF-8 comment/unrelated-value fixture, since only the extracted key
    must be printable ASCII, and reran the same command:
    `15 failed, 1 passed, 87 deselected in 0.77s` (exit 1).
    Implemented one UTF-8(-BOM) read, exact assignment-name matching, quote
    stripping and the fixed empty-value error. Updated the original invalid-key
    test to check `code == "disabled"` instead of the superseded message.
    Green with the identical command:
    `16 passed, 87 deselected in 0.67s` (exit 0).

11. Final verification after the lead's key-format follow-up, using the exact
    combined command in step 9:
    `140 passed, 19 subtests passed in 14.03s` (exit 0).
    This covers 112 J1 cases and the existing agent-kit regression suite.
    Repeated step 5's exact Ruff command: `All checks passed!` (exit 0).

### Design and limits

- Strict JSON/base64 client, fresh image placeholders, baseline RGB JPEG with
  metadata discarded, crop coordinates mapped back to the full frame.
- One retry only for 429/503/529; response bytes are bounded, TLS verification
  stays on, errors contain fixed codes, and keys cannot be echoed in model/status.
- Breaker and counters share one lock; network requests run concurrently. One
  recovery probe is allowed, and stale requests cannot undo a newer open/latch.
- Evaluation calls injected/lazy U2/U1, records only indexes and scalar metrics,
  and prints only summary JSON. An uncertain SEE counts as incorrect, not skipped.
  Empty denominators/latency populations are null; latency percentiles use linear
  interpolation at `(n-1)*q` across targets, absent checks and SEE checks.
- Synthetic set: 12 invented scenes (3 OS styles x 2 themes x 2 resolutions),
  each with buttons, menu, dialog, text field and a 16/20/24-pixel icon. PNG files
  and adjacent labels are deterministic for a seed (default 0).

Optional multipart is deliberately skipped and `multipart=True` is refused;
JSON/base64 is fully covered. The evaluator's normal defaults require J2's
`agent_kit.vision` at integration time; offline tests inject the fixed interface.
No real API request, real screen capture, device input or external service was used.
Required skills under `.codex` were unreadable under the active deny policy;
the brief's explicit Karpathy rules were applied directly. No other track's
files or the fixed `jev_types.py` were changed. No open contract questions.

### Operator commands — only after specific route approval

Do not run these as implementation verification. First merge J2's vision module.
The operator must set `JEV_KEY_FILE` to their existing local key-file path (the
environment variable contains a path, never the key). Run from the integrated
repository root. Both commands generate entirely synthetic input before upload.
No real-screen dataset has been authorized by this work.
The client accepts the lead's `.env`-style key file as well as a raw key file;
these commands do not require a separate plaintext copy of the key.

Phone / Termux:

```sh
python -B -m wireless_kvm.jev_eval --key-file "$JEV_KEY_FILE" --send-screens --synthetic .tmp/jev-eval/synthetic-phone --out .tmp/jev-eval/phone-synthetic.json
```

PC / PowerShell:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m wireless_kvm.jev_eval --key-file "$env:JEV_KEY_FILE" --send-screens --synthetic .tmp/jev-eval/synthetic-pc --out .tmp/jev-eval/pc-synthetic.json
```

### Cleanup and handoff

Remove only generated pytest scratch using the required interpreter:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c 'import shutil; shutil.rmtree(".pt-tmp", ignore_errors=True)'
```

Cleanup returned exit 0 with no output; `Test-Path -LiteralPath .pt-tmp`
returned `False`. No scratch or generated image dataset remains.

Attempted `git add --intent-to-add -- agent_kit/jev.py tests/fake_typesafe.py tests/test_jev.py wireless_kvm/jev_eval.py tests/test_jev_eval.py specs/jev-router/tasks.md`
solely to make the new-file diff visible for review. It returned exit 1:
`fatal: Unable to create .../.git/index.lock: Permission denied`.
No escalation was requested and nothing is staged or committed. All six owned
files remain untracked; plain `git diff --stat` consequently has no output.
The lead can add them locally for a normal diff. Per-file `git diff --no-index
--stat -- NUL <file>` provides review statistics without writing the index.

# Implementation evidence

## J2 — engine SEE checkpoints and targets (jx-engine)

Scope: only the J2 files from the assignment; no network, devices, runtime data,
services, delegation or commits. Fake Askers and synthetic frames only. The fixed
`jev_types.py` interface is unchanged. Skill files outside this folder cannot be
read under the assignment's access limit; the supplied Karpathy rules apply.

All commands run from this checkout. Interpreter: `C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe`.

- J2.1 RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  — **27 failed in 0.43s**, all because `agent_kit.vision` did not exist (the requested implementation was missing; pytest and Pillow worked).
- J2.1 GREEN: same exact command after adding the pure policy module — **27 passed in 0.22s**.
  Covers ordered refusal gates, inclusive boundaries, confidence floor raise,
  1/2 request counts, refinement geometry and bounds, full-frame centres, region
  crops, abstain-first choices, frozen results and unchanged JevError propagation.

- J2.2 RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_script.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  — **11 failed, 119 passed in 0.81s**. Failures show SEE targets/conditions are not parsed and alternative errors are not specific; tools work.
- J2.2 GREEN: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_script.py tests/test_workflow.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  — **169 passed, 5 skipped in 2.74s**. SEE uses the existing frozen patterns field with one literal; no new field changes old canonical JSON. Existing workflow tests are unchanged.

- J2.3 RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  — **50 failed, 57 passed in 1.78s**, because Engine did not accept vision/thresholds. Existing OCR and disabled-vision cases passed.
- J2.3 GREEN: same exact command after engine integration — **107 passed in 0.45s**.
  Includes polling/final look, settle waits, cancellation (including before crop
  refinement), same-frame clicks, every refusal/error code, held-key release,
  no OCR on SEE failure, existing-detection failure text, baseline updates,
  operator thresholds, prevalidation and epoch/source binding.
- Initial lint: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/vision.py agent_kit/script.py agent_kit/engine.py tests/test_vision.py tests/test_script.py tests/test_engine.py`
  — **All checks passed!** (exit 0).

- J2.4: added the optional SEE syntax, decisions/thresholds, startup opt-in,
  two-sentence privacy note and spec link to `docs/pocket-engine.md`; READ and
  exact typing verification remain OCR. Documentation reviewed against the spec.
- Affected regression suite: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py tests/test_script.py tests/test_engine.py tests/test_workflow.py tests/test_perception_cache.py tests/test_perception.py tests/test_agentic_timings.py tests/test_agentic_server.py tests/test_agentic_engine.py tests/test_wireless_agent.py tests/test_action_safety.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  — **1392 passed, 5 skipped in 37.09s** (exit 0).
  Scope includes every existing test file found referencing Engine/script plus
  policy tests. No full unrelated hardware suite or live acceptance was run.
- Final lint: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/vision.py agent_kit/script.py agent_kit/engine.py tests/test_vision.py tests/test_script.py tests/test_engine.py`
  — **All checks passed!** (exit 0).
- `git -c core.excludesFile= diff --check` — no output, exit 0.
  Existing files retain their working-tree CRLF endings; new files use LF.
  The empty Git exclude override avoids an inaccessible user-wide ignore file.

Design: a pure policy module depends only on Asker/shared types; frozen SEE AST
values reuse the existing patterns field and preserve old canonical JSON; engine
request guards check cancellation before/after each ask, including refinement;
SEE polling always captures a fresh frame and keeps text's final look/settle;
Jev errors use the existing failure/release path without OCR fallback.

No feature deviations. Refinement crops use the full frame and clamp to frame
size when it is smaller than 280 pixels. No interface changes or open questions.
No commit was created; lead review/server wiring/live evaluation remain external
track work, not J2 acceptance claims.

- Cleanup: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c 'import shutil; shutil.rmtree(".pt-tmp", ignore_errors=True)'`
  — exit 0. A subsequent interpreter assertion confirmed **.pt-tmp removed**.
- Final `git -c core.excludesFile= status --short` contains only the eight J2
  files (five modified and three untracked); branch is `jx-engine`.
  `git -c core.excludesFile= diff --stat`: **5 files changed, 361 insertions(+),
  17 deletions(-)**; Git's ordinary stat excludes the three untracked new files.

## J3 — autopilot and server wiring (jx-pilot)

Implemented locally, uncommitted, 2026-11-13. Only J3-owned files changed.
No network requests, real screen capture, device input, background services,
credentials or runtime data were used. Tests use synthetic images and injected
clients/transports; existing loopback test fixtures remain local.

- [x] J3.1: Validate complete goal/plan before I/O; reuse script secret, layout
  and key checks. Settle through metadata, ask once per step with abstaining
  options first, apply every U3 gate, compile input with the selected profile,
  verify delivery and CRC change, stop without replay. Propose mode sends nothing.
- [x] J3.2: Startup-only flags, paired screen-send acknowledgement, bounded
  values, sanitized errors and lazy injectable client factory. Add status.jev,
  goal/plan selector, process admission and a single private audit row. Review
  proposals become normal, exact act approvals; consuming one never asks again.
- [x] J3.3: Document flags, privacy, hand-back behavior, authority limits and SEE
  grammar. Update the exact language and status snapshots.
- [x] Verify affected tests, Ruff, whitespace, existing line endings and docs JSON.
- [x] Delete .pt-tmp using the specified interpreter after verification.

Design and merge notes:

1. Autopilot uses only jev_types and public client APIs. The shared interface,
   engine.py, script.py, vision.py and jev.py are untouched. Reference rules carry
   an MIT attribution comment.
2. Review captures one registered full-scene PNG through a small client adapter;
   this keeps the normal act observation registry and exact-byte revalidation.
   The proposal and returned act arguments identify the same frame. No OCR or
   second perception request is needed for a proposal.
3. The specification explicitly hands back [ctrl+s] despite the whole-word
   consequential list not matching it. The implementation also guards this combo
   and its control/cmd/meta aliases. Small targets hand back without refinement,
   as the J3 brief specifies.
4. Audit script_sha256 hashes canonical goal+plan+profile+control_epoch, with no
   goal/plan text in the audit. Existing immutable audit counts are requested
   upper bounds (max_steps); returned inputs/reports are actual dispatch counts.
   If actual executed counts must be stored in that row, the lead must extend
   action_safety.py's finalization API, which is outside J3 ownership.
5. _make_jev currently expects JevClient(key_file=..., send_screens=True,
   url=..., timeout_ms=...). J1's concrete constructor is not present on this
   track; the lead must confirm that constructor when merging. Engine(...)
   construction is intentionally unchanged: the lead wires vision=self.jev and
   thresholds=self.jev_thresholds after merging J2.

Required .codex skills could not be loaded: the active filesystem policy denies
that tree, and this brief prohibits outside reads. The supplied Karpathy rules
were applied directly. No extra permissions or agents were requested.

Exact command/result record (PowerShell, from this checkout):

1. Autopilot red, before implementation: assertions report missing autopilot
   behavior; pytest and dependencies ran successfully.

   `& "C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe" -B -m pytest tests/test_autopilot.py -q -p no:cacheprovider --basetemp=.pt-tmp`

   Footer: `31 failed in 0.69s` (exit 1).

2. Autopilot green after implementation:

   `& "C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe" -B -m pytest tests/test_autopilot.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`

   Footer: `31 passed in 0.28s` (exit 0).

3. Server wiring red, before implementation: unknown Jev flags, missing server
   parameters/selector/schema and missing SEE description.

   `& "C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe" -B -m pytest tests/test_agentic_engine.py -k jev -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`

   Footer: `17 failed, 77 deselected in 1.77s` (exit 1).
   First implementation run: `3 failed, 14 passed, 77 deselected in 2.88s`:
   the review wrapper treated the internal handler content list as a public
   response dict. Corrected it to use the handler's structured payload.
   Green rerun of the same command: `17 passed, 77 deselected in 2.71s` (exit 0).

4. First affected-suite run, before updating contractual snapshots:

   `& "C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe" -B -m pytest tests/test_autopilot.py tests/test_agentic_engine.py tests/test_agentic_server.py tests/test_mcp_v2.py tests/test_mcp_native_startup.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`

   Footer: `3 failed, 804 passed in 30.87s` (exit 1). Failures were the old exact
   run description and two old status-key snapshots. Updated those expectations
   to include the specified SEE/goal form and status.jev.

5. Additional regression coverage: invalid goals/limits before I/O, newer-frame
   settling deadline, whole-word matching, Pause during perception, changed
   review plan/profile/epoch/screen, and audit begin/finalize failures.

   `& "C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe" -B -m pytest tests/test_autopilot.py tests/test_agentic_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`

   Footer: `141 passed in 14.52s` (exit 0).

6. Sanitized factory failure red/green: a fake constructor raised an OSError
   containing an obviously fake sensitive file label. The red run exposed that
   exception instead of a flag-only error. Wrapped initialization failures.

   `& "C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe" -B -m pytest tests/test_agentic_engine.py -k jev_factory_failure -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`

   Red footer: `1 failed, 101 deselected in 0.53s` (exit 1).
   Green footer: `1 passed, 101 deselected in 0.31s` (exit 0).

7. Final affected-suite verification, including the original script/engine,
   driver, client, approval and wireless adapter tests:

   `& "C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe" -B -m pytest tests/test_autopilot.py tests/test_agentic_engine.py tests/test_agentic_server.py tests/test_mcp_v2.py tests/test_mcp_native_startup.py tests/test_engine.py tests/test_script.py tests/test_driver.py tests/test_agent_kit.py tests/test_action_safety.py tests/test_wireless_agent.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`

   Footer: `1297 passed, 19 subtests passed in 49.71s` (exit 0).

8. Ruff initial run (same list below without tests/test_agentic_server.py):
   one F401 unused math import in autopilot.py; removed the import. Final command:

   `& "C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe" -B -m ruff check agent_kit/autopilot.py agent_kit/agentic_server.py agent_kit/mcp_server.py tests/test_autopilot.py tests/test_agentic_engine.py tests/test_agentic_server.py`

   Output: `All checks passed!` (exit 0).

9. `git diff --check`: no output (exit 0). An interpreter-only local check
   confirmed zero bare LF in each existing modified file (CRLF preserved), and
   parsed the new documentation JSON successfully. New Python files use LF.

10. Scratch cleanup (after all pytest commands):

    `& "C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe" -B -c 'import shutil; shutil.rmtree(".pt-tmp", ignore_errors=True)'`

    No output, exit 0. No commit or staging performed.

11. Final metadata edge case, red/green: the first post-input metadata may already
    be a changed frame. Accept it immediately when its ID is newer than the
    captured frame; do not require yet another metadata ID. Older frames never
    establish a change.

    `& "C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe" -B -m pytest tests/test_autopilot.py -k first_metadata -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`

    Red footer: `1 failed, 40 deselected in 0.31s` (exit 1).
    Green footer: `1 passed, 40 deselected in 0.24s` (exit 0).
    Reran the exact full command from step 7 after the fix:
    `1298 passed, 19 subtests passed in 48.00s` (exit 0).
    Reran the exact Ruff command from step 8: `All checks passed!` (exit 0).
    Repeated the cleanup command from step 10 after this last test run:
    no output, exit 0. Final `git diff --check`: no output, exit 0.

## Track C1 — repository cleanup (jx-clean, 2026-11-13)

Scope: behavior-preserving cleanup only. No J-track files, firmware sources,
workflows, historical specs or runtime/credential contents changed. No network,
capture, input, application startup, other agents, commits or downloads used.
The installed Karpathy skill is inaccessible under this task's path restriction;
the supplied principles were applied directly. No outside project/skill files
were read; only the assigned external interpreter and its installed packages ran.

### C1.1 Read-only inventory (completed before implementation)

Read in order: `AGENTS.md`, `.specify/memory/constitution.md`,
`specs/jev-router/spec.md`, `agent_kit/jev_types.py`, then `.gitignore` and the
relevant tracked sources, launchers, manifests and documentation. There is no
`pyproject.toml`; the attempted read reported that missing path. Initial working
tree was clean, branch `jx-clean`.

The inventory used `git ls-files -z`, standard-library `ast.parse` and text-token
reference searches over 306 tracked text files, including 142 Python/PYW files.
The search included tests, examples, docs, launchers, requirements, tool/server
registration code, historical specs/plans and generated skill metadata. Runtime
and credential paths were excluded. Package modules were checked for references
to their basename outside their own file; top-level definitions were checked for
all token occurrences, including their own definition. These conservative checks
identify candidates, not proof that a public API can be removed.

| Category / candidate | Evidence / search | Decision |
| --- | --- | --- |
| Dead modules in `agent_kit`, `wireless_kvm`, `kvm` | AST parses plus external token-reference index: **zero** modules without references. Documented `python -m` entry points, launchers and registration count as references. Package `__init__` files are retained. | No deletion proven safe. |
| Unreferenced top-level functions/classes | Whole-corpus definition-token count returned only `agent_kit/jev_types.py:172` `Thresholds`. | Protected J interface, reserved for the concurrent feature; do not change. |
| Identical helpers | AST body equality ignoring docstrings found the three-line exception constructors at `agent_kit/perception.py:30`, `agent_kit/visual_worker.py:26`, `kvm/link.py:39`. Each sets `code` and calls its exception superclass. No identical function with at least four body statements was found. A same-name near-duplicate scan using `SequenceMatcher` on indented AST lines, 5–151 source lines and similarity at least 0.92, returned no further candidates. | List only; these represent distinct exception types and need no shared abstraction. |
| Active supervision documentation | Search command below; `kvm/config.py:137` removes the retired key; current `docs/computer-use.md:16` and `AGENTS.md:92` agree. Phone-controller startup-pause statements concern the separate phone server. Historical supervision verification already has a removal notice. | No verified active contradiction to fix. Historical counts/claims retained. |
| Broken relative Markdown links | Inline-link parser resolves URL-decoded relative targets against each document; skips anchors, URLs and absolute paths. **Zero missing Markdown-file targets**, including README/AGENTS table rows. **24 missing local runtime-evidence targets**, listed below. | No replacement target established; preserve historical evidence references and protected J docs. Runtime contents not read. |
| Documents with no inbound Markdown links | Same link graph; candidates and byte sizes listed below. Lack of a Markdown link does not establish lack of use. | Retain notices, tooling metadata, plans and historical reports. |
| Tracked generated files | `git ls-files -z` filtered for path components `__pycache__`, `.pytest_cache`, `.ruff_cache`, `.test-temp`, `.pytest-tmp-*`, `.pt-tmp`, `.pio`, `managed_components`, `build`, and suffixes `.pyc`, `.pyo`, `.elf`, `.bin`, `.map`, `.o`: **zero** tracked candidates. | Nothing to untrack/delete. |
| Missing ignore rules | NUL-delimited `git check-ignore --no-index -z --stdin` probe below: **2/9** generated paths ignored before change. Existing recursive `__pycache__` and `.pio` rules work. Root Ruff cache has a tool-created self-ignore, but nested Ruff caches lack project coverage. | Add seven narrowly scoped rules; keep existing specific generated-component rules. |

Exact supervision search (exit 0; matching paths/lines summarized above):

```powershell
rg -n --glob '*.md' --glob '*.py' --glob '*.pyw' --glob '*.bat' --glob '*.ps1' --glob '*.sh' --glob '!docs/research/**' --glob '!_ref/**' --glob '!logs/**' --glob '!runs/**' --glob '!backups/**' --glob '!.tools/**' --glob '!.tmp/**' --glob '!.venv*/**' 'supervised_mode|starts paused|start paused|startup.pause|startup pause' README.md AGENTS.md docs agent_kit kvm wireless_kvm tests examples LocalKVM.pyw
```

Startup cross-check: `rg -n 'paused|pause\(' agent_kit/agentic_server.py
agent_kit/wireless_client.py wireless_kvm/termux/pocket-agent.sh kvm/link.py`
returned `kvm/link.py:188` (`agent_paused = False`) and
`agent_kit/wireless_client.py:57` (`_paused = True`), confirming that the two
documented startup states refer to different implementations.

Exact inventory summary command (rerun after the edit, same tracked corpus;
the initial detailed scan produced the candidate tables above):

```powershell
@'
import ast, collections, pathlib, re, subprocess, urllib.parse
paths = subprocess.check_output(['git', 'ls-files', '-z']).decode().split('\0')
def safe(p):
    return not (set(pathlib.PurePosixPath(p).parts) & {'logs', 'runs', 'backups', '.tools', '.tmp', '_ref', '.git', '__pycache__'} or pathlib.Path(p).name in {'config.json', 'state.json', 'agent-token', 'wireless.private', '.env'} or p.endswith(('.key', '.pem', '.private', '.env', '.local.h')) or pathlib.Path(p).name.startswith('platformio_override'))
texts = {p: pathlib.Path(p).read_text(encoding='utf-8-sig', errors='replace') for p in paths if p and safe(p) and pathlib.Path(p).suffix.lower() in {'.py', '.pyw', '.md', '.txt', '.toml', '.cfg', '.ini', '.bat', '.ps1', '.sh', '.yaml', '.yml', '.json', '.html', '.js', '.ts'}}
trees = {p: ast.parse(t, filename=p) for p, t in texts.items() if p.endswith(('.py', '.pyw'))}
index = collections.defaultdict(collections.Counter)
for p, t in texts.items():
    for word, count in collections.Counter(re.findall(r'\b\w+\b', t)).items(): index[word][p] = count
modules, definitions = [], []
for p, tree in trees.items():
    if not p.startswith(('agent_kit/', 'wireless_kvm/', 'kvm/')): continue
    if not p.endswith('__init__.py') and not (set(index[pathlib.Path(p).stem]) - {p}): modules.append(p)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and sum(index[node.name].values()) == 1: definitions.append(f'{p}:{node.lineno} {node.name}')
missing, linked = [], set()
for p, t in texts.items():
    if not p.endswith('.md'): continue
    for match in re.finditer(r'(?<!!)\[[^\]\n]*\]\((<[^>]+>|[^\s)]+)(?:\s+[^)]*)?\)', t):
        target = match.group(1).strip('<>')
        if re.match(r'^[a-zA-Z][\w+.-]*:', target) or target.startswith(('#', '/', '\\')): continue
        target = urllib.parse.unquote(target.split('#')[0].split('?')[0])
        if not target: continue
        dest = pathlib.Path(p).parent / target
        linked.add(dest.resolve())
        if not dest.exists(): missing.append((p, target))
generated = [p for p in paths if p and re.search(r'(^|/)(__pycache__|\.pytest_cache|\.ruff_cache|\.test-temp|\.pytest-tmp-[^/]*|\.pt-tmp|\.pio|managed_components|build)(/|$)|\.(pyc|pyo|elf|bin|map|o)$', p)]
print(f'Corpus: {len(texts)} text files; {len(trees)} Python files')
print('Module candidates:', modules)
print('Definition candidates:', definitions)
print(f'Missing local links: {len(missing)}; missing Markdown targets: {sum(target.endswith(".md") for _, target in missing)}')
print('Markdown files with no inbound Markdown link:', sum(p.endswith('.md') and pathlib.Path(p).resolve() not in linked for p in texts))
print('Tracked generated candidates:', generated)
'@ | & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -
```

Exit 0, actual output:

```text
Corpus: 306 text files; 142 Python files
Module candidates: []
Definition candidates: ['agent_kit/jev_types.py:172 Thresholds']
Missing local links: 24; missing Markdown targets: 0
Markdown files with no inbound Markdown link: 42
Tracked generated candidates: []
```

#### For the operator to decide (retained)

Missing runtime evidence is not bundled with this clone; artifact sizes are
unknown because runtime paths are out of scope. No attempt was made to recover,
read, rewrite or delete those artifacts. Document sizes below describe only the
tracked Markdown files.

| Document (bytes) | Missing relative targets under `../runs/` |
| --- | --- |
| `docs/agentic-mcp.md` (54,022; protected J3 file) | `agentic-mcp-upgrade/synthetic-som.png` |
| `docs/firmware-ota-20261103.md` (2,355) | `firmware-ota-20261103/result.json` |
| `docs/verification-computer-use.md` (8,521) | `verification-20261103-python.xml`; `capture-ui-synthetic/fake-esp32`; `capture-ui-synthetic/synthetic-benchmark.json`; `capture-ui-synthetic/synthetic-benchmark-sequential-before-fix.json`; `verification-20261103-source.json` |
| `docs/verification-firmware-20261103.md` (4,712) | `verification-firmware-20261103.json`; `verification-firmware-20261103-python.xml` |
| `docs/verification-host-fixes.md` (8,959) | `verification-host-fixes-20261103-python.xml`; `verification-host-fixes-20261103-mcp.json`; `verification-host-fixes-20261103-live-before.json`; `capture-encoding-synthetic/encoding-benchmark.json`; `host-fixes-ui-synthetic/synthetic-benchmark.json`; `capture-encoding-synthetic/rejected-candidate.diff`; `verification-host-fixes-20261103-backups.json` |
| `docs/verification-native-pacing-20261103.md` (5,057) | `latency-20261103/native-acceptance.json`; `latency-20261103/benchmark_native_acceptance.py`; `latency-20261103/native-wait-probe.json`; `latency-20261103/verification.json` |
| `docs/verification-remove-supervision.md` (4,206) | `verification-remove-supervision-20261103-python.xml`; `verification-remove-supervision-20261103-source.json`; `verification-remove-supervision-20261103-runtime.json` |
| `docs/verification-source-freshness-20261103.md` (4,453) | `verification-freshness-python.xml` |

Unlinked documents (sizes in bytes; filenames relative to the shown directory):

| Directory | Candidates and sizes | Why retained |
| --- | --- | --- |
| `.agents/skills/` | `speckit-analyze/SKILL.md` 12,294; `speckit-checklist/SKILL.md` 23,040; `speckit-clarify/SKILL.md` 19,998; `speckit-constitution/SKILL.md` 1,587; `speckit-converge/SKILL.md` 13,738; `speckit-implement/SKILL.md` 888; `speckit-plan/SKILL.md` 672; `speckit-specify/SKILL.md` 829; `speckit-tasks/SKILL.md` 808 | Discovered by tooling rather than Markdown navigation; managed files. |
| `.specify/presets/lean/` | `README.md` 1,486; `commands/speckit.constitution.md` 1,400; `commands/speckit.implement.md` 696; `commands/speckit.plan.md` 490; `commands/speckit.specify.md` 641; `commands/speckit.tasks.md` 624 | Tooling presets. |
| `.specify/templates/` | `checklist-template.md` 2,078; `constitution-template.md` 2,396; `plan-template.md` 3,795; `spec-template.md` 4,687; `tasks-template.md` 9,423 | Tooling templates. |
| `agent_kit/` | `grounding-NOTICE.md` 4,825; `overlay-review-NOTICE.md` 1,104 | Legal attribution notices. |
| `docs/plan/` | `task_list.md` 2,313 | Historical planning record. |
| `docs/superpowers/plans/` | `2026-11-03-localkvm-firmware.md` 2,753; `2026-11-03-remote-mcp.md` 2,634; `2026-11-03-remove-supervision.md` 2,832; `2026-11-04-wireless-kvm.md` 2,638; `2026-11-11-performance-upgrade.md` 4,434; `2026-11-11-system-correction.md` 7,595; `2026-11-11-wireless-agent-integration.md` 6,977 | Historical plans, not unused implementation. |
| `docs/` | `verification-firmware-20261103.md` 4,712; `verification-remote-mcp-20261103.md` 2,871; `verification-source-freshness-20261103.md` 4,453; `wireless-evals.md` 2,348; `wireless-verification-20261104.md` 6,675 | Verification history and evaluation procedures; not safe to delete based on graph alone. |
| `specs/agentic-mcp-upgrade/` | `plan.md` 2,557; `spec.md` 4,563; `tasks.md` 749 | Protected feature history. |
| `specs/jev-router/` | `spec.md` 11,734 | Current shared contract, protected. |
| Other `specs/` | `pocket-speed/plan.md` 6,252; `pocket-standalone/plan.md` 3,297; `visual-grounding-marks/tasks.md` 46,130 | Protected feature history. |

### C1.2 Test-first safe changes

No application behavior changed and no tests were deleted. The only
implementation edit is `.gitignore`: recursive ignores for `.pytest_cache`,
`.ruff_cache`, `.test-temp`, `.pytest-tmp-*`, `.pt-tmp`, plus generated
`firmware/*/managed_components` and `firmware/*/build` directories. Source files
and packaged binary assets do not get blanket extension ignores. Preserve the
existing CRLF line endings.

Exact red/green probe command (PowerShell, from repository root):

```powershell
@'
import subprocess
paths = ['.pytest_cache/C1-probe', 'nested/.ruff_cache/C1-probe', '.test-temp/C1-probe', '.pytest-tmp-c1/C1-probe', '.pt-tmp/C1-probe', 'tests/__pycache__/C1-probe.pyc', 'firmware/c1-probe/.pio/C1-probe.bin', 'firmware/c1-probe/managed_components/C1-probe', 'firmware/c1-probe/build/C1-probe.elf']
result = subprocess.run(['git', 'check-ignore', '--no-index', '-z', '--stdin'], input=b'\0'.join(path.encode() for path in paths)+b'\0', capture_output=True)
assert result.returncode in (0, 1), result.stderr
ignored = {path.decode() for path in result.stdout.split(b'\0') if path}
missing = [path for path in paths if path not in ignored]
print(f'{len(ignored)}/{len(paths)} generated paths ignored; missing: {missing}')
assert not missing, 'generated paths must be ignored'
'@ | & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -
```

RED, before `.gitignore` edit, exit 1:

```text
2/9 generated paths ignored; missing: ['.pytest_cache/C1-probe', 'nested/.ruff_cache/C1-probe', '.test-temp/C1-probe', '.pytest-tmp-c1/C1-probe', '.pt-tmp/C1-probe', 'firmware/c1-probe/managed_components/C1-probe', 'firmware/c1-probe/build/C1-probe.elf']
AssertionError: generated paths must be ignored
```

Earlier exploratory probes were corrected before implementation: newline text
input included CR on Windows, so NUL-separated binary input was substituted;
the root Ruff cache self-ignores, so the Ruff probe uses an absent nested folder.
The final red probe above fails for missing project ignore rules, not tooling.

Implementation applied only to `.gitignore` after the inventory above: seven
patterns added, existing CRLF verified and retained. The exact edit command was:

```powershell
@'
from pathlib import Path
p = Path('.gitignore')
data = p.read_bytes()
assert b'\r\n' in data and data.replace(b'\r\n', b'').count(b'\n') == 0
addition = b'\r\n# Generated test/lint caches and temporary verification directories.\r\n**/.pytest_cache/\r\n**/.ruff_cache/\r\n**/.test-temp/\r\n**/.pytest-tmp-*/\r\n**/.pt-tmp/\r\n\r\n# ESP-IDF dependencies and build products for any firmware target.\r\n/firmware/*/managed_components/\r\n/firmware/*/build/\r\n'
p.write_bytes(data + addition)
print('.gitignore: seven generated-directory patterns added; CRLF preserved')
'@ | & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -
```

Exit 0: `.gitignore: seven generated-directory patterns added; CRLF preserved`.

GREEN, same NUL-delimited probe after the edit, exit 0:

```text
9/9 generated paths ignored; missing: []
```

### C1.3 Full verification

Before any implementation change:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/ -q -p no:cacheprovider --basetemp=.pt-tmp
```

Exit 0, actual footer:

```text
4486 passed, 19 skipped, 260 subtests passed in 145.02s (0:02:25)
```

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit wireless_kvm kvm tests examples
```

Exit 0, actual footer:

```text
All checks passed!
```

After implementation, the exact same full-suite command above returned exit 0:

```text
4486 passed, 19 skipped, 260 subtests passed in 133.58s (0:02:13)
```

After implementation, the exact same full-package Ruff command above returned
exit 0:

```text
All checks passed!
```

Passed/skipped/subtest counts are unchanged. No tests were added or removed.
Cleanup uses the assigned interpreter, not `Remove-Item`:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c 'import shutil; shutil.rmtree(".pt-tmp", ignore_errors=True)'
```

Cleanup returned exit 0 with no output. `.pt-tmp` was first verified to resolve
to the expected direct child of this workspace and not to be a symlink.

Final supplementary verification command:

```powershell
@'
import pathlib, subprocess
paths = ['.gitignore', 'README.md', 'agent_kit/wireless_client.py', 'tests/test_agent_kit.py', 'firmware/esp32s3_capture/CMakeLists.txt', 'firmware/esp32s3_hid/src/main.cpp', 'requirements-agentic-lock.txt', 'specs/jev-router/tasks.md']
result = subprocess.run(['git', 'check-ignore', '--no-index', '-z', '--stdin'], input=b'\0'.join(path.encode() for path in paths)+b'\0', capture_output=True)
assert result.returncode == 1 and not result.stdout, result.stdout
raw = pathlib.Path('.gitignore').read_bytes()
assert raw.count(b'\r\n') and b'\n' not in raw.replace(b'\r\n', b'')
assert raw.count(b'\r\n') == 33
scratch = pathlib.Path('.pt-tmp')
assert scratch.resolve() == pathlib.Path.cwd() / '.pt-tmp' and not scratch.is_symlink()
print('8/8 source/manifest paths remain visible; .gitignore has 33 CRLF lines; .pt-tmp cleanup target verified inside workspace')
'@ | & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -
```

Exit 0, actual output:

```text
8/8 source/manifest paths remain visible; .gitignore has 33 CRLF lines; .pt-tmp cleanup target verified inside workspace
```

`git diff --check` returned exit 0 with no output. `git diff -- .gitignore`
showed only the 11 appended lines (seven patterns and explanatory spacing/comments).

Status: C1.1–C1.3 complete. Changes are limited to `.gitignore` and this C1 task
section. No commits. No Python or documentation deletion/change was justified by
the inventory; uncertain items remain listed above. No reference code was ported.
Open operator decision: whether to retain the historical local-artifact links or
establish an approved repository-backed evidence index; no runtime-data access is
needed for the completed cleanup.

## Lead: review, integration and project cleanup (2026-11-13)

- [x] L1 Reviewed J1 (client), J2 (vision, engine, grammar), J3 (autopilot, server)
  and C1 (cleanup) diffs: TLS verification, key handling, strict validation,
  gates, approvals, budget and audit. No defects inside the tracks.
- [x] L2 Integration defects found at merge, test first:
  `_make_jev` passed a `send_screens` argument the client does not have, so
  enabling Jev always failed; the engine was never given the Jev asker, so SEE
  lines would always be refused. RED: `2 failed, 102 deselected`; GREEN:
  `2 passed, 102 deselected` (tests/test_agentic_engine.py).
- [x] L3 Phone bundle: the merged tests import test_autopilot.py; the bundle's
  test list now includes test_autopilot.py, test_vision.py, test_jev.py and
  fake_typesafe.py. RED `1 failed, 12 passed, 2 skipped`; GREEN `13 passed, 2 skipped`.
- [x] L4 Full suite on the merged branch: `4763 passed, 19 skipped, 260 subtests
  passed in 145.92s`; Ruff clean on agent_kit, wireless_kvm, kvm, tests, examples.
- [x] L5 Live folder cleanup (the operator: "clean everything unused"): caches,
  `artifacts/redmi-root` (public downloads), firmware `.pio` and
  `managed_components` deleted; `backups/` and `workstation-upgrade/` moved to
  `Documents\LocalKVM-archive\project-cleanup-2026-11-13\` (private: holds
  configuration and token copies). 692 MB to 72 MB, excluding venv, tools and tmp.
  AGENTS.md, the constitution and two guides updated for the moved folders.
- [x] L6 the operator's Jev authorization recorded in AGENTS.md and the spec; key
  placeholder created at `wireless.private/jev.env` (not read afterwards).
- [x] L7 Key provisioning and PC synthetic real-API evaluation completed by
  Claude on 2026-11-13; see the real-API measurements below. Key contents
  were not read by Codex. Keep the measured 0.85 verification threshold.
- [ ] L8 Real-frame PC/phone J5 selection benchmark completed below; live
  SEE workflow and autopilot input acceptance remain pending an idle target.
  Fresh frames are available now; no power-cycle action was performed here.
- [x] L9 Termux paired Jev options implemented, tested and installed; existing
  Windows AgentArguments forwarding documented. Phone deliberately restarted
  with Jev enabled, paused, autonomy off and zero admitted actions (2026-11-13).


## J4 — verify every Jev click point (jx-verify)

Only J4-owned files; no network, services, devices, captures, credentials or
other agents. The fixed `jev_types.py` is unchanged. Required external skill
files are denied; the supplied Karpathy rules are applied directly. Existing
CRLF line endings are retained. For frames smaller than 360 x 280, verification
uses the available frame dimensions; boundary points clamp to the last pixel.
No reference code was ported.

### J4.1 — locator (test first)

Command (RED and GREEN):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py -q -p no:cacheprovider --basetemp=.pt-tmp`

- RED, exit 1: `22 failed, 16 passed in 0.52s`. Missing `verify_point`,
  missing `verification` and unchanged 1/2-request acceptance caused failures;
  pytest and Pillow worked.
- GREEN, exit 0: `38 passed in 0.27s`. Exact wording, crop bounds/size,
  ring/crosshair geometry, immutable frame/result, threshold boundary and
  override, verification failure/error, gate order and 2/3 request counts.


### J4.2 — autopilot (test first)

Command (RED and GREEN):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_autopilot.py -q -p no:cacheprovider --basetemp=.pt-tmp`

- RED, exit 1: `5 failed, 43 passed in 0.50s`. Clicks execute/propose without
  requesting verification; a verification-error case reaches input admission.
- GREEN, exit 0: `48 passed in 0.37s`. Both modes verify after the existing
  gates; refusal, timeout and cancellation send nothing. Executed rows record
  `verification` and `verification_ms`; TYPE/KEY make no additional request.


### J4.3 — evaluator (test first)

Command (RED and GREEN):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_jev_eval.py -q -p no:cacheprovider --basetemp=.pt-tmp`

- RED, exit 1: `3 failed, 8 passed in 1.20s`: missing verification summary fields.
- GREEN, exit 0: `11 passed in 1.05s`. Records contain the verification scalar;
  overall/per-OS summaries count target acceptances after the verification gate,
  wrong accepted points and `unverified_target` refusals. Legacy `accepted_rate`
  remains an alias of `verified_accept_rate`. Empty rates and error verification
  are null. No prompt text, paths or images are emitted.

### J4.4 — integration blocker; implementation stopped

Required command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py tests/test_autopilot.py tests/test_jev_eval.py tests/test_engine.py tests/test_agentic_engine.py tests/test_jev.py -q -p no:cacheprovider --basetemp=.pt-tmp`

Exit 1: `14 failed, 397 passed in 21.40s`.

- Eight failures are existing SEE-target fixtures/assertions in the owned
  `tests/test_engine.py`, which still supply only the coarse answer and expect
  1 request per target. Pending: supply an `on` verification response, expect
  2 requests (4 for a two-SEE-endpoint drag), and distinguish the copied crop
  from the captured full frame. The baseline-update test also needs that response.
- Six failures require edits to **unowned** `tests/test_agentic_engine.py`:
  `test_jev_review_is_one_exact_normal_act_approval[CLICK-Click New-mark_id-1]`
  and the five `test_jev_review_rejects_changed_binding_without_reasking_or_input`
  variants. They assert `len(asker.calls) == 1`; the required click verification
  correctly produces 2 calls. The approval/no-input behavior otherwise passes
  those assertions. Request counts before and after approval consumption should
  remain 2 for CLICK (1 for TYPE/KEY); consuming approval must never re-ask.
- Per the explicit ownership stop rule, implementation stopped at this point.
  Do not hide verification calls in the shared fake to accommodate stale tests.
  Lead must expand ownership or adjust those integration assertions separately.
  J4.5 docs/spec edits and owned engine fixture updates have not been started.

Ruff command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/vision.py agent_kit/autopilot.py wireless_kvm/jev_eval.py tests/test_vision.py tests/test_autopilot.py tests/test_jev_eval.py`

Exit 0: `All checks passed!`.


Full suite (required even for this blocked handoff):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/ -q -p no:cacheprovider --basetemp=.pt-tmp`

Exit 1, exact footer:
`14 failed, 4769 passed, 19 skipped, 260 subtests passed in 145.48s (0:02:25)`.
Only the same eight owned SEE fixtures and six unowned integration request-count
assertions failed. There were no other full-suite failures.

`git -c core.excludesFile= diff --check` returned exit 0 with no output.
A byte-level check confirmed all seven changed files retain CRLF and the fixed
interface/unowned files remain unchanged. An attempted `core.excludesFile=NUL`
status override was rejected by Git (`cannot use NUL as an exclude file`);
using an empty override instead succeeded without consulting external ignores.

After asserting `.pt-tmp` resolves to the direct workspace child and is not a
symlink, cleanup ran exactly:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c 'import shutil; shutil.rmtree(".pt-tmp", ignore_errors=True)'`
Exit 0, no output; interpreter assertion confirms `.pt-tmp` no longer exists.

Handoff: J4.1–J4.3 implemented with passing focused tests and Ruff; J4 is **not
complete**. Resume with ownership for the six integration assertions, update
the owned SEE fixtures, finish the short J4.5 docs/spec updates, and rerun the
required six-file suite plus full tests and Ruff. No commits or external input.
Open scope question: may J4 adjust those assertions in `tests/test_agentic_engine.py`,
or will the lead own that small integration update?


### J4 resumed — lead authorized integration tests (2026-11-13)

The lead explicitly expanded ownership to `tests/test_agentic_engine.py` for
verification responses, request counts and a review-mode refusal regression.
The earlier scope question is resolved; the earlier blocked handoff above is
historical evidence, not the current status. No production behavior changed
in this continuation.

Added the two requested regression tests before fixture/doc edits. Their
underlying verification behavior was already implemented test-first in J4.1/J4.2,
so these are integration coverage rather than a new missing behavior.

Initial command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_agentic_engine.py -k 'test_see_target_verification_failure_stops_before_input or test_jev_review_unverified_click_creates_no_approval_or_input' -q -p no:cacheprovider --basetemp=.pt-tmp`

Exit 1: `1 passed, 211 deselected, 1 warning, 1 error in 0.57s`.
The error was pytest setup: Windows denied resetting the existing `.pt-tmp`;
it was not a missing behavior. A required sandbox escalation retry was declined
before execution. The lead then instructed no escalation, a fresh scratch name
for each run, and leaving locked scratch for lead cleanup. The prescribed
ignore-errors cleanup command returned 0 but `.pt-tmp` remained; no further
attempts touch that locked directory.

Fresh-folder regression command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_agentic_engine.py -k 'test_see_target_verification_failure_stops_before_input or test_jev_review_unverified_click_creates_no_approval_or_input' -q -p no:cacheprovider --basetemp=.pt-tmp-j4a`

Exit 0: `2 passed, 211 deselected in 1.20s`.

Updated only the affected SEE fixture responses/counts and review-mode request
counts. Passing verification is explicitly scripted at the inclusive .85
boundary. SEE still uses the captured frame for coarse requests and a marked
copy for verification; frame count, binding, click location, no-input and approval
consumption assertions remain. A two-endpoint SEE drag makes four requests.
Approval consumption makes no extra perception request; TYPE/KEY still make one.
The added engine regression uses .8499 and asserts `unverified_target` before
any input/OCR. The server regression also forbids calling `ApprovalStore.request`,
with no returned proposal/approval/action and no device reports.

Required focused command after fixture updates:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py tests/test_autopilot.py tests/test_jev_eval.py tests/test_engine.py tests/test_agentic_engine.py tests/test_jev.py -q -p no:cacheprovider --basetemp=.pt-tmp-j4b`

Exit 0: `413 passed in 21.44s`.

J4.5: updated only the SEE section of `docs/pocket-engine.md`, the Jev section
of `docs/agentic-mcp.md` and U2/U3 of the spec. They describe the exact marked
crop/noul, inclusive verification gate, request counts, no-input/no-approval
refusal and OCR-text/brain fallback. The measurements are explicitly attributed
as synthetic, PC, 2026-11-13; the spec keeps all supplied measurements. The
existing autopilot small-box refusal is documented accurately; it is unchanged.


### J4 final verification and handoff

Full suite command (fresh scratch):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/ -q -p no:cacheprovider --basetemp=.pt-tmp-j4c`

Exit 0, exact footer:
`4785 passed, 19 skipped, 260 subtests passed in 143.94s (0:02:23)`.

Ruff command (all changed Python files):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/vision.py agent_kit/autopilot.py wireless_kvm/jev_eval.py tests/test_vision.py tests/test_autopilot.py tests/test_jev_eval.py tests/test_engine.py tests/test_agentic_engine.py`

Exit 0: `All checks passed!`.

`git -c core.excludesFile= diff --check`: exit 0, no output.
A byte-level check confirms all 12 changed files retain CRLF; the fixed interface
and all unowned production files remain unchanged. The only expanded ownership
was the lead-authorized integration test file.

Per the lead's latest scratch instruction, these directories are left for the
lead to remove: `.pt-tmp` (locked), `.pt-tmp-j4a`, `.pt-tmp-j4b`, `.pt-tmp-j4c`.
The three new names appear untracked; do not commit them. No further cleanup or
escalation was attempted after the lead's instruction.

J4.1–J4.5 complete, with the two requested integration regressions, focused
suite, full suite and Ruff passing. No commits. No network, live capture, input,
services, credentials or delegation used. No open questions. The small-frame
crop clamp and synthetic-only accuracy limits are explicit in the docs/spec.

## Lead: real-API measurements (2026-11-13, synthetic screens, from the PC)

Command: `python -m wireless_kvm.jev_eval --synthetic .tmp/jev-eval/synthetic
--key-file wireless.private/jev.env --send-screens`. 12 generated screens
(Windows-, GNOME- and macOS-like, light and dark, 1920x1080 and 1366x768),
60 click targets, absent targets and SEE statements. Nothing private was sent.

| Version | Accepted alone | Wrong clicks accepted | Hit rate of accepted | SEE accuracy | Absent accepted | p50 / p95 per target |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Box gates only (80f7cfb) | 52/60 | 14 | 73% | 100% | 0% | 344 / 620 ms |
| With click-point verification (25db948) | 25/60 | 0 | 100% | 100% | 0% | 547 / 938 ms |

- "the Save button": Jev's box sat about 65 px left of the button, on the gap
  next to Cancel, at 0.80 to 0.92 confidence, on all 12 screens. A zoomed second
  box did not fix it (4/12, confidence median 0.28). The marked-crop question
  scored the wrong points 0.00 to 0.15 and the true centre 0.99.
- Refused targets fall back to OCR text targets or the brain. Most refusals are
  the wide text field (true-centre verification median 0.73) and 16 to 24 px
  icons. Next candidate to raise acceptance without losing precision: local OCR
  snapping of text-labeled targets inside Jev's coarse region, then Jev
  verification of the snapped point (not started).
- Real screens of each target OS are still unmeasured (L8).


## Track J5 - fast text targets and verified SEE OCR snap (jx-snap)

Scope: only `agent_kit/vision.py`, `agent_kit/engine.py`, the three assigned
unit-test files, SEE docs, spec U2/U4 and this section. No shared-contract,
client, autopilot, server, wireless, grammar or reference-source changes.
Synthetic in-memory images, fake Asker/readers/devices only; no network,
credentials, capture, input, services, installation, delegation or commits.
The supplied Karpathy principles are applied; the skill files and historical
handoff are outside this brief's permitted reads and were not loaded.

### J5.1-J5.4 test-first evidence

1. Added tests before production changes: crop-only pointer verbs and drag ends,
   exact coordinates/binding, question order, every JevError, low presence/count/
   box confidence, none/several, OCR missing/ambiguous/nth fallbacks, alternatives,
   escaped pipes, matching priority, IN region, cancellation, timings/counters,
   CHANGE baseline, verified SEE snap, no-reader/no-label/multiple-label refusal,
   crop bounds and no OCR after a successful original verification/coarse refusal.

   Command:
   `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py tests/test_engine.py tests/test_script.py -q -p no:cacheprovider --basetemp=.pt-tmp-j5a`

   Exit 1: `49 failed, 276 passed in 2.12s`. 48 expected missing-behavior failures
   (missing `reader` parameter/`text_crop`, absent fast-path counters/requests,
   no SEE snap). One test assertion incorrectly assumed JSON preserved literal
   Unicode. Fixed that assertion to decode the existing canonical JSON; no
   production grammar/serialization change.

2. Repeated the corrected red suite, before production changes:
   `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py tests/test_engine.py tests/test_script.py -q -p no:cacheprovider --basetemp=.pt-tmp-j5b --tb=no`

   Exit 1: `48 failed, 277 passed in 1.19s`. All failures are missing feature
   behavior, not missing tools. The single-quote grammar regression passes.

3. Implemented shared 3x/minimum-400x240 frame-clamped OCR crop, intersected with
   IN bounds. Text targets ask Jev once about the first alternative, then retain
   existing OCR matching, nth/ambiguity, point normalization and baseline updates.
   Jev refusals/errors and inconclusive crop matching silently use the original
   full-frame/IN-region OCR path. Added numeric `text_fast_path` hits/fallbacks;
   guarded vision/OCR maintain `vision_ms`/`read_ms` and cancellation checks.
   SEE passes a guarded reader into optional `locate(reader=None)`; only failed
   final-point verification plus exactly one nonempty single-quoted label permits
   local OCR snapping. The snapped point must pass another verification request.
   No grammar change: existing parser, expansion and canonical JSON preserve the
   quoted label. The fixed `jev_types.py` interface is untouched.

   Green command:
   `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py tests/test_engine.py tests/test_script.py -q -p no:cacheprovider --basetemp=.pt-tmp-j5c --tb=short`

   Exit 0: `325 passed in 1.18s`.

4. Required focused/integration run after initial implementation/docs:
   `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py tests/test_engine.py tests/test_script.py tests/test_agentic_engine.py tests/test_workflow.py -q -p no:cacheprovider --basetemp=.pt-tmp-j5d`

   Exit 0: `469 passed, 5 skipped in 17.61s`.

5. Review added further regressions for unchanged full-frame failure codes,
   disjoint IN hint, inclusive/custom thresholds, accumulated counters,
   cancellation during crop OCR and after failed SEE verification, literal SEE
   label pipes, and snapping after refinement with all four requests counted.
   A legal 1980-character OCR target exposed Jev's stricter question length.
   Before the fix:
   `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py -k long_legal_script_target -q -p no:cacheprovider --basetemp=.pt-tmp-j5e --tb=short`

   Exit 1: `1 failed, 148 deselected in 0.42s`. Failure was `result["ok"]`
   false because question validation raised ValueError, confirming missing
   fallback behavior. The fast-path request now treats validation ValueError
   like Jev refusal, preserving legal OCR targets without changing shared types.

6. Green focused/integration rerun after that fix and extra regressions:
   `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py tests/test_engine.py tests/test_script.py tests/test_agentic_engine.py tests/test_workflow.py -q -p no:cacheprovider --basetemp=.pt-tmp-j5f --tb=short`

   Exit 0: `480 passed, 5 skipped in 17.44s`.

### J5.5 documentation and review notes

Updated only spec U2, new U4, and the engine SEE section. Added the supplied
lead measurements with the label **real frame, PC, 2026-11-13**, explicitly one
fixed frame rather than a broad accuracy claim. Phone savings are an estimate
to measure, with fallback overhead stated. Documented crop geometry, IN bounds,
text fast-path gates, OCR authority, counters, request counts and verified SEE
snap, plus the existing single-quote grammar behavior.

Material assumption/limit for lead review: the requested crop optimization relies
on Jev's untrusted count and first-alternative hint for matches outside the ROI.
It preserves matching rules and fallback results; it cannot prove full-frame
selection equivalence from crop OCR alone (especially across alternative labels
or an unseen higher-priority match). Docs say duplicates outside the crop are
covered by the count question, not OCR. No full-frame pre-read was added because
that would remove the requested speed benefit. No threshold/control/approval/
budget policy was weakened. No reference project rules were ported in J5.

Ruff command (run after initial green, then again after extra regressions):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/vision.py agent_kit/engine.py tests/test_vision.py tests/test_engine.py tests/test_script.py`

Both runs exit 0: `All checks passed!`.
`git -c core.excludesFile= diff --check`: exit 0, no output.

### J5 final cancellation review and full-suite evidence

7. First full suite, before the final cancellation regression:
   `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/ -q -p no:cacheprovider --basetemp=.pt-tmp-j5g`

   Exit 0: `4845 passed, 19 skipped, 260 subtests passed in 147.93s (0:02:27)`.

8. Final review caught that ScriptError subclasses ValueError. Persistent
   cancellation tests passed because the next guard stopped execution, but a
   one-shot cancellation could be swallowed by the new question-validation
   fallback. Added a transient cancellation regression before fixing it:
   `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py -k transient_cancellation -q -p no:cacheprovider --basetemp=.pt-tmp-j5h --tb=short`

   Exit 1: `1 failed, 149 deselected in 0.42s`. The fake cancellation fired once
   after the Jev request; the engine incorrectly returned success. Explicitly
   re-raise ScriptError before handling JevError/ValueError. No cancellation can
   fall through that fallback now; the test proves no OCR or input occurs.

9. Required focused/integration verification after that correction:
   `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_vision.py tests/test_engine.py tests/test_script.py tests/test_agentic_engine.py tests/test_workflow.py -q -p no:cacheprovider --basetemp=.pt-tmp-j5i --tb=short`

   Exit 0: `481 passed, 5 skipped in 17.59s`.

A byte-level check confirms all 8 changed files retain CRLF. The initial branch
was clean; only the assigned files were changed. `agent_kit/script.py` and the
fixed `agent_kit/jev_types.py` remain untouched. No commits.

10. Final full suite, after the transient cancellation correction (fresh scratch):
    `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/ -q -p no:cacheprovider --basetemp=.pt-tmp-j5j`

    Exit 0: `4846 passed, 19 skipped, 260 subtests passed in 147.43s (0:02:27)`.

Final Ruff (after the last production change):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/vision.py agent_kit/engine.py tests/test_vision.py tests/test_engine.py tests/test_script.py`

Exit 0: `All checks passed!`.

Scratch cleanup used the permitted interpreter and `shutil.rmtree` with
`ignore_errors=True` for only `.pt-tmp-j5a` through `.pt-tmp-j5j`, after asserting
each resolved parent is the current workspace. No Remove-Item or escalation.
A final name-only `.pt-tmp*` listing reports: `Leftover scratch folders: none`.
There was no pre-existing `.pt-tmp` folder. No other files were deleted.

J5 implementation and verification are ready for lead review; no commits.
Open review question: if the brief's full-frame selection equivalence is meant
as an absolute guarantee, the specified first-alternative/count + crop algorithm
cannot establish it. The implementation follows the requested gates and matching
rules and the docs disclose that limitation. A stronger guarantee would need a
more conservative policy or broader OCR, which is a lead design decision.


## J5 crop-accuracy follow-up - Codex lead (jx-snap, 2026-11-13)

Scope is only `agent_kit/engine.py`, `tests/test_engine.py`, the relevant text
fast-path paragraphs in `docs/pocket-engine.md` and `specs/jev-router/spec.md`,
and this appended evidence. Started clean at `e88b8af` on `jx-snap`; preserved
that committed implementation. Codex worked alone, using the named Python
3.12.10 `.venv-agentic` interpreter. No external provider dispatch, real screen,
device/input, live app/service startup, download, credentials/runtime inspection,
escalation or commit. Test-scoped synthetic/fake fixtures only, as in the common
brief; no live network use was attempted.
The supplied Karpathy guidance is applied directly; installed skill files and
historical handoff remain outside the task's permitted reads.

Design: retain the existing Jev presence, chosen-`one` probability >= .5 and
box gates. After crop OCR, accept only `find_text` priority `exact`, exactly one
match and `target.nth is None`. Every explicit nth, including #1, and every
words/substring/fuzzy crop selection falls back to the unchanged full-frame or
original-IN-region path. Request/read ordering, cancellation guards, binding,
normalization, baseline updates, timings and hit/fallback counters are retained.
The first-alternative hint and Jev count remain untrusted; exact-only acceptance
cannot prove global uniqueness across alternative labels or absolute full-frame
selection equivalence. Both docs retain this limitation.

### Test-first evidence

Added 12 synthetic regressions before production changes: words, substring and
fuzzy crop matches hiding an exact result elsewhere; #1 with one/two crop
matches and #2 with two crop matches selecting a different reading-order item
when restricted to the crop. Each case runs without a region and with IN right,
compares all resulting pointer-report bytes with the existing no-vision path,
and checks original ROI/binding, capture/request counts and fallback counters.
IN-right fixtures include an exact decoy outside the original region; nonexact
fallback cases also check 100 ms vision / 400 ms read timing. Existing exact
successful pointer/alternative/escape/priority and count-gate tests remain;
the former nth-hit case is replaced by the stricter nth fallback regressions.

Every run used a fresh unique --basetemp. Commands below contain the actual
names used (each was generated with PowerShell `[guid]::NewGuid()`).

1. RED, tests only; production acceptance unchanged:

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py -k 'nonexact_crop or explicit_nth_falls_back' -q -p no:cacheprovider --basetemp=.pt-j5-crop-red-9e846a89d26643d990db4e62410dfa85 --tb=short
   ```

   Exit 1: `12 failed, 149 deselected in 0.82s`. All 12 failed on differing
   pointer reports despite successful runs; no missing tool/import or parse
   failure. This confirms the inaccurate crop selections before the fix.

2. GREEN, after the minimal crop acceptance change:

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py -k 'nonexact_crop or explicit_nth_falls_back' -q -p no:cacheprovider --basetemp=.pt-j5-crop-green-7971b655f6e7414d87040e9e1006a532 --tb=short
   ```

   Exit 0: `12 passed, 149 deselected in 0.41s`.

3. Focused engine/vision/script/agentic-engine/workflow verification:

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_vision.py tests/test_script.py tests/test_agentic_engine.py tests/test_workflow.py -q -p no:cacheprovider --basetemp=.pt-j5-crop-focused-ea615f2f457247f8b75b8ae4017a5aa8 --tb=short
   ```

   Exit 0: `492 passed, 5 skipped in 17.67s`.

4. Changed-Python Ruff and whitespace verification:

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/engine.py tests/test_engine.py
   git -c core.excludesFile= diff --check
   ```

   Both exit 0; Ruff: `All checks passed!`; diff check: no output.

5. Worker full suite on the fixed implementation:

   ```powershell
   & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/ -q -p no:cacheprovider --basetemp=.pt-j5-crop-full-c00e1a678b6743dbbd8d28938569a657 --tb=short
   ```

   Exit 0: `4857 passed, 19 skipped, 260 subtests passed in 185.92s (0:03:05)`.

Cleanup used only the named interpreter and `shutil.rmtree(...,
ignore_errors=True)` for the four exact per-run scratch paths above. Before
recursive cleanup, each resolved absolute path was checked to be a direct child
of this clone, equal to its expected path and not a symlink; absence was checked
afterwards. Result: all four paths absent. No Remove-Item or escalation.

Final review confirms only the five named files changed, original CRLF is
retained, and previous tasks evidence is an unchanged prefix. No commit. The
intended deviation from the original J5 crop behavior is solely the stricter
acceptance rule requested here; no fixed-interface, SEE-snap or other changes.
Remaining limitations: Jev uniqueness/other alternative labels remain untrusted,
real-screen/phone accuracy and latency were not measured, and a fallback may add
Jev plus crop-OCR work before the original read. No absolute equivalence promised.

Lead verification (Codex, 2026-11-13): independent full suite with the same
Python 3.12 interpreter, `-B -m pytest tests -q -p no:cacheprovider
--basetemp='C:/Users/Example/AppData/Local/Temp/j5-lead-full-20261113-a'
--tb=short --maxfail=1`: 4857 passed, 19 skipped, 260 subtests passed in
148.28 s. Repository-wide Ruff (`agent_kit wireless_kvm kvm tests examples`,
`--no-cache`) passed. Initial sandbox runs failed in pytest temp-directory
setup with WinError 5; the fresh, elevated lead run is the verification.


## Track L9 - Jev phone-launcher options (Codex, 2026-11-13)

Scope: only `wireless_kvm/termux/pocket-agent.sh`, `env.example`,
`tests/test_remote_launcher.py`, `docs/phone-controller.md`, and this appended
L9 section. Lead is Codex per the current brief (supersedes jx-common's older
lead label). Existing shared contract, Windows launcher and service code stay
unchanged. No credentials/runtime reads, network, real devices/input, app or
background service startup, downloads, external providers, agents or commits.
Installed skills are under a denied path; applied the supplied Karpathy rules
and test-first requirements without claiming those skill files were loaded.

L9.1 tests added before production changes: default/explicit disabled, inherited
environment cannot enable Jev, paired settings in either order with an absent
absolute path containing spaces, exact argv and existing Host/engine/autonomy
options, one-sided refusals, duplicates, invalid flags and shell metacharacters.
Errors must be exact generic messages; refusals have no Python-stub output or
injection markers. Shared POSIX stubs now also run under usable Git Bash on PC;
if no runnable shell exists, phone tests explicitly skip rather than pretend.
Git Bash smoke check returned exit 0, `shell-ok`.

RED command (fresh scratch):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_remote_launcher.py -q -p no:cacheprovider --basetemp=.pt-tmp-l9-red-a --tb=short`

Exit 1: `51 failed, 46 passed in 12.10s`. All failures are the missing Jev
settings handling (`unknown setting` instead of the expected paired success or
specific refusal); no missing tools/setup failures or skipped shell checks.
Existing Host tests and no-setting default passed with the real shell/stubs.

Progress: L9.1 RED recorded; L9.2 launcher implementation, L9.3 docs and L9.4
focused launcher/bundle/HTTP + Ruff verification pending.


L9.2/L9.3 implemented: off-by-default settings, ASCII absolute-path allowlist
(with literal spaces, no shell metacharacters), strict 0/1 flag and paired
validation before Python; the existing duplicate/unknown-key parser remains
data-only. The launcher forwards the path and acknowledgement once each without
opening the key file. Documented both settings and Windows `-AgentArguments`
forwarding; no service/Windows code changes. Existing Pause/autonomy/Host paths
are preserved. An empty path plus 0 remains disabled.

Initial GREEN command (fresh scratch):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_remote_launcher.py -q -p no:cacheprovider --basetemp=.pt-tmp-l9-green-a --tb=short`


Exit 0: `97 passed in 12.62s`. All shell cases ran on PC using Git Bash.
Initial Ruff also exited 0, `All checks passed!`.
Review retained native Termux's actual shell path in stub shebangs; Windows
Git Bash uses `/bin/sh`. Both fixture settings and stubs are written with LF,
while all five repository files retain CRLF. Corrected the Markdown Windows
example to use ordinary single backslashes. Final focused verification pending.


### L9 final verification and handoff

Focused launcher/bundle/HTTP command (fresh scratch, after final fixture review):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_remote_launcher.py tests/test_phone_bundle.py tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp-l9-final-a --tb=short -rs`

Exit 0: `207 passed, 2 skipped in 17.61s`.
Both skips are existing real-symlink bundle tests on Windows:
`tests/test_phone_bundle.py:173` and `:201`, `OS does not permit creating symlinks`.
No launcher or HTTP tests skipped; all launcher cases ran using Git Bash.
The HTTP tests use only their in-test loopback fake and synthetic authentication.
No real listener, controller, provider or device was started.

Final Ruff command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check tests/test_remote_launcher.py`

Exit 0: `All checks passed!`.
`git -c core.excludesFile= diff --check` returned exit 0 with no output.
A byte-level check returned `CRLF verified for all five assigned files`.
No full suite was run, as requested; the focused suite covers the changed launcher,
bundle packaging and HTTP Host/Origin behavior.

Scratch cleanup used only the prescribed interpreter, Path boundary/link checks
and `shutil.rmtree(..., ignore_errors=True)` for exactly `.pt-tmp-l9-red-a`,
`.pt-tmp-l9-green-a`, `.pt-tmp-l9-final-a`. Exit 0; `L9 scratch leftovers: none`.
No Remove-Item, escalation or deletion of pre-existing scratch was used.

L9 implementation, docs and focused verification complete for lead review.
Only this L9 evidence was appended to tasks.md; the lead-owned L9 checkbox and
all earlier evidence remain untouched. No commits, subagents, hc access, network
beyond the authorized in-test loopback fake, or runtime/credential reads.
No deviation from the approved launcher design and no open questions.
Limits: path characters are deliberately the documented ASCII allowlist;
key existence/contents are left to the Python client. Native Termux/phone tests,
Windows launcher live startup and Jev/device operation were not performed;
phone acceptance remains with the lead. Existing service and Windows forwarding
were taken from the brief, and neither file was read or changed for this task.

Lead verification of L9 (Codex, 2026-11-13): launcher/bundle/HTTP tests
with Git Bash available passed: 207 passed, 2 skipped in 17.98 s.
The two skips are Windows symlink fixtures; launcher cases executed.
Repository-wide Ruff passed. Full merged suite and native phone verification follow.


## Codex lead: integration, phone update and frozen-frame measurement (2026-11-13)

- Strict J5 guard: 183d8c2, integration ae481ef. Launcher: 896aa02,
  integration d9754c9. Local shadow branches saved; no public push.
- Independent merged PC full suite, Python 3.12, `-B -m pytest tests -q
  -p no:cacheprovider --basetemp='C:/Users/Example/AppData/Local/Temp/jev-merged-full-20261113-a'
  --tb=short --maxfail=1`: **4920 passed, 8 skipped, 260 subtests**, 161.70 s.
  Git Bash was on PATH, so launcher tests ran rather than skipping on Windows.
  Full Ruff on agent_kit/wireless_kvm/kvm/tests/examples passed.
- Live post-apply engine/vision/script/agentic-engine/workflow tests: 492 passed,
  5 skipped, 17.06 s. Live launcher/bundle/HTTP: 207 passed, 2 skipped, 17.84 s.
- Backups in herdr-work/localkvm: backup-before-apply-jev-exact-2026-11-13 and
  backup-before-apply-jev-launcher-2026-11-13. Normalized live/shadow diff empty.
- Phone staged native Python 3.14 suite including standalone launcher/bundle
  tests: **1158 passed, 2 skipped**, 76.42 s. One existing ONNX Runtime warning
  identifies Android as unsupported; this did not fail the tests or measured OCR.
  Installed engine/Jev/vision/HTTP tests: **417 passed**, 19.51 s.
- Source bundle: 115 archive members, 114 payloads; SHA256
  `1e8bcc23b9cdc30781f9bc69955a7a54c72f32f120d571a753324f51a25c5717`. All payload hashes verified before and after install.
  Canonical archive: artifacts/pocket-standalone/pocket-agent.tar.gz.
- Phone backup: ~/.local/state/pocket-agent/backup-before-jev-20261113/
  (source.tar.gz, env.before, install-report.json), private permissions.
  The key stayed at its existing path; no key contents were printed or copied.
  Added only JEV_KEY_FILE and JEV_SEND_SCREENS=1 to the existing environment data.
  Service PID and control epoch changed deliberately; authenticated status shows
  Jev enabled, paused, autonomy off, zero admitted actions. Six tools; no bearer 401.
  No clicks, pointer movements, typing or firmware changes were sent/performed.
- Three synthetic phone Jev checks returned jev-1.14.0: 412.70 / 286.43 / 298.89 ms,
  scores 0.98 / 0.98 / 0.97. Separate client; service request counter remains zero.

### Actual J5 engine measurements (one saved real frame)

The first read-only capture was uniformly dark and yielded no labels. A later
fresh capture yielded eight short, unique exact OCR labels. Only that second
saved image was used for every PC/phone question and comparison. No targets were
measured against the dark image. Frame SHA256:
`6e41e57fc5010dbc19c62c80cc621da4719e5dd32f960bb1b915b9c98b42b7f9`; 1920x1080. Raw image/label manifest remain local during
measurement and are removed after results are recorded; reports contain numeric
target IDs and timings, no screen text or images.

| Platform | Full OCR median | Jev + crop/fallback median | Crop hits | Reference box agreement |
| --- | ---: | ---: | ---: | ---: |
| PC | 1883.00 ms | 640.50 ms | 7/8 | 8/8 |
| Redmi | 6853.95 ms | 1662.36 ms | 7/8 | 8/8 |

Phone fast-path hits took 1184.13-2764.85 ms (median 1622.85 ms); the fallback
took 6984.95 ms versus 6690.03 ms on its full-OCR baseline. Phone Jev request
median: 618.585 ms. Maximum point displacement from full-frame OCR: PC 2.81 px,
phone 2.22 px; every result remained inside its reference OCR box.

Method: reusable operator harness scratch-harness-20261113/j5_frozen_bench.py
executes the real Engine and TextReader with an input sink that only records
compiled reports. This measures complete engine selection on the phone, including
real Jev requests and actual crop OCR, rather than adding estimated component
times from the older hard-coded cropocr.py. One run per target/platform; initial
OCR warmup excluded, fresh binding for every timed run prevents unchanged-image
cache hits. Capture and HID are excluded; the PC saved-frame fetch took 734 ms.
These are eight OCR-reference comparisons on one frame, not human-validated
click accuracy, a broad benchmark or end-to-end workflow acceptance. No live input.

Sanitized local artifacts: artifacts/pocket-standalone/j5-frozen-pc-20261113.json,
j5-frozen-phone-20261113.json, jev-followup-20261113.json.

### Remaining acceptance and proposals

- Phone Tailscale is Running/online; active --no-logs-no-support and
  TS_NO_LOGS_NO_SUPPORT=true confirmed; zero peers. N01-N03 need a second client
  and operator participation. No global Windows install was inferred.
- Typing/shortcut/SEE workflow/autopilot acceptance needs an idle target;
  no uncertain input was replayed and the service remains paused.
- Public-only Hydrogen helper checked image criteria; lead read official docs
  directly. Icon experiment and source-grounded capture-stall proposal are in
  [followup-notes.md](followup-notes.md). Neither was implemented or flashed.
- Both private implementation helpers used Sol 6.1 xhigh. Hydrogen received
  only a generic public-docs prompt in an empty public folder. All helpers closed.

Final operational check: an occasional authenticated status request returned
`offline` while the loopback service still answered and rejected unauthenticated
calls. Two immediate read-only rechecks passed with the same service PID,
Jev enabled, paused, autonomy off and zero admitted actions. No input or
Resume was attempted. Cause is not established; retain this as an open
intermittent S3/status transport observation, not a solved defect.
Phone staging/frame/label scratch was removed after all 114 installed
payload hashes were rechecked; phone source/env backup remains.
## Phone-local Codex continuation (2026-11-13)

The operator selected Codex directly in Termux. The updated controller is now launched
as Codex's stdio MCP child; the former background HTTP controller is disabled.
The engine and paired Jev flags are preserved. Repeated status-only checks
confirmed paused, autonomy off, zero actions and Jev enabled with zero requests,
including while Tailscale was stopped. Codex discovers all six tools; account
sign-in and a real status-only model turn are now verified. That turn reported
Jev enabled with zero requests and the controller paused, autonomy off, zero
actions. No new Jev accuracy/latency measurement
or target input occurred. See specs/pocket-standalone/tasks.md, P01-P04, and
docs/codex-on-phone.md. The earlier intermittent status/offline finding remains
open; later successful reads do not establish its cause or a fix.

Phone UI follow-up (2026-11-13): wireless debugging stayed connected during a
Codex interface freeze on pocket.observe. A synthetic large-image tool result
reproduced the UI spin when its fullscreen activity details were expanded.
The same fixture passed in --no-alt-screen mode; the backed-up phone launcher
now uses that mode. No Jev, perception, bundle or target-input behavior changed.
Visible-session and real-screen acceptance remain pending; see the phone tasks.

2026-11-14 preparation: a complete Terra/medium direct-control phone profile now
packages the local operating guides and retains the existing Jev/engine/OCR
stack. Installer preserves paired Jev options without reading the key. No Jev
algorithm, provider route, live accuracy measurement or real-screen test changed.
The migration was subsequently installed and verified on the phone: 190 native
checks passed; a real Terra/medium session used the guide and one synthetic
action without approval prompts. No real screen, Jev request or target input.
Both real status checks are currently offline; configured board TCP endpoint
returns no route to host. See PCF01-PCF07 in specs/pocket-standalone/tasks.md.

Later 2026-11-14 follow-ups: board reachability restored (authenticated status
0.430 s). The failed mouse demo was invalid pixel-valued script coordinates plus
disabled raw-point startup support, not evidence of Jev or Wi-Fi failure. the operator
then authorized coordinate scripts: launcher/guidance update 36bbd33 installed,
ENGINE_RAW_POINTS=1 saved, normalized synthetic motion verified. Existing phone
session needs reopening to load the option (PCF09). Jev algorithm/settings remain
unchanged; no target input, screen or Jev request during this enablement.

### 2026-11-15 orchestrated upgrades

See [Pocket upgrade record](../pocket-upgrades/tasks.md) and
[frozen-frame measurements](../pocket-upgrades/vision-work.md). Optional icon
candidates are implemented and installed but OFF: post-review synthetic PC
accepts 1/24 versus baseline 0/24, phone both 0/24, zero wrong/absent accepts.
Phone wall p50 was 616.32 ms baseline versus 642.43 ms candidates; no demonstrated
phone gain. Local oracle recall 22/24 is not end-to-end accuracy. Existing Jev
configuration and strict verification stay unchanged. Capture epochs invalidate
host caches; new firmware is built but awaits explicit flashing approval.
Final integration: 5281 passed, 11 skipped, 260 subtests; Ruff clean. No real
target capture, input, Resume or flash. See the new record for pending acceptance.

2026-11-15 deployment follow-up: the operator approved Wi-Fi flashing and resolved the
initial HID USB release blocker. Capture-health firmware4edacba installed with
HTTP200/new boot847b891a. Seven postflash metadata checks showed fresh1920x1080,
epoch2 and advancing IDs414–511. Jev settings unchanged; no target input or Resume.
Full idle/stall acceptance remains open in specs/pocket-upgrades/tasks.md.
