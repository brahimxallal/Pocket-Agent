# Verification: remove mandatory supervision

The November 3 change below applies to the root application. The wireless compact MCP host has a
separate startup policy. Review binds an approved request to one payload, while full mode retains
the observation and interruption checks. Respect a human Pause in either mode.
[MCP startup policy](agentic-mcp.md)

On 2026-11-03, the operator requested removal of supervised mode. The root application now
starts unpaused without a supervision setup step. Old `agent.supervised_mode` values are
ignored. The server, MCP, browser-use tools, visual worker and diagnostic no longer require it.

The 10-action supervised batch cap, 50-action run budget, 10-minute run timer and operator-only
Resume restriction were removed. The ordinary 200-action batch maximum remains. Authenticated
REST, MCP and browser-use callers can explicitly Resume; they must observe again afterward.

Manual Pause/Stop, optional `auto_pause_on_human`, authentication, loopback client restrictions,
the 4,000-item queue cap, observation expiry and geometry, epoch invalidation, cancellation
latches and uncertain-outcome/no-replay handling remain. A human Pause is not silently undone.
This change does not authorize cloud disclosure or establish a photo-only privacy boundary.

## Evidence

| Check | Result |
| --- | --- |
| Regression-first checks | Startup, action/time budgets, ordinary-server adapters and diagnostic failures reproduced before removal |
| Full Python suite | **1,385 passed, 32 subtests passed**, 39.08 seconds |
| Dependency-free UI tests | **25 passed** |
| Ruff on changed Python modules/tests | Passed |
| Independent source review | Core and adapter changes reviewed; no actionable regression found |
| MCP metadata discovery | Initialize + tools/list passed; **16 default tools**, including Resume; zero backend calls |
| Source backup integrity | All **79 archive entries** match the SHA-256 manifest |
| Reloaded local application | Reachable, authenticated, unpaused; retired mode and run-limit fields absent |
| Hardware readiness from status | Capture available at 1920×1080, link connected, HID enabled, kill switch clear |

The full suite used isolated fake devices:

```text
py -3.14 -m pytest tests -q -p no:cacheprovider --basetemp runs/pytest-remove-supervision-20261103 --junitxml runs/verification-remove-supervision-20261103-python.xml
node tests/test_frame_ui.js
```

The temporary pytest fixtures were removed after testing. The retained XML is
`runs/verification-remove-supervision-20261103-python.xml` (historical local artifact at `../runs/verification-remove-supervision-20261103-python.xml`).
The source manifest is
`runs/verification-remove-supervision-20261103-source.json` (historical local artifact at `../runs/verification-remove-supervision-20261103-source.json`).

The old local server was stopped gracefully, its dedicated viewer closed, and the updated app
relaunched. The first close attempt took longer than the bounded wait; a subsequent process
check confirmed the old viewer exited before launching another one. No unrelated browser
window was closed. No target screenshot was requested or exported, and no target task input
was sent. Shutdown can release previously held keys. The new app's capture remains local.

Only whitelisted status fields were retained in
`runs/verification-remove-supervision-20261103-runtime.json` (historical local artifact at `../runs/verification-remove-supervision-20261103-runtime.json`).
Readiness is a status check, not proof that a target application completed a task. No live email,
VS Code typing, phone connection, scheduled task or cloud model session was exercised.

Existing MCP client processes retain their loaded Python code/tool catalogue. Restart the
Codex/Claude MCP session to load the updated tools. The existing registration remains valid.

## Rollback

`backups/before-remove-supervision-20261103-010823.zip` and its adjacent JSON manifest contain
source/documentation only. Stop the app before restoring. Restoring the archive reinstates the
old supervision behavior; remove the replacement `tests/test_control_api.py` if restoring the
archived `tests/test_supervised_api.py`. Preserve private runtime config, tokens, logs, ledgers
and browser profiles. They were excluded from the archive.

See [the current setup guide](computer-use.md). Earlier performance measurements remain in the
[historical report](verification-computer-use.md); UI performance was not re-benchmarked for
this control-policy removal.
