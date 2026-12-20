# LocalKVM Performance Upgrade Implementation Plan

Use the November 11 review and measured results to see which candidates passed their gates. Before applying any claimed gain to the consolidated engine, reproduce a comparison with the same workload, host and sample boundaries. [Performance results](../../research/performance-upgrade-20261111.md) · [Current synthetic benchmark](../../../bench/README.md)

> **For agentic workers:** Use subagent-driven-development and test-driven-development
> for the disjoint tasks below. Root integrates and verifies; no device controller.

**Goal:** Reduce demonstrated host/model latency without degrading accuracy or
changing the input safety contract, and expose stage durations for future tuning.

**Architecture:** Add passive request-local timing metadata, avoid internal JPEG
base64 conversion, and benchmark bounded Holo image-token profiles on the existing
local model. Retain current default unless the declared accuracy/speed gate passes.

**Tech Stack:** Existing Python 3.12 environment, Pillow/RapidOCR CPU, PowerShell
7.4+, Holo2 IQ4_XS/Q8_0 and llama.cpp b12202 on the existing 4GB GPU.

See the [specification](../../../specs/performance-20261111/spec.md),
[design and verification plan](../../../specs/performance-20261111/plan.md) and
[live task checklist](../../../specs/performance-20261111/tasks.md).

## Task 1: Timing metadata

- [x] Add `tests/test_agentic_timings.py` exercising fake-clock stage durations,
  OCR-only/grounding, approvals, failed/confirmed input, post-capture failure,
  unchanged expiration and independent concurrent calls. Ensure response text
  and structured values agree and timings contain only fixed numeric fields.
- [x] Run the new tests and confirm missing timing behavior fails.
- [x] Add an independent performance clock and request-local stage collection in
  `agent_kit/agentic_server.py`, without changing the existing safety clock.
- [x] Run new tests and existing agentic/autonomy/action safety/MCP tests.

## Task 2: Internal frame bytes

- [x] Add tests to `tests/test_wireless.py` and `tests/test_wireless_agent.py` for
  exact raw JPEG bytes, unchanged legacy base64, stale/malformed frame rejection,
  exactly two freshness captures and identical crop/output behavior.
- [x] Prove raw mode is missing, then implement it in `wireless_kvm/bridge.py`
  and consume it in `agent_kit/wireless_client.py` after all existing validation.
- [x] Benchmark alternating old/new paths with deterministic synthetic JPEGs;
  record median/p95 and exact output equivalence. Retain all protocol checks.

## Task 3: Model profiles and benchmark

- [x] Extend launcher tests for bounded profile propagation and refusal to reuse
  mismatched/duplicated/overriding command arguments, including privacy flags.
- [x] Prove failures, then implement exact expected process validation and
  image-token parameters in the existing launchers.
- [x] Generate the documented 60 cases and measure production GroundingClient
  sequentially at 1024, 768, 512 and 256 tokens, with zero simultaneous models.
- [x] Repeat and holdout-check candidates against the specification gate;
  otherwise restore and retain 1024. Preserve all original assets.

## Task 4: Integration and deployment

- [x] Review requirements and code independently; fix relevant findings.
- [x] Run Ruff and the full `tests` suite in the existing environment.
- [x] Document exact results, timings semantics, efficient observation use,
  remaining typing cost and the distinction between disk and live deployment.
- [x] Confirm local model health/profile and remove only named generated scratch.

No firmware flashing, private capture, remote input, full-autonomy change,
credential access, new provider, downloads, Git initialization or commits.

## Measurement-led amendment: repeated OCR

The CPU probe measured roughly 1.5 seconds even for identical fresh pixels.
Root owns the following bounded extension, with independent design/code review:

- [x] Add synthetic tests for concrete RapidOCR cache hits with fresh IDs;
  image/geometry/epoch/source/detector/settings misses; invalid-binding checks
  after warming; custom-detector bypass; failed inference and concurrent misses.
- [x] Prove the repeated inference test fails, then cache only one successful
  tuple of validated/capped detections and discarded/truncated counts. Decode
  every shot, build fresh marks/results, retain no image or observation handle.
- [x] Benchmark the retained original against new code using generated images
  and the installed CPU OCR with Python socket entry points guarded. Check exact outputs and a
  changed-image sequence, then repeat the full regression and source review.
