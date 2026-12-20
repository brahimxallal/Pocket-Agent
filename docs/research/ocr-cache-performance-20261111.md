# Exact-frame CPU OCR reuse

Cache-hit latency measures the cost of reusing OCR on the measured input. A post-action check has an additional obligation to establish frame freshness and evaluate the expected effect. Use the cache timings for OCR work and the receipt contract for action outcomes. [OCR implementation](../../agent_kit/textreader.py) · [Screen receipts](../pocket-engine.md#verify-the-final-action-with-a-screen-receipt)

The deployed one-entry detection cache reduced warm OCR-plus-overlay time on an
identical synthetic frame with fresh observation IDs from **1563.10 ms to 22.23 ms**: about
70.3 times faster, or 98.6% less time for this stage. This is not a complete-task
speedup. Capture, network, Holo grounding, input and Codex decision time are absent.

| Fresh observation case | Original median | Current median |
| --- | ---: | ---: |
| Identical bytes and control/source binding | 1563.10 ms | 22.23 ms |
| Alternating changed pixel | 1668.38 ms | 1544.06 ms |
| Alternating control epoch | 1557.29 ms | 1569.40 ms |

Changed pixels or epochs force inference. Their timing differences are run
variation, not an established speed improvement; changed-epoch median rose
0.8%. No claim is made for startup speed or tail latency.

## Method and equivalence

Python 3.12, the installed CPU RapidOCR, and a generated 1280x720 panel with six
button labels and sixteen text rows. Compared the retained original module with
the deployed module using independent engines. Each case used six paired calls,
alternating original/current order and excluding the first pair from its median.
Every pair used the same screenshot bytes and a fresh observation ID. Every pair
asserted exact annotated PNG equality, complete metadata equality and the current
observation binding. The changed-pixel case alternated one corner pixel; the
changed-epoch case alternated only the control epoch.

Both native engines remained resident, and this is one generated panel on one
machine. Python socket connect/DNS entry points were guarded; that is not OS-level
or native-library network isolation. No device or real screenshot was used.

## Behavior and verification

Every call still decodes and validates the fresh image. Reuse requires the same
concrete RapidOCR detector, source-byte hash, MIME, geometry/crop, control epoch,
source generation and OCR settings. Only one validated, filtered and capped set
of text/box/score detections is retained. New marks, overlay and observation
bindings are built every time. No image, visual grounding point or action handle
is cached; custom detectors are bypassed and failed inference is not cached.

The bounded last detection tuple stays in local memory until replacement or
process exit. It is not persisted or cleared merely by Pause; a changed epoch
prevents reuse. Independent source review found no remaining defect. Focused
perception/cache tests passed 88 tests while the native backend test was deferred
during model benchmarking. Final Python 3.12 verification included that backend
test and passed the full suite: 3505 passed, 1 skipped, 260 subtests. The separate
Python 3.14 affected-path suite passed 513 tests, with its optional native OCR
environment absent and skipped.

[Raw paired samples and source/image hashes](ocr-cache-performance-20261111.json).
Original sources remain under `.tmp/performance-20261111/before`.

```powershell
& .\.venv-agentic\Scripts\python.exe -B .tmp/performance-20261111/benchmark_ocr_cache.py
```
