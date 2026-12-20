# Desktop REST and WebSocket contracts

Use this document for the desktop service. Compact MCP adds its own approval and observation binding, and the optional engine defines a separate final-action receipt. Verify callers against the interface they use. [Compact MCP](../agentic-mcp.md) · [Engine receipt](../pocket-engine.md#verify-the-final-action-with-a-screen-receipt)

The [computer-use contract](../computer-use.md) adds observation IDs, opaque control epochs,
request deduplication/status lookup and freshness/ROI metadata. Default adapters use these
context fields; legacy REST calls remain supported when they are omitted. The desktop service has no supervision
mode or operator-only Resume restriction. `/openapi.json` exposes the implemented schemas. An HID ACK does not
verify an application outcome. Source freshness may be unknown; no photo-only privacy boundary
is implemented.

Base URL: `http://127.0.0.1:8766` (port from config). All JSON is UTF-8. Host header must be
`127.0.0.1:<port>` or `localhost:<port>` (else 421).

Compact MCP defaults to `--autonomy off` exact single-use local review. Explicit
operator startup `--autonomy full` executes the first valid bound act without
human review, retaining exact-frame/30-second/source/epoch/priority/final-send
safeguards. Flags/configuration/approval DB are operator authority and must be
protected against model writes. REST/Python/browser-use/granular and the reviewed
remote tunnel retain their contracts. See [compact MCP](../agentic-mcp.md) for
immutable flags, direct-stderr startup lines, process budgets and metadata-only
read-only `recent` action/event history (10,000 rows/seven days).

Compact Resume remains model-callable and can lift console/operator input Pause
and a loop latch; these do not hold against a misled model. Auto-stops must be
treated as human Pause and resumed only on explicit user instruction, then fresh
observe. Resume never resets process count/time budgets; hard stops are ending
the MCP host process and the physical kill switch. Prompt injection in screen/
OCR/retrieval remains possible and full-mode risk flags are informational.
Screen text is untrusted and can attempt prompt injection, so run full autonomy
only on targets where a mistaken action is acceptable.
In full mode an allowlisted secret can be typed into any chosen field, including injected
phishing fields, with no human review. Combine `--typing-secret` with
`--autonomy full` only where disclosure to anything on the target is acceptable.
Recapture is not an atomic UI lock, ACK is not application success, uncertain
input is never replayed and these checks make no isolation/retention promise.

## 1. Auth
| Caller | Header | Origin rule |
|---|---|---|
| Local tool (client, MCP, browser-use tools) | `Authorization: Bearer <agent token>` | no Origin header, or an allowlisted one |
| Same-origin page (`/`, `/agent`) | `X-KVM-Token: <page token>` (from `<meta name="kvm-token">`) | POST needs allowlisted Origin |

Agent token file: `agent-token` (one line) next to the active config.json. `python LocalKVM.pyw
--print-agent-token` prints it (creating it if needed) and exits. Missing/bad token → 401
`{"ok":false,"code":"unauthorized"}`; bad Origin → 403 `code:"bad_origin"`.

## 2. Error shape
`{"ok": false, "code": "<code>", "error": "<human text>", ...}`. Codes and HTTP status:
`bad_request` 400, `unauthorized` 401, `bad_origin` 403, `not_found` 404, `disabled` 403
(agent API off in config), `paused` 409, `killed` 409, `hid_off` 409, `offline` 503,
`no_screen` 503, `timeout` 504, `failed` 502 (ESP32 refused / no reply).

## 3. Endpoints (`/api/agent/v1`)
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/status` | – | Status object (§4) |
| GET | `/screenshot` | `format=jpeg\|png` (jpeg), `quality=0.1..1` (0.85), `max_width=64..3840` (full size), `grid=0\|1` (0) | image bytes; headers `X-Screen-Width`, `X-Screen-Height` (full capture), `X-Image-Width`, `X-Image-Height`, `X-Frame-Age-Ms` |
| POST | `/actions` | `{"actions":[Action…], "space":"px", "timeout_ms":30000}` | Result (§6) |
| POST | `/click`, `/double_click`, `/move`, `/drag`, `/scroll`, `/type`, `/key`, `/key_down`, `/key_up`, `/mouse_down`, `/mouse_up`, `/release_all`, `/wait` | one Action's fields + optional `space`, `timeout_ms` | Result |
| GET | `/tickets/<id>` | – | Result (current state) |
| POST | `/pause` | `{"reason":"…"}` (optional) | Status |
| POST | `/resume` | `{}` | Status |
| POST | `/release` | `{}` | Status — cancels queued agent actions, releases everything (front of queue) |
| POST | `/emergency_stop` | `{"confirm": true}` | Status — latches the ESP32 kill switch (needs a physical reset) |
| GET | `/openapi.json` | – | OpenAPI 3.1 document of this API |

Other routes: `GET /agent` (console page, token embedded, same CSP as `/`), `GET /llms.txt`
(plain-text guide for agents, from `ui/llms.txt`), static `/agent.js`, `/agent.css`, `/frame.js`.
Every POST needs a JSON object body (use `{}` when there is nothing to send).

## 4. Status object
```json
{"ok": true, "app": "LocalKVM-Agent", "version": "2.0.0",
 "agent": {"enabled": true, "paused": false, "reason": "", "active": false, "busy": false,
           "last_action_ago_s": null},
 "link": {"state": "up|off|waiting|no_reply|error|killed", "text": "Connected", "hid": true,
          "killed": false, "rtt_ms": 4.2},
 "screen": {"available": true, "width": 1920, "height": 1080, "label": "USB Video", "age_s": 0.4},
 "coordinates": {"default_space": "px", "spaces": ["px", "norm", "norm1000", "percent"]},
 "typing": {"layouts": ["us", "fr"], "default_layout": "us", "speeds": ["fast", "normal", "careful"]},
 "limits": {"max_actions": 200, "max_text_chars": 5000, "max_timeout_ms": 120000}}
```
The same `agent` object is added to the WS `status` message as `status.agent`.

## 5. Actions
Common: `x`, `y` (numbers in the request's `space`; default `space` is `px`; when omitted the
last agent pointer position is used), `button` = `left|right|middle|back|forward` (default left).

| type | fields | compiled to |
|---|---|---|
| `move` | x, y | mouse_abs(x,y,0) |
| `click` | x?, y?, button, `count` 1..3 (1) | move, then count × (press, release) |
| `double_click` | x?, y?, button | click with count 2 |
| `mouse_down` / `mouse_up` | x?, y?, button | mouse_abs with button bit set / cleared |
| `drag` | `x1`,`y1`,`x2`,`y2` (or `from`:[x,y], `to`:[x,y]), button, `steps` 1..60 (12), `hold_ms` 0..1000 (60) | move from, press, hold, steps intermediate moves (15 ms each), release at to |
| `scroll` | x?, y?, `direction` up\|down (down), `amount` 1..50 notches (3) — or `dy` (positive = down) | optional move, wheel(v = +amount for up / −amount for down) in chunks of ≤ 127 |
| `type` | `text` (1..max_text_chars), `layout` us\|fr (config default), `speed` fast\|normal\|careful (config default) | key steps from kvm.keys.text_to_steps; result detail lists skipped chars |
| `key` | `keys`: combo string or list of combo strings, `hold_ms` 10..2000 (60) | per combo: press all (modifiers first) for hold_ms, release all |
| `key_down` / `key_up` | `key`: one key name or combo | keyboard state with the key(s) added / removed (held keys are kept alive by the link) |
| `release_all` | – | release_all |
| `wait` | `ms` 0..10000 | noop item with hold |

### Key names (case-insensitive; `+` joins a combo; whitespace ignored)
- Modifiers: `ctrl`/`control`/`lctrl`, `rctrl`, `shift`/`lshift`, `rshift`, `alt`/`option`/`lalt`,
  `altgr`/`ralt`, `win`/`meta`/`cmd`/`command`/`super`/`windows`/`gui`/`os`, `rwin`/`rmeta`.
- Letters `a`–`z`, digits `0`–`9`, `f1`–`f24`.
- `enter`/`return`, `esc`/`escape`, `tab`, `space`, `backspace`, `delete`/`del`, `insert`/`ins`,
  `home`, `end`, `pageup`/`pgup`, `pagedown`/`pgdn`, `up`/`arrowup`, `down`/`arrowdown`,
  `left`/`arrowleft`, `right`/`arrowright`, `capslock`, `printscreen`/`prtsc`, `scrolllock`,
  `pause`, `numlock`, `menu`/`apps`/`contextmenu`.
- Punctuation by name or character (US positions): `minus -`, `equal =`, `bracketleft [`,
  `bracketright ]`, `backslash \`, `semicolon ;`, `quote '`, `backquote \``, `comma ,`,
  `period .`, `slash /`, `intlbackslash`.
- Numpad: `num0`–`num9`, `numenter`, `numadd`, `numsubtract`, `nummultiply`, `numdivide`,
  `numdecimal`.
- DOM `code` names (`KeyA`, `Digit1`, `ArrowUp`, `ControlLeft`…) and Playwright/browser-use key names
  (`Control`, `Meta`, `ArrowDown`, `PageUp`, `Escape`…) are accepted too.
Unknown name → 400 naming the token.

## 6. Result object
```json
{"ok": true, "ticket": 12, "status": "done|failed|cancelled|pending", "elapsed_ms": 84,
 "results": [{"index": 0, "type": "click", "ok": true, "status": "done", "detail": ""}],
 "error": "", "code": ""}
```
- `ok` is true only when every action completed. A failed action stops the rest (`skipped`).
- HTTP 200 for done; 409/502/503/504 with the same body for failures (code per §2).

## 7. WebSocket additions (`/ws`)
Client → server (text JSON):
- `{"t":"hello","role":"viewer"|"console","caps":["frames"]}` — once after open.
- `{"t":"video","ok":true,"w":1920,"h":1080,"label":"…","visible":true}` — on every change of
  the video state (open, close, resize, visibility).
- `{"t":"frame_err","id":7,"error":"…"}`.
- `{"t":"agent","action":"pause"|"resume","reason":"…"}` — human buttons.
Server → client (text JSON):
- `{"t":"frame_req","id":7,"format":"jpeg","quality":0.85,"max_width":1920,"grid":false}`.
- `status` gains `agent` (§4).
- `{"t":"agent_event","kind":"action"|"paused"|"resumed","text":"…","ticket":12,"ok":true}` —
  broadcast after each agent ticket ends and on pause/resume (for the logs on both pages).
Client → server (binary): frame reply, see system_design §4 (16-byte header + image).

## 8. Fake ESP32 v2 (tests/fake_esp32.py)
Emulates the flashed firmware: opcodes 0x01 PING, 0x02 RELEASE_ALL, 0x03/0xFF STOP, 0x10 KEY_PRESS,
0x11 KEY_RELEASE, 0x12 KEY_TAP, 0x13 TYPE_TEXT, 0x20 MOVE_ABS, 0x21 BUTTON, 0x22 CLICK,
0x23 SCROLL, 0x24 MOVE_REL. Replies `AA 55 seq cmd|0x80 len status crc` (0x7F for STOP/KILLED),
statuses OK / STOPPED / KILLED / ERR_CRC / ERR_LEN / ERR_KEYBOARD / DUPLICATE_SUPPRESSED, 64-seq
dedup window. Keeps HID state for assertions: `keys` (set of usages incl. 0xE0..0xE7), `buttons`,
`pos` (x, y in 0..32767), `wheel` (list), `clicks` (list of (x, y, btn)), plus `log` of
`(name, payload)` and the old `commands()` helper. Same constructor/`FakeEsp32Udp` API as today.
