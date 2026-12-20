# Native input pacing — 2026-11-03

The timers below were measured in the Windows native input path. To evaluate a wireless engine
profile, record the selected profile, transport, delivery result and observable target outcome on
that path. [Engine profiles](pocket-engine.md#profiles)

Version **2.0.3** replaces the 2.0.2 sleep-polling hold path with an interruptible
Windows high-resolution timer. Other platforms, unavailable APIs and native failures
use the existing interruptible condition mechanism. No pacing preset, firmware,
provider route or global Windows timer setting changes.

This follows the [2.0.2 latency measurements](verification-latency-20261103.md).
It removes the measured multi-millisecond cancellation penalty while preserving
accurate short holds. It does not establish zero end-to-end latency.

## Implementation and failure behavior

- Each active hold owns one unnamed, non-inheritable timer and one event. No extra
  thread or idle timer is used. Handles close after the wait returns.
- Cancellation checks, event reset/arming, notification and ownership share the
  Link condition lock. A notification before entering the native wait persists.
- Observation expiry caps the wait; long holds retain held-input watchdog refresh.
- Native failures preserve remaining duration through condition waits. A failed
  notification can delay cancellation until the timer or its finite guard returns.
  Neither this path nor OS scheduling is a real-time guarantee.
- Release remains a priority cleanup request, not proof of physical USB release.

## Paired production measurements

Verified archived hold implementations and current production code ran in seeded
randomized order. Shared cancellation/refresh methods were compared as syntax trees,
allowing only the notification-helper call. Machine load was uncontrolled. Results
describe this Windows/Python 3.14 host, not universal limits.

| Measurement | Original condition | 2.0.2 sleep | 2.0.3 native |
| --- | ---: | ---: | ---: |
| Pause-to-host-hold-return p95, 120 samples each | 0.0855 ms | 4.7031 ms | 0.1045 ms |
| Same, maximum | 0.1046 ms | 5.1941 ms | 0.1960 ms |
| 111 mixed characters, normal, median of 3 | 4.845 s | 3.997 s | 3.958 s |
| 111 mixed characters, fast, median of 3 | 4.588 s | 2.420 s | 2.400 s |

Typing used a loopback fake ESP32 with a requested 3 ms acknowledgement delay. Every
run produced exactly 318 key events, left no held keys and reported no fake-device
violations. Native factory use was counted so fallback could not masquerade as a
successful test. These three-run medians are not target-PC typing benchmarks.

Compared with sleep polling, cancellation p95 fell about **97.8%** with typing speed
preserved. Against the original condition, native p95 was about **0.019 ms higher**.
The literal "without worse cancellation response" gate remains **not demonstrated**;
it has not been silently relaxed. No physical release latency was measured.

- Production measurements (historical local artifact at `../runs/latency-20261103/native-acceptance.json`) and
  benchmark (historical local artifact at `../runs/latency-20261103/benchmark_native_acceptance.py`).
- Initial feasibility probe (historical local artifact at `../runs/latency-20261103/native-wait-probe.json`) reused
  handles; production measurements above include per-hold ownership costs.
- Verification manifest (historical local artifact at `../runs/latency-20261103/verification.json`).

## Verification and remaining work

Thirteen integration cases failed against the prior implementation. Native resource
and integration tests then passed: cancellation before waiting, release/resume,
reconfigure/shutdown, expiry, watchdog refresh, failed native operations, cleanup,
and skipped successor input. Independent review found no production blocker; its
unsupported-Windows smoke-test correction was applied. Mocked fallback tests remain
mandatory. The final full suite passed **1,552 tests plus 32 subtests** in 39.74 s,
exit code 0. A sandboxed attempt failed on Windows temporary-fixture permissions;
the authorized outside-sandbox run was clean. Production source parses as Python
3.8 and Ruff passed. An isolated 500-cycle native creation/notification/wait/close
check left the process handle count unchanged (126 before and after).
Capture/JavaScript source is unchanged.

The last successful helper check reported **2.0.1**. The final two checks instead
received connection refused; its cause is unknown. Loading the helper/viewer,
reconnecting MCP, numeric-only live capture measurement, physical target acceptance
and timing through the chosen model host remain outstanding. No private screen or
typed data was sent to a model during these tests.

## Primary references

[Microsoft's timer API](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-createwaitabletimerexw)
documents high-resolution timers from Windows 10 version 1803. The
[multiple-object wait API](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-waitformultipleobjects)
supports timer/event waiting and requires handles to stay open during a wait.
[Relative timer deadlines](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-setwaitabletimer)
use negative 100-nanosecond units; these units are not an accuracy guarantee.
