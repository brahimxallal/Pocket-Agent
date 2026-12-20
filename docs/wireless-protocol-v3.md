# Pocket Agent wireless protocol v3

## Deployment verified on 2026-11-12

The operator authorized flashing. The provisioned D7/FastUsb S3 application was
uploaded through the existing authenticated HTTPS OTA endpoint: HTTP 200,
`updated:true`, followed by a new boot identity and API 3 feature advertisement.
The 1,055,232-byte image has SHA-256 prefix `49299a25ccb28083`.
The `promicro16_fast` image was then written through the identified Pro Micro's
USB bootloader on COM11; avrdude verified all 7,266 program bytes.

An explicit connection negotiated **250000 baud**, absolute pointing readiness
and all three advertised v3 features. A sequence of **101 neutral reports** was
fully acknowledged in **359 ms using two requests**. This measures neutral
report transport, not actual typing speed. A final neutral release was confirmed.

The operator chose to leave the Pro Micro attached to the Windows controller.
No key-down, text, pointer movement or click was sent to Windows. Read-only MCP
startup in review mode exposed `observe`, `act`, `retrieve`, `status`, `control`
and `run`; workflow listing succeeded. The temporary processes were closed.
The saved MCP host configuration and autonomy settings were not changed.

Fedora/application acceptance remains pending. Postflash video opened without
USB errors but reported zero frames and no image dimensions; screen capture and
rollover typing have therefore **not** passed live acceptance. No firmware
rollback or capture-setting change was attempted on that evidence alone.

Protocol v3 batches a known timeline on the S3. Each input still needs its own
Pro Micro acknowledgement. A completed timeline establishes delivery, not success
in the target application; use a fresh checkpoint to establish that.

The HTTPS authentication, pinned certificate, explicit connect, session and link
epoch checks, physical kill switch and 1500 ms endpoint watchdog remain. This
change does not enable remote access or unattended operation. The optional local
Wi-Fi setup access point is described below.

## Discovery and compatibility

`GET /status` and `POST /connect` advertise:

```json
{"api":3,"features":{"sequence":1,"frame_meta":1,"uart_retry":1},"uart_baud":38400}
```

These are additions to their existing objects. `/status` also reports
`input_age_ms`: milliseconds since the last acknowledged relative or absolute
input, or `-1` before any such acknowledgement. `uart_baud` reports the selected
rate. Missing `features` means no new features: hosts must retain the per-report
`/command` and legacy frame paths. Absolute pointer capability still comes from
the negotiated `absolute_pointer` object; the sequence feature does not imply it.

Every authenticated request enables TCP_NODELAY. There is no new authentication
or approval bypass.

## Capture-health extension (2026-11-15; hardware acceptance pending)

New `/status` firmware advertises `features.capture_health:1`. Its `video`
object separates `stream_open` (a UVC handle is open) from `streaming` (a valid
JPEG was published in the current lifecycle within 500 ms). An unchanged or
black JPEG that keeps publishing is fresh; CRC/stability never determines health.

`state` is `no_device`, `waiting_first`, `fresh`, `late`, `stalled`,
`reconfiguring` or `power_cycle_required`. The first-frame/publication timeout is
5 seconds; 30 seconds without publication gives power-cycle guidance. A deliberate
D7 transition reports `reconfiguring` and starts a new first-frame window when
the transition ends. `stall_cause` distinguishes `disconnected`, `no_first_frame`,
`no_callbacks` and `invalid_frames` (callbacks without successful publication);
it is `none` before a stall or while fresh/reconfiguring.

Additional fields are `capture_epoch`, `open_age_ms`, `frames_published`,
`recoveries`, `self_recoveries` and `auto_recovery`. `frame_age_ms` is `-1`
until publication in the current epoch. All ages use monotonic time. Automatic
recovery is off (`recoveries:0`, `auto_recovery:"off"`); resumed valid publication
returns to `fresh` and increments `self_recoveries` after a detected stall.
There is no automatic root-port reset, stop/start or close/reopen on a wedge.
A partially failed stream start retains its handle until device-gone.

Disconnect, a new open and D7 reconfiguration invalidate frame bytes and history
and advance `capture_epoch`. Frame IDs remain increasing within a boot; clearing
history resets stability and interval evidence. `/frame` adds `X-Capture-Epoch`,
and `/frames` adds `capture_epoch`. Both reject unavailable/reconfiguring video
and publication older than 500 ms. Late callbacks/events from old stream handles
cannot publish into or disconnect a newer handle; callback context is a non-owning
integer token, never a pointer to freed storage.

