# Computer-use upgrade verification — 2026-11-03

Use this November 3 report for the core REST/Python and viewer behavior it tested. For current
wireless compact MCP, check the startup mode, observation binding and approval path before
interpreting an action result.
[Interface and compatibility guide](computer-use.md#interfaces-and-compatibility)

**Historical verification:** the supervision requirements tested below were subsequently removed
at the operator's request. See [current removal verification](verification-remove-supervision.md)
and [the current guide](computer-use.md). Earlier test counts and measurements remain unchanged.

At the time of this verification, the root application contained the supervised upgrade described in
[the setup and protocol guide](computer-use.md). The original viewer/console layout is retained.
No live capture device, target PC input, private runtime configuration, credential, provider
account or cloud model was used for verification. Supervision was not enabled in the operator's
live config. This folder has no Git metadata; no commit or pull request was created.

## Checks

| Check | Result / scope |
| --- | --- |
| Full Python suite | **1,383 passed + 32 subtests**, 34.42 s, exit 0; JUnit evidence (historical local artifact at `../runs/verification-20261103-python.xml`) |
| Deterministic fault scenarios | Includes 1,000 seeded interruption/failure scenarios plus boundary regressions in the full suite |
| JavaScript synthetic unit checks | **25/25**, including opaque IDs, ROI mapping, hung fetch/body/decode, source replacement, background freshness, stale gestures and post-ACK refresh |
| Chrome synthetic UI | **7 checks**, no page errors; original console, full screen, detail, stale-state screenshots retained |
| Real-app Chrome with fake camera/ESP32 | **33/33**, exit 0 on final integrated code; no console errors or protocol misuse |
| Ruff | All changed Python implementation/adapters and new regression files checked; passed |
| Runtime syntax | 23 Python runtime files parse with Python 3.8 grammar; actual test execution used Python 3.14, not a Python 3.8 runtime |
| Safe demo | One synthetic click, synthetic typing, changed image, input acknowledged, paused at end; exit 0 |
| Rollback archive | SHA-256 verified all 60 archived source files against its manifest |

Final Python command:

```text
py -3.14 -m pytest tests -q -p no:cacheprovider --basetemp runs/verification-20261103-final2-temp --tb=short --junitxml=runs/verification-20261103-python.xml
```

Windows sandbox permissions prevented temporary test-directory access. Authorized runs outside
that sandbox used the same fake-device fixtures. The first integrated run passed 1,382 tests and
failed a test that assumed no pre-existing queue entries. Capture attachment now schedules a
safety release. The assertion now compares the complete queue before/after capacity rejection;
the full rerun above passed. Temporary fixture directories were removed after verification.

Use `node tests/test_frame_ui.js` for dependency-free JavaScript checks. The browser harness is
`node tests/test_ui_browser.js <artifact-directory> [baseline-frame.js]`; baseline-agent.js next
to the optional baseline frame enables post-action comparison. Baseline source was extracted
from the source-only rollback archive; extracted scratch copies were removed afterward.

The real-app test command is `python tests/e2e_browser.py --chrome <chrome.exe> --out <directory>`.
It needs a local Python environment with Playwright. This run reused an existing local cached
Python environment; no global packages or browsers were installed. Captures in
fake-esp32 (historical local artifact at `../runs/capture-ui-synthetic/fake-esp32`) contain only the synthetic camera/UI.

## Performance evidence

Chrome 156.0.8078.74; animated synthetic 1920×1080 canvas with a 30 fps stream. Capture comparison
alternates baseline/final order, uses eight warmups and 200 measured samples per mode. Post-ACK
comparison uses 200 samples per version with loopback stub REST and synthetic SVG images.
These numbers exclude HDMI buffering, actual USB/HID acknowledgement and provider latency.

| Measurement | Baseline p50 / p95 | Final p50 / p95 |
| --- | --- | --- |
| JPEG, width 1280 | 38.2 / 51.4 ms | 38.0 / 50.3 ms |
| Full PNG | 52.3 / 69.7 ms | 52.6 / 68.7 ms |
| ACK to newly displayed picture | 314.9 / 326.8 ms | 31.3 / 74.6 ms |

Post-action p95 improved **77.2%** in this workload. Both capture modes met the target of no
regression above 10%; their small differences should not be generalized as a hardware speedup.
The optional ROI PNG measured 15.2 / 26.2 ms and about 3,126 bytes versus 256,222 bytes for a
full PNG. ROI content/size determines the benefit.

Raw samples and exact UI code hashes (historical local artifact at `../runs/capture-ui-synthetic/synthetic-benchmark.json`)
are retained, together with an earlier sequential run that failed the capture target (historical local artifact at `../runs/capture-ui-synthetic/synthetic-benchmark-sequential-before-fix.json`).
The full-frame drawing path was restored to its simpler original form, and baseline/final
capture measurements were interleaved to reduce scheduling bias. The final measurements above
passed both targets; a physical-device benchmark remains necessary before promising those gains
on a real installation.

## Delivered priorities

| Priority | Delivered change | Evidence |
| --- | --- | --- |
| P0 | Failure cleanup, atomic queue cap, operator pause, bounded runs, epoch invalidation | Link/supervised API tests; failures, reconfiguration, late callbacks, repeated Resume |
| P0 | Local client transport and disclosure controls | Loopback-only URL, no proxy/redirect, forced browser-use telemetry/sync flags off, sanitized errors |
| P1 | Exact-image actions and safe recovery | Observation/geometry/TTL/source tests; expiry at dispatch, no replay, request-ID conflict and lookup |
| P1 | Responsive adapters | MCP lifecycle/schema, bounded workers, stalled-read cancellation/EOF, browser-use image/context contract tests |
| P1 | Capture feedback and speed | Bounded capture/encode/decode, freshness distinctions, fresh post-ACK fetch, optional source ROI, benchmarks above |
| P2 | Adoption and rollback | Diagnostic, safe demo, protocol/OpenAPI documentation, regression tests, source archive and manifest |

Independent reviews found and led to regression fixes for stale modifier state after reconnect,
delayed cancellation crossing control epochs, capture changes during compilation/queueing,
run-limit callbacks pausing a newer run, observation expiry after admission, Resume accounting,
opaque UI IDs parsed as numbers, background presentation mistaken for source staleness, and
MCP read calls blocking cancellation. Relevant defects were reproduced before their fixes.

## Boundaries that remain

- Full-screen computer use is possible. ROI does not limit disclosure or remove sensitive
  pixels. Partial-screen cloud use requires a separately verified local extraction/preview/egress
  boundary; hold cloud dispatch until that exists and is authorized.
- Same-origin UI has operator controls, including Resume. A browser agent able to operate that
  UI is not technically isolated from those controls. Default MCP/bearer paths restrict Resume.
- HID acknowledgements do not prove business success. Unknown/partial outcomes require review.
  In-memory duplicate suppression does not survive restart/expiry and is not exactly-once delivery.
- Capture-card buffering, direct input on the target, process/power loss and provider retention
  remain outside the guarantees of this software. Unknown source age stays unknown.
- Cloud providers, real hardware timing, installed browser-use runtime and native provider action
  APIs were not exercised. Generic MCP/REST compatibility is not certification of a model/host.
- Scheduling and native provider runners remain separate work. Legacy compatibility remains explicit; server supervision is opt-in.

## Source record and rollback

Source manifest (historical local artifact at `../runs/verification-20261103-source.json`) records modified baseline files,
new files and their final hashes. The root source archive is
`backups/computer-use-20261102-234042.zip`, with the adjacent SHA-256 JSON manifest.
It excludes runtime settings, state, tokens, recordings, logs and browser profiles.

Stop the app before rollback. Restore the archive's listed files and remove only new upgrade
files listed in the source manifest. The historical `workstation-upgrade/START_HERE.md` received
only a notice pointing to the root guide; removing that notice restores its prior content.
Do not delete or overwrite private runtime data as part of source rollback.
