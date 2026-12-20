# Performance implementation design

The original transport and OCR experiments used different workloads. Compare [wireless frame measurements](../../docs/research/wireless-frame-performance-20261111.md) to frame work and [OCR cache measurements](../../docs/research/ocr-cache-performance-20261111.md) to OCR work. Preserve the original denominators when citing either.

The approved task direction is measured host optimization with existing assets.
Three disjoint implementation tracks run under one integrator. No agent owns the
target device; only the model track may sequentially manage the verified local
Holo process for synthetic testing. Start: 17:35 UTC; deadline: 19:35 UTC.

## Alternatives considered

- Hardware/model replacement could help but adds cost and compatibility risk
  without an end-to-end profile. Retain the measured existing assets.
- A batched device protocol could improve typing but requires firmware and live
  acceptance. Preserve the working protocol for this deployment.
- Select measured host/model changes: content-free timings, raw internal JPEG
  transport and accuracy-gated image-token budgets. This is the selected approach.

## Ownership and interfaces

- Timing agent: `agent_kit/agentic_server.py`,
  `tests/test_agentic_timings.py`. Request-local timing fields; independent clock;
  no new files/logs/network at runtime. Existing structured/text results agree.
- Transport agent: `wireless_kvm/bridge.py`, `agent_kit/wireless_client.py`,
  wireless tests and a focused synthetic conversion benchmark. Default legacy
  responses stay base64; adapter requests bytes after the same validation.
- Model agent: `wireless_kvm/start-holo.ps1`, `start-system.ps1`, `start_model.py`
  only if required for exact argv comparison, launcher tests and synthetic model
  benchmark. Validate parameters/reuse before starting or reusing anything.
- Root: plan, integration, baseline/regression tests, documentation and reviews.
  Following the measured 1.5-second repeated OCR cost, root also owns
  `agent_kit/perception.py` and focused cache tests/benchmark. The cache stores
  only validated capped detections, never an image or observation/action handle.
  Decode/validation, source/epoch binding and fresh mark rendering remain per-call.

## Verification

Baseline and final command (unique temporary path per invocation):

```powershell
& .\.venv-agentic\Scripts\python.exe -B -m pytest tests -q -p no:cacheprovider `
  --basetemp="$env:TEMP/localkvm-perf-<phase>-20261111" --tb=short --maxfail=1
```

Run focused new tests first to prove missing behavior, then implementation and
focused regressions. Run Ruff on changed Python files. Review specification
compliance before final code quality review. Request one independent Claude review
under the existing project-data approval if the operator approves the quota use;
otherwise disclose that review limitation and retain Codex reviews.

Benchmark only generated images/fake transport. Keep concise result JSON and
methodology under `docs/research/`; remove named temporary datasets afterward.
Verify the final local model profile/health using metadata only. Report deployment
on disk separately from MCP registration and live hardware verification.