The compact wireless client pauses, changes its control epoch and invalidates its
source when the capture epoch changes. Both `screenshot()` observations and engine
`frame()` captures use the same source identity and check status after downloading
a frame, refusing it if capture changed during the request. Older firmware
without the field keeps its existing behavior. Fresh
video returning never resumes control or replays input. A `power_cycle_required`
frame error explicitly advises physically power-cycling the capture dongle.

D7 startup is consumed once. Each explicit mode request, including the same mode,
may run once; finished/failed requests and an automatic default fallback are not
replayed. The trial returns to camera supervision after finishing and ticks health
while waiting for HD frames. A different request arriving during a trial remains
pending. HID/UART logic is unchanged.

## Sequences

`POST /sequence?wait_ms=W` accepts `Content-Type: application/octet-stream`.
The normative encoder, validation order and error names are in
[sequence_wire.py](../wireless_kvm/sequence_wire.py). The PC checkout and the
optional `--with-tests` phone package include `tests/conformance/sequence_vectors.txt`.

| Offset | Bytes | Meaning |
| --- | --- | --- |
| 0 | 4 | `PKS1` |
| 4 | 16 | Raw session bytes from the 32-character session string |
| 20 | 4 | Network sequence number, big endian |
| 24 | 2 | Step count, big endian |
| 26 | 2 | Zero flags |
| 28 | 4 | Zero reserved bytes |
| 32 | 16 per step | Operation, zero flags, big-endian delay in ms, 12-byte report |
| End | 4 | Big-endian IEEE CRC-32 of everything before it |

Operation `2` sends a full relative keyboard/mouse report; `4` sends an absolute
position report. Limits are 1–1024 steps, 16,420 body bytes, 0–10,000 ms delay per
step and at most 60,000 ms nominal duration (sum of delays plus 20 ms per report).
Delays start after acknowledgement. While keys, modifiers or buttons are held,
no delay may exceed 1000 ms, including an absolute step after a previous relative
report left input held. Send keepalive reports when a longer hold is needed.

Validation finishes before input. HTTP 400 returns `bad_length`, `bad_magic`,
`bad_crc`, `bad_header`, `bad_count`, `bad_step`, `hold_gap` or `too_long`, in the
reference's order. Session or capability failures return 409. `/command` and
`/sequence` share one network sequence counter. A new request must use exactly
the next number; old, skipped or colliding identities return 409. Neither counter
wrap nor a fresh sequence number is a retry mechanism.

One player runs at a time. Another sequence or a command returns 409 `busy`.
An identical sequence POST (same sequence, length and CRC) returns the current
or retained result without repeating input. Its session must still match. Retained
results remain readable after control readiness or absolute capability was revoked;
new input still requires those checks. A retry validates against the held state at
its original acceptance.
The player owns one startup-allocated body buffer; concurrent POST validation
uses bounded scratch storage and cannot replace its steps.

`GET /sequence?seq=N&wait_ms=W` retrieves the result without input. Unknown or
evicted numbers return 404. Both handlers clamp `wait_ms` to 0–250 ms (default 0)
before returning a snapshot. Results remain until another input command is
accepted or a successful explicit connect establishes a new session.

```json
{"seq":7,"crc":"0a1b2c3d","state":"done","completed":3,"count":3,"released":null,
 "uart_status":0,"reason":"","elapsed_ms":61,"frame_id":1234,"input_age_ms":4}
```

Every POST and GET result includes `crc`: eight lowercase hexadecimal digits
from the accepted body's CRC-32 trailer, which covers its session bytes. The host
requires its sent chunk's CRC on every result, including retained results after
release, so a reused sequence number from another session cannot silently replace
its result unless the CRC also collides. CRC is not a cryptographic identity.

While playback runs, an authenticated accepted/repeated sequence POST or GET for
the current retained sequence renews a 2500 ms controller lease. Unknown sequence
GETs, invalid/wrong-session POSTs and other endpoints do not renew it. Expiry
cancels with reason `lease` and attempts neutral RELEASE. The host polls with
`wait_ms=250` at least once per second, limiting adaptive local waits to 750 ms.
Failed HTTP delivery still has an unknown outcome; lease expiry requests release
without proving physical release.

