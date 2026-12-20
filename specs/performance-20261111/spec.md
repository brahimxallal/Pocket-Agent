# Measured LocalKVM performance upgrade

The performance targets below use the November 11 workloads. For a current comparison, use the task, repetitions and success definition in the [simulator benchmark](../../bench/README.md) and record the host. The [OCR cache measurements](../../docs/research/ocr-cache-performance-20261111.md) retain their original comparison.

Date: 2026-11-11. Operator requests a plan and complete deployment within two
hours, using parallel agents. Existing hardware, firmware, model assets and
review-mode authorization are retained. This request authorizes local source
deployment and sequential synthetic evaluation on the existing local Holo route;
it does not authorize waking, capturing or controlling the target PC.

## Outcome

Expose where compact observations/actions spend time, remove demonstrated
redundant host processing, and select a faster Holo image budget only when a
controlled synthetic comparison supports it. Report local improvements separately
from end-to-end task speed, which cannot be measured on the sleeping target.

## Required behavior

1. Compact observe/act results can report numeric, finite, nonnegative elapsed
   stage durations. Timing uses an independent performance clock and must not
   alter freshness, approval, cancellation, pause, replay or autonomy behavior.
   No image/text/target/credential values, logs, files, telemetry or extra network
   calls are introduced by timing instrumentation.
2. The wireless adapter can consume already-validated JPEG bytes internally,
   without a base64 encode/decode round trip. Legacy screenshot responses remain
   compatible. The two-frame freshness barrier, status checks, frame validation,
   crop/scale, image sanitization and source-byte revalidation remain intact.
3. The local Holo launcher supports bounded image-token profiles and validates
   the complete expected existing process configuration before reuse. Defaults
   remain at 1024 until a candidate passes the selection gate. No downloads,
   concurrent models, private data or additional provider routes are permitted.
4. A reproducible synthetic benchmark measures the selected 1024-token baseline
   and lower budgets with the same model, runtime, prompts, dataset and scoring.
   Record per-case results, changed-image/reused-image latency, errors/timeouts,
   versions and hashes. Never silently retry or omit failed requests.
5. Document efficient use of OCR, keyboard shortcuts and valid returned action
   observations. Keep input paused and saved autonomy off. Do not edit host MCP
   configuration, firmware or device provisioning.
6. Measurement amendment at 18:10 UTC: repeated CPU OCR costs about 1.5 seconds
   on an identical generated frame. Add a one-entry local OCR computation cache
   only for the concrete RapidOCR backend. Every fresh image is decoded and
   validated; only identical source bytes, geometry, control/source identity,
   detector and settings may reuse validated detections. Render fresh marks and
   bind a fresh result on every call. Cache no image, visual guess, action or
   observation handle; injected/stateful detector callables are never cached.
   The last bounded text/box/score tuple can remain in process memory until
   replacement or exit. No persistence or new disclosure route is added.

## Model selection gate

- Use the existing 60-case seed `20261111` benchmark for direct comparison.
- A candidate needs zero errors/timeouts, at least the fresh baseline hit count
  (and at least the documented 53/60), no lost baseline-hit cases, and at least
  20% lower changed-image median.
- Repeat qualifying baseline/candidate and evaluate a separate 60-case seed
  `20261112` before changing the default. The candidate must retain the baseline
  hits on the holdout as well. If none qualifies, retain 1024 and explain why.
- This is a deployment guard on synthetic evidence, not a statistical proof of
  general accuracy or arbitrary-task reliability.

## Boundaries and acceptance

Use test-first changes, fake devices, synthetic images, review and the complete
`tests` suite. Preserve unrelated work and line endings. The root is not a Git
repository; no Git initialization, commits or old-clone replacement is included.
Keep a source-only pre-change snapshot under the task scratch directory. Do not
read credentials, runtime configuration/state, logs/runs/backups/.tools or browser
profiles. All agents inherit these restrictions.

Typing batching and transport freshness redesign require device protocol work;
they are assessed and documented but excluded from this host-only deployment.
Do not remove acknowledgement or freshness checks to obtain a speed number.
