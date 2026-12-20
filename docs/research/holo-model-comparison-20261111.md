# Local Holo deployment comparison — 2026-11-11

The measurements below establish the model choice for the tested machine and image workload. To diagnose a new run, identify the active model and image-token profile first. The follow-up records the independent holdout used to keep the profile. [Holo image-token comparison](holo-token-profiles-20261111.md) · [Provider guide](../llm-providers.md)

Selected: the existing Herdr **Holo2-4B IQ4_XS + Q8_0 projector**, served with
llama.cpp **b12202 / d6be06557**, CUDA 12.4, on the GTX 1650 SUPER (4 GB).
This selection preserves the integrated, tested Holo2 coordinate contract and
reuses existing assets. The separate Q4_K_M/b12110 copy added earlier in this
session is redundant after verification of this deployment.

## Method and results

The existing local `herdr-work/public/grounding-bench` generator produced 60 cases
with seed string `20261111` and four targets per screen. The five sizes were
1920x1080, 1366x768, 1280x1024, 1080x1920 and 3840x2160. Each profile received
the same cases in the same order through production `GroundingClient`, family
`holo2`, alias `holo2-4b-local`, loopback port 8080 and a 20-second request budget.
Inputs were generated images only; no target captures were benchmark inputs.

Generation uses `generate_dataset(path, num_cases=60, seed='20261111',
targets_per_screen=4)`. Each `Case` is passed to `GroundingClient.ground` with
`image_png=case.read_png_bytes(path)`, `target=case.description`, and the case's
original width/height. `grounding_bench.scorer.score_case` scores the returned
point against the half-open target box; `summarize` produces the breakdowns.
The [JSON record](holo-model-comparison-20261111.json) retains all synthetic
case results and per-request new/same-image timings.

| Profile | Hits | Errors | Timeouts | Changed image median | Same image median |
| --- | --- | --- | --- | --- | --- |
| Holo2 Q4_K_M, b12110 | 52/60 (86.7%) | 0 | 0 | 9,863.73 ms | 450.19 ms |
| Holo2 IQ4_XS, b12110 | 52/60 (86.7%) | 0 | 1 | 8,895.60 ms | 445.26 ms |
| Holo2 IQ4_XS, b12202 | 53/60 (88.3%) | 0 | 0 | 8,870.17 ms | 442.84 ms |

All runs used GPU offload 99, context 2048, one slot, four CPU threads, flash
attention, Jinja, and min/max image tokens 1024. IQ4_XS/b12110's first request
exceeded 20 seconds; it was retained as a timeout, not silently retried or removed.
Its following same-image request also paid remaining first-use overhead. The
selected b12202 profile's first request after process startup took 9,382.19 ms,
and no request timed out. This is not an operating-system-reboot measurement.

Q4_K_M was already warm when its run began, so cold-start comparisons are not
controlled. Three quarters of requests reuse an image: the roughly 0.44-second
number is not the speed of processing an arbitrary changed screen. There was no
repeated-trial confidence interval, independent real-world evaluation, GPU-memory
peak trace, or claim that a one-case accuracy difference is statistically robust.
The prior Herdr 55/60 IQ4_XS and 51/60 Qwen3-VL-2B reports used another dataset;
they are supporting historical evidence, not scores directly comparable here.

IQ4_XS weights are 223,119,360 bytes smaller than Q4_K_M. Observed total GPU use
(including the desktop) was about 3,628 MiB immediately after IQ4_XS load and
3,728 MiB after the multi-resolution run, versus a prior 3,838 MiB Q4_K_M snapshot.
These are snapshots, not isolated model allocations or guaranteed headroom.

## Model scope and current sources

The [H Company Holo2 model card](https://huggingface.co/Hcompany/Holo2-4B)
identifies the Apache-2.0 Qwen3-VL-based model. The
[quantizer's file list](https://huggingface.co/mradermacher/Holo2-4B-GGUF)
provides IQ4_XS and Q4_K_M variants; its ordering is not a measured GUI-accuracy
ranking. Both sources were checked on 2026-11-11.

[Holo3.1-4B](https://huggingface.co/Hcompany/Holo-3.1-4B/raw/main/README.md)
is a newer Apache-2.0 Qwen3.5-based computer-use model with native function calling.
It was identified in the current primary-source check but was not downloaded,
adapted or benchmarked on this PC. The current strict Holo2 prompt/parser cannot
be assumed to implement a new family's contract. This deployment decision favors
the measured, compatible local profile; it does not assert that Holo2 beats every
newer model. No additional inference provider or private-data route was used.

## Asset identities and operational verification

| File | SHA-256 |
| --- | --- |
| Existing `Holo2-4B.IQ4_XS.gguf` | `1092ae515da785d76329aaf5da409968805bf193bf5c3025108b3b24ba4eefda` |
| Existing `Holo2-4B.mmproj-Q8_0.gguf` | `ddcadf125c400c605b56a97038c89dd3de9ef70df59af8c3cee88ea732086933` |
| Existing b12202 `llama-server.exe` | `e3009ccf4f0623c73d25db49f9f8bdcfd387b053c30adc89d9f48b2f9e88e3f6` |
| Redundant `Holo2-4B.Q4_K_M.gguf` | `7081e269fb8b93952d4a913989698ab54d176fb658251b3a4b21d587d83c4ca6` |

Live verification used the selected weights/runtime and unified MCP wrapper:
Holo proposed the Notepad new-tab plus icon; the bound click opened the tab;
French-layout typing produced the test text, confirmed by the post-action image
and OCR. Both actions acknowledged, no replay. The session ended paused with
physical release confirmed. This proves that path, not arbitrary task reliability.

Startup testing exposed and fixed inherited model stdio handles preventing a
cold-start MCP client from exiting. The model now launches detached with all
three standard streams discarded and inherited handles closed. A real cold start
then exposed all five tools in 4.579 seconds, exited its client normally, and a
second launcher call reused the healthy model. The saved entry defaults to review
mode, with a 90-second startup allowance, using Codex's documented
[MCP timeout setting](https://developers.openai.com/codex/config-reference/).

Final regression: **3,439 passed, one skipped, 260 subtests passed**, 92.93 seconds.
The nine launcher/process tests and Ruff passed. Removed only the redundant
project-local model/runtime copy (4.11 GiB) and session scratch after verification;
the original Herdr assets and these synthetic result records are preserved.
