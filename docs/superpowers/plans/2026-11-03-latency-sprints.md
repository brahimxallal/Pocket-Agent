# LocalKVM latency sprints

This is the original latency work order. Use its verification record to identify the completed sprint, then use the current benchmark’s fixture and timing boundaries when repeating a comparison on the consolidated tree. [Sprint verification](../../verification-latency-20261103.md) · [Engine benchmark](../../../bench/README.md)

> For agentic workers: use the installed Superpowers subagent development,
> debugging, test-first and verification skills, with Karpathy's guidelines.

**Goal:** minimize the complete observe → model decision → input → verification
latency for computer-use agents, including the requested GPT-6.1 Terra, without
weakening input correctness, freshness, privacy, or interoperability. Literal zero
latency is physically impossible; measure the remaining cost rather than promise it.

**Architecture:** retain the local HDMI/browser capture, loopback REST service,
MCP/browser-use adapters and acknowledged ESP32 HID protocol. Change measured
bottlenecks in place. Compare dedicated-worker image encoding with the current path,
make timed input holds accurate, and optionally return a fresh observation with an
action result to eliminate an unnecessary model/tool round trip.

**Tech stack:** browser Canvas/ImageCapture/Web Workers, Python standard library,
MCP, existing ESP32-S3 firmware. No additional cloud service, public tunnel, capture
backend, firmware upload or model dispatch is required for the first changes.

## Evidence and boundaries

- Current live baseline, 12 fresh JPEG1280 quality .85 captures: total p50 **34.438 ms**,
  p95 **68.482 ms**; capture p50 **6.6 ms**, encode p50 **24.0 ms**; all source freshness
  reports `fresh`. Image bytes were discarded locally. See
  `runs/latency-20261103/live-baseline.json`.
- The previous 1051 ms screenshot / 1022 ms encoding stall is historical evidence,
  **not reproduced in the current live baseline**. A previous main-thread
  OffscreenCanvas change was reverted because it did not fix that mechanism.
- Native firmware was flashed and returned neutral-release ACKs around 4 ms. Those
  individual observations do not establish click/application latency percentiles.
- Fake-device input measurements confirmed Windows condition-wait overshoot. At
  identical pacing with a 3 ms fake ACK and 111 mixed characters, normal typing fell
  from 5.760 to 4.133 seconds; fast fell from 3.733 to 2.766 seconds. Each retained
  318 HID events. These are two repetitions per preset, not physical target results.
- A 100-sample synthetic encoder comparison reproduced hidden-window tails:
  JPEG1280 total p95 was 1050.2 ms on HTML canvas versus 59.2 ms in a worker.
  Visible JPEG p95 was 41.2 versus 48.9 ms, so the benefit is predictable background
  performance, not a speedup in every condition. Main-thread OffscreenCanvas retained
  the idle-encoding stall. This benchmark used independent prototype functions;
  production integration is verified separately.
- No private screenshots, typed data, credentials or logs may be sent to another
  provider. Live capture profiling reports numeric metadata only. Use synthetic
  visual data for browser fixtures. A cloud model benchmark needs separately
  established account controls and authorization; model capability is not proof of
  the active session's configuration or observed latency.

## Sprint 0 — measured baseline and research

- [x] Revalidate source, running service and latest firmware deployment evidence.
- [x] Measure fresh live captures with numeric-only local output.
- [x] Read current primary browser and OpenAI computer-use documentation.
- [x] Finish synthetic HTML/main-Offscreen/worker and input/HTTP/MCP baselines.
  Readback-context tuning is deferred: the worker fixes the measured scheduling
  mechanism without an additional rendering heuristic.

Relevant primary sources:

