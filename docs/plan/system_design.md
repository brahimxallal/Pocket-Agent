# System design — LocalKVM-Agent

When diagnosing input delivery, distinguish the host ticket result, the resulting screen state and physical key release. A queued Pause or release during transport loss cannot establish the state of the board. Use an observed outcome for the application and a separate hardware acceptance run for physical release. [Computer-use contract](../computer-use.md) · [Hardware acceptance](../hardware-acceptance.md)

## 1. Link tickets (completion)
- `Ticket`: id (int, increasing), `items` count, `results` list (one per item: ok, status, detail),
  `state` pending|done|failed|cancelled, `event` (threading.Event), `created`, `finished`.
- `Item.ticket: Optional[Ticket]`, `Item.index: int` (position in the ticket). Agent items use
  `source="agent"` and `critical=True`; they are never merge targets (merging only touches
  `source=="user"` items) and human items never merge into them.
- `Link.submit_agent(items, ticket)`: under `_cv`: refuse (ticket failed) when paused, offline
  (transport None), HID off, or killed; else append and notify.
- Resolution in `_process` after the item finished (after its hold): outcome ok|dup → ok;
  timeout → "no reply from the ESP32"; rejected → firmware status (KILLED → "kill switch on");
  abort → cancelled ("stopped"); HID off → "keyboard/mouse are off"; DriverError → message.
  On the first failure the rest of the ticket's queued items are removed and marked
  `skipped`; the ticket ends `failed`.
- Every queue purge (stop, cancel, transport failure, offline wait, trim, shutdown, resync
  filter, agent purge) goes through `_purge(predicate, reason)` which resolves removed items'
  tickets as cancelled/skipped. A dup re-queue keeps the item (and its ticket) pending.
- `noop` op: an item with only a hold (used by the `wait` action); never sent to the driver.

## 2. Holds and watchdog refresh
`_hold(seconds)`: waits in slices of <= 0.1 s on `_cv` (interrupted by stop/cancel/halt/agent purge);
when something is held (held_kb or mouse buttons) and the driver is enabled, it calls
`driver.encode("key_report", mods, keys)` for the current held state — the pockethid driver returns
only its watchdog refresh frame when due — and exchanges those frames. Long holds therefore keep
keys pressed (firmware watchdog = 500 ms).

## 3. Agent pause / human override
- `Link.agent_paused`, `Link.pause_reason`; `pause_agent(reason)` purges queued agent items
  (tickets cancelled "paused: <reason>"), interrupts an agent hold, and appends a critical
  `release_all` if the agent holds keys/buttons; `resume_agent()` clears the flag.
- Auto-pause: the WS handler calls `agent.note_human_input(event)` for kb (any change), steps, wh,
  and ma/mr whose buttons differ from 0 or from the last human buttons. It pauses only when
  `config.agent.auto_pause_on_human` is true and an agent action happened in the last 30 s.
- `status.agent = {enabled, paused, reason, active, busy, last_action_ago_s}` is included in every
  status message so every UI shows it.

## 4. Frame relay (FrameBroker)
- Each WS connection has metadata: `role` ("viewer" | "console"), `caps` (list), `video`
  ({ok, w, h, label, visible, ts}).
- Source selection: connections with "frames" in caps and video.ok; prefer visible, then the most
  recent video update.
- Request: server sends text `{"t":"frame_req","id":N,"format":"jpeg"|"png","quality":Q,
  "max_width":W,"grid":bool}` to the chosen connection; waits up to 3 s for the binary reply.
- Reply (binary WS message): 16-byte header, big-endian:
  `u32 id | u16 img_w | u16 img_h | u16 full_w | u16 full_h | u8 format(1 jpeg, 2 png) | 3 bytes 0`
  followed by the encoded image. Failure: text `{"t":"frame_err","id":N,"error":"..."}`.
- Concurrent identical requests share one in-flight request; a frame newer than 150 ms is reused.
- WS max message size is raised to 8 MiB per connection.

## 5. Tokens
- Page token: per run (unchanged), embedded in `/` and `/agent`.
- Agent token: `secrets.token_urlsafe(32)` in a file `agent-token` next to config.json, created on
  first start, reused afterwards; `--print-agent-token` prints it. Compared with
  `hmac.compare_digest`. Accepted only by `/api/agent/v1/*` as `Authorization: Bearer <token>`.
  Requests carrying an Origin header must also pass the Origin allowlist.
- Page-token requests (`X-KVM-Token`) to agent endpoints need an allowlisted Origin for POST, as
  today.

## 6. Coordinates
- Spaces: `px` (pixels of the full capture frame; needs a known screen size), `norm` 0..1,
  `norm1000` 0..1000, `percent` 0..100. px → norm uses `(x + 0.5) / W`. Values outside the space
  (beyond a 0.5 % tolerance) → 400. Agent pointer position is remembered (starts at centre).
- The human UI calibration (`calib`) does not apply to agent actions (identity mapping).

## 7. Threading
- REST handler threads build items and call `submit_agent`, then wait on `ticket.event` (bounded
  by `timeout_ms`, default 30 s, max 120 s). On timeout the response is 504 with
  `status:"pending"` and the ticket id (GET `/api/agent/v1/tickets/<id>` later). Tickets are kept
  for 10 minutes (max 256).
- FrameBroker uses its own lock + per-request Event; WS sends use the existing per-socket lock.

## 8. Identity & launch
- Port 8766, APP_NAME `LocalKVM-Agent`, profile `%LOCALAPPDATA%\LocalKVM-Agent\browser-profile`,
  log `logs/localkvm-agent.log`, shortcut `LocalKVM Agent.lnk`.
- App window flags add `--disable-background-timer-throttling --disable-renderer-backgrounding
  --disable-backgrounding-occluded-windows` (frames keep flowing when covered); optional
  `--remote-debugging-port=N` (`--remote-debugging-address` is not used; Chrome binds 127.0.0.1).
- Exit watchdog: any agent API call counts as presence; with `agent.enabled` the 600 s "no window
  ever" limit does not apply.