At a held-state chunk boundary the host removes the final delay from the old
chunk and starts the next with a state-only relative keepalive carrying that
delay; movement and wheel bytes are zero. It stops and releases if acknowledged
input is already at least 1300 ms old before the next chunk. Keepalive reports
count in both total and acknowledged report counts.

| State | Meaning and next action |
| --- | --- |
| `running` | Poll GET; do not submit a new sequence. |
| `done` | All reports were individually acknowledged and delays completed. Check the application with a fresh observation. |
| `failed` | Report `completed + 1` has an unknown outcome. No later report was sent. Inspect the target and explicitly reconnect when control readiness was revoked; do not replay the timeline. |
| `cancelled` | Release, reconnect, kill, link loss, update mode or an inactive controller stopped playback. No further timeline reports are sent. Inspect and explicitly resume/reconnect as appropriate. |

After an abort, `released` is true only if the neutral RELEASE was acknowledged;
false means physical release is unconfirmed. Otherwise it is null. A watchdog or
a requested release alone is not release confirmation. `uart_status` retains the
last timeline-report status: 0 OK, 1 bad request, 2 session, 3 sequence, 4 USB
failure, or 255 without a matching acknowledgement. An abort's release does not
overwrite that report status. Reasons include `uart_unconfirmed`, `release`,
`connect`, `kill_switch`, `link_epoch`, `update_mode`, `inactive`, `cancelled` and `lease`.

Each report rechecks control and cancellation under the control mutex. Delays
release that mutex and recheck cancellation in slices of at most 10 ms. Timer
notifications provide sub-tick sleeps without changing the FreeRTOS tick rate.
Release, kill, link loss and OTA cancel playback before their release attempts.

## What done proves

