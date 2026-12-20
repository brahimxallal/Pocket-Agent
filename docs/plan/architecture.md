# Architecture — LocalKVM-Agent

This diagram explains the desktop viewer, service and capture path. Pocket also supports a wireless compact client and a native Termux controller. Before tracing an action, identify which process owns capture and the board connection on that deployment. [Wireless agent](../wireless-agent.md) · [Phone controller](../phone-controller.md)

```
 AI agent (browser-use / Claude in Chrome)        Tool agent (MCP client, script)
        │ DOM + screenshots, clicks                       │ JSON-RPC stdio
        ▼                                                 ▼
 ┌──────────────────────┐                     ┌────────────────────────┐
 │ /agent console page  │──REST (page token)─▶│ agent_kit/mcp_server.py │──REST (Bearer agent token)─┐
 │ ui/agent.{html,js,css}│◀─WS status─────────┐└────────────────────────┘                             │
 └──────────────────────┘                     │  agent_kit/kvm_client.py ──REST (Bearer)──────────────┤
                                              │  agent_kit/browser_use_tools.py (uses kvm_client) ────┤
 ┌──────────────────────┐  WS: kb/ma/steps…   │                                                       ▼
 │ Human viewer page /  │────────────────────▶├──────────── kvm/server.py (127.0.0.1:8766) ◀───────────┘
 │ ui/index.html+app.js │◀── frame_req ───────┤  Handler: Host/Origin/token checks, routes
 │ + ui/frame.js (grab) │── binary frame ────▶│  kvm/agent.py: AgentService (actions→items, tickets,
 └──────────────────────┘                     │                pause, FrameBroker, token file)
        ▲ getUserMedia (capture card)          │  kvm/keys.py: key names, combos, text→steps (US/FR)
                                               ▼
                                  kvm/link.py (single hid-link worker, FIFO, stop-and-wait,
                                  tickets resolved per item, hold refresh, agent purge)
                                               ▼
                                  kvm/drivers/pockethid.py (press/release protocol) → UDP/serial
                                               ▼
                                  ESP32-S3 firmware (USB HID on the target PC)
```

## Components
| Component | Responsibility | New / changed |
|---|---|---|
| `kvm/__init__.py` | APP_NAME `LocalKVM-Agent`, version 2.0.0 | changed |
| `kvm/config.py` | default port 8766, `agent` section, explicit config path | changed |
| `kvm/main.py` | `--config`, `--remote-debugging-port`, distinct single-instance check, log name | changed |
| `kvm/browser.py` | own profile dir, anti-throttling flags, optional CDP port | changed |
| `kvm/ws.py` | per-connection max message size, `send_binary` | changed |
| `kvm/keys.py` | key-name table, combo parser, text→steps (port of `ui/hid.js`) | new |
| `kvm/agent.py` | AgentService: token, action compiler, tickets, pause/auto-pause, FrameBroker | new |
| `kvm/link.py` | Ticket plumbing, `submit_agent`, purge helper, hold refresh, `noop` items, status.agent | changed |
| `kvm/server.py` | `/api/agent/v1/*`, `/agent`, `/llms.txt`, WS hello/video/frame/agent messages | changed |
| `ui/frame.js` | shared frame grabber + WS frame responder | new |
| `ui/agent.*` | agent console page | new |
| `ui/app.js`, `index.html`, `app.css` | hello/caps, frame responder, agent chip + pause, key fallback, map table fix | changed |
| `agent_kit/` | client, browser-use tools, MCP server | new |
| `examples/` | browser-use and plain-client examples | new |
| `tests/` | fake ESP32 v2, updated + new tests | changed/new |

## Trust boundaries
- Browser pages from other origins: blocked by Host allowlist, Origin allowlist, custom auth
  header (forces CORS preflight, which is never granted), CSP `frame-ancestors 'none'`.
- Local processes: the **agent token** (persistent file next to config) grants agent endpoints only.
  The **page token** (per run, embedded in served pages) grants everything, as before.
- The ESP32 is reached only through the link worker.

## Key decisions
1. **Frames are relayed from the page that owns the capture card** (capture cards are usually
   exclusive; the human's app window already has camera permission). Fallback: the console page can
   start its own capture.
2. **Agent actions are compiled server-side into normal link items** with `source="agent"`, never
   merged with human input, all critical, carrying a ticket → completion and per-action outcome.
3. **Coordinates**: request-level `space` = `px` (capture pixels; default), `norm` (0..1),
   `norm1000` (0..1000) or `percent` (0..100). The console page and browser-use tools use percent.
4. **Stdlib only** for the server and agent_kit client/MCP; browser-use is an optional dependency of
   `agent_kit/browser_use_tools.py` only.
