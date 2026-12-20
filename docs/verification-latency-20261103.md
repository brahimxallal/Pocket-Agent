# LocalKVM latency verification — 2026-11-03

Compare these November 3 figures only with runs using the same timing endpoints. The later wireless
barrier measures report delivery. A screen receipt waits for fresh visual evidence of an application
effect and can include OCR time. None of those intervals alone measures physical key release after a
stop. [Wireless delivery boundary](wireless-protocol-v3.md#what-done-proves)

This records the **2.0.2** stage. The [2.0.3 input-pacing follow-up](verification-native-pacing-20261103.md)
supersedes its sleep-based implementation and cancellation measurements. Capture
source is unchanged; the latest full regression result is 1,552 tests plus 32 subtests.

Release **2.0.2** reduces two measured local delays and removes an optional agent tool
round trip. The earlier Wi-Fi firmware deployment remains recorded in the
[OTA report](firmware-ota-20261103.md); this latency work requires no firmware flash.

## Changes

- Encode prepared screenshot crops in a persistent local worker. Limit the relay to
  one active and one waiting request, with deadlines measured from arrival. Stop
  encoding on disconnect/cancellation and discard late results. Unsupported worker
  startup retains the existing canvas fallback; failed submitted jobs are not replayed.
- Use bounded sleeps for timed HID holds on Windows, preserving configured durations,
  interruption checks and held-input refresh. More frequent wakeups are the tradeoff.
- Optional `observe: {}` on MCP/browser-use actions returns input acknowledgement and
  a fresh image together. Capture failure preserves the input result and requires
  observation-only recovery. Requested and returned crop geometry must agree.

Adoption and recovery examples are in [Computer use](computer-use.md#fewer-tool-round-trips).
The [sprint plan](superpowers/plans/2026-11-03-latency-sprints.md) records remaining gates.

## Measurements

All image content in browser tests was synthetic. Real HDMI capture probes returned
numeric timings only; screen bytes were discarded locally. No target typing/clicks,
cloud-model requests or provider-account changes were used for these measurements.

| Workload | Before | After / candidate | Scope |
| --- | ---: | ---: | --- |
| Hidden JPEG1280 total p95 | 1050.2 ms | 59.2 ms | 100 samples per encoder; synthetic prototype |
| Hidden full PNG total p95 | 1114.1 ms | 102.4 ms | Same prototype comparison |
| Visible JPEG1280 total p95 | 41.2 ms | 48.9 ms | Worker is not faster in every condition |
| Normal typing, 111 mixed characters | 5.760 s | 4.133 s | Two runs, fake device, 3 ms reply delay |
| Fast typing, same workload | 3.733 s | 2.766 s | Same 318 HID events; no held-key leaks |
| Production JPEG1280 capture p95 | — | 41.7 ms | 200 synthetic headless browser captures |
| Production full PNG / ROI PNG p95 | — | 54.5 / 23.2 ms | 200 samples each |
| UI acknowledgement to next displayed image p95 | — | 55.2 ms | 200 stub actions; no model or real HID |
| Final production hidden JPEG / full PNG p95 | — | 49.7 / 38.6 ms | 30 samples each after 15-second hidden dwell |
| Final production minimized JPEG / full PNG p95 | — | 31.3 / 41.1 ms | 30 samples each after 15-second minimized dwell |

The live **pre-reload** baseline was 34.438 ms median / 68.482 ms p95 over 12 fresh
JPEG1280 captures, all reported fresh. Current live visibility was not measured.
100 non-actuating ESP32 pings gave 3.030 / 3.349 ms median/p95; 100 REST status reads
gave 1.710 / 15.474 ms. Other synthetic work ran concurrently, so these are not
isolated laboratory results.

Raw timing artifacts are local under `runs/latency-20261103/`,
`runs/latency-input-postpatch-20261103.json`,
`runs/latency-capture-worker-20261103/worker-benchmark-100.json`, and
`runs/latency-ui-integration-20261103/`. The prototype encoder benchmark executes
its own functions; its end-of-run source hash does not prove production execution.
The final production probe is `runs/latency-capture-worker-20261103/production-probe.json`;
its captured script hashes match the final worker implementation. It verified 258
transferable bitmap deliveries, including 86 crops, exact crop RGB values, no silent
fallback and one explicitly forced unsupported-worker fallback.

## Verification status and limits

- Regression tests cover ACK preservation, cancellation/EOF, epochs, returned crop
  mismatch, held modifiers, queue bounds, late frames and worker lifecycle.
- Browser integration covers dimensions, cropped images, stale-click blocking,
  console behavior and absence of page errors.
- Final full Python regression: **1,504 tests plus 32 subtests passed** in 43.82 s,
  exit code 0, with no temporary-directory cleanup warning. Ruff and JavaScript
  syntax checks passed. Earlier socket aborts led to the rejected-POST correction
  documented below; they are not dismissed as transient failures.
  **39 JavaScript tests passed**, including delayed deadline callbacks and unsupported
  worker drawing contexts. The sustained-background production probe passed.
- The existing live helper/viewer has not yet been reloaded into 2.0.2. The optimized
  live capture path and physical target application have therefore not been measured.
  Restart the helper, reload its sole capture window, and reconnect the MCP client.
- Direct LocalKVM MCP tools were absent from this hosted session's tool catalogue.
  Local client and adapter tests do not prove that another host has loaded the tools.
- One combined tool call replaces separate action and screenshot tool calls. No
  inference/network time saving is claimed without measuring the selected model host.
- Crops reduce exported area but do not recognize private pixels or enforce photo-only
  use. Reported crop validation cannot establish that a faulty backend's pixels match
  its metadata. Unknown physical source freshness remains unknown.
- A 5 ms requested sleep slice is not a real-time guarantee. Scheduling, USB delivery,
  application rendering, capture cadence and model inference still take time.

## Research basis

[Chromium's encoder](https://raw.githubusercontent.com/chromium/chromium/main/third_party/blink/renderer/core/html/canvas/canvas_async_blob_creator.cc)
uses idle scheduling for main-thread JPEG/PNG, including a one-second desktop
fallback. Worker conversion avoids that scheduling path. The sustained hidden test
reproduced this mechanism; a brief background test did not reliably trigger it.

[Python sleep documentation](https://docs.python.org/3.14/library/time.html#time.sleep)
and [Windows wait documentation](https://learn.microsoft.com/en-us/windows/win32/sync/wait-functions)
explain the timer distinctions. The implementation decision is supported by local
whole-workload measurements, rather than timer resolution claims alone.

[OpenAI computer-use integration guidance](https://developers.openai.com/api/docs/guides/tools-computer-use-integration)
supports returning an observation after ordered actions. The host controls image
detail, model settings and transport; standard MCP images do not select those settings.

## Continuation audit

The next runtime check still reported helper **2.0.1**, with no source changes since
the verification manifest. The ESP32 link had changed to `no_reply`: three empty
PINGs inside the sandbox and three outside it timed out. Read-only Windows checks
outside the sandbox found a connected IPv4 interface and a route, but the board's
neighbor state was `Incomplete`. This established a temporary reachability problem,
not its cause or a firmware regression. No reset, flash, target input or network
configuration change was attempted. Sanitized evidence is in
`runs/latency-20261103/runtime-continuation-check.json`.

The latest check reported the link up again. Five non-actuating PINGs all returned
`OK`, with median **4.187 ms** (range 3.322–6.887 ms). Recovery is recorded in the
same artifact; its cause is unknown. This verifies protocol reachability at that
time, not click delivery or application behavior. The helper still reports **2.0.1**.

Completion remains unproven. Live activation and measurement are outstanding;
paired production comparisons against both the immediate pre-latency source and
the original computer-use acceptance baseline are now recorded below. The plan's
literal requirement for no worse cancellation response also needs resolution:
bounded sleep trades immediate notification wakeup for more accurate pacing.
Passing functional cancellation tests alone does not establish equal latency.

The reproducible cancellation artifact is
`runs/latency-20261103/hold-cancellation.json`, produced by the adjacent
`benchmark_hold_cancellation.py`. Sixty seeded phase pairs under concurrent browser-test
load measured pause-to-host-hold-return p95 **1.311 ms → 8.590 ms**, with observed maxima
3.333 and 11.376 ms. It never starts the Link worker or a transport. The literal
"without worse cancellation response" criterion is **not met** by this measurement;
it has not been silently relaxed. The earlier lighter probe's roughly 4 ms p95 is
not a general bound. Host release/stop dispatch also waits for the single link worker;
on-device watchdog behavior is separate protection, not a host-release latency measurement.

The simpler interruptible socket-pair/select alternative was measured and rejected before
production changes. For a requested 4 ms wait, 30 samples gave median/p95 12.273/16.599 ms
for select, 14.942/18.353 ms for Condition and 4.598/5.143 ms for the current sleep path.
See `runs/latency-20261103/select-wait-probe.json`. Microsecond timeout units do not
establish microsecond scheduling precision on this machine.

A second, local-only prototype used one reusable precision timer thread to wake an
interruptible condition. Sixty paired cancellation samples gave p95 0.212 ms for the
original condition path, 4.247 ms for current bounded sleep and 0.498 ms for the
prototype. The prototype had no observed idle wakes or leaked thread, but added lifecycle
complexity, did not establish the literal no-regression criterion, and had slightly
slower short holds than current sleep. CPU measurements were too quantized for a reliable
comparison. It was **not promoted to production**. The script and complete scope are in
`runs/latency-20261103/probe_timer_thread.py` and `timer-thread-probe.json`.

### Paired production comparisons

Each comparison below used 200 samples with source provenance verified against the
archives and earlier benchmark hashes. Capture variants were interleaved; post-ACK
tests used sequential version runs with stub SVG responses, not physical HID or model
inference. All browser functional checks passed.

| Baseline scope | Metric | Before p95 | Current p95 |
| --- | --- | ---: | ---: |
| Immediately before this latency sprint | JPEG1280 capture | 72.0 ms | 66.4 ms |
| Same | Full PNG capture | 71.8 ms | 57.9 ms |
| Same, explicit paired ROI supplement | ROI PNG capture | 27.3 ms | 26.3 ms |
| Same | Post-ACK display | 49.8 ms | 48.3 ms |
| Original computer-use upgrade baseline | JPEG1280 capture | 48.2 ms | 39.7 ms |
| Same | Full PNG capture | 67.9 ms | 57.3 ms |
| Same | Post-ACK display | 321.9 ms | 50.9 ms |

The capture regression criterion passes for this sprint's three measured image modes.
The original post-ACK improvement criterion also passes against its documented original
baseline (84.2%); it does **not** establish a new 20% improvement from this sprint
(the incremental change was 3.0%). Historical UI gains must not be attributed to worker
encoding. Results and exact baseline/harness provenance are in
`runs/latency-paired-20261103/gate-results.json` and its adjacent `provenance.json`.

### Follow-up reliability corrections

MCP and browser-use release/cancel results now distinguish priority cleanup requests
from physical device acknowledgement. Four new regression tests failed before the
wording fix and passed afterward. Control endpoint timing/behavior is unchanged.

A subsequent full regression run reported 1,479 passing tests and 32 passing subtests
but failed a denied POST test with a Windows socket abort. A deterministic follow-up proved the server
could parse a rejected POST's unread body as another HTTP request. The fix sends the
rejection, write-half-closes the connection, and discards opaque remaining input with a
64 KiB / 200 ms processing budget before full close. Normal fully consumed POST
connections retain keep-alive. Unsupported transfer encoding is rejected before reading
or declaring a body consumed. Twenty-four deterministic regression cases passed,
including independent review. The final full suite passed **1,504 tests plus 32
subtests**, exit code 0. This failure is no longer dismissed as transient.
[RFC 9112](https://www.rfc-editor.org/rfc/rfc9112.html#section-9.6) describes
the connection-framing and TCP-reset concerns behind staged teardown.
