# Task list — LocalKVM-Agent

The boxes below belong to the original desktop work packages. To resume development, check the November 23 reconciliation first and match any remaining item to its current implementation and acceptance test. [Project reconciliation](../../PROJECT_RECONCILIATION.md) · [Desktop API contract](tech_doc.md)

Contracts: [tech_doc.md](tech_doc.md). Design: [system_design.md](system_design.md),
[architecture.md](architecture.md). Requirements: [PRD.md](PRD.md).

Safety for every package: never contact the real ESP32 (the address in the copy's config.json) or
COM5, never launch the app with the real config; tests use temp configs + fake ESP32 on 127.0.0.1
with `firmware_dir: ""`. Python for tests: `py -3.14 -m pytest`.

## WP-0 Copy (done)
- [x] Copy to `Desktop\LocalKVM-Agent` (no caches, no logs).

## WP-1 Core backend (owner: main session)
- [ ] Identity: APP_NAME, version, port 8766, profile dir, log name, shortcut script.
- [ ] `--config`, `--print-agent-token`, `--remote-debugging-port`; anti-throttling flags.
- [ ] `kvm/keys.py` (names, combos, text→steps port of hid.js).
- [ ] `kvm/link.py` tickets, `_purge`, `submit_agent`, `noop`, `_hold` refresh, pause, status.agent, rtts race fix.
- [ ] `kvm/agent.py` AgentService (token, action compiler, coordinate spaces, tickets registry, FrameBroker, auto-pause).
- [ ] `kvm/ws.py` max size per connection, `send_binary`.
- [ ] `kvm/server.py` routes, WS hello/video/frame/agent handling, `/agent`, `/llms.txt`, openapi.
- [ ] Tests: `tests/test_keys.py`, `tests/test_agent_api.py`.

## WP-2 Front end (owner: frontend agent)
- [ ] `ui/frame.js` (grab + responder), `ui/agent.html|js|css`, `ui/llms.txt`.
- [ ] `ui/app.js`/`index.html`/`app.css`: hello + caps, video reports, frame responder, agent chip +
      pause/resume + console link, key fallback (e.key + flags), pointerup by e.button, command-map
      table for the new driver.

## WP-3 Agent kit + docs (owner: integrations agent)
- [ ] `agent_kit/kvm_client.py`, `agent_kit/browser_use_tools.py`, `agent_kit/mcp_server.py`.
- [ ] `examples/`, `AGENTS.md`, README section, `tests/test_agent_kit.py`.

## WP-4 Test repair (owner: tests agent)
- [ ] `tests/fake_esp32.py` v2 (tech_doc §8), `tests/test_map.json`.
- [ ] Update `test_protocol.py`, `test_link.py`, `test_server.py`, `e2e_browser.py` to the press/release driver.

## WP-5 Integration & review (main session)
- [ ] Full suite green; manual QA of `/agent` in a real browser against the fake ESP32.
- [ ] code-reviewer + security-reviewer pass; fix CRITICAL/HIGH.
