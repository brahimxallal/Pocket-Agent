# Holo image-token profile comparison — 2026-11-11

These token counts describe image input to the local grounding model. The November 23 workflow-discovery experiment measures text returned by MCP. Keep their denominators separate when estimating end-to-end cost. [Grounding model comparison](holo-model-comparison-20261111.md) · [Workflow-discovery decision](../adr/metadata-only-workflow-discovery.md)

**Retained default: 1,024 image tokens.** The 768-token profile was about 28% faster on changed images, but lost three baseline-hit cases on the original seed and scored five fewer hits on the holdout. No candidate passed the predeclared gate.

All runs used the existing Holo2-4B IQ4_XS + Q8_0 projector with llama.cpp b12202 on the GTX 1650 SUPER. Only generated images were sent to the existing loopback service. There was no target capture, input, firmware change or new inference route.

## Initial comparison

| Tokens | Hits / 60 | Errors / timeouts | Changed image median | Same image median | Lost baseline hits |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1024 | 53 | 0 / 0 | 8.898 s | 0.449 s | 0 |
| 512 | 43 | 0 / 0 | 4.418 s | 0.419 s | 11 |
| 256 | 29 | 0 / 0 | 2.671 s | 0.410 s | 25 |
| 768 | 54 | 0 / 0 | 6.382 s | 0.436 s | 3 |

The gate was declared before measuring: at least the fresh baseline hit count and 53/60; no missed case that the baseline hit; no errors/timeouts; at least 20% lower changed-image median. Promotion also required a quiet repeat and a separate-seed holdout. The exact 20% boundary has a regression test.

## Secondary repeat and holdout

These extra runs investigated the promising net 54/60 result at 768 after it had already failed the original gate. They did not relax the gate or promote that profile.

| Run | Tokens | Hits / 60 | Changed image median | Same image median |
| --- | ---: | ---: | ---: | ---: |
| repeat | 1024 | 53 | 8.914 s | 0.447 s |
| repeat | 768 | 54 | 6.385 s | 0.438 s |
| holdout | 1024 | 58 | 8.900 s | 0.444 s |
| holdout | 768 | 53 | 6.392 s | 0.432 s |

Both original-seed repeats reproduced every predicted point and hit outcome exactly. The holdout (`20261112`) scored 58/60 at 1,024 and 53/60 at 768; 768 lost 6 baseline-hit cases. All 480 requests completed without an error or timeout. A single independent-seed comparison is still limited evidence, not a universal accuracy ranking.

## Reproduction and identity

The existing `herdr-work/public/grounding-bench` package generated `num_cases=60`, seed string `20261111` (holdout `20261112`), and `targets_per_screen=4`. Each run had 15 generated images across five sizes, including portrait and 4K. `GroundingClient` performed the production Holo2 request and coordinate parsing; the existing scorer used half-open target boxes. Image generation and disk reads were outside the per-request timing. Failures would remain in the results without retries.

Run `python -B tests/benchmark_holo_profiles.py --image-tokens 1024 --seed 20261111 --output <local-result.json>` from the project environment. The CLI verifies/starts the exact requested local profile; it refuses an occupied mismatched profile. To change profiles, first stop only the independently verified model process. Never run concurrent models on this GPU.

The wrappers accept explicit `-ImageTokens 256`, `512`, `768` or `1024`; both retain 1024 by default. Reuse now requires the full expected executable command line, including token limits, loopback binding, offline/privacy flags and cache settings. Equivalent but reordered or extra arguments are deliberately refused. The detached model stream behavior and autonomy defaults are unchanged.

Request settings: Holo2, `holo2-4b-local`, 20-second deadline, temperature `0.0`, maximum output tokens `256` and thinking disabled. GPU offload 99, context 2048, one slot, four CPU threads and flash attention were constant.

After all runs, freshly calculated SHA-256 values matched the [prior selected-asset record](holo-model-comparison-20261111.md). Running the runtime with `--version` returned `0.9.0-dev (build 12202, commit d6be06557)`, Clang 20.1.8 for Windows x86_64. These are after-run identity checks, not pre-run hash captures.

The first four runs and the 1,024 repeat did not capture source hashes before starting; their source identities were later verified while the relevant sources were unchanged. The final three runs captured source hashes before requests. A concurrent OCR-cache change modified `PerceptionEngine`; AST comparison confirmed `prepare_grounding_png` and `_decode_source` unchanged. The JSON records that distinction, all generator/image/source hashes, request settings, cases and timing samples.

## Limits and final service

Three quarters of requests reuse an image; the roughly 0.4-second repeated-image median is not arbitrary new-screen latency. Each run started with a fresh model process, but the OS file cache was warm. The initial baseline may overlap the end of a fake regression suite; its quiet repeat had identical predictions and changed-image latency within 0.2%. No confidence interval, long soak, GPU peak trace or real-workflow validation is claimed.

Restored service: PID `12132`, `http://127.0.0.1:8080`, strict 1,024-token profile, healthy, and exactly one `llama-server` process. No device controller was started. Saved launchers do not reload an existing MCP host.

The complete local [JSON record](holo-token-profiles-20261111.json) retains all eight runs and conservative gate decisions.
