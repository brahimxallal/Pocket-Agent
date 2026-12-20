# Pocket Agent hardware acceptance

`python -m wireless_kvm.accept` is an **operator command** for the S3 and Pro
Micro boards. It sends input directly through the wireless transport, outside
the MCP approval layer. A model must never run an actuating stage on its own
initiative. This implementation was tested only with `FakeDeviceV3` and
synthetic images. **On 2026-11-12 the lead ran `safe` from the Redmi against the
real boards under the operator's setup authorization; all six stages passed.**
Later the same day, the operator explicitly authorized live feature testing. French
typing, pointer delivery and a checkpointed scratch-editor sequence passed on
the connected GNOME Linux target; details follow below.

Keep the target visible and the physical kill switch accessible. This command
does not flash firmware, start the application or change saved settings. It
does not prove target application success from a HID acknowledgement.

## Connection and records

Run from the checkout with the project's Python environment. With an existing
`wireless.private/mcp-client.json`, the command takes `--url`, `--token-file`
and `--ca-file` from `mcpServers.wireless-kvm.args`. Otherwise the operator must
provide `--url`; private files default to `wireless.private/device-token` and
`wireless.private/device-cert.pem`. Explicit command-line values override the
configuration. Provision those files locally; never paste their contents into
chat, logs or a report.

`--pin-certificate` passes the existing certificate-pinning option to `Device`.
TLS certificate verification remains enabled. The command prints neither the
address nor the private paths or file contents.

Each invocation appends one JSON object per measured stage to `--output FILE`.
The default is `<checkout>/.tmp/acceptance/accept-<UTC date>.jsonl`; its directory
is created automatically. Choose a local output path. The record contains no
images, OCR text, typed secrets, address, token, certificate, session identifier
or full boot identity. Boot identities are shortened to eight characters.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | Every applicable check passed. Informational checks can have `pass:null`. |
| 1 | A check, transport request, verification or local record operation failed. |
| 2 | Refused, for example missing actuation/layout authority, existing session or kill switch. |

`status` never opens a session. Every other stage checks status before connecting
and refuses an existing control session unless the operator supplies
`--take-over`. **Take-over never overrides a latched kill switch**; physical reset
is required. `safe` may reuse the sessions that its own preceding stages opened.
Each stage that attempts a connection ends with one neutral release attempt
and a status summary. A refused preflight sends no input or release request.

## Stages

