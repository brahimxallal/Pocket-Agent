# Capture reliability fix — 2026-11-15

For reproduction, use the [capture repair tests](../../tests/test_capture_fix.py). The subsequent [remote capture correction](../pocket-tailnet/remote-phase-fix-20261116.md) addresses a different failure during tailnet preflight. Identify the failing stage before comparing their results.

Helper: Claude Opus 5.5 for root t7g. Clone `wt/review`, branch
`pocket-observe-fast-20261115`, baseline 0bcf511. Uncommitted, for root to
review and commit. Synthetic only: no devices, credentials, runtime state,
images of a real screen or input.

## Change (75 insertions, 11 deletions plus a new test file)

- `wireless_kvm/bridge.py`: `FrameError(code, message, details=None)`. The 750 ms
  download check now attaches `stage=download`, `attempt` (`fetch`, or `barrier`
  for the legacy two-frame barrier), `header_age_ms`, `round_trip_ms`,
  `age_upper_bound_ms`, `limit_ms=750` and `bytes`. Limits, ordering, the
  watermark and the discard path are unchanged; the discard is still never
  stale-checked.
- `agent_kit/wireless_client.py`:
  - The 3000 ms processing check on both `screenshot` and `frame` attaches
    `stage=processing`, `age_upper_bound_ms`, `download_bound_ms`,
    `processing_ms` and `limit_ms=3000`.
  - `_capture_error` adds an allowlisted copy as `body["capture_diagnostics"]`
    (enumerated strings, plus finite non-negative numbers between 0 and 1e9)
    and says `(download stage)` or `(processing stage)` in the message. Other
    reasons, such as timeout or reused, get no diagnostics. No exception text or
    device text is copied.
  - Error-only recovery: in `screenshot(fresh=True)` only, after a
    download-stage `frame_stale`, the client waits once for a fixed
    `STALE_REFETCH_BACKOFF_S = 0.25` and then makes one more `GET /frame`
    against the same discard watermark. It never repeats. The wait is sliced
    at 25 ms or less and aborts with `stale_control` as soon as the control
    epoch changes or the client closes (Pause, release, cancel, close). A
    refetch that is also stale reports `attempt=refetch` and `backoff_ms=250`.
    Success paths are untouched: no added wait or request.
- `tests/test_wireless_agent.py:479`: an intended contract update. A stale
  fresh observe now makes 3 frame GETs instead of 2.
- `tests/test_capture_fix.py`: 18 new tests.

## Evidence

- RED, before implementation: 13 failed, 5 passed. The 5 that passed guard
  behaviour that already existed (other reasons carry no diagnostics; a Pause
  during the download admits no image).
- GREEN: `tests/test_capture_fix.py` 18 passed. Related suites
  (`test_capture_fix`, `test_wireless_agent`, `test_wireless`,
  `test_agentic_engine`, `test_typing_secrets`, `test_agentic_server`,
  `test_wireless_tailnet_proxy`, `test_wireless_frames_benchmark`,
  `test_pocket_speed_review`, `docs/research/probes/phone_frame_age.py`):
  **1273 passed in 49.23 s**, `--basetemp=.pytest-tmp-capture-fix-opus-green5`.
  Ruff on the touched Python files: clean. Root runs the full suite.
- Synthetic cadence sweep. This uses the probe's device model through the real
  `WirelessAgentClient` and `Bridge` on a simulated clock, with a 5 ms phase
  step and a 10 ms uplink. These are model inputs, not device measurements:

| I (ms) | body T (ms) | stale before | stale with one 250 ms backoff |
|---|---|---|---|
| 430 | 383 | 7/86 | 0/86 |
| 430 | 453 | 29/86 | 0/86 |
| 500 | 420 | 22/100 | 0/100 |
| 355 | 453 | 14/71 | 13/71 (control case: not universal) |

  Why it works in the model: a stale result means the selection age is above
  B = 750 - (uplink + T). The refetch shifts the phase by
  (T + 2·uplink + 250) mod I, so it recovers when that shift lands the
  selection inside [0, B). With I ≈ (T + 2u + 250)/n the phase barely moves,
  which the 355/453 case shows.

## Guarantees (tested)

- No stale image is admitted. The 750 and 3000 ms limits are unchanged, and
  every image admitted in the sweep had a true receipt age under 750 ms.
- Read-only: only `GET /status` and `GET /frame`. No input, reconnect, resume
  or replay. At most 3 frame GETs per fresh observe, all on the same watermark.
- A Pause or close during the backoff skips the refetch (`stale_control`, 2
  GETs). A Pause during the candidate GET returns no image.
- Latency added only on error: 250 ms plus one GET, under the existing socket
  timeouts. Those timeouts apply per socket operation, so one GET is not
  capped at 3 s of wall-clock time if the body arrives in slow pieces.
- Pause latches immediately, because `_release` calls `_stop_local` before it
  acquires `_operation`. The backoff loop notices the epoch change within
  25 ms and gives up `_operation`. The physical `release_all` then proceeds
  through the normal serialization.
- The observe tool's error `structuredContent` carries `capture_diagnostics`
  (tested through `AgenticMcpServer.call_tool`). It contains no image block and
  no private text.

## Limits and remaining work (not done, by instruction)

- Act path: `typing_secrets.public_action_error` copies only
  `capture_reason`. Diagnostics need it to copy `capture_diagnostics`, which
  is already allowlisted by `_stale_diagnostics`. Root-owned file.
- Engine `run`: `engine.py`'s result has only `code=no_screen`. Exposing the
  numbers needs an edit there. Engine `frame()` gets diagnostics but no
  backoff refetch: it was not modelled, and barrier semantics differ.
- Successful observes do not report whether a refetch happened. `Screenshot`
  lives in `kvm_client.py`, which I did not edit.
- The sweep proves only the model. Live value is unmeasured. Next check: the
  sole-controller metadata run (diagnosis next check 2), then read
  `capture_diagnostics` from real failures to split phase/cadence from
  transport (r alone > 750 - margin) and processing.
- Root independently reran `tests/test_capture_fix.py`: 18 passed in 1.31 s,
  same sweep counts. Implementation frozen; root integrates.
