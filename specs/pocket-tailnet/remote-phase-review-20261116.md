# Remote capture preflight correction: Opus review

Use the [implementation and installation record](remote-phase-fix-20261116.md) to distinguish the review’s proposed tests from checks actually run. Preserve both the original freshness guard and the interpretation of the preflight timing when comparing remote routes.

Date: 2026-11-16. Reviewer: Claude Opus 5.5, read-only. Scope: uncommitted diff in
`wt/pocket` against HEAD `4d463a9`, covering `agent_kit/wireless_client.py`,
`tests/test_tailnet_capture_phase.py`, `specs/pocket-tailnet/remote-phase-fix-20261116.md`
and `capture-phase-20261116.md`. For context I also read `wireless_kvm/bridge.py`
(`_read_frame`, `screenshot`, `discard_frame`, `_frame_locked`) and the `/frame`
long-poll handler in `firmware/esp32s3_capture/src/video.cpp`. I ran no tests, builds,
devices or network checks. The lead reports targeted tests RED 7F/36P then GREEN 196,
the full suite GREEN (5472 passed, 11 skipped) and Ruff clean. I have not verified
these results.

## Verdict

**No blockers.** The fallback does not bypass cancellation, generation checks, the
watermark, the input barrier or the authoritative stale guards, and it does not distort
the existing read-only refetch. It is safe to commit as a preflight-only fix. It is not
evidence of remote success.

## Checks

- **Cancellation and Pause.** Every returned hint, slow-RTT or exhausted, comes after the
  post-read `_check_capture_current(epoch)`. `_capture_frame` checks again immediately
  before `bridge.screenshot`. Waits still poll every 25 ms. The bridge lock is held per
  metadata read only. Unchanged.
- **Generations.** `hint = meta` is assigned only after the dict, boot and
  capture-epoch checks and the numeric range checks. Bad metadata still raises before
  any image, on fast and slow links (new slow-bad test). Non-ConnectionError failures
  still propagate. The ConnectionError path still returns `None` after an epoch check.
- **Watermark and discard.** A fallback hint can now carry an ID at or below the
  watermark, for example a fresh screenshot whose metadata reports the frame it just
  discarded. That is harmless: `_frame_locked` still rejects `frame <= last_frame` under
  the bridge lock. The firmware `/frame?after=` long-poll waits up to 450 ms for a newer
  frame and never relabels a cached one. Metadata still never writes the watermark.
- **Input barrier.** `frame()` still passes `min_input_age_ms` to the image GET, so the
  firmware's barrier wait and the hint's same-boot lower-ID rejection are unchanged.
- **Stale guards.** The 750 ms download bound and the 3000 ms processing bound still
  decide admission. Preflight now produces no `frame_stale` at all. The screenshot
  refetch is still gated on `stage == "download"` and `fresh`, at most once, against
  the same discard watermark. A preflight miss therefore cannot trigger a refetch.
- **Absent hint.** In practice `hint is None` happens only on the ConnectionError path.
  Its semantics match the existing transport fallback, as the spec says.

## Findings (advisory, non-blocking)

1. **Phase benefit is lost at high RTT for observations without discard or barrier**
   (`wireless_client.py`, `if elapsed >= 65: return hint`). `screenshot(fresh=True)` and
   `frame(after_input=True)` with recent input are still phase-aligned by the firmware
   long-poll. `screenshot(fresh=False)` and `frame(after_input=False)` instead fetch
   whatever frame is current when `hint.id > watermark`. That frame can be as old as one
   `interval_ms`, plus half the metadata RTT, plus an HD transfer of 600 ms or more. Real
   750 ms download failures remain likely, as the fix spec already acknowledges. If
   measurements confirm this, one cheap option needs no extra read: on the slow path,
   sleep (interruptibly, as now) about `interval_ms - age_ms - elapsed/2` before the
   image GET. Measure before adding it.
2. **Worst-case observation latency grows.** A fresh screenshot can now take two phases
   (each up to 1 s, plus a last read already started), two image GETs, the backoff and
   processing. That can exceed 4 s, where the old preflight failed in about 1 s. This is
   bounded and correct. Check that any engine checkpoint or MCP client timeout above
   `screenshot()` tolerates it.
3. **Dead diagnostics entries.** `_DIAGNOSTIC_ENUMS["stage"]` still allows
   `"preflight"`, and `_DIAGNOSTIC_NUMBERS` still lists `preflight_reads` and
   `preflight_ms`, but nothing produces them now. Leaving them is harmless. Remove them
   only if a test asserts the allowlist contents. Not necessary for this fix.
4. **Fake device does not model the `after=` long-poll.** `TailnetDevice.request` always
   returns a new ID. So no test exercises the real fallback case where the hint ID
   equals the watermark and the image GET must wait for, or fail on, the next frame.
   Bridge-level reused-frame rejection is covered by the `reused` case.

## Tests (only those worth adding)

- Optional: parametrize `test_epoch_change_interrupts_before_image` (the `metadata`
  case) with a slow metadata hook, at least 65 ms, so a Pause during a slow read is
  proven to abort before the image on the new early-return path. Today this is covered
  only by the code order, which shares the same check line.
- Optional: run `screenshot()` (fresh) with slow metadata and `frame_ages=[5, 200, 20]`.
  Assert exactly one refetch, three image GETs, both phases seeing the discard
  watermark, and no second refetch. This mirrors
  `test_existing_refetch_keeps_discard_watermark_for_both_preflights` on the slow path.

The existing new tests are adequate for the claimed behaviour: slow RTT at 80/150 ms for
both paths, exhaustion falling through to normal validation, a stale or reused frame
still failing at the download stage, and slow bad metadata stopping before any image.

## Spec wording

The `capture-phase-20261116.md` edits match the code: best-effort target, fallback on
RTT of 65 ms or more or on window exhaustion, refetch only after an actual
download-stage failure. The plan in `remote-phase-fix-20261116.md` correctly keeps
remote acceptance pending a retest from another network, and records download failures
separately.

## Process note

One early `preflight` grep ran across the whole pocket clone and matched old generated
`.pytest-tmp-*` bundle trees. I used none of that output. The rest of the review stayed
within the files named above.

No credentials, runtime data, logs or images were read for this review.