The November 23 Windows/Redmi comparison used synthetic screens and simulated input. A physical
release-latency claim still needs an authorized run measuring from the stop request to all keys
released on the wired target. Record the number of trials and p95 against the 100 ms target. Keep
host queue and transport ACK timings in separate fields.
[Delivery barrier semantics](wireless-protocol-v3.md#what-done-proves)

| Stage | What it sends | What it measures/checks |
| --- | --- | --- |
| `status` | One `GET /status`; no connect or HID input | API 3, `sequence`, `frame_meta`, `uart_retry`; negotiated baud, session, kill, video dimensions and a network summary in the record |
| `link` | Explicit connect and neutral release | 250000 baud, absolute readiness and release acknowledgement |
| `neutral` | All-zero relative reports, default 5 rounds of 1024 | Acknowledgement count, report timing, request count and UART failure delta |
| `cancel` | Six neutral reports with 500 ms delays in a worker; cancellation after about 500 ms | Unknown/interrupted transport outcome, fewer reports acknowledged than submitted, retained device state `cancelled`, `released:true` |
| `lease` | One neutral six-report sequence with 1000 ms delays and `wait_ms=0`; no request for 3.2 s; one result GET | Retained sequence identity, `cancelled`, reason `lease`, `released:true` |
| `frames` | Metadata `GET /frames` about every 100 ms for `--seconds` (default 3); optionally up to three `/frame` downloads with `--fetch` | Distinct IDs, observed frames/second, last interval and stability count; downloaded byte counts and times only |
| `typing` | Only with `--actuate`: 100-character lines plus Enter, `--repeat N` per profile (default 1, range 1–10) | Transport counts, elapsed time, characters/second; robotic T1 limits; optional exact whole-line local OCR verification |
| `pointer` | Only with `--actuate`: five absolute moves per profile; `--click` adds one robotic centre click | Time and reports per move; T2 counts for that additional click |
| `safe` | `status`, `link`, `neutral`, `cancel`, `lease`, `frames`, in that order | One record for each completed/failed stage; stops immediately at the first failure/refusal |

All-zero reports press no keys or buttons and cause no movement. The safe
stages still acquire control and release held input, so coordinate with other
controllers. Cancel and lease measurements require sequence firmware; frames
requires frame metadata. Missing features never silently enable those paths.
Legacy firmware can run neutral and typing through `/command` per report.
`status` and `link` deliberately test the API 3 / fast-board acceptance targets.
A missing legacy UART counter is recorded as unavailable, not as zero failures.

`frames` fails on HTTP 503 with `no fresh video`, or when IDs never advance.
Its observed frame rate counts IDs seen during polling; it can undercount video
faster than the polling cadence. `interval_ms` is the device's frame interval.
The stability count means repeated equal image size/CRC, not a frozen frame ID.
With `--fetch`, JPEGs exist only in memory long enough to count their bytes.

## Verified phone run, 2026-11-12

`python -B -m wireless_kvm.accept safe --output
.tmp/acceptance/phone-live-20261112.jsonl` ran in native Termux. API 3, all three
required features, 250000 baud and absolute readiness passed. All five batches
of 1024 neutral reports were acknowledged; UART failure delta was zero. Their
elapsed times were 3768.037, 3705.013, 3767.849, 3789.018 and 3712.086 ms
(weighted mean 3.661 ms/report). Cancellation and lease expiry both left the
device cancelled and released; release acknowledgements passed throughout.

Frame metadata advanced through 13 distinct IDs in 3.001 seconds at 1920x1080;
the last reported interval was 243 ms. No frame was downloaded. The sanitized
PC record is `artifacts/pocket-standalone/phone-acceptance-20261112.json`.
These measurements establish neutral transport and metadata behavior, not
target application typing, pointing or checkpoint success.

## Verified actuating run, 2026-11-12

The Redmi ran `typing --actuate --layout fr --verify --take-over` and
`pointer --actuate --layout fr --take-over` against a separate blank document.
The paused MCP service was stopped before the operator acceptance commands and
restored afterward. Existing documents were not edited. OCR stayed on the phone.

| Profile | 100 characters plus Enter | Characters/second | Reports | Requests | Local OCR |
| --- | ---: | ---: | ---: | ---: | --- |
| robotic | 416.177 ms | 240.28 | 103/103 | 2 | 3/3 fragments |
| normal | 2747.306 ms | 36.40 | 202/202 | 4 | 3/3 fragments |
| human | 23442.869 ms | 4.27 | 222/222 | 32 | 3/3 fragments |

These durations measure input delivery, excluding OCR and connection/release
overhead. Robotic was 6.60 times faster than normal in this editor. OCR verified
three fixed fragments per line, not a byte-for-byte comparison of every character.
All five pointer destinations per profile were acknowledged; mean move latency
was 42.86 ms robotic, 75.99 ms normal and 693.39 ms human. Cursor coordinates were
not independently measured. A separate engine click into the scratch editor,
followed by typing `POCKET_CLICK_OK`, passed its local text checkpoint.

The preceding quick safe run passed all six stages: 768/768 neutral reports,
3.691 ms/report in the measured batches, zero UART failures, cancellation and
lease release. Video metadata advanced through 10 IDs in 2.026 seconds at
1920x1080. Records: `artifacts/pocket-standalone/quick-safe-20261112.json` and
`artifacts/pocket-standalone/live-profiles-20261112.json`.

Engine testing used the existing `Engine` and `WirelessAgentClient` directly in
an operator-authorized harness. It did not approve MCP requests or change the
service's autonomy mode. Initial UI checkpoints stopped safely on timeouts;
continuations inspected the current state rather than replaying earlier input.
The original `gnome.terminal` workflow stopped at its search checkpoint after
5284 ms of OCR against a 3000 ms budget. After inspecting the settled search,
the continuation opened the terminal, but a short launch delay did not establish
shell readiness and its output marker was not verified. A fresh observation then
confirmed a blank ready prompt. A new `free -h` diagnostic guarded by prompt and
`Mem:|Swap:` checkpoints passed: 10 reports, 136.646 ms input, 13.237 s total,
including 11.098 s local OCR. The failed input was not replayed.

US layout, other applications, a fully successful unmodified terminal workflow,
and end-to-end MCP approval execution remain open.

## Before actuating stages

The operator must first connect the Pro Micro's USB HID port to the **target**,
power the S3, supply live HDMI video and complete the safe stages. For typing,
focus an empty text editor on the target and select the matching `us` or `fr`
keyboard layout. Use an editor that accepts rollover typing without shortcuts,
completion or other automatic transformations. For pointer testing, expose a
target area where the five moves and optional click are acceptable. The command
refuses pointer input without negotiated absolute readiness.

Only after that setup and an explicit operator decision:

```text
python -m wireless_kvm.accept safe --output LOCAL_RECORD.jsonl
python -m wireless_kvm.accept typing --actuate --layout us --verify --take-over --output LOCAL_RECORD.jsonl
python -m wireless_kvm.accept pointer --actuate --click --take-over --output LOCAL_RECORD.jsonl
```

These are instructions for the operator, not authorization for an agent to run
them. Omit `--verify` when inspecting the target visually. Without `--actuate`,
typing/pointer print what would be sent and exit 2 before connecting or sending
an input request. Typing also requires an explicit layout.

Profiles run in `robotic`, `normal`, `human` order, seeded with 19. Each
line starts with its profile and a two-digit counter, has a deterministic
lowercase/digit/space body, and ends deliberately with `end <profile> <counter>`.
Every line is exactly 100 characters, followed by Enter. All 25-character windows
are unique across the full run, including `--repeat 10`; no line is a prefix or
repeat of another. These replace the truncated repeated pangram.

`--repeat N` types N lines per profile (1–10, default 1). The record keeps each
line's transport result and per-profile totals; `characters_per_second` uses
100 characters per line and input time only. Human compilation uses the
negotiated per-report time for compensation, as the agent does. Pointer
destinations are `(0.5,0.5)`, `(0.2,0.2)`, `(0.8,0.2)`, `(0.8,0.8)`, `(0.2,0.8)`.

With `--verify`, the tool lazily loads the project's local `TextReader` and the
already installed CPU OCR models. It requests one fresh frame behind a 100-ms
input barrier **after all N lines of each profile**, then reads it once. Firmware
waits for the frame without an extra host sleep or input replay. Every expected
line must equal a complete screen line after collapsing runs of whitespace and
trimming outer whitespace. All 100 expected characters, including the end
marker, must match, with nothing else following it on that row. Same-row OCR
boxes are combined; fuzzy, substring and fragment matches never count. Use an
editor wide enough to show each complete line and enough visible rows for N
lines. Wrapping, scrolling a line out of view or OCR mistakes fail verification.

Version 2 retires `fragments_found`. Each profile has `lines` and totals;
each line records `number`, `verified`, `characters_expected` (100) and transport
counts/timing. An unverified line additionally records zero-based
`first_difference` and `characters_read` (normalized length), never the text.
Unavailable capture/OCR records false with zero length and difference index 0.
`lines_read` is the screen-row count. Neither stdout nor records retain typed
text, OCR text or frames. Failed verification stops before the next profile;
missing OCR dependencies stop the stage. Provision OCR separately. Without
`--verify`, `verified:null` leaves visual inspection to the operator.

### Typing investigation and results, 2026-11-12 and 2026-11-13

The operator reported that in the faster profiles, most in robotic, the last
characters of a line sometimes looked untyped although the test passed. The
lead re-ran the original stage from the Redmi against GNOME Text Editor (French
layout) and inspected the frame.

- **No character was lost.** The three old lines were complete and exactly 100
  characters. They ended `...over the la` (robotic), `...over the laz` (normal)
  and `...over the lazy` (human) because the text was cut at 100 characters
  after profile names of 8, 7 and 6 letters.
- **The old check could not have caught a loss.** The historical "3/3
  fragments" result verified less than it appeared to: its last fragment also
  occurred earlier in the same line and in the other profiles' lines.

Baseline on the code before these fixes. Lines were 100 characters with a unique
end marker; one local OCR read on the phone, then a character-for-character
comparison of every line. Characters include the Enter after each line.

| Profile | Lines exact | Characters | Reports | Input time | Characters/second |
| --- | ---: | ---: | ---: | ---: | ---: |
| robotic, 30 lines in one timeline | 30/30 | 3030 | 3064 | 10932 ms | 277 |
| normal, 8 lines in one timeline | 8/8 | 808 | 1616 | 22267 ms | 36.3 |
| human, 3 lines | 3/3 | 303 | 690 | 72830 ms | 4.2 |

Robotic averaged 3.57 ms per report across three 1024-step chunks. A further 25
robotic lines of 96 characters were complete as well (5 separate timelines, 20
in one timeline of 2002 reports in 7181 ms), except that the first of those 20
lost its first four characters to the shortcut defect below, not to the
transport.

**Shortcut defect found on the way (fixed).** On the French target `KEY ctrl+a`
opened the editor's quit dialog instead of selecting all: key names were
resolved to US key positions, so AZERTY received Ctrl+Q. The following typed
characters went into that dialog until a space closed it. Every report was
acknowledged; only the screen showed the loss. `KEY`, `HOLD` and `RELEASE` now
resolve a single unmodified character through the target layout.

New stage with the delivery barrier, 2026-11-13, `typing --actuate --layout fr
--verify --repeat 5` from the Redmi:

| Profile | Lines | Reports acknowledged | Requests per line | Input time per line | Characters/second | Exact verification |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| robotic | 5 | 520/520 (104 per line, barrier included) | 2 | 371.4 to 387.7 ms | 264 | not run: no video |
| normal | not run | | | | | pending |
| human | not run | | | | | pending |

The stage stopped after the robotic lines because the capture delivered no
frame. **Those five lines were sent without a view of the target.** The lead
resumed after a pause of several hours and did not observe first; the capture
had stalled about 2 h 50 min earlier. What the keystrokes reached is unknown.
Because of this, `typing --verify` now checks for fresh video before it
connects and refuses with `no fresh video` when it cannot read the screen back:
no session is taken and nothing is sent.

**Capture stall (hardware acceptance open).** The deployed firmware kept
`streaming:true` while `frame_age_ms`
passed 10,000,000 and `frames_received` stayed constant; `/frames` and `/frame`
returned 503. Re-selecting the mode with `python -m wireless_kvm.video_mode
1080` ended in the D7 phase `power_cycle_required`. The firmware restarts the
stream only after a USB disconnect event. Recovery is
a USB power cycle of the capture dongle (unplug and replug it, or power-cycle
the kit). The 2026-11-15 capture-health source slice now reports freshness from
successful JPEG publication, stalls at 5 seconds and power-cycle guidance at
30 seconds. It invalidates history on lifecycle changes, exposes capture epochs
and pauses the host on a changed epoch. Automatic USB recovery is off. Native
synthetic tests do not establish deployment or recovery of the observed dongle.

After root reviews/builds default and D7 binaries, records their identities and
rollback procedure, and the operator approves flashing, verify:

1. Static desktop for 60 seconds: continuing identical JPEGs stay `fresh`.
2. Black/no-signal HDMI: record whether publication continues; content alone must
   not cause a stall.
3. Unplug/replug capture: epoch advances, old history disappears, IDs increase
   and the host stays paused until an explicit Resume and new observation.
4. A naturally observed stall: `late` after 500 ms, `stalled` at 5 seconds,
   `power_cycle_required` at 30 seconds; distinguish stopped callbacks from
   callbacks that fail publication. No automatic reset/reopen or HID input.
5. If publication resumes by itself: `fresh` returns and `self_recoveries`
   increases, while host control remains paused.
6. Explicit D7 mode change: `reconfiguring` during transitions, fresh history and
   epoch afterwards; no repeated startup hook or automatic mode replay.

USB transfer/callback ordering during an in-place D7 format change and long idle
endurance still require real hardware acceptance. No root-port reset experiment
is included in this slice.

Still pending, all needing live video: exact verification of the new lines in
all three profiles; the shortcut fix on the target (`ctrl+a` selects all); the
terminal workflows.

Operational note: twice, the first connection made within a few seconds of `sv
down pocket-agent` failed as unconfirmed and succeeded on the next attempt.
Check `status` first after stopping the service.

## Reading a record and handling failure

`tool:"pocket-accept"` and `version:2` identify the format. `started_utc` is the
stage start time. Each `checks` entry has `name`, `expected`, `actual` and `pass`;
stdout prints a short line for each check. A stage has `pass:null` when refused.
The `device` object contains the shortened boot identity, API, allowlisted
features and baud. `measurements.status` contains only a sanitized summary.

`measurements` includes stage request count, report totals, acknowledged reports,
elapsed milliseconds, milliseconds per report and round-trip timing summarized
as count/min/median/max. `reports_sent` counts logical reports in attempted input
POSTs; an attempted POST does not prove delivery. `reports_planned` preserves the
full compiled total on an abort, while `reports_acknowledged` counts confirmed
delivery. Round/profile timings isolate input from connection,
final release and status overhead; stage totals include that overhead. A duration
below the clock's resolution has no meaningful throughput and is recorded as
null. Typing stores per-line results and per-profile totals. Robotic T1 is at most three
requests and 110 reports per line, including Enter and the delivery barrier.
Sequence timelines ending neutral append one zero-delay neutral report; its ACK
proves the target USB host collected the original final report. This is not
application/render verification. `delivery_barrier` is true only after successful
completion; `delivery_barrier_reports` counts appended reports (one even when its
outcome is unknown). Those reports count in planned/sent/acknowledged totals as
appropriate. Held-final-state and legacy timelines have no barrier; the latter
would require a separate HTTPS round trip. Empty timelines stay no-ops.
The optional T2 click is one request carrying four reports, including the barrier. Those count checks apply only to `sequence`; on
`per_report`, their expectations and pass values are null and actual counts are
still recorded.

Any failed, unconfirmed or interrupted input ends the stage. Bridge's existing
failure release is reused; cleanup never adds another release after it. Check
`physical_release_confirmed` and `replay_permitted:false`. An unknown result or
failed release never triggers another input attempt. The underlying `Device`
may perform its existing single identical, deduplicated wire resend; the tool
never creates a new sequence or request to retry an uncertain action. An
unconfirmed release relies on the endpoint watchdog and operator inspection,
not on a success claim. Preserve the record, inspect the target and explicitly
reconnect when appropriate. Do not replay the failed line, click or timeline.
A failed cleanup takes precedence over a refusal: it records failure and exits 1.

Compare measured results with the synthetic counts and estimates in
`docs/research/pocket-agent-speed-20261112.md`. Synthetic success establishes the
tool's contracts only; board timing, USB delivery, real text correctness and
live video remain operator acceptance work.
