# Host reliability and capture investigation — 2026-11-03

The observations below belong to the November 3 host investigation. When diagnosing a similar
failure, distinguish a source frame of unknown age, an unconfirmed input and a missing application
effect. Use frame metadata to diagnose freshness, ticket status for delivery, and an independent
observation for application success.
[Current observation and interruption contract](computer-use.md)

The operator reported a 1,050 ms median for fresh screenshots, roughly 1,020 ms in encoding,
22 rejected sequential MCP reads out of 100, and 5.4 seconds to type 111 characters. These are
reported live observations; the measurements below use synthetic data unless stated otherwise.

## MCP sequential-call race

The stdio adapter used worker-thread liveness as its admission flag. A response could reach the
client before that worker finished its cleanup, causing the immediately following call to fail
with a false busy error. The same ordering affected mutating calls and older-protocol batches.

The fix uses explicit read/action admission locks. Under the stdout lock, completed work clears
its action identity and releases its slot before publishing the response. Slow backend work
still occupies its slot; there is no automatic replay, unbounded queue or extra backend parallelism.

- Regression first: deterministic read/action/batch tests failed before the fix and passed after.
- Full Python suite: **1,388 passed, 32 subtests passed**, 41.69 seconds.
- Independent stress check: **1,000 sequential status calls, zero errors**, over real OS pipes
  with a fake backend. Its 0.431-second duration is not a hardware or real-service benchmark.
- Independent review and a blocked-flush probe verified ordered replies, stale cancellation
  rejection, current cancellation delivery and preservation of the next action's identity.
- Ruff passed on the changed Python modules/tests.
- After restoring the original capture code, its **25 UI tests passed**. The retained standalone
  benchmark script passed its syntax check.

Evidence: Python report (historical local artifact at `../runs/verification-host-fixes-20261103-python.xml`),
MCP stress result (historical local artifact at `../runs/verification-host-fixes-20261103-mcp.json`).

## Capture investigation

An initial local-only live probe reproduced the reported delay across ten fresh JPEG1280
requests: median total **1,051.543 ms**, acquisition **13.850 ms**, encoding **1,021.650 ms**.
All returned `unknown` freshness. The probe discarded image bytes locally, saved no image files
and output only whitelisted numeric timing/freshness metadata. It sent no target input.
Live timing metadata (historical local artifact at `../runs/verification-host-fixes-20261103-live-before.json`).

Computer Use subsequently reported that the real viewer was minimized. Its attempt to activate
that viewer was blocked because the tool could not determine the browser URL with enough
confidence to enforce policy. Windows UI control was stopped; no alternative control route was
used to bypass that block. A controlled foreground/background comparison of this live viewer
and a post-change live speed check remain uncompleted.

The independent synthetic benchmark uses an isolated browser and validates actual
`document.visibilityState` before sampling. Playwright's default focus emulation initially kept
pages visible; attaching with `noDefaults` produced genuine hidden-tab measurements. These
tests never open a camera or use target pixels. Chrome version: 156.0.8078.74; ten samples per
condition, two warmups, alternating HTML/Offscreen encoder order:

| Condition | HTML p50 / p95 (ms) | Main-thread Offscreen p50 / p95 (ms) |
| --- | --- | --- |
| Visible JPEG1280 | 20.9 / 28.9 | 23.5 / 38.7 |
| Hidden JPEG1280 | 43.9 / 299.0 | 26.3 / 98.0 |
| Visible PNG1080 | 33.3 / 52.7 | 39.6 / 63.5 |
| Hidden PNG1080 | 38.2 / 62.5 | 36.4 / 66.3 |

No one-second delay reproduced in that synthetic comparison. A separate 200-sample synthetic
1080p30 capture comparison found JPEG p95 52.4 ms versus 52.5 ms and PNG p95 75.2 ms versus
70.8 ms. Seven browser UI checks passed. This validates the tested candidate's basic behavior,
not a fix for the live stall. The reports' `final` labels refer to that rejected candidate.

