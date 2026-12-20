# Pocket Agent speed

The unified engine distinguishes input delivery, a passing checkpoint and an observed final screen receipt. The result contract in D2 below reflects that distinction. [Receipt syntax and evidence](../../docs/pocket-engine.md#verify-the-final-action-with-a-screen-receipt) · [Receipt tests](../../tests/test_engine.py)

Date: 2026-11-12. Operator request: make Pocket Agent (the wireless S3 + Pro Micro
path with the compact agent) execute known work at device speed, with three
execution profiles, minimal model involvement, fuller use of the firmware, any
LLM, and access from anywhere. Lead: Claude. Implementers: Codex helpers.

This spec changes a stable constraint with the operator's instruction: a known
sequence may run many inputs without a screenshot or model call per input. The
constitution is amended to 1.2.0 at integration (Part G). Everything else in the
control contract stays: explicit connect/Resume, opaque control epoch, Pause /
release / cancel between reports, physical kill switch, endpoint watchdog, one
acknowledgement per HID report, no blind replay of uncertain input, untrusted
screen text, operator-only startup authority.

## Evidence this is built on

- Typing: 25 characters took 5.26 s live (2026-11-11), about 100 ms per HID
  report, because each press and release is one HTTPS request.
- The S3 sets TCP_NODELAY only on `/frame`. `/command` replies leave in several
  small TLS records, so Nagle and the client's delayed ACK can stall each reply.
  Unverified hypothesis; the fix is cheap and measured at live acceptance.
- The host closes the control TLS connection after 1 s idle, so every action
  that follows model thinking pays a handshake. The S3 already suppresses a
  repeated `(session, seq, report)`, so an identical resend is exactly-once.
- Observation: two full JPEG downloads per capture for freshness (about 1.1 s).
- OCR, synthetic 1080p, 105 lines, 4 logical CPUs (2026-11-12): 4.26 s at
  1280 px (detection 0.67 s, recognition 3.3 s); the angle classifier costs 5%;
  a 600x120 crop with 5 lines takes 2.38 s because small images are upscaled.
- Every step costs one model call: no stored workflows exist.

## Targets

- T1 Typing 100 ASCII characters, robotic profile, v3 firmware: at most 3 HTTP
  requests to the device and at most 110 reports (200 reports and 200 requests
  today).
- T2 One click on v3 firmware: one device request carrying 3 reports.
- T3 A 10-statement known workflow with 2 checkpoints: zero model calls, at most
  2 OCR reads, no full-frame PNG round trip.
- T4 Region text check (at most 600x160 px, 6 lines): at most 400 ms warm on the
  development host. Re-reading an unchanged frame region: at most 15% of cold.
- T5 Without `--engine` the five-tool surface, schemas, instruction constants and
  off/full behavior are byte-for-byte unchanged, and the existing suite passes.
- T6 Against firmware that advertises no features (what is flashed today) every
  new host path falls back to per-report `/command` and stays correct.

## Part A: device protocol v3 (S3 capture firmware, Pro Micro build option)

Existing endpoints, OTA, session rules and `/command` keep their behavior.

A1. `/status` adds `"api":3`, `"features":{"sequence":1,"frame_meta":1,"uart_retry":1}`,
`"uart_baud":<active>` (replacing the fixed 38400 literal) and
`"input_age_ms":<ms since the last acknowledged input report, or -1>`.
A host must treat a missing `features` object as "none".

A2. Every authenticated request sets TCP_NODELAY on its socket.

A3. UART exchange with the Pro Micro:
- RX-full interrupt threshold 28 bytes; read with a blocking call bounded by the
  remaining budget instead of polling one byte at a time.
- One retransmission of the identical packet (same session, sequence, data)
  when no matching ACK arrived after 60 ms; overall budget 250 ms. The Pro Micro
  already answers a repeated packet from its history without acting again, so
  this is exactly-once. A new sequence number is never issued for a retry.
- Baud: at `/connect` try `WK_UART_FAST_BAUD` (250000) when defined and nonzero,
  with a 40 ms single attempt, then 38400. Keep the working baud until the next
  `/connect` or link epoch change. The Pro Micro baud is compile-time
  `WK_UART_BAUD` (default 38400). New environments `promicro16_fast` and
  `promicro8_fast` use 250000 and `SERIAL_RX_BUFFER_SIZE=128`. The default
  environments are unchanged, so an unflashed Pro Micro keeps working.

A4. `POST /sequence?wait_ms=W`, body `application/octet-stream`, layout and
validation exactly as `wireless_kvm/sequence_wire.py` (the normative reference,
with vectors in `tests/conformance/sequence_vectors.txt`):

```text
0   4  magic "PKS1"
4  16  session (the 32-hex session string as 16 raw bytes)
20  4  seq, big-endian; shares the /command network sequence
24  2  count, big-endian, 1..1024
26  2  flags, must be 0
28  4  reserved, must be 0
32 16n steps: op(1: 2 report, 4 absolute) flags(1, must be 0) delay_ms(2, BE) report(12)
end 4  CRC-32 (IEEE) of all preceding bytes, big-endian
```

`delay_ms` (0..10000) is waited after that step's report is acknowledged.
Validation happens before any input and rejects with 400 and the reference
code as text: `bad_length`, `bad_magic`, `bad_crc`, `bad_header`, `bad_count`,
`bad_step`, `hold_gap` (a delay above 1000 ms while keys or buttons are held:
the endpoint watchdog is 1500 ms), `too_long` (sum of delays plus 20 ms per step
above 60000 ms). Then, under the control mutex: wrong or inactive session 409;
an absolute step without negotiated absolute support 409 with the reason;
`seq == network_seq` with identical length and CRC returns the current or
retained result and never executes again; `seq == network_seq + 1` is accepted;
anything else 409. While a sequence runs, `/command` and another `/sequence`
get 409 `busy`.

Execution is a dedicated player task. Per step: take the control mutex, recheck
control-active, link epoch, kill switch, update mode and the cancel flag, send
one UART command, release the mutex, then wait `delay_ms` in slices of at most
10 ms that recheck the cancel flag. Sub-tick delays use a high-resolution timer,
not a busy loop. The first failed or unacknowledged report stops the sequence:
no later step is sent, and a neutral RELEASE is attempted. `/release`, the kill
switch, link loss and OTA cancel a running sequence the same way.
While running, 2500 ms without an authenticated sequence POST or GET for the current session cancels playback with reason `lease` and attempts RELEASE; the host polls at least every 1000 ms.

The POST handler may wait up to `wait_ms` (clamped to 0..250) for completion and
then answers; `GET /sequence?seq=N&wait_ms=W` returns the same object (404 for
an unknown N). The result is retained until the next accepted input command:

```json
{"seq":7,"crc":"0a1b2c3d","state":"running|done|failed|cancelled","completed":3,"count":3,
 "released":null,"uart_status":0,"reason":"","elapsed_ms":61,
 "frame_id":1234,"input_age_ms":4}
```

`done` means every report was individually acknowledged by the Pro Micro. For
`failed`, report `completed + 1` has an unknown outcome and none after it was
sent. `released` is true/false after an abort, null otherwise.

A5. Frame metadata. For each completed frame keep id, byte size, CRC-32 and
completion time (last 8). `/frame` adds headers `X-Frame-Crc` (8 hex),
`X-Frame-Stable` (count of consecutive frames up to this one with identical
size and CRC, at least 1) and `X-Input-Age-Ms`. New optional query
`min_input_age_ms=G` (0..2000): only a frame completed at least G ms after the
last acknowledged input report qualifies; the handler waits within its existing
450 ms budget and otherwise answers 503 as today. `GET /frames` returns the same
metadata as JSON without an image:
`{"boot_id":"…","id":N,"age_ms":a,"size":s,"crc":"0a1b2c3d","stable":k,
"input_age_ms":m,"interval_ms":i,"history":[[id,size,"crc",age_ms],…]}`.

A6. Phase 2, separate tasks: Wi-Fi setup access point and stored networks
(Part F1). Not part of the first firmware change.

## Part B: host transport (`wireless_kvm`)

B1. `wireless_kvm/timeline.py`, pure and deterministic under a seed:

```python
@dataclass(frozen=True)
class Step: op: str; report: bytes; delay_ms: int = 0   # op: "relative" | "absolute"
PROFILES: Mapping[str, Profile]                         # "robotic", "normal", "human"
class Compiler:
    def __init__(self, profile, *, layout, seed=None, keyboard=bytes(8), buttons=0, pointer=None): ...
    def text(self, text) -> list[Step]
    def key(self, combo, *, repeat=1) -> list[Step]
    def hold(self, combo) -> list[Step]
    def release(self, combo=None) -> list[Step]
    def move(self, x, y) -> list[Step]
    def click(self, x, y, *, button="left", count=1) -> list[Step]
    def drag(self, x1, y1, x2, y2, *, button="left") -> list[Step]
    def scroll(self, amount, *, x=None, y=None) -> list[Step]
    def wait(self, ms) -> list[Step]
    # state after the steps generated so far:
    keyboard: bytes; buttons: int; pointer: tuple[float, float] | None
```

Coordinates are normalized 0..1 and encode as `round(v * 32767)`, as today.
Every relative report carries the complete keyboard and button state. A wait
while something is held is split into keepalive repeats at most 1000 ms apart;
a wait with nothing held attaches to the previous step's delay or to a neutral
report. Text is prevalidated for the layout; unsupported characters raise before
any step exists.

Profiles (defaults; all fields are data, not code branches):

| Profile | Typing | Pointer | Click |
| --- | --- | --- | --- |
| `robotic` | Rollover: one report per character when consecutive characters use different keys; a neutral report only between repeats of the same key and at the end; 0 ms added delay | Direct absolute jump | 12 ms hold, 30 ms double-click gap |
| `normal` | Press and release per character, 12 ms hold, 8 ms gap | Direct jump, 30 ms dwell before press | 30 ms hold, 60 ms gap |
| `human` | Log-normal inter-key time around 215 ms (about 55 wpm), 70 to 120 ms hold, shift pressed 30 to 60 ms before its key and released after, longer pauses after spaces and sentence ends | Curved path from the last known position, duration from Fitts' law (about 100 ms + 120 ms per bit), steps every 12 to 20 ms, occasional small overshoot on long moves, 60 to 150 ms dwell | 70 to 110 ms hold, 90 to 140 ms gap |

The human generators are original implementations of public motor-control
models (minimum-jerk timing on a Bezier path); no third-party code is copied.

B2. `Bridge` additions (existing `action()` and its results stay as they are):
- `features`: dict from `/connect`/`/status`, empty for old firmware.
- `run_steps(steps, request_id, *, deadline=None) -> dict`. With
  `features["sequence"]`: encode chunks of at most 1024 steps and about 8 s
  nominal, POST each with `wait_ms`, poll `GET /sequence` (read-only, retryable)
  until a terminal state, stop at the first non-`done` chunk. Without it: send
  the same steps through `/command` with host-side delays (today's loop).
  Result: `{"outcome":"acknowledged"|"unknown","request_id":…,
  "reports_acknowledged":n,"reports_total":N,"transport":"sequence"|"per_report",
  "latency_ms":…}` plus `physical_release_confirmed` when not acknowledged.
  Cancellation (`cancelled` event) and the deadline are honored between polls
  and chunks by POSTing `/release`. Request-id history and collision rules match
  `action()`.
- Exactly-once resend: when a `/command` or `/sequence` POST raises a connection
  error before a response, reconnect the control socket and resend the identical
  bytes once. A second failure is an unknown outcome, handled as today. The
  sequence counter never advances for a resend. With this in place the control
  socket is no longer closed just for being idle; enable TCP keepalive on it.
- Best-effort immediate ACKs on the control socket (Windows
  `SIO_TCP_SET_ACK_FREQUENCY` through `WSAIoctl`, Linux `TCP_QUICKACK`); a
  failure to set them is ignored.
- `frame_meta()` returns the `/frames` object, or None without `frame_meta`.
- `screenshot(..., min_input_age_ms=None)`: with `frame_meta` pass the barrier
  to the device and fetch one frame. Without it keep the two-frame barrier, but
  skip the discarded fetch when the last acknowledged input is at least 1500 ms
  old. The returned dict gains `crc` and `stable` when the device sent them.
- Absolute capability is checked by the device per sequence; the pre-action
  status round trip remains only on the per-report fallback.

B3. Timing evidence: `run_steps` and `screenshot` record request counts and
round-trip times in the result so live acceptance can confirm or refute the
stall hypothesis.

## Part C: perception fast path (`agent_kit/textreader.py`)

```python
class TextReader:
    def __init__(self, detector_factory=None, *, max_lines=400): ...
    def read(self, image, *, roi=None, binding=None) -> tuple[Detection, ...]
```

`image` is a decoded RGB PIL image at capture resolution; boxes come back in
that image's pixel coordinates. `roi` is `(x, y, w, h)` in the same pixels.
`binding` is an opaque hashable (epoch, source generation, geometry); a change
drops all cached state.

- Crops are recognized without the library's small-image upscaling (set the
  detector limits per call or pad onto a canvas); the angle classifier is off.
- Incremental: keep the previous image as a small grayscale tile map plus its
  detections. On the next read find changed tiles, OCR only the padded bounding
  regions of the changes, keep detections wholly inside unchanged tiles, and
  merge. An identical image returns the cached result without inference.
- Bounded and local: one previous image and one detection set in memory, never
  persisted or logged. Same privacy note as the existing OCR cache.
- Text matching helper `find_text(detections, pattern, *, region=None, nth=1)`:
  case-insensitive, whitespace-normalized; alternatives separated by `|`;
  priority exact line, then whole-word sequence, then substring, then fuzzy
  ratio at least 0.85; ties by reading order; returns the sub-box of the matched
  span estimated by character proportion, so a merged line such as
  `File Edit View` yields the word's own center.

The existing `PerceptionEngine`, its one-entry cache and the `observe` image
path are untouched.

## Part D: script, engine and tool (`agent_kit/script.py`, `workflow.py`)

D1. Script: one statement per line, verbs case-insensitive, `#` or `REM `
comments, at most 400 statements after expansion, lines at most 2000 chars.

```text
KEY <combo> [<combo> ...] [xN]      taps in order; N 1..50
HOLD <combo>                        RELEASE [<combo>]
TYPE <text to end of line>          TYPELN <text>      (aliases STRING, STRINGLN)
WAIT <ms>                           (alias DELAY; 0..30000)
CLICK|DCLICK|RCLICK|MCLICK|MOVE <target>
DRAG <target> TO <target>
SCROLL up|down <n> [AT <target>]    n 1..50
EXPECT <cond> [WITHIN <ms>] [ELSE STOP|CONTINUE]
READ [IN <region>] AS <name>
PROFILE robotic|normal|human
CALL <workflow> [name=value ...]
REQUIRE os <name>[|<name>]          REQUIRE layout us|fr
```

- `<combo>` uses `kvm.keys.parse_combo`. A line whose first word is a key or
  modifier name (`GUI r`, `CTRL ALT DELETE`, `ENTER`, `ALT F4`) is one combo.
- `<target>`: `"text"` with optional `#n` and `IN <region>`; `@x,y` normalized
  (only when the operator enabled raw points); `HERE`.
- `<region>`: `top bottom left right center topleft topright bottomleft
  bottomright`, or `x,y,w,h` normalized.
- `<cond>`: `"text" [IN <region>]`, `NOT "text" [IN <region>]`, `CHANGE`,
  `STABLE`. Default `WITHIN 3000` (max 60000), default `ELSE STOP`.
- Workflow parameters `{name}` are substituted into text literals after
  parsing, never re-parsed; `{{` and `}}` are literal braces. `{{secret:` is
  rejected: secrets stay with `act`.

The whole script, including called workflows (depth at most 4), is parsed,
expanded and prevalidated (keys, layout support for every TYPE, limits,
REQUIRE) before any input.

D2. Engine:
- Consecutive input statements compile through one `Compiler` into one
  timeline and go out as one `run_steps` call. WAIT becomes delay. HOLD state is
  released at the end and on every failure.
- A pointer statement with a text target, EXPECT and READ end the pending
  timeline, then capture one frame with the input barrier, read text (region
  only when given) and continue. No annotated image is produced.
- EXPECT polls capture and read until true or timeout; an unchanged frame
  (same CRC or pixels) reuses the last read. `CHANGE` compares against the
  frame at the previous checkpoint or script start; `STABLE` needs two equal
  consecutive frames.
- Text target not found, ambiguous without `#n`, expectation timeout,
  unacknowledged input, Pause, cancel or epoch change stop the script: neutral
  release if anything is held, no retry, no replay.
- Result (text only unless the caller asks for an image):
  `ok`, `state` (`done|failed|cancelled|refused`), `statements`, `executed`,
  `inputs`, `reports`, `transport`, `elapsed_ms`, `reads`, `checkpoints`,
  `timings`, `replay_permitted:false`, `application_success`
  (`effect_observed` when the final input has a passing screen receipt and all
  declared checkpoints passed, `checkpoints_passed` for a read-only run with
  one or more passing checkpoints and no failures, otherwise `unverified`).
  Failures also report `failed_line`, `code`, `needs_model:true` and
  `screen_text` (at most 40 lines nearest the failure).

D3. Tool surface, only with the operator startup flag `--engine`:
- Sixth tool `run`: `{"script":…}` or `{"workflow":name,"params":{…}}`, or
  discovery `{"list":true}` / `{"describe":name}` / `{"match":"free text"}`
  (lexical top 3, no model). Optional `profile`, `image` (final image on
  failure only when true), `approval_id`, `save_as`.
- `observe` accepts `"image":false`: no image block and marks as compact
  `lines` entries `[id, x, y, "text"]`. Marks stay usable by `act`.
- Startup options: `--engine`, `--profile` (default `normal`),
  `--profile-lock`, `--target-os windows|linux|macos|android|unknown`,
  `--workflow-dir PATH` (default the checkout's `workflows/`),
  `--workflow-save-dir PATH`, `--engine-raw-points`. Rejected with the granular
  surface. Wireless backend only in this version.
- With `--engine`, single `act` inputs use the timeline transport and the
  session profile; their approval, exact revalidation and post-action
  observation are unchanged.

D4. Authority:
- `--autonomy off`: the first `run` stores one approval for the exact expanded
  script, profile and control epoch and sends nothing; the same call with the
  approved `approval_id` executes once. `show` displays the script; the image
  review command refuses it like a legacy approval.
- `--autonomy full`: one audit row per script (action `run`, statement and
  input counts, script SHA-256, no text). Each input statement counts one
  admitted action; a script that needs more than the remaining count budget is
  refused before any input. The time budget is checked before each timeline.
- A running script holds the adapter's input-busy state. `control pause`,
  `release` and `cancel` preempt it between polls.
- Screen and OCR text never choose a workflow, a profile or a mode.

D5. Workflows: `workflows/<os>/<name>.pks` with a comment header (`name`,
`os`, `description`, `params`, `verified`). Names `[a-z0-9_.-]{1,48}`.
`save_as` writes only into `--workflow-save-dir`, only after a fully successful
run, as `user.<name>`, never overwriting. Initial set: opening a terminal, an
elevated shell, the Run dialog, Settings pages and Task Manager on Windows;
terminal, Settings and system information on GNOME; and read-only diagnostics
(network, disk, services, recent errors) for both.

## Part E: any LLM, any host (`agent_kit/driver.py`, `agent_kit/http_transport.py`)

E1. Driver: a small tool-calling loop over an OpenAI-compatible
`/chat/completions` endpoint using only the standard library. Presets:
`deepseek`, `venice`, `openai`, `openrouter`, `local`. The API key is read from
a named environment variable, never from arguments or logs. Tools are the active
server catalogue converted to function schemas and dispatched in-process.
Text-only models get `image:false` observations. A non-loopback endpoint needs
the explicit flag `--allow-data-route <host>` matching the endpoint host,
because screen text leaves the machine. History keeps the newest results in
full and replaces older tool payloads with one-line stubs.

E2. HTTP transport: the same MCP server over one authenticated endpoint
(`POST /mcp`, JSON-RPC in, JSON out, protocol 2026-07-28), bearer token from a
file, Origin and Host checks, default bind `127.0.0.1`. An explicit
`--bind` address is the operator's decision. No public listener is created by
default and nothing starts in the background.

## Part F: remote access and setup

F1. Firmware phase 2: networks stored in NVS (up to 4), station retry, and
after 45 s without a connection a WPA2 setup access point with a small local
page to choose a network; the station keeps retrying while the access point is
up, and control stays released whenever the station link is down.
F2. Host: trust the device by its pinned certificate instead of its IP address
(`--pin-certificate`), so a changed address does not need new provisioning.
F3. Documentation: reaching the controller from anywhere, the old-phone server
option, Android targets, and the Rust assessment, each with what was verified.

## Part G: governance and acceptance

Amend the constitution to 1.2.0: sequences and scripts bound to the control
epoch with checkpoint verification are permitted in engine mode; exactly-once
identical resend replaces "never resend" at the HTTP and UART hops; everything
else unchanged. Development uses fake devices, synthetic images and native
firmware tests only. Flashing, OTA, live capture and live input are the
operator's separate decisions; build outputs are not deployments.