- [Chromium encoder implementation](https://raw.githubusercontent.com/chromium/chromium/main/third_party/blink/renderer/core/html/canvas/canvas_async_blob_creator.cc):
  main-thread JPEG/PNG uses idle encoding; worker conversion takes a different path.
- [OffscreenCanvas conversion](https://developer.mozilla.org/en-US/docs/Web/API/OffscreenCanvas/convertToBlob)
  and [bitmap ownership](https://developer.mozilla.org/en-US/docs/Web/API/OffscreenCanvas/transferToImageBitmap).
- [Chromium hidden idle-period cutoff](https://raw.githubusercontent.com/chromium/chromium/main/third_party/blink/renderer/platform/scheduler/main_thread/main_thread_scheduler_impl.h):
  short visibility tests can miss the delayed background stall.
- [Python sleep timing](https://docs.python.org/3.14/library/time.html#time.sleep)
  and [Windows wait functions](https://learn.microsoft.com/en-us/windows/win32/sync/wait-functions):
  timer behavior depends on the primitive and OS scheduling; no hard real-time promise.
- [OpenAI computer-use integration](https://developers.openai.com/api/docs/guides/tools-computer-use-integration):
  execute allowed actions in order and return a screenshot after the batch. Host
  image-detail settings and screenshot dimensions must preserve usable visual detail.
- [GPT-6.1 Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra):
  documented computer-use/MCP support; this does not prove active host availability.

## Sprint 1 — reduce unnecessary waits and tool turns

Files: `kvm/link.py`, focused input tests; `agent_kit/mcp_server.py`,
`agent_kit/browser_use_tools.py`, `agent_kit/kvm_client.py`, adapter tests.

- [x] Measure `Condition.wait` versus high-resolution `time.sleep` on this machine;
  choose a bounded, interruptible hold implementation only if the actual Link
  benchmark confirms the benefit. Preserve pause/epoch checks and held-input refresh.
- [x] Add optional `observe: {}` to existing action tools. Omission keeps current
  behavior; the object requests a fresh screenshot **after terminal ACK**.
  Capture options: width, format, quality, grid and optional ROI. Inherit the
  grounding observation's ROI when no new ROI is explicitly supplied.
- [x] Preserve ACK, ticket and request identity if capture fails. Report the action
  as acknowledged with an observation error, instruct observation-only recovery,
  and never replay the input automatically. Keep cancellation/release responsive.
- [x] Surface capture/encode/source-sequence metadata already available in headers.
- [x] Replace fixed one-second prompt advice with immediate fresh observation and
  further observation only when the application state actually needs time.

Required assertions include:

```python
assert calls == ["action_ack", "fresh_capture"]
assert combined["action"]["request_id"] == original_request_id
assert capture_failure["action"]["ok"] is True
assert capture_failure["observation_error"]["recovery"]  # observe only; no replay
assert returned_roi == reference_roi  # when the caller did not override it
```

Reject pending/uncertain actions as a source of successful verification; preserve
the old tools, exact-image coordinates and epoch/source checks. Measure one model
tool round trip instead of two; do not label fake-tool time as model inference time.

## Sprint 2 — predictable fresh-frame encoding

Files: `ui/frame.js`, optional `ui/frame-encoder-worker.js`, `kvm/server.py` static
route/CSP, `tests/test_frame_ui.js`, synthetic browser benchmark.

- [x] Benchmark HTML canvas, main-thread OffscreenCanvas and dedicated-worker
  OffscreenCanvas in visible/hidden/minimized
  isolated synthetic windows. Include crop/draw/transfer/encode and payload bytes.
- [x] Implement the measured winner with a bounded worker lifecycle if supported.
  Crop and scale before the worker transfer; keep the frame local. Use a same-origin
  external script and narrow CSP. Preserve a working fallback for unsupported or
  failed workers without unbounded queues or accumulated late jobs.
- [x] Preserve source age, crop coordinates, grid, deadlines and changed-track
  rejection. Close transferred bitmaps and terminate failed/stopped workers.
- [x] Test late completions, timeout/reconnect, worker failure, pixel dimensions,
  ROI content and successful fallback using synthetic data.

Do not ship a branch merely because its isolated encoder number is lower. Compare
whole request cost and correctness, and retain the simple path where a branch adds
cost without a measured or mechanism-supported benefit.

## Sprint 3 — integration, adoption and acceptance

- [x] Run focused regression tests, then full Python/JS checks and synthetic browser
  integration. Store source hashes, p50/p95 timings and workload definitions.
- [ ] Re-measure live fresh capture locally in comparable conditions after loading
  the changed viewer. Report visibility and runtime version uncertainty honestly.
- [x] Compare 111-character synthetic typing at identical configured pacing/ACK
  delays; aim to remove timer overshoot, not silently reduce reliable HID holds.
- [x] Demonstrate optional action+observation reduces tool calls while preserving
  failures, cancellation and privacy. Document recommended use for GPT/Claude and
  the boundary at which the client controls model settings/transport latency.
- [x] Update sprint results and identify the next largest measured cost. Physical
  target-app behavior and real model latency require evidence at those layers.

Acceptance: no correctness regression; fresh-image p95 remains below **150 ms** in
the healthy tested live condition and improves where measured; no unbounded encode
queue or stale-frame substitution; actual short holds approach requested durations
without worse cancellation response; optional verification takes one tool call;
ROI never silently expands; no secrets or private images enter external tools.
These local criteria are milestones, not proof the entire persistent goal is done.

Continuation audit: do not treat "without worse cancellation response" as passed
from functional tests. An initial in-memory comparison found the bounded-sleep
hold returning several milliseconds later after notification than Condition.wait.
Preserve a reproducible measurement and resolve/report this tradeoff explicitly.
Also compare current production capture against the immediate pre-latency source;
the older 20% post-ACK improvement criterion uses its original upgrade baseline,
not an arbitrarily selected faster or slower source snapshot.

## Current acceptance state

Sprints 0–2 are implemented and locally verified. Sprint 3 is partially complete:
1,552 Python tests, 32 subtests and 39 JavaScript tests pass; production-script browser
checks passed, including sustained hidden/minimized operation. See
[the verification report](../../verification-latency-20261103.md) and
`runs/latency-20261103/verification.json` for scope, artifacts and limitations.

The last successful helper check reported 2.0.1; updated source is 2.0.3. The final
two checks received connection refused, so service activation is still outstanding.
A temporary ESP32
reachability failure recovered: the latest five non-actuating PINGs all returned
OK, median 4.187 ms. The cause of the interruption is unknown. Loading the helper,
capture window and adapter, then numeric-only live remeasurement, remains outstanding.
The active hosted session has no direct LocalKVM tools. Actual model-host inference,
transport and target rendering latency have not been measured. Those are the next
measurement boundaries; no additional speculative local optimization is justified
by the completed benchmarks. Real input acceptance still needs a disposable target
test with an authorized observation route.

Paired capture checks passed for JPEG, full PNG and ROI PNG. The original upgrade's
post-ACK improvement criterion passed against its original baseline (84.2%); this
latency sprint's incremental post-ACK improvement was 3.0%. The literal no-worse
cancellation criterion remains unproven. The 2.0.2 sleep path added a measured
multi-millisecond delay. A third, threadless native timer/event candidate was then
implemented after successful feasibility tests; production p95 was 0.1045 ms versus
4.7031 ms for sleep and 0.0855 ms for the original condition in a fresh paired run.
The approximately 0.019 ms difference from the original remains explicit. Native
failure/unavailability falls back to interruptible condition waits. See the
[2.0.3 verification](../../verification-native-pacing-20261103.md), including typing,
race/resource tests and the unchanged physical/model-host measurement boundaries.
Release acknowledgement wording and rejected-POST framing corrections remain
included in the clean final regression run.
