# LocalKVM system correction plan

The historical model configuration below identifies the local GPU setup used for this correction. Check the active process and model profile before interpreting a new timing. The comparison and holdout reports retain the measurements behind the selection. [Grounding model comparison](../../research/holo-model-comparison-20261111.md) · [Image-token holdout](../../research/holo-token-profiles-20261111.md)

**Goal:** Correct the redundant model deployment and saved autonomy change, and
leave a reproducible local OCR + grounding + wireless MCP system with measured
model selection and a verified target interaction.

**Architecture:** Retain the reviewed Herdr compact agent and wireless adapter.
Compare the two existing Holo2 quantizations through the production grounding
client, using the same synthetic dataset and runtime. Reuse the earlier assets
when accuracy and latency support that choice. A Windows startup wrapper will
ensure the chosen local model is ready before serving MCP; ordinary OCR stays on
CPU. Saved autonomy returns to review/off, with full mode an explicit operator
startup choice. No firmware changes or additional inference providers.

**Stack:** Python 3.12, RapidOCR/ONNX CPU, llama.cpp CUDA, PowerShell 7.4+, existing
ESP32-S3/Pro Micro wireless control. Execute inline under the user's instruction
to plan and complete the correction; do not dispatch helpers automatically.

## 1. Evidence and model selection

- [x] Read Herdr handoff, benchmark reports, implementation/review records and
  existing launchers. Six core agent modules match the integrated Herdr source
  after normalizing line endings. Keep those modules unchanged unless a test
  demonstrates a defect.
- [x] Generate 60 deterministic synthetic cases using the existing public
  `grounding_bench` package. Run Q4_K_M and IQ4_XS sequentially, never concurrently
  on the 4 GB GPU, through `agent_kit.grounding_client.GroundingClient`.
- [x] Record accuracy, failures, first/new-image and repeated-image latency,
  runtime/model hashes and GPU memory. Prefer IQ4_XS if quality is comparable and
  it improves memory headroom; retain Q4_K_M if measured quality warrants it.
  Current primary model sources inform scope; newer model families are not
  automatically compatible with this client's validated prompt/parser.

## 2. Reproducible startup and corrected configuration

- [x] Update `wireless_kvm/start-holo.ps1` to reference the selected existing
  assets, preserve loopback/offline/log-disabled settings and report readiness.
- [x] Add `wireless_kvm/start-system.ps1`: validate/reuse the expected healthy
  local model or start it, direct setup messages to stderr, then execute the
  existing compact wireless MCP launcher with grounding configured. Do not
  connect/capture/type merely because the MCP host starts. Default autonomy off.
- [x] Exercise meaningful startup failure/reuse/stdout tests with fake processes
  and a fake local model probe before implementing those branches. Verify real
  model startup separately. Keep one controller and refuse unexpected services.
- [x] Correct only the saved `wireless-kvm` MCP entry to the unified wrapper in
  default review mode. Do not read credential contents or unrelated host config.

## 3. Verification

- [x] Run affected launcher/adapter/grounding/autonomy tests and Ruff. Extend
  production code only for reproduced failures; preserve all existing guards.
- [x] Use one temporary MCP client for a bounded, explicitly authorized desktop
  test: fresh observation, Holo-selected Notepad target, one input, then fresh
  image/OCR confirmation. Never replay an uncertain outcome. Confirm physical
  release when ending the test. Verify active settings separately from saved ones.
- [x] Verify restart/reuse of the chosen model and five-tool discovery over the
  actual stdio entry point. Report if Codex's currently registered tool surface
  still requires reconnect/restart.

## 4. Cleanup and handoff

- [x] Remove only this session's redundant model/runtime copies after the selected
  deployment is verified; preserve the earlier Herdr originals and project data.
- [x] Update `docs/wireless-agent.md` with the exact launch command, selected
  model evidence, operator-only autonomy choice, current verification and limits.
- [x] Remove temporary clients/images, keep concise synthetic benchmark results,
  and report what is running and any remaining externally blocked acceptance.

No Git initialization, commits, old-worktree imports, credential reads or private
screen export to an additional provider are part of this plan. A successful
desktop smoke test does not establish arbitrary-task reliability or a perfect model.

## Final evidence

- Selected existing IQ4_XS/b12202: 53/60 synthetic hits, zero timeouts/errors,
  changed-image median 8.87 s and same-image median 0.44 s. Q4_K_M/b12110 was
  52/60 with a 9.86 s changed-image median. Full records are in
  `docs/research/holo-model-comparison-20261111.md` and its JSON companion.
- New launcher tests first demonstrated missing reuse/refusal/wrapper behavior
  (five failures), then passed. Real cold-start shutdown exposed inherited model
  stdio handles; stopping that model immediately unblocked the client. Added
  `wireless_kvm/start_model.py` to detach it with DEVNULL streams/closed inherited
  handles. The final nine startup/process tests passed, including a real harmless
  sleeper proving the parent's output pipe closes while its child stays alive.
- Real cold startup through the final wrapper discovered the five compact tools
  in 4.579 s and exited normally. A second call reused the same model process.
- Live selected-model test: Holo found the Notepad plus icon, exact-bound click
  opened a tab, French typing produced the test message, image/OCR verified it.
  Two acknowledged actions, no replay, then Pause with physical release confirmed.
- Final full command: `.venv-agentic/Scripts/python.exe -B -m pytest tests -q
  -p no:cacheprovider --basetemp=.tmp/system-final-verification-20261111
  --tb=short --maxfail=1`: **3439 passed, 1 skipped, 260 subtests passed in 92.93 s**.
  Ruff passed for `wireless_kvm/start_model.py` and `tests/test_system_launcher.py`.
- Corrected only the saved `wireless-kvm` entry through Codex's local configuration
  API: unified wrapper, French layout, autonomy off, 90-second startup/tool timeout.
  Confirmed those saved fields separately. The current Codex tool registration
  still needs a reconnect/restart; successful temporary-client discovery does not
  claim a hot reload of the existing conversation's tool catalogue.
- Removed the redundant `.tools/holo2` installation (4.11 GiB) and named session
  scratch directories/files after checking resolved paths. Herdr originals and
  synthetic result records remain. Holo health is `ok`; input is paused.

## Later performance follow-up, 2026-11-11

Continue with [the performance results](../../research/performance-upgrade-20261111.md)
and [task checklist](../../../specs/performance-20261111/tasks.md) for the later
17:35–19:35 UTC work window. That work added passive stage timings, raw internal
JPEG transport, exact-frame OCR detection reuse and strict bounded model-profile
reuse. It retained 1024 image tokens after 480 synthetic requests and holdout
regressions at faster profiles. Final Python 3.12 tests: 3505 passed, 1 skipped,
260 subtests; Python 3.14 affected-path checks: 513 passed, 1 skipped, 19 subtests.

The later session did not capture, control, wake or Resume the target. Its tool
catalogue still lacked the five LocalKVM tools, so it could not freshly verify
target connection or physical pause/release. The earlier live proof above remains
historical. The restored model was separately verified healthy, one process,
loopback-only, offline, with the selected 1024-token profile.
