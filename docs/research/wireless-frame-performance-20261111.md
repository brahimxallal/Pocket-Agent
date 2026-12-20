# Internal wireless JPEG transport measurement

The benchmark below measures conversion and transport-adapter work on synthetic frames. Capture-device latency and freshness at the physical source require a separate measurement. Use this benchmark for an adapter regression and the hardware procedure for device acceptance. [Wireless client](../../agent_kit/wireless_client.py) · [Hardware acceptance](../hardware-acceptance.md)

Measured 2026-11-11, 17:57 UTC, using Python 3.12.10 and Pillow 13.0.0.
The source change removes two JPEG base64 encodes and one decode from each
default fresh adapter screenshot. The legacy bridge screenshot response remains
base64 by default; only the in-process adapter requests raw bytes.

The full synthetic adapter median improved by **0.64–4.20 ms** across four cases.
This is a small host processing improvement, not an end-to-end task benchmark.
Network, device capture, HID input, OCR, grounding and Codex reasoning were absent.

## Results

All values below are milliseconds. There were 30 measured before/after pairs
after five warmup pairs per stage and case. Before/after order alternated.

| Synthetic input | JPEG bytes | Before median | After median | Before p95 | After p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| UI, 1280×720 | 71,872 | 24.965 | 24.329 | 25.797 | 25.221 |
| Detail, 1280×720 | 146,144 | 120.334 | 119.028 | 139.625 | 132.134 |
| UI, 1920×1080 | 107,948 | 62.243 | 60.727 | 66.973 | 64.125 |
| Detail, 1920×1080 | 327,141 | 152.396 | 148.192 | 163.631 | 168.387 |

The isolated frame validation/conversion stage removed a median 0.754, 1.531,
1.128 and 4.176 ms respectively. Full adapter medians fell roughly 1.1–2.8%.
The highest-detail case had a worse p95 despite its lower median; this run does
not establish improved tail latency. These are one-machine CPU measurements,
not statistical guarantees or estimates for an arbitrary target screen.

## Equivalence and safety

Every paired adapter capture produced exactly identical output PNG bytes and
stable metadata: image/screen dimensions, ROI, MIME type, freshness, source
generation, source sequence/mode and age basis. Random observation IDs/control
epochs and time-derived age values are deliberately excluded from equality.
Both versions made exactly one synthetic status request and two frame requests
per adapter screenshot. The default 1280 output-width limit resized the 1920
inputs. Generated source images used JPEG quality 85; detail images contain
deterministic random 8×8 color blocks, and UI images contain twelve labeled rows.

The production change preserves the existing JPEG envelope/size validation,
frame age/sequence/boot checks, two-frame freshness barrier, status checks,
Pillow decoding/cropping/resizing/output encoding, observation binding and locks.
Input, acknowledgements, pause, autonomy and firmware are unchanged.

Focused synthetic verification: **274 passed, 2 deselected** across
`tests/test_wireless.py` and `tests/test_wireless_agent.py`; the excluded tests
were stdio startup and a synthetic TLS server. The new raw-mode regression
selection first produced 13 failures against the original implementation.
The separate benchmark checks passed **2 tests**. Ruff passed all six changed
Python files. The first broad sandbox test invocation could not access pytest's
temporary directory; the same synthetic selection passed outside the sandbox.
The integrator separately owns full-suite and deployment validation.

## Reproduce

The baseline source-only snapshot is intentionally retained at
`.tmp/performance-20261111/before`. The benchmark imports the exact original
bridge and adapter modules and the current versions, supplying only an in-memory
fake device. No Device object, controller, socket or private image is created.
The fixed seed is 20261111. Source and generated-JPEG hashes, exact timings and
request counts are in [the result JSON](wireless-frame-performance-20261111.json).

```powershell
& .\.venv-agentic\Scripts\python.exe -B tests/benchmark_wireless_frames.py `
  --baseline-root .tmp/performance-20261111/before `
  --output docs/research/wireless-frame-performance-20261111.json `
  --iterations 30 --warmup 5
```

Run this short CPU measurement without simultaneous model benchmarks or heavy
tests. No synthetic image files are written. Output-byte equality is checked
outside the timed capture, as are request counts; p95 uses nearest rank.
