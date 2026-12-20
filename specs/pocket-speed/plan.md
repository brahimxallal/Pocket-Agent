# Pocket Agent speed: implementation plan

Before timing a script, decide what observation establishes task success. A faster acknowledgement alone cannot demonstrate a successful workflow. Use the [engine receipt contract](../../docs/pocket-engine.md#verify-the-final-action-with-a-screen-receipt) and the [matched simulator workload](../../bench/README.md) when comparing profiles.

Read `spec.md` first. Five tracks run in parallel in separate clones of the
shadow repository, each on its own branch from `pocket-speed`. The lead (Claude)
wrote the spec, the normative `wireless_kvm/sequence_wire.py` and its vectors,
reviews every diff, merges, runs the full suite and the firmware build check,
and gets one cross-provider review of the input-control changes.

## Alternatives considered

- Rewriting the backend in Rust. Rejected for now: measured cost is in request
  round trips, UART time, frame transfer and model inference, none of which a
  host-language change removes. See `docs/research/pocket-agent-speed-20261112.md`.
- Typing engine and layouts inside the firmware. Rejected: the S3 becomes a
  generic player of host-compiled timelines, so profiles, layouts and human
  timing stay testable on the host and need no reflash to change.
- A synchronous device handler for whole sequences. Rejected: the single HTTP
  task would block frames and `/release` for the sequence's length.
- Removing acknowledgements for speed. Rejected: every report keeps its own
  Pro Micro acknowledgement; the gain comes from fewer round trips.
- A new default tool surface. Rejected: `run` is opt-in with `--engine`, so
  existing hosts, golden tests and review-mode behavior do not move.

## Tracks and file ownership

A track changes only its own files. Shared contracts are the spec, the
reference module and the vectors; nobody but the lead edits those.

| Track | Branch | Owns |
| --- | --- | --- |
| W firmware | `pk-wire` | `firmware/esp32s3_capture/src/{main.cpp,video.cpp,video.h}`, new `firmware/esp32s3_capture/src/sequence.h`, `firmware/promicro_hid/{platformio.ini,src/main.cpp}`, `firmware/wireless_common/wireless_wire.h` (additive only), new `tests/wireless_sequence.cpp`, new `tests/test_wireless_sequence_native.py`, existing native harness files if a change requires it, new `docs/wireless-protocol-v3.md` |
| H host transport | `pk-host` | new `wireless_kvm/timeline.py`, `wireless_kvm/bridge.py`, new `tests/wireless_fake_v3.py`, new `tests/test_timeline.py`, new `tests/test_wireless_sequence.py`, new `tests/benchmark_wireless_sequence.py` |
| P perception | `pk-percept` | new `agent_kit/textreader.py`, new `tests/test_textreader.py`, new `tests/benchmark_textreader.py` |
| E engine | `pk-engine` | new `agent_kit/script.py`, new `agent_kit/workflow.py`, `agent_kit/agentic_server.py`, `agent_kit/mcp_server.py`, `agent_kit/wireless_client.py`, `agent_kit/action_safety.py` (audit action `run` and script approvals only), new `workflows/**`, new `tests/test_script.py`, `tests/test_workflow.py`, `tests/test_agentic_engine.py` |
| L providers | `pk-llm` | new `agent_kit/driver.py`, new `agent_kit/http_transport.py`, new `tests/test_driver.py`, new `tests/test_http_transport.py`, new `docs/llm-providers.md` |

Interfaces between tracks are fixed by the spec so each can test against fakes:

- E calls H through `Compiler`, `PROFILES`, `Bridge.run_steps`,
  `Bridge.frame_meta`, `Bridge.screenshot(raw=True, min_input_age_ms=…)` and
  `Bridge.features`. E's unit tests use a fake bridge with those names. The
  lead adds cross-track integration tests after merging H then E.
- E calls P through `TextReader.read` and `find_text`. E's tests inject a fake
  reader.
- L uses only `McpServer.handle`, `call_tool` and `specs`.
- The fake device `tests/wireless_fake_v3.py` (track H) implements Part A with
  `sequence_wire.validate_sequence`; the firmware (track W) must pass the same
  vectors natively.

## New client surface for the engine (track E, `WirelessAgentClient`)

```python
def compiler(self, profile: str, *, seed=None) -> Compiler      # layout and held state bound
def execute(self, steps, *, control_epoch, request_id) -> dict  # epoch/pause/capacity gates, no observation id
def frame(self, *, after_input=True) -> Frame                   # decoded RGB image + ids, no PNG round trip
def frame_meta(self) -> dict | None
```

`Frame` carries `image`, `width`, `height`, `frame_id`, `crc`, `boot`,
`control_epoch`, `source_generation` and `received_at`. `execute` applies the
same refusal rules as `_perform` (paused, closed, cancelled, stale epoch, full
history) and the same stop-on-unknown behavior, and records a ticket and
request so `status` lookups work.

## Verification

Each track works test-first and records commands and real results in
`tasks.md`. Common command, run from the track's clone:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest <paths> -q -p no:cacheprovider --basetemp=.pt-tmp
```

- W: native harness with `g++ -std=c++11 -Wall -Wextra -Werror`, every vector,
  player stop/cancel/retry cases, Pro Micro harness unchanged and green. The
  lead runs the ESP-IDF `-Check` build and both Pro Micro builds.
- H: timeline unit tests per profile (determinism under a seed, report
  validity through `sequence_wire`, rollover rules, keepalives, layout
  prevalidation), bridge tests against the v3 fake and the legacy fake
  (fallback), resend-exactly-once, cancellation, chunking. Targets T1, T2, T6.
- P: synthetic images only; incremental equals cold on changed and unchanged
  regions; ROI timing gate T4 recorded by the benchmark.
- E: parser accept/reject tables, engine with fake client/reader, tool
  gating (T5), approvals and audit, budgets, Pause mid-script. Target T3.
- L: fake HTTP model server and fake MCP server; no real provider call.
- Lead: full suite on the merged branch, Ruff on changed Python, integration
  tests across H, P and E, independent Codex review of the input-control diff,
  then application to the live project from repository blobs with a backup.

Baseline before any change (2026-11-12, clone of the live snapshot, Python
3.12): 3509 passed, 1 skipped, 260 subtests in 103.90 s.

## Not in this change

Flashing or OTA of any board, live capture or input, edits to the operator's MCP
host configuration, starting services, new provider calls with real screens,
and Git history for the live project. Those are the operator's decisions.
