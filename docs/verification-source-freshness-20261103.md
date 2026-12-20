# Capture-track freshness repair — 2026-11-03

This record concerns timestamps and frame identity on the browser capture relay. When verifying a
wireless action, preserve the observation and control epoch together and check fresh application
evidence after input. Repeated pixels alone cannot distinguish a stationary scene from a stalled
source. [Current computer-use contract](computer-use.md)

The operator reported changing screen content with unknown source freshness. The prior relay
relied on `requestVideoFrameCallback` presentation progress. A covered/minimized viewer can
stop that progress while `ImageCapture` still acquires pictures; the old code deliberately
reported unknown in that case. It also associated presentation evidence with a separately
acquired bitmap rather than a timestamp attached to that exact frame.

The relay now prefers `MediaStreamTrackProcessor` where exposed in the viewer's context.
It continuously consumes a one-frame processor queue, retains one latest frame, and exports
a clone only after a new advancing timestamp arrives following the request. Superseded,
duplicate, cancelled and stopped frames are closed; readers are cancelled/released without
stopping the original capture track. A stalled source returns its last frame marked stale
after a bounded 1.5-second wait. Replayed timestamps never satisfy a new request. Source changes
and ended tracks discard old observations. ImageCapture/video remain compatibility fallbacks.

`source_age_basis` / `X-Source-Age-Basis` distinguishes:

- `capture_time`: valid `VideoFrame.metadata().captureTime`, when the browser exposes it.
- `track_timeline`: advancing source timestamps anchored to the earliest observed delivery.
  This measures a **lower bound** on age; initial card/driver buffering is unmeasured.
- `video_presentation`: presentation progress in the compatibility fallback.
- `unknown`: no usable timing evidence.

Source-specific timestamps are never subtracted directly from the performance clock.
Acquisition/encoding and relay residence count toward age. Known source age continues advancing
while an observation is held, so it cannot authorize coordinates after reaching three seconds.
The API, OpenAPI and Python/MCP metadata preserve the timing basis. Physical HDMI pixel age
is not established by relative progress or by a browser/driver capture-time estimate.
See the [W3C clock model](https://w3c.github.io/mediacapture-extensions/#video-timestamp-concepts)
and [Chrome's raw-track API documentation](https://developer.chrome.com/docs/capabilities/web-apis/mediastreamtrack-insertable-media-processing).

## Verification

- Regressions failed before their corresponding changes, including missing raw-track support,
  dropped timing metadata, observation age not advancing, undocumented headers, and replayed
  timestamps returning fresh observations.
- `py -3.14 -m pytest tests -q --basetemp=.test-temp/freshness-final
  --junitxml=runs/verification-freshness-python.xml`: **1,568 passed, 32 subtests passed**, 40.04 s.
  JUnit report (historical local artifact at `../runs/verification-freshness-python.xml`).
- `node --test tests/test_frame_ui.js`: **57 passed**. Covers visible/hidden raw capture,
  timestamps with unrelated origins, capture-time validation, delays, duplicates/replays,
  stalls, cancellation, replacement, cleanup, fallback, encoding, ROI and existing UI behavior.
- `node tests/test_freshness_browser.js`: Chrome **156.0.8078.74**, isolated temporary profile
  and a fake camera only. Presentation callbacks disabled. Verified actual document visibility.
  **12 visible + 12 hidden captures** all returned `track_processor`, `track_timeline`, finite
  ages, advancing sequences and fresh status. Maximum relative age: visible **145.3 ms**,
  hidden **12.0 ms**. These are synthetic functional checks, not hardware latency benchmarks.
  Ended capture rejected. Temporary browser profile removed by the harness.
- Ruff passed on all changed Python code/tests. JavaScript syntax checks passed.
- Read-only live diagnostic confirmed the existing service, capture and HID were ready.
  No target input, target screenshot export, real-camera capture or private-screen inspection
  was performed. The running service/viewer was not restarted, and live hardware freshness
  with the new code remains unverified.
- Automatic approval review rejected removal of `.test-temp/freshness-final` with
  `blocked by policy`. That test scratch directory remains; no alternate deletion was attempted.

Restart LocalKVM Agent/reload its capture viewer, then reconnect MCP processes to activate
both sides of the update. On browsers without raw-track support, unknown timing can remain
legitimate; the update does not manufacture capture timestamps.
