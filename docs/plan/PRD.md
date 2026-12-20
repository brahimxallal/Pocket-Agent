# PRD — LocalKVM-Agent (LocalKVM edition for AI browser agents)

This is the original desktop product brief. Its problem statement describes the starting point. To establish which acceptance conditions have since been met on Windows and Termux, use the current control contract and the reconciliation evidence. [Computer-use contract](../computer-use.md) · [Project reconciliation](../../PROJECT_RECONCILIATION.md)

## Problem
LocalKVM lets a human drive a second PC through an HDMI capture card (picture) and an ESP32-S3
USB-HID bridge (keyboard/mouse). AI browser agents (browser-use, Claude in Chrome, Playwright-based
agents, MCP clients) faced these limitations at the start of the project:

- The target screen exists only as pixels in a `<video>`; there is no frame or coordinate API.
- There is no completion signal: an agent cannot know whether a click/keystroke reached the target.
- Merging rules and silent drops (offline, unverified map, kill switch) swallow agent actions.
- Keys are mapped from `KeyboardEvent.code` only; synthetic agent typing (insertText, flagged
  modifiers) is lost. Win-key combos degrade to plain letters in a window.
- The click that focuses the stage is itself forwarded; overlays/toasts cover the picture; no
  text status; no human override for an autonomous agent.

## Goal
A copy of LocalKVM (`Desktop\LocalKVM-Agent`) that an AI agent can operate deterministically and
safely, while the original LocalKVM stays untouched.

## Users
1. **browser-use agents** (Python >= 3.11) — perceive pages through DOM element indexes + screenshots,
   act by index clicks, coordinate clicks (`coordinate_x/y`), `input`, `send_keys`, custom tools.
2. **Claude in Chrome / computer-use style agents** — screenshot + coordinate clicks.
3. **Tool-calling agents** (MCP clients such as Claude Code, scripts) — call a local API directly.
4. **The human operator** — can pause the agent or take over at any time.

## Requirements
### Must
- R1 Separate identity: own port (8766), app name, browser profile, shortcut, log; never opens or
  talks to the original's window; `--config` flag for safe testing.
- R2 Agent REST API (`/api/agent/v1`), token-protected, localhost only: status, screenshot, actions
  (click, double-click, move, drag, scroll, type, key combos, key down/up, mouse down/up,
  release-all, wait), pause/resume, release, emergency stop (explicit confirm).
- R3 Every action call returns only after the ESP32 acknowledged it (or failed), with per-action
  results and a reason on failure (offline, paused, kill switch, keyboard/mouse off, timeout).
- R4 Screenshot of the target (JPEG/PNG, optional downscale, optional labelled grid) relayed from
  whichever LocalKVM page holds the capture card.
- R5 Agent console page `/agent`: live screen image (click on it = click on target), labelled
  controls for every action (index-clickable), percent rulers/grid, zoom for precision, text
  status, action log, embedded instructions for agents, no modals/toasts over the picture.
- R6 Human override: Pause/Resume agent in both UIs; auto-pause when the human uses keyboard,
  buttons or wheel while an agent is active; emergency stop always available.
- R7 Integrations: stdlib Python client, browser-use custom tools, stdlib MCP stdio server,
  example scripts, AGENTS.md / llms.txt.
- R8 Tests: fake ESP32 updated to the real firmware protocol; existing suite green; new tests for
  keys, agent API, tickets, frame relay, client and MCP server.

### Should
- S1 Keyboard fallback in the human UI for synthetic events (e.key + modifier flags).
- S2 Long key holds refreshed so the firmware's 500 ms watchdog never drops a held key.
- S3 Anti-throttling browser flags and optional `--remote-debugging-port` for CDP attach.

### Won't (this iteration)
- Horizontal scroll (firmware has none), OCR, cloud relays, multi-target support.

## Safety & confidentiality
- Localhost only; Host + Origin checks; agent token scoped to agent endpoints (cannot change
  config, flip the command map or quit).
- Screen frames and typed text are the target PC's data. Nothing is sent anywhere by LocalKVM.
  Docs state plainly that an agent driven by a cloud LLM sends page screenshots to that provider and
  needs the operator's authorisation.
- Emergency stop latches the ESP32 kill switch (physical reset needed) — never used as a "cancel".

## Success metrics
- An agent can: read status, take a screenshot, click a target pixel, type text, press a combo,
  and get an acknowledged result for each, end-to-end against the fake ESP32.
- browser-use index/coordinate clicks on `/agent` produce the right target coordinates.
- Full test suite passes with `py -3.14 -m pytest`.
