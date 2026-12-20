# Tailnet capture-phase preflight: design review (2026-11-16)

This review refers to the preflight design before the implementation and hardware checks. Follow the [capture-phase record](capture-phase-20261116.md) for the resulting behavior and the [remote correction](remote-phase-fix-20261116.md) for the later high-RTT case.

Reviewer: Claude (map helper), read-only. Source: `wt/pocket` HEAD `73bd070`,
`wireless_kvm/bridge.py` and `agent_kit/wireless_client.py` only. No devices, network,
builds, edits or credentials. Verdict: **sound in shape. Fix B1 before implementing
(a likely regression on an idle socket, not seen on hardware). M1 to M4 are must-fix
details. Nothing else blocks.**

## Blocker

**B1. Preflight-first loses the existing idle-video-socket reconnect.**
`Bridge._read_frame` (bridge.py:367-387) loops twice on `ConnectionError` ("A peer
may have closed an idle video socket"). `Device.prepare_video` only connects when
`sock is None`, so it cannot detect a socket the peer already closed. Once the metadata
read on that socket goes first with the rule "metadata failure: no image GET/retry",
a peer-closed idle socket fails the observation with `capture_transport`. The frame GET
used to recover by reconnecting once. The engine `frame()` path has no discard GET
before it, so after any idle gap (a long action script) it is the path most exposed.
The phone experiment ran captures back to back and did not cover this case.
Fix (choose one, and test it):
- (preferred) allow exactly one reconnect for the metadata read on `ConnectionError`,
  matching `_read_frame`. Count it in the 8-read/1 s budget. A metadata GET is
  read-only and idempotent, never input, so the "never replay uncertain input" rule
  does not apply. The retry stays on the video socket.
- or fail open: on a metadata *transport* error, skip phase selection and run the
  existing frame GET, which keeps its own reconnect and the unchanged 750 ms guard.
  Validation failures (boot, capture_epoch, malformed) must still abort (see M3).

## Must-fix details

**M1. `use_video` must force `control = False` in `_request_once`.** `/frames` is in
the control route set (bridge.py:167). If only `video` is set, `control` also stays
true. Then `_configure_control_socket` runs on the video socket, an unconnected
`_control_conn` object gets created, `_control_used_at` is updated, and any exception
runs **`close_control()`**, which tears down the healthy input socket. Write it as
`video = use_video or <frame route>; control = not video and (...)`. Add a test: after
a failed metadata read, `_control_conn` is the same object and still open.

**M2. Diagnostics allowlist drops `stage="preflight"`.** `_DIAGNOSTIC_ENUMS["stage"]`
holds only `("download", "processing")` (wireless_client.py:26). `_stale_diagnostics`
then returns `None`, so a preflight timeout reports no `capture_diagnostics` and no
"(… stage)" suffix. Add `"preflight"`. Any new numeric fields (for example
`preflight_reads`, `preflight_ms`, `last_age_ms`, `metadata_rtt_ms`) must go into
`_DIAGNOSTIC_NUMBERS` or they are silently dropped. Keep them numbers or enums only:
no text, crc or ids.

**M3. Validation failures must map to the existing outcomes, not to `frame_stale`.**
Copy `WirelessAgentClient.frame_meta` (wireless_client.py:484-503):
- `boot_id != self._boot` → `_stop_local()` + `stale_observation`.
- `capture_epoch` not an int ≥0, or `!= self._capture_epoch` → clear `_source`/`_dimensions`,
  `_stop_local()`, then `stale_observation`.
- Malformed `id`/`age_ms`/`interval_ms` (use `type(v) is int`, which rejects bool,
  plus ≥0 and sane upper bounds) → `capture_failed`/`ValueError` path, no image GET.
Only "no fresh phase found within budget" becomes `FrameError("frame_stale", stage="preflight")`.
That keeps the download-only refetch rule (wireless_client.py:296) from firing on it.

**M4. Watermark comparison must follow `_frame_locked`'s boot-reset rule without changing
state.** `_frame_locked` resets `last_frame` to 0 when the frame boot changes
(bridge.py:426-427). If the preflight compares metadata `id` with `bridge.last_frame`
from an older `frame_boot`, a new boot's small ids can never pass. The result is a
false `frame_stale preflight`, mostly on the engine path, which has no discard first.
Use `watermark = bridge.last_frame if meta.boot_id == bridge.frame_boot else 0`.
Read both under `bridge.lock`. Never write `last_frame`/`frame_boot` (that matches
"don't move watermark").

## Cancellation, Pause, epoch: confirmed correct, with notes

- Pause, close and Release all go through `_stop_local`, which rotates `_epoch` under
  `_state` (wireless_client.py:102-111). So an epoch check between reads and waits is
  sufficient. The extra `_closed` check is harmless.
- `_release` takes `_stop_local` first and then waits for `_operation`
  (wireless_client.py:199-201). The per-read epoch check is what limits Pause→`release_all`
  latency to one in-flight metadata read rather than the whole 1 s budget. Keep the check
  **immediately before** `bridge.screenshot` as well as between reads.
- **Do not wait with `bridge.cancelled.wait(slice)`.** It is already set while paused, so
  it returns at once and the wait turns into a busy loop that burns all 8 reads. Use
  `time.sleep(min(remaining, 0.025))` the way `_stale_backoff` does. Never test `cancelled`
  as a ban, and never clear it (confirmed: paused observation must still work).
- An epoch abort must raise `LocalKVMError("stale_control", …)` so it leaves through
  `except LocalKVMError: raise`. It must not raise a `FrameError`.
- The time budget is soft: each read is still bounded by the 3 s socket timeout
  (bridge.py:114). Worst-case preflight is about 1 s + 3 s. Document that rather than
  claiming a hard 1 s.

## Locking

Every capture and action path already holds `_operation`, so client paths are serialized.
Still take `bridge.lock` **per metadata read** (as `Bridge.frame_meta` does), and when reading
`last_frame`/`frame_boot`. Never hold it across waits. This keeps video-socket use under
the same lock as `_read_frame`. Existing race, unchanged: `Bridge.close()` calls
`close_video()` without the lock. If that ever races, `_video_conn` can be `None` and fail
with `AttributeError`, which is outside the client's except tuple. Not a new risk.

## Metrics semantics

- `age_upper_bound_ms`/`source_age_ms` remain frame-GET-only, which is correct: the
  preflight runs before a new GET, so the stated basis still holds. Do not fold preflight
  time into the age.
- Keep preflight timings **separate** from `request_count`/`round_trips_ms` (those count
  frame GETs). Report them as their own fields if needed.
- Report total observe latency honestly. Fresh path = discard GET (~600 ms tailnet) +
  preflight (median 208 ms) + frame GET (~602 ms). That is about 1.4 s. The 815 ms
  experiment total probably left out the discard (please confirm). The 250 ms
  `_stale_backoff` before the refetch now overlaps the preflight's own phase wait. Leaving
  it unchanged is acceptable for minimal scope.
- An unchanged item, flagged as a possible follow-up only: `/frames.id` could set the
  discard watermark without the 158 KB discard download. It needs its own review
  (same counter? same "sampled after action" meaning?) and should not be done here.

## Engine path note

The frame GET still carries `min_input_age_ms`. A preflight-selected fresh frame does not
guarantee that barrier is met, but the firmware enforces it, so this is safe. If the barrier
makes the GET wait, the phase gain is lost for that call. That costs speed, not correctness.

## Tests to require (fake Device subclass with `proxy` set; no hardware)

1. Idle socket: the first metadata read raises `ConnectionError`. Then either one
   reconnect followed by success (preferred B1 option) or fall-through to the frame GET.
2. A metadata failure never closes or replaces `_control_conn` (M1).
3. A preflight timeout produces `frame_stale` with `capture_diagnostics.stage=="preflight"`
   and triggers no refetch (M2).
4. A boot or capture_epoch mismatch produces `stale_observation` and `_stop_local`, with no
   image GET (M3).
5. A boot change on the engine path, with an old high `last_frame`, still selects a phase (M4).
6. A Pause during the wait raises `stale_control` before any frame GET. A paused-at-start
   observation (cancelled already set) still waits the real intervals: assert elapsed time ≥
   the summed waits (catches the busy loop).
7. LAN, legacy, no-proxy and `_capture_epoch is None` paths are unchanged. Existing fakes
   skip the preflight.

---

# Final focused diff review (2026-11-16, ~03:25)

Scope: uncommitted `wt/pocket` diff on HEAD `73bd070`: `agent_kit/wireless_client.py`
(written 03:24:41), `wireless_kvm/bridge.py` (03:21:39), `tests/test_tailnet_capture_phase.py`
(03:23:51). Static review only. I did not run tests; root reports >200 targeted tests passing.
For field ranges I read only the public firmware lines `video.cpp:48-61,336-347` and the
`interval_ms()` helper.

**Verdict: no blockers.** Fix R1 before the phone install. R2 is a cheap fix that removes
a spurious failure.

## Earlier findings: status

| Item | Status |
| --- | --- |
| B1 idle socket | Fixed. `ConnectionError` returns `None`, epoch rechecked, then the existing frame GET with its own single reconnect. `_request_once` already closed the video socket, so no third socket. The narrow `ConnectionError` catch matches `_read_frame`. Timeouts and HTTP errors do not fall back. |
| M1 control routing | Fixed. `control = not video and …`. Covered by two transport tests. |
| M2 diagnostics | Fixed. `"preflight"` stage plus `preflight_reads`/`preflight_ms` are allowlisted, numbers only. |
| M3 generation | Fixed. Boot/capture_epoch is checked before numeric fields. An invalid or mismatched generation clears `_source`/`_dimensions` + `_stop_local` + `stale_observation`. Malformed numbers raise `ValueError`, which leads to `capture_failed`. |
| M4 watermark | Fixed. `old_boot/old_frame` are read under `bridge.lock`. Watermark is 0 on a boot mismatch. Nothing is mutated. |
| Cancellation | Correct. Epoch/closed checks run before and after prepare, before and after each read, on every sleep slice of 25 ms or less, after the fallback, and immediately before the image GET (`_capture_frame`). Waits use `time.sleep`, never `cancelled.wait`. `cancelled` is never tested or cleared. Paused-at-start observation still works. |
| Locking | `bridge.lock` is a plain `Lock`, taken per read and for prepare and never across waits. No caller holds it on entry, so no deadlock. |
| Legacy skips | Non-`Device`, `proxy is None` (LAN), no `frame_meta`, and `_capture_epoch is None` all return before any I/O. |
| Route parsing | `/frames` on the video socket → JSON object path. Non-200 (firmware 503 when age >500 ms or not ready) → `ValueError`, video closed, `capture_failed`, no image. |

## Remaining findings

**R1 (medium, semantics regression).** In `_capture_frame` the hint check
`frame.get("boot_id") != hint["boot_id"]` raises `frame_invalid` (no_screen). That runs
*before* the existing handling of a frame from a new boot (`_stop_local()` +
`stale_observation "Capture boot changed"`), which is now unreachable whenever a hint
exists. The hint boot was already checked against `self._boot`. So a reboot between
metadata and download now reports `no_screen` without stopping control. It is not a
safety hole: the next `status()` (every action calls it first) still detects the boot
change and stops. But the existing outcome changes.
Fix: `if hint is not None and frame.get("boot_id") == hint["boot_id"] and frame["frame_id"] < hint["id"]`.
Let a boot mismatch fall through to the existing checks.
Test: the frame download returns a different `x-boot-id` from the hint → `stale_observation`,
`client.bridge.cancelled.is_set()`, `client._paused`.

**R2 (low-medium, spurious failure).** The firmware returns `interval_ms` 0 while
`history.count <= 1` (`interval_ms() const { return count>1 ? … : 0; }`). History is
cleared by `invalidate()`, which also increments capture_epoch. So `/frames` gives
`200` with `interval_ms: 0` for the first published frame after any capture
start or restart. The implementation's lower bound of 1 rejects it, giving `capture_failed`
with no image for about one frame interval after each capture (re)start (the observe
right after a resume that follows a capture restart). Fix: bound `interval_ms` to
`(0, 2000)`. The existing clamp already turns a negative wait into 10 ms. Move the
`{"interval_ms": 0}` test case from "bad metadata" to a valid case that waits and then selects.
Keep negative, bool, float and non-int values rejected.

**R3 (low, optional).** `if time.monotonic() >= deadline: break` runs before the
freshness test. A read that *started* inside the budget but returned a fresh, newer
frame just after the deadline is discarded, giving a false `frame_stale preflight`. Moving the
break to just after the `return meta` test lets that last in-budget read count. The 750 ms
guard is unchanged and the bound grows by at most one read.

**Nit.** The second `not isinstance(meta, dict)` check is unreachable (the first check already
raised). Remove it.

## Edge tests worth adding (fake Device, no hardware)

1. R1: hint/frame boot mismatch → existing `stale_observation` + stop (above).
2. R2: `interval_ms: 0` + stale age → one wait of ≥10 ms, then selection. No error.
3. A non-`ConnectionError` metadata failure (`TimeoutError`, `http.client.IncompleteRead`,
   HTTP 503 → `ValueError`) → no fallback, no image GET, `capture_timeout`/`capture_transport`/`capture_failed`.
   This pins the fallback scope.
4. A `ConnectionError` on a *later* read (after one valid stale read) → falls back to exactly one
   image GET and does not retry metadata. This documents that any read may fall back.
5. Fresh path: a download-stage stale on the first `_capture_frame` → backoff → the second
   preflight uses the *discard* watermark (not advanced by the stale download) → one refetch only.
6. (if R3) A fresh read that completes after the deadline → selected. Total ≤ deadline + one read.

---

# Final verdict (2026-11-16, ~03:29)

Rechecked `agent_kit/wireless_client.py` (03:28:15), `tests/test_tailnet_capture_phase.py`
(03:28:13) and the one-line additions to the phone bundle allowlist (`wireless_kvm/phone_bundle.py`,
`tests/test_phone_bundle.py`). Static review; I did not run tests. Root reports RED 3F/33P → GREEN 113.

- **R1 fixed.** The hint check is now `frame.boot_id == hint.boot_id and frame_id < hint.id`.
  A boot mismatch reaches the existing `_stop_local` + `stale_observation`, which
  `test_boot_change_during_download_retains_stop_outcome` pins (asserts paused + cancelled).
- **R2 fixed.** `interval_ms` is bounded `(0, 2000)`. `-1`/inf/bool are still rejected (bad-metadata
  params). `test_zero_interval_after_first_publication_can_wait` checks the 10 ms clamp wait, then one image.
- **R3 fixed.** The deadline break now follows the fresh `return meta`. Reads still start only
  before the deadline. `test_fresh_last_sample_started_in_budget_can_complete`'s timing (read
  starts at ~0.99 s, finishes ~1.01 s, plus a 0.6 s download → 1.6–1.65 s) matches the code path.
- **Nit removed.** One `isinstance(meta, dict)` check remains.
- **Edge tests present and correct:** TimeoutError / IncompleteRead / 503-ValueError → no fallback and
  no image. A later ConnectionError → exactly one image after two metadata reads. Both refetch
  preflights see the discard watermark (11, 11), with the second and third image paths equal. Prior-pause
  observation is preserved.

**Verdict: APPROVED. No blockers or remaining findings for this scope.** Still outstanding outside
this review: the full suite, the phone bundle install and hardware timing on the tailnet. Hardware
should confirm the idle-close fallback and the interval-0 window, which no hardware run has
exercised yet.
