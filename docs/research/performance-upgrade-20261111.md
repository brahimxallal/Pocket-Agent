# LocalKVM performance work — 2026-11-11

These measurements cover individual stages on the November 11 setup. The November 23 benchmark exercises complete synthetic engine cases and retains failed samples. Compare changes within the same fixture and timing boundary before attributing a shift to transport, perception or the model. [Engine benchmark instructions](../../bench/README.md) · [Review of these stage measurements](performance-review-20261111.md)

Status: source deployment, measurements, reviews and regression checks complete.
The authorized live feature examples also completed through one temporary
controller, which exited paused with physical neutral release confirmed. Native
Codex tool registration remains unresolved. No firmware changes or new providers
were introduced. This report separates measured local stage latency from
complete-task latency.

The largest accepted gain is exact-frame CPU OCR reuse: **1563.10 to 22.23 ms**
on a fresh observation with unchanged pixels and binding. Raw JPEG transport
saves another **0.64–4.20 ms** in synthetic adapter measurements. Passive numeric
stage timings expose the remaining costs. Holo stays at **1024 image tokens**:
the faster profiles failed the predeclared accuracy gate.

## OCR cache measurement

The one-entry cache reuses only bounded validated detections after decoding and
validating the fresh image. Every response gets new marks and observation
bindings. Changed pixels, geometry, epoch, source, detector or settings force
inference; custom detectors bypass the cache. The last detection tuple can remain
in local memory until replacement or process exit, including through Pause.
It is never persisted, and an epoch change prevents reuse.

An alternating paired benchmark compared retained original and deployed source.
Identical fresh frames improved from 1563.10 to 22.23 ms (about 70.3x for this
stage). Changed-pixel medians were 1668.38/1544.06 ms; changed-epoch medians were
1557.29/1569.40 ms. The latter controls establish no changed-frame speedup.
Every paired annotated image and complete metadata payload matched exactly.
See [method, limitations and raw results](ocr-cache-performance-20261111.md).

## Model decision

Eight runs made 480 synthetic requests with no errors or timeouts. The primary
seed reproduced the original 53/60 accuracy at 1024. Smaller budgets reduced
changed-image latency but lost previously correct targets:

| Image tokens | Primary hits | Changed-image median | Previously correct targets lost |
| --- | ---: | ---: | ---: |
| 1024 | 53/60 | 8.898 s | — |
| 768 | 54/60 | 6.382 s | 3 |
| 512 | 43/60 | 4.418 s | 11 |
| 256 | 29/60 | 2.671 s | 25 |

The promising 768 profile was repeated and checked on a separate seed despite
failing the strict no-regression gate. Repeat accuracy/points were identical;
holdout accuracy was **58/60 at 1024 versus 53/60 at 768**, losing six baseline
hits and gaining one. The default remains 1024. Same-image grounding remains
about 0.44 seconds. See [the complete model report](holo-token-profiles-20261111.md)
for asset identities, per-case outcomes and the distinction between identities
captured before requests and those verified afterward.

## Baseline

The existing full synthetic suite passed: **3439 passed, 1 skipped, 260 subtests**
in 91.40 seconds with the project Python 3.12 environment. The sandbox initially
denied access to pytest's temporary directory; the elevated run passed.

The existing Holo comparison records a changed-image median of 8.87 seconds and
same-image median of 0.44 seconds, with 53/60 hits. See
[the original comparison](holo-model-comparison-20261111.md). The new image-budget
comparison used a fresh baseline and a separate holdout, retaining the default.

## CPU OCR findings

Generated a 1280x720 panel containing six button labels and sixteen text rows.
No real screenshot was used; Python socket connection/DNS entry points were
guarded in the benchmark process. This is not OS-level or native-library network
isolation. Timed the production CPU PerceptionEngine, including overlay
generation, four times per width using one reused engine.

| Image width | Warm median | Button labels recovered |
| --- | ---: | ---: |
| 1280 | 1501.7 ms | 6/6 |
| 960 | 1473.4 ms | 6/6 |
| 640 | 1419.2 ms | 6/6 |