[Chromium's current encoder source](https://raw.githubusercontent.com/chromium/chromium/main/third_party/blink/renderer/core/html/canvas/canvas_async_blob_creator.cc)
sets a 1,000 ms idle-start fallback on Windows and applies idle encoding to main-thread JPEG/PNG
without an HTMLCanvas/OffscreenCanvas distinction. That mechanism is consistent with the live
measurement, but has not been established as the cause in the exact running browser build.
Simply switching to main-thread OffscreenCanvas does not establish a bypass. The candidate was
therefore **reverted**; `ui/frame.js` and its existing test file match the pre-investigation bytes.
No production encoding optimization was shipped and no live speedup is claimed.

Retained evidence: visible/hidden benchmark (historical local artifact at `../runs/capture-encoding-synthetic/encoding-benchmark.json`),
200-sample capture/UI comparison (historical local artifact at `../runs/host-fixes-ui-synthetic/synthetic-benchmark.json`),
rejected candidate diff (historical local artifact at `../runs/capture-encoding-synthetic/rejected-candidate.diff`), and
the runnable `tests/benchmark_frame_encoding.js`. Synthetic temporary profiles were cleaned up.
Unknown source freshness remains explicit; fresh delivery cannot establish physical HDMI age.

Next capture step: manually show the existing viewer and repeat the timing-only probe, then
return it to the same minimized condition for comparison. If idle starvation is confirmed,
evaluate encoding in a dedicated worker with bounded requests, timeout cleanup and fallback.
Require at least 100 fresh samples per condition, a clear reduction from the one-second stall,
no material foreground p95 regression, and passing ROI/freshness/source-change tests before
adopting it. Keep image pixels local throughout.

## Typing and firmware

The host's normal typing speed inserts 14 ms held + 10 ms released per stroke, and waits for
separate press/release acknowledgements. Compiling 111 plain characters produced 222 frames
and 2.664 seconds of explicit delays. Existing `speed="fast"` uses 6 + 4 ms, yielding the same
222 frames and 1.110 seconds of delays. Shifted and dead-key characters can require more frames.
The reported 5.4 seconds is compatible with host pacing plus transport/scheduling overhead;
the report does not establish the latency of each component.

A default `key` action also includes 60 ms hold + 30 ms release. Its reported 124 ms and a
30 ms click therefore are not directly comparable raw link round-trip measurements.
Keyboard/protocol tests passed: 24 tests and 6 subtests. Default speed was not changed, and no
firmware was flashed. The host sends KEY_PRESS/KEY_RELEASE rather than firmware TYPE_TEXT/KEY_TAP.
The status API does not identify the flashed firmware build; exact source/version remains needed
for a firmware review. Protocol-map compatibility does not prove flashed binary identity.

## Versions and direct tool discovery

The application and agent kit patch versions are now **2.0.1**. The read-only diagnostic reports
`server_version` and `client_version`; its new contract assertion failed before the change and
all four diagnostic tests passed afterward. Release numbers help distinguish updates, but they
are not hashes of a running process or proof that a viewer has reloaded JavaScript.

Before reload, the live service reported 2.0.0, ready capture/HID and no supervision field.
The served frame script matched the source on disk; that does not establish which script an
already-open viewer had loaded. The service was left running; it was not restarted after the
Windows UI policy block. Reconnect the MCP process to load the race fix. The unchanged capture
code does not need a reload for an experimental encoder.

The local CLI reports 0.166.0. The saved `localkvm-agent` entry is enabled, points to the expected
stdio Python script, and has no enabled/disabled tool filter. This conversation's tool catalogue
still has no direct LocalKVM tools. Saved configuration is not proof of an active connection,
and this investigation did not establish the host-side discovery failure's cause.

For local clients, inspect `/mcp` and restart/reconnect the server through the client's controls.
Hosted chat tool availability can differ from local CLI configuration. See the
[official MCP guide](https://learn.chatgpt.com/docs/extend/mcp?surface=cli). No public tunnel,
cloud dispatch or new external service was created to work around discovery.

## Source backup

Three source-only archives cover the changed existing files:
`backups/mcp-race-before-20261103.zip`, `backups/capture-before-20261103.zip`, and
`backups/host-fixes-docs-before-20261103.zip`. Their content hashes are in
the backup manifest (historical local artifact at `../runs/verification-host-fixes-20261103-backups.json`).
They exclude runtime config, tokens, logs and browser profiles. Stop the app before restoring.
The capture archive contains flat entries: restore `frame.js` to `ui/frame.js` and
`test_frame_ui.js` to `tests/test_frame_ui.js`, rather than extracting them into the project root.
