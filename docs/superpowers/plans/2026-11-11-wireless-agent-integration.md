# Wireless agent integration

Use the wireless agent guide to trace which client an operator-selected startup mode creates. The earlier board evidence belongs to the setup tested then. The hardware acceptance guide identifies the separate run needed to verify a board or transport change. [Wireless agent](../../wireless-agent.md) · [Hardware acceptance](../../hardware-acceptance.md)

Goal: run the existing compact agent's OCR, visual grounding, reviewed/full
execution, loop limits and retrieval against the proven wireless S3/Pro Micro
transport. Earlier tests covered the boards and firmware used at the time. This work connects the
software stacks. No firmware changes or live control are part of development.

Architecture: add `agent_kit/wireless_client.py`, implementing the compact
agent's client contract over `wireless_kvm.bridge.Bridge`. Reuse the existing
agent, approval store, perception, grounding and retrieval implementations.
Select the backend explicitly at startup; the existing REST default stays
compatible. A wireless host starts disconnected, and `control resume` explicitly
connects. Never run it alongside another controller of the same device.

Implementation and evidence:

- [x] Write failing synthetic adapter/integration tests in
  `tests/test_wireless_agent.py`. Cover fresh cropped images and geometry,
  explicit connection, every compact action, reviewed and full execution,
  no replay of unknown results, reboot/capture changes, pause during input,
  loop/action limits, grounding and local retrieval.
- [x] Implement the adapter with bounded observations and retained requests.
  Bind input to epoch, boot, dimensions and observation; reject unsupported
  absolute pointing before any input. Serialize transport work, but allow
  stop controls to latch cancellation before waiting for an active request.
  Preserve acknowledgement separately from application success. Invalidate
  observations on stops, reconnects, source changes and uncertain delivery.
- [x] Add explicit `--backend wireless`, certificate and target-layout startup
  options in `agent_kit/mcp_server.py`. Validate options before opening files.
  Reuse compact OCR/grounding/retrieval/autonomy options. Reject incompatible
  granular/legacy options, and close wireless connections at shutdown.
- [x] Test CLI wiring and a synthetic end-to-end compact MCP workflow through
  the real wireless bridge. Run focused tests, then the full regression suite
  and lint. Use fake devices, synthetic images and temporary stores only.
- [x] Obtain an independent review for the new control/concurrency boundary,
  address actionable findings, and document the unified startup/workflow.

Live acceptance is separate: switch the configured host to the unified entry
point, explicitly connect, observe an authorized target, execute desktop
workflows and exercise interruption/reconnect. Test counts do not establish
that this deployment step has happened. Optional grounding requires an already
configured local model endpoint; retrieval requires a selected local corpus.

## Review and verification record

### Live activation follow-up, 2026-11-11

The operator authorized the connected-device test. The live MCP path exposed a
Windows startup deadlock: first importing NumPy in an observation worker while
the main thread blocks reading stdin can stall native initialization. A synthetic
subprocess regression reproduced the timeout before the fix. Compact startup now
imports optional NumPy before serving; OCR models remain lazy. Missing NumPy does
not disable status/control. The regression and final full suite passed: **3,430
passed, one skipped, 260 subtests passed**, exit 0, 104.57 seconds. Ruff passed.

The connected target was Windows with a French-layout Notepad window, rather than
the historical Fedora target. Initially the video was black and one wake-key
request had an unknown UART/USB outcome; it was inspected and never replayed.
After the target became available, the final adapter completed four acknowledged
actions: a new editor tab, exact three-line synthetic typing (including AZERTY,
digits and punctuation), an OCR-mark-selected absolute click opening the View
menu, and Escape to dismiss it. New images established the typed text and menu
result. Control was paused with physical neutral release confirmed, then the
temporary host was closed. The synthetic test tab was left visible, unsaved.

The saved `wireless-kvm` MCP entry now uses the unified wireless backend, explicit
French layout, protocol compatibility, full mode, loop stop, and process limits
of 30 actions / 600 seconds. This takes effect when Codex next starts that MCP
connection; the existing tool registration was still the old surface. Live loop
stopping was not deliberately triggered. Holo grounding was not configured or
started, and no new model/provider route was introduced. Screenshots and temporary
diagnostic clients are removed after verification; credentials remain unread.

Claude reviewed the design and then the adapter, bridge, observation registry,
startup wiring and synthetic tests. No runtime settings, credentials or target
images were included. Findings were checked against the actual firmware before
changes; the reviewer did not run tests or edit files.

- Added one bridge-level absolute drag plan, with no status handshake during
  the hold and explicit uncertainty when timing cannot establish continuity.
- Kept the wireless transport's existing 256-character text limit. Larger text
  is rejected before input; one shared deadline bounds compound operations.
- Status now shares the control TLS socket: firmware configures only two sockets
  with LRU eviction. Idle sockets are replaced before input; only read-only status
  can retry after a closed connection. Input requests still never retry.
- Shutdown latches the closed state before waiting for transport, preventing a
  concurrent Resume from reviving control during shutdown.
- Status-reported geometry and decoded JPEG geometry have separate baselines.
  Changes to either invalidate old coordinates.
- The review's possible queued-frame concern does not apply to this firmware:
  `video.cpp` copies the single `latest` buffer under its mutex and returns its
  ID. Sampling/discarding that frame, then requiring a higher ID establishes the
  post-request boundary. It does not prove target rendering has finished.
- The compact agent re-captures and validates before input; human review does not
  submit the old, aged geometry record directly to the wireless adapter.

Each reproduced defect received a failing regression before its fix. The focused
wireless/compact/transport run after review passed **353 tests**. Both launcher
syntax checks and Python lint passed. Final full suite: **3,429 passed, one skipped,
260 subtests passed**, exit 0, 90.68 seconds. The skip is Windows symlink creation
in `tests/test_retrieval.py:142`. Command:

```powershell
& .\.venv-agentic\Scripts\python.exe -B -m pytest tests -q -p no:cacheprovider --basetemp=.tmp/wireless-agent-final-tests --tb=short -rs --maxfail=3
```

Live MCP activation and target acceptance remain separate. No existing host
configuration, provisioning or firmware was changed by this implementation.
