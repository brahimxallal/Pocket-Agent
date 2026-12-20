# OCR upgrade review (Claude Opus 5.5, 2026-11-16)

The dense-text ideas below are review proposals. Refer to the [implementation and native acceptance record](ocr-upgrade-20261116.md) for changes that actually shipped in that build. The [OCR tests](../../tests/test_textreader.py) are the local starting point for a new regression.

Read-only review for lead t7g of the integration clone `wt/pocket` at
`2666321`, plus its uncommitted diff to `agent_kit/textreader.py` and
`tests/test_textreader.py`. I read `agent_kit/{textreader,perception,agentic_server,engine}.py`,
`docs/pocket-engine.md` 295-375 and the installed public RapidOCR 3.10 source.

The only things I ran were synthetic simulations in the scratchpad: generated
pixels, a fake row-band detector and pure arithmetic. No models were run, no
tests or builds, no device, no network, and I read no credential, runtime or
log data. The PC profile figures are the lead's
(`research/ocr-profile-compare-20261116.json`).

## Final verdict on the diff: APPROVE (one optional hardening)

The patch reuses a crop's batch within one read when its exact tuple survives
into the next growth iteration. It is correct and removes only repeated work:

- **Keys are exact.** Every region is a tuple of ints: `_padded` uses
  floor/ceil, `_union`, `_grow_edges` and `_roi_box` produce ints. `in` and
  equality are therefore reliable.
- **Reuse equals re-inference.** The image is fixed within a read (the caller
  contract) and `_detect` depends only on the crop pixels and the detector.
  RapidOCR keeps no per-call state that affects results: it rebuilds the
  preprocess op on every call, `update_params` gets None values and the CPU
  arena is off. ORT CPU gives the same output for the same input and thread
  count, so reuse returns what the current code would recompute.
- **Keeping only the previous iteration loses nothing.** Regions only grow or
  merge, so a tuple that leaves the list can never return. The attempt-16
  `[box]` would already have converged had `box` been present earlier.
- **Failure behaviour is right.** A `PerceptionError` mid-loop publishes
  nothing, and the memo is local, so no batch survives into later reads. The
  failure/retry test covers this.
- **Call order is unchanged.** The dict comprehension runs `_detect` in region
  order, and the lock scope is unchanged.

**Optional hardening, not blocking.** `batches = list(current_batches.values())`
stays aligned with `zip(regions, batches)` only because `_complete_regions`
never returns duplicate regions (identical non-empty boxes intersect and are
merged). `batches = [current_batches[r] for r in regions]` removes that hidden
coupling at no cost.

**Tests.** The duplicate-call invariant (`len(calls) == len(set(calls))`), the
merged and separated cases, later-image invalidation and the failure/retry
`count(stable_crop) == 1` together cover reuse, no reuse across reads and
correctness against a cold read. The lead reports the 3 new tests red before
the change, and 84 tests green with the existing TextReader and benchmark
suites after it.

**Expected benefit is narrow.** It helps only reads with several separate
regions where at least one grows. It does not touch the dense-text case below.

## Deferred ideas (with gates)

### D1. Dense-text cascade: bound the growth loop (highest phone value)

`_complete_regions` pads old lines by `_PAD`=16 px. On editor or terminal text
(about 20 px pitch, DB boxes enlarged by `unclip_ratio` 1.6), adjacent boxes
are less than 16 px apart, so one changed tile chains through the whole
contiguous text block. The crop edges then sit exactly 16 px from the old line
edges, and `_grow_edges` uses the same 16 px margin. A new box only 0.4-1 px
larger than the old one therefore starts another pass.

Simulation with a fake detector, one 60x14 change on a 1920x1080 frame:

| Line gap | Lines | Detector px / cold | Passes | Note |
| ---: | ---: | ---: | ---: | --- |
| 6 px | 50 | 0.66 | 1 | stable boxes |
| 6 px | 50 | **1.42** | **2** | 1 px crop-edge offset |
| 20 px | 29 | 0.10 / 0.21 | 1 / 2 | without / with offset |
| 40 px | 18 | 0.07 / 0.16 | 1 / 2 | without / with offset |

Every dense pass recognizes all 50 lines again, at about 0.5 s per long line on
the phone. A one-line edit in a maximized editor can therefore cost more than a
cold read. The read is also uncancellable throughout, because the engine calls
`guard()` only around `reader.read`, so Pause waits for every pass. The
per-read memo cannot help here: the block is one region, and its tuple changes
when it grows.

**Candidate:** before each incremental pass, if
`sum(area(r) for r in regions) * 2 >= area(box)`, set `regions = [box]`. This
is the existing attempt-16 fallback taken earlier. Its output is byte-for-byte
the cold read, it introduces no new kind of output, and untriggered paths keep
the sparse 0.07-0.21 wins.

**Gate:** on the lead's dense 1080p fixture with the real local models, make
about 10 one-tile edits at different lines and record passes, detector pixels
and ms. Adopt if two or more passes occur in at least 2 of the 10 edits.
Otherwise the fixed cost (0.66 to 1.0 of cold detection) is not worth it.

Not proposed without real-frame accuracy data: a `_grow_edges` margin below
`_PAD`, or keeping padded context while replacing only core lines. Both would
fix the root cause, but both change which lines are re-read.

### D2. Observe ROI detection scale (hold for real accuracy data)

`PerceptionEngine` uses RapidOCR's defaults: detector `limit_type` min at 736,
global min side 30, vertical padding, classifier on. Small ROIs are upscaled
for detection only, because recognition crops come from the unscaled image.

From the code's arithmetic, default against native detector megapixels:

| ROI | Default (MP) | Native (MP) | Ratio |
| --- | ---: | ---: | ---: |
| 960x540 | 0.97 | 0.52 | 1.8x |
| 640x360 | 0.97 | 0.25 | 3.9x |
| 640x120 | 2.90 | 0.08 | 35x |
| 1920x60 | 2.17 | 0.12 | 18x |
| 300x40 | 4.05 | 0.02 | 198x |

A full frame is 1.0x. Small ROIs can cost more detection than a full frame,
which plausibly explains the phone's 5.3 s ROI against 11.7 s full (I have not
measured this).

The lead's PC profile for native detection with the classifier on: ROI times
fell 2-3.6x at 6/6 exact. Turning the classifier off lost the upside-down
fixture, so the classifier stays on. TextReader already runs with it off and
would miss upside-down text too.

**Gate:** one existing local real frame, read full and at 3 ROIs (one below
150 px tall, including 9-11 px text), with both configurations and 2 repeats.
Exact lines must not drop and ROI median time must fall.

Hazards if implemented later:

- The cache in `analyze` checks `type(detector) is RapidOCRDetector`. A
  subclass would silently disable the same-frame cache, so use `isinstance`.
- The lazy detector construction in `analyze` has no lock.
- Share one instance with TextReader only once both have identical
  configurations, including the classifier.

### D3. Multi-slot cache for identical-tile hits only

This would serve alternating ROIs on unchanged pixels and would be exact. I
have no evidence on how often it would fire, so skip it unless trace counts
show it.

### Rejected

- **Single-buffer tile hashing:** 19.2 against 19.3 ms on 1920x1080 with
  identical digests. blake2b dominates either way.
- Already settled earlier: downscaling the detector, thread changes, reusing
  stale observations, skipping freshness or cancellation checks, a cross-read
  crop memo, and model or library upgrades.