When the task needs application confirmation, the wireless engine can pair the final input with
`EXPECT RECEIPT`. It requires a new receipt and its expected destination on one newer frame. A
delivery barrier, a stable frame and a matching application receipt support three different claims.
Durable writes can require an independent readback.
[Engine receipt contract](pocket-engine.md#verify-the-final-action-with-a-screen-receipt)

The S3 sends one report and waits for the Pro Micro ACK before sending the next.
The Pro Micro ACK follows `HID().SendReport` for both the keyboard and mouse
reports: it means written to the USB IN endpoint, not collected by the target.
That endpoint has two banks (`EP_DOUBLE_64`), is polled every 1 ms, and `USB_Send`
blocks until a bank is free. By ACK N+1 both parts of report N have therefore
been collected by the target USB host. Only the newest report may still be in
the endpoint for about 2 ms. These endpoint facts were supplied by the lead's
2026-11-12 firmware/core inspection; this track verified the host with fakes only.

For a nonempty sequence timeline ending with no held keys, modifiers or buttons,
`Bridge.run_steps` appends one all-zero relative report, with zero delay, at the
end of the last sequence. Its ACK establishes USB-host collection of every
original timeline report. It does not establish that the application processed
or displayed the input. The extra neutral report itself may still be pending.
Compiler final state is unchanged. A held final state gets no barrier. Legacy
per-report transport gets none because another HTTPS request is not equally
cheap; empty timelines remain no-ops. No delay or firmware change is added.

The result includes `delivery_barrier` (true only on acknowledged barrier
completion) and `delivery_barrier_reports` (number appended, including on
failure). The report counts in `reports_total` and, when ACKed,
`reports_acknowledged`; acceptance's `reports_sent` counts it in an attempted
POST. Failure on the barrier uses the existing unknown-outcome path: one neutral
release attempt and no timeline replay. An identical transport resend retains
its existing session, sequence and bytes. A fresh observation is still needed
for application success. Live on 2026-11-13 from the Redmi: five robotic lines, 520/520 reports acknowledged including the five barrier reports (104 per line). Screen verification of that run is pending because the capture had stalled.

## UART and optional fast Pro Micro builds

An ordinary UART exchange retransmits the exact packet once after 60 ms without
a matching ACK, and stops at a 250 ms total budget. The session, sequence and
report bytes remain identical. Existing Pro Micro duplicate history answers the
resend without submitting the HID report again. ACKs with another operation,
session or sequence are ignored; a matching failure stops the exchange.
Input REPORT/ABSOLUTE retries are suppressed after a kill flag or GPIO stop, link
epoch change, offline state, update mode or sequence cancellation; OPEN/RELEASE
may still retry. Release publishes cancellation before waiting for the control
mutex. The host also suppresses a command/sequence POST retry after its cancellation
event is set, while read-only GET retry remains available.

At explicit connect the S3 tries `WK_UART_FAST_BAUD` (default 250000) once for
40 ms, then tries 38400. Setting `WK_UART_FAST_BAUD=0` disables the fast probe.
The confirmed rate is retained across Wi-Fi/link epoch changes: the Pro Micro's
physical baud does not change with Wi-Fi. Explicit connect re-probes. OTA OPEN
uses the same helper, keeping a confirmed rate; before any baud is confirmed it
probes fast then falls back to 38400. Release after boot first tries the current
rate; if it gets no ACK and baud has never been confirmed, it probes with OPEN
(which itself neutralizes input) and then sends RELEASE. A matching USB/error ACK
confirms the baud and remains a real failure, rather than triggering a wrong-baud
fallback. Expected unanswered probes do not inflate the UART failure counter.
The default
`promicro8` and `promicro16` builds still use `WK_UART_BAUD=38400`.
Optional `promicro8_fast` and `promicro16_fast` builds set it to 250000 and set
`SERIAL_RX_BUFFER_SIZE=128`. The HID protocol and descriptors are unchanged.
Choose the environment matching the physical clock and voltage of the board.

## Frame metadata and input barriers

`GET /frame` keeps its existing image, `after`/`boot` behavior, freshness headers
and 450 ms wait budget. Added headers are `X-Frame-Crc` (eight lowercase hex
digits), `X-Frame-Stable` (consecutive equal size/CRC frames, starting at one) and
`X-Input-Age-Ms`. CRC is computed after the JPEG copy, before publishing the
completed frame. It is an equality hint, not a cryptographic identity.

`min_input_age_ms=G`, from 0 to 2000, requires a frame completed at least G ms
after the latest acknowledged input. If no input has been acknowledged, there
is no input-time restriction. A frame before the input cannot satisfy even a
zero-ms barrier. Lack of a qualifying fresh frame returns 503 within the existing
wait policy. Malformed barriers return 400. Input age is measured when the
response snapshot is selected, consistently with status and sequence results;
`-1` denotes no acknowledged input. The barrier itself compares frame completion
time against input time, so increasing response age cannot make an old image
qualify.

`GET /frames` returns metadata without JPEG bytes:

```json
{"boot_id":"…","id":14,"age_ms":3,"size":42100,"crc":"0a1b2c3d",
 "stable":2,"input_age_ms":51,"interval_ms":100,
 "history":[[13,42100,"0a1b2c3d",103],[14,42100,"0a1b2c3d",3]]}
```

History contains the last eight completed valid frames, oldest first.
`interval_ms` is the interval between the newest two (zero before two frames).
No fresh available video returns 503. Metadata and image selection use the video
mutex; input time is read atomically, without nesting it with the control mutex.

## Update order and rollback

1. Have the lead complete the ESP-IDF 5.5.3 build check and the appropriate AVR
   builds. Native synthetic tests do not establish hardware timing or USB success.
2. With the operator's separate deployment approval, update the S3 over its
   existing authenticated HTTPS OTA route first. It remains compatible with an
   unflashed Pro Micro at 38400. Keep a known-good S3 image available. Existing OTA
   release checks, project validation and boot-image selection remain in place.
3. The Pro Micro fast build is optional and requires a USB flash. It has no OTA
   route. Use the matching 8 MHz or 16 MHz environment and existing electrical
   precautions; 5 V UART requires level translation to the S3.
4. Explicitly connect and inspect advertised features, baud and capability before
   the operator's live input acceptance test. Never infer active baud from a build
   flag alone.

To go back, restore a fast Pro Micro to its default 38400 USB build **before**
restoring an older S3 image that only speaks 38400. With v3 still on the S3,
explicit connect automatically falls back to the default Pro Micro. An S3 build
with the fast probe disabled is also an option once the Pro Micro is at 38400.
Restore the known-good S3 image through the established OTA process while release
is confirmed; if UART release cannot be established, use the existing physical
recovery path rather than bypassing the OTA gate. A reboot or link epoch change
requires an explicit new control connection.

## Local Wi-Fi setup access point

`WK_SETUP_AP` defaults to `1`. Building with `-DWK_SETUP_AP=0` removes the setup
feature and retains the original compiled-network/static-IP connection behavior.
Unprovisioned builds without a valid token and `WK_BUILD_CHECK` builds never start
a setup access point. Nothing in setup sends HID input; station loss still
revokes the control epoch and invokes the existing release path. HTTPS control
on port 443 keeps its authentication and control checks.

The compiled `WK_SSID`/`WK_PASSWORD` network is index 0 and is always tried first
after boot. Four additional networks can be stored as indices 1–4. Each attempt
gets up to 12 seconds, in order, repeating while offline. Static IP settings
apply only to network 0; every stored network uses DHCP. Failed connection events
do not restart the offline timer.

After 45 seconds continuously offline since boot or the last connection, the
board raises `PocketAgent-xxxx`, where `xxxx` is the last four lowercase hex digits
of its base MAC. It uses WPA2-PSK and allows at most two clients. Station retries
continue; scans run between attempts and the page lists up to 12 SSIDs. The APSTA
radio follows the station channel when associated, so a client may need to reconnect
when the station joins a different channel. After the station gets an address,
setup stays available for 60 seconds, then its HTTP server and AP stop. Losing
the station during that grace period keeps setup available.

The setup passphrase is exactly:

```text
lowercase_hex(SHA256(ASCII("pocket-agent-setup:") || ASCII(WK_TOKEN))[0:8])
```

It is 16 lowercase hex characters. Compute it on the controller locally from the
existing token file; the token itself never goes into the setup form. For example,
The operator can run this locally, substituting the token file path:

```powershell
python -c "import hashlib,pathlib,sys; t=pathlib.Path(sys.argv[1]).read_text(encoding='ascii').strip(); assert len(t)==64 and all(c in '0123456789abcdefABCDEF' for c in t); print(hashlib.sha256(('pocket-agent-setup:'+t).encode('ascii')).digest()[:8].hex())" PATH_TO_TOKEN_FILE
```

The output is the setup password; keep it local. This documentation command was
not run by the implementation agent, and no token file was read.

1. Join the board's `PocketAgent-xxxx` Wi-Fi using that passphrase.
2. Open `http://192.168.4.1/` (the default ESP-IDF AP interface address). There is
   no captive DNS, external resource, JavaScript or Internet dependency.
3. Select a scanned SSID or type one, then save its password. SSIDs are 1–32
   bytes; WPA2 passphrases are 8–63 printable ASCII characters, or empty for an
   open network. Saving an existing stored name replaces its password and starts
   a station attempt. Network 0 is read-only here.
4. Refresh the page to see the new station address, or read `GET /state`, which
   returns only `connected`, `ssid` and `ip`. Passwords are never returned or
   logged. `POST /save` and `POST /forget` accept bounded URL-encoded forms;
   forgetting a stored index restarts the network cycle. Only the feature's
   `pk_wifi/networks` NVS record is written; other NVS data is untouched.
5. Reconnect the controller to the station address. A changed IP does not change
   the installed TLS certificate, whose address identity may still name the old
   address. Use the host's certificate-pinning support to trust the already pinned
   certificate at its new address; do not disable certificate verification. The
   lead supplies this host feature separately. Establish a new explicit control
   connection after the network/epoch change.

The plain HTTP server runs only while setup is up. Each request must have the AP
interface as its local destination address; requests arriving through the station
address receive 403. `/status` adds `net`, for example:

```json
{"net":{"active":1,"setup_ap":true,"stored":2}}
```

`active` is the selected network index, including an attempt in progress, or `-1`
when none is selected (such as during a scan). `setup_ap` reports the running setup
server/AP; `stored` excludes the compiled network. With setup compiled out this
addition is omitted.

If setup is unavailable—for example, the token/provisioning is missing, the feature
is compiled out, or Wi-Fi cannot be reached—recover by physically flashing the
saved provisioned image. Restore the matching Pro Micro baud before reverting to
an older S3 image, as described above. No automatic NVS erase is used as recovery.

Historical implementation note: the original v3/setup-AP authoring track ran
native synthetic tests only (with a separate lead ESP-IDF check of W01–W07) and
performed no upload, service, capture or live input. Subsequent operator-authorized
deployments flashed the S3 v3 image and `promicro16_fast` on 2026-11-12 (see the
deployment record at the top of this file and [hardware acceptance](hardware-acceptance.md))
and the capture-health firmware on 2026-11-15; live setup-AP hardware acceptance
and full capture-stall endurance remain pending.
