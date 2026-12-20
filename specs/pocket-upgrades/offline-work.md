# Offline planner implementation record — 2026-11-15

The [offline runtime](../../wireless_kvm/offline_runtime.py) and [runtime tests](../../tests/test_offline_runtime.py) define what the host can check without a live model or target. The [operator guide](../../docs/pocket-offline.md) records the execution gate and evidence needed to use this path.

Scope: `agent_kit/offline.py`, `wireless_kvm/offline.py`, `tests/test_offline.py`,
and `docs/pocket-offline.md`. Root owns packaging, runtime startup, installation,
model assets, primary-profile preservation and real-phone acceptance.

The approved bounded route implements a four-command exact Windows catalog plus
an optional experimental local-model suggestion. Exact names/full-string aliases
alone produce fixed `run` handoff payloads. Settings always uses `ms-settings:`;
the model and user text cannot supply parameters, workflow paths or generated code.
Unknown, multiple and negated exact tasks abstain. Suggestions never execute or
produce a handoff; syntax validation is not semantic validation.

Model HTTP is fixed to `127.0.0.1:8089`, alias `pocket-offline`, one request with a
40-token schema-constrained output. No URL argument, environment proxy handling,
redirects, retries, remote fallback, model startup, screen capture, credentials,
retrieval, grounding or Jev integration is introduced. Strict parsing rejects
duplicates, non-finite JSON, extra keys, unknown actions, malformed/truncated output,
oversize responses and tool calls. CLI errors contain fixed codes only.

## Execution gate: pending, fail closed

Inspection found `WirelessAgentClient.resume()` calls `Bridge.connect()`, which
POSTs `/connect` without an exclusive-acquisition condition. The firmware handler
in `firmware/esp32s3_capture/src/main.cpp` cancels an existing sequence and replaces
the session. A read-then-connect check is insufficient because another owner can
connect between them. No host-only lock was invented.

The lead explicitly approved leaving standalone actuation unavailable in this slice.
`--execute` returns stable `exclusive_controller_unavailable` before configuration
or server imports, credential reads, Resume, capture or input. No standalone client
is constructed, so no additional client cleanup/audit path exists. The exact
handoff can be manually used by an already owned engine, retaining that engine's
existing audit, Pause, epoch and uncertain-delivery behavior.

Future actuation requires genuine exclusive acquisition and independent review,
fresh observation, a single initialization Resume for the newly owned session,
fail-closed status/checkpoint handling, owned-client cleanup on every path, and no
Resume/replay following failures. This gate is not satisfied by these unit tests.

## Evidence and limits

The lead measured the installed pinned Qwen2.5-0.5B-Instruct Q4_K_M on the Android
phone: 8/20 correct, every output schema-valid; unsupported and negated tasks were
misrouted. Load 2.083 s; warm median 1.349 s, p95 2.835 s; cold first request 7.217 s;
RSS 551192 KiB, maximum 570864 KiB; minimum MemAvailable 1749076 KiB. Accuracy fails
the spec's 90% gate. Suggestions remain explicitly experimental and cannot actuate.
These are lead-provided measurements, not measurements made by this worker.

Test-first baseline failed because the new offline module did not exist; subsequent
synthetic tests cover exact aliases/abstention, fixed independent handoff dictionaries,
strict model parsing, local-only fixed HTTP requests, sanitized errors, no retries,
mutually exclusive modes and refusal before controller/provider imports. Root will
record final independent verification and installation in the shared execution record.

Worker verification used the live `.venv-agentic/Scripts/python.exe` with `-B`:
`pytest tests/test_offline.py tests/test_workflow.py -q -p no:cacheprovider` with a
fresh explicit basetemp outside the repository: **111 passed, 5 skipped** (Windows
symlink privileges). Focused Ruff on the three new Python files passed. CLI smoke
checks returned the fixed Settings handoff, the exclusive-ownership refusal, and
abstention for `do not open settings`, without touching a controller or model.