The first 1280 call, including lazy OCR initialization, took 2681.1 ms. This is a
single-panel probe with sequential widths, not a general accuracy benchmark.
The modest timing difference does not justify reducing the default resolution.
Raw numeric results: [perception latency](perception-latency-20261111.json).
The exact synthetic probe source is retained locally at
`.tmp/performance-20261111/profile_ocr.py`.

A separate exploratory run compared default ONNX threading with explicit 1, 2
and 4 intra-op threads, alternating profile order. The host reports four logical
CPUs. Warm medians were 1469.6, 3267.7, 1845.8 and 1470.0 ms respectively. All
recovered text/box signatures matched on this panel. Multiple initialized engines
were resident during this probe, so it is exploratory rather than a clean isolated
throughput comparison. Defaults remain unchanged; there was no promising gain to
validate further. [Numeric results](perception-threads-20261111.json).
Its exact source is retained at `.tmp/performance-20261111/profile_ocr_threads.py`.

ONNX Runtime documents that thread pools and spinning can affect contention and
that explicit counts require workload-specific testing; a lower count is not
automatically faster. [Primary documentation](https://onnxruntime.ai/docs/performance/tune-performance/threading.html).

## Transport findings

The existing per-report protocol means 100 ordinary characters require 200
acknowledged command requests. The later host typing patch selects the existing
fast profile (6 ms hold/4 ms gap), reducing deliberate timing from 2.4 to 1 second
before network/device time. These figures are derived from code; the separate
live examples below do not establish maximum USB or typing throughput.
Batching requires a device protocol change and physical acceptance; neither is
included here. No acknowledgements, status checks or freshness captures are being
removed.

The internal JPEG-to-base64-to-JPEG conversion was removed without changing
the transmitted device protocol or legacy MCP response. Alternating synthetic
adapter medians improved 0.64–4.20 ms (1.1–2.8%); one p95 worsened, so no tail
improvement is claimed. Output pixels and stable metadata matched, and both
versions retained one status and two frame requests. See
[the transport benchmark](wireless-frame-performance-20261111.md).

## Verification and deployment boundary

- Final Python 3.12 full suite: **3505 passed, 1 skipped, 260 subtests** in
  105.63 seconds. The first integration run exposed an instruction-hash mismatch;
  original MCP instructions were restored without changing golden assertions.
  The focused MCP-v2/timing check then passed 91 tests before the full rerun.
- Python 3.14 affected-path suite: **513 passed, 1 skipped, 19 subtests** in
  23.23 seconds, including the established `test_agent_kit.py` check.
- Ruff passed all 16 changed production/test Python files for the initial source
  work. Independent Codex reviewers checked implementation and recomputed model
  outcomes/medians/gates and OCR medians/hashes. See [review record](performance-review-20261111.md).
- The integrator independently verified Holo health `ok`, alias `holo2-4b-local`,
  exactly one `llama-server` process (PID 12132), only `127.0.0.1:8080` listening,
  offline mode and both image-token limits at 1024. The model owner additionally
  verified the exact complete command line and asset identities.
- Removed 17 named generated test directories after checking resolved paths;
  preserved source-only rollback snapshots and useful synthetic measurement
  records/scripts. Original Herdr assets and firmware were untouched.

Changes are installed in the existing project. The initial development and
benchmark phase used synthetic data only; later operator authorization allowed
the live continuation below. The native conversation catalogue still does
**not** expose `observe`, `act`, `retrieve`, `status` or `control`, although all
five real tools were discovered and used through one temporary stdio controller.
Saved host configuration was unchanged. Native registration remains the
outstanding operational issue; target sleep does not explain that gap.

## Authorized live continuation

The operator approved 30 actions/3600 seconds. After four admitted actions and
confirmed neutral close, a patched controller started at 22:57 UTC on 2026-11-11
with the remaining 26 actions/2900 seconds. A typing timeout had exposed a host
cleanup gap: the patch now attempts one neutral release after interruption,
independent of the 30-second input budget, while retaining unknown outcome,
disconnect and no-replay behavior. Each press/release remains separately
acknowledged. Verification: four expected failures before the patch, then 21
focused passes, one synthetic TLS pass and Ruff clean across three changed files.

- The 25-character `gnome-control-center power` input took 5263.942 ms and was
  visually verified without a repeated ending character.
- Holo first returned a wrong point for Automatic Suspend while that control was
  absent from the General pane. The integrator rejected it visually without
  clicking. Holo subsequently selected Power Saving; an exactly bound click
  succeeded after earlier unsent validation rejections. The successful observe
  reported grounding 599.877 ms, cached OCR 1.994 ms, capture 1132.467 ms and total
  2266.344 ms. Earlier changed crops required about 9.5-10.2 seconds of grounding;
  the fast observation does not establish that speed on changed screens.
- The Power UI visibly confirmed automatic suspend on battery and when plugged
  in, automatic screen blanking and Dim Screen all off. Low-battery automatic
  Power Saver was unchanged.
- A new blank editor document preserved the existing document. Synthetic text
  `PocketAgent - fast HID OK\n` (25 characters) took 5280.525 ms; OCR and the
  returned image confirmed the exact visible text. The unsaved demo remained open.

The final controller reported 16 admitted actions and 684.25 seconds elapsed,
with video, HID and absolute pointing up, French layout and full mode under its
26-action/2900-second limits. Including the four earlier actions, the continuation
used 20 of 30 authorized actions. Exit paused with physical neutral release
confirmed, driver exit code 0 and no controller remaining. Local Holo health was
`ok`. Observation/OCR reuse, retrieval, Holo clicking and editor typing examples
are complete through this temporary transport; native conversation registration
is still unresolved. The current screenshot and synthetic TLS test temporary
directory were removed. No uncertain input was replayed. Detailed evidence is in the
[task record](../../specs/performance-20261111/tasks.md).

## Remaining speed limits

| Cost | Evidence and implication |
| --- | --- |
| Changed-screen Holo grounding | About 8.9 seconds; largest measured local stage. Use OCR for readable targets and Holo when visual grounding is needed. Lower token budgets failed the declared accuracy gate. |
| CPU OCR on changed images | About 1.5 seconds on the generated panel. The new cache helps only exact repeated bytes/bindings. |
| Repeated full observation work | A confirmed action already returns an observation. Reuse it only while valid; capture/transport still run when a new observation is requested. |
| Character-by-character HID | 100 ordinary characters imply 200 acknowledged requests plus 1 second of explicit fast-profile timing. Device batching is a separate firmware/protocol project. |
| Approval, Codex and application waits | Not separately measured. Full autonomy was enabled for the authorized live examples; it removes local per-action approval waiting without speeding model inference, transport or rendering. |

The local models provide CPU text/box detection and Holo visual coordinates on
the existing local inference route. Codex still plans the task and calls tools;
these models do not replace it with a local task planner. Local perception can
avoid asking a large model to locate every readable label, but this run does not
measure hosted-model costs or establish that screenshots/OCR never reach the
hosted client: normal observation responses can still contain them.

## Acceptance and remaining measurements

The [specification](../../specs/performance-20261111/spec.md) declares the model
accuracy/speed gate and the [task checklist](../../specs/performance-20261111/tasks.md)
tracks tests, reviews, deployment and cleanup. Source-only originals and hashes
are retained at `.tmp/performance-20261111/before` for review/rollback.

The live continuation measured selected observation stages and completed typing
requests. Complete-task time and separate wireless round-trip, application-rendering
and Codex decision costs remain unmeasured; process elapsed time is not a controlled
complete-task benchmark.

## Lessons from the operator's `C:\AAA` tracking pipeline

Source-only inspection on 2026-11-11, requested by the operator. Two independent
read-only tracks checked GPU execution and pipeline/measurement behavior. No
tracker, camera, model export or benchmark was launched. Runtime settings,
recordings, logs, credentials and calibration data were not read. `C:\AAA` was
not modified. Its README reports roughly 59 FPS on the same GTX 1650 SUPER;
this inspection does not reproduce that measurement or establish active settings.

The earlier explanation that Holo is slow mainly because of the PC was too broad.
Model workload, inference implementation and measurement boundaries matter.
The tracker exports a small YOLO26n person-pose model and a separate dog model,
with defaults of FP16 and static 640x640 input. Holo is a 4-billion-parameter
vision-language model. The public YOLO26n-pose reference lists 2.9 million fused
parameters; the exact custom local checkpoint count was not inspected. Parameter
counts are not a latency ratio. See [Ultralytics pose reference](https://docs.ultralytics.com/tasks/pose)
and [Holo model card](https://huggingface.co/Hcompany/Holo2-4B).

Verified implementation lessons:

- [Export recipe](</C:/AAA/scripts/export_engines.py:149>): static TensorRT
  engines and FP16 by default. INT8 is an explicit alternative, not evidence of
  the active engine. A 4 GB builder workspace setting is not runtime VRAM use.
- [TensorRT wrapper](</C:/AAA/src/inference/trt_engine.py:59>): resident context,
  stream, device buffers and pinned host outputs. CUDA graph capture is enabled
  by default after five detector calls and replays inference plus output copies;
  capture failure falls back to ordinary execution. Upload/preprocessing still
  allocates tensors outside the graph. NVIDIA documents that graphs reduce kernel
  launch overhead; this does not establish that Holo's bottleneck is launch overhead.
  [Primary explanation](https://docs.nvidia.com/deeplearning/tensorrt/latest/performance/optimization.html#inference-with-cuda-graphs).
- [Scheduler](</C:/AAA/src/inference/scheduler.py:50>) and
  [source defaults](</C:/AAA/src/config.py:133>): reliable locked tracking can
  use a detector stride of three, with confidence and prediction-age limits.
  A 60 Hz consumed-frame loop can therefore involve about 20 detector calls per
  second while locked. Searching or unreliable tracking runs detection again.
  This is source behavior, not proof those defaults produced the reported run.
- [Inference loop](</C:/AAA/src/inference/process.py:226>) and
  [publisher](</C:/AAA/src/inference/result_publisher.py:55>): consume the newest
  frame and discard obsolete results rather than process a growing backlog.
  Shared memory avoids frame serialization, but ring writes, GPU upload and
  display paths still contain copies; this is not end-to-end zero-copy.

Measurement cautions: rolling FPS includes prediction-only iterations, whose
inference samples are recorded as zero. The pipeline's latency timestamp starts
after acquisition/resize and ends before output/device application, so it is not
physical end-to-end latency. The optional GPU letterbox defaults off and includes
a GPU-to-CPU readback before inference uploads again. Its standalone
[preprocessing benchmark](</C:/AAA/scripts/benchmark_preprocess.py:37>) omits
explicit CUDA synchronization and that live readback, so its verdict alone cannot
establish completed live-path speed. These limitations do not disprove the
operator's observed tracking FPS; they define what each metric can establish.

Transfer to LocalKVM: keep expensive models resident, reuse bounded computation,
avoid obsolete perception work before issuing observations, and measure completed
stages with clear boundaries. Use fast OCR/known-target handling before optional
Holo grounding. A specialized GUI detector would need suitable training and
accuracy validation; the existing person/dog models are not a direct substitute.
The current Holo service is already resident and the exact-frame OCR cache is
already deployed, so these are not missing features to reinstall.

Do not transfer fire-and-forget output, duplicate UDP delivery, prediction-only
click coordinates, mutable borrowed observation frames or overlaying an old
result on a newer frame. Those are different tradeoffs from LocalKVM's exact
observation binding and uncertain-input rules. No new runtime optimization was
deployed as part of this source inspection.
