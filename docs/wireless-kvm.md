# Wireless KVM extension — setup and acceptance

This extension lives in the existing LocalKVM-Agent project. The original viewer,
REST/MCP adapters, HID firmware, command map and provisioned settings remain in
place. The installed D7-specific profile defaults to 1920×1080 and delivered
3.70 FPS in the final detailed-screen test. See the [D7 setup and hardware
results](d7-hd-experiment.md). OTA, warm restart, physical typing, pointer movement
and a right-click were verified on hardware. Development/testing used Windows
and Python 3.12 for those historical measurements. Use the [current setup](../README.md#install) for a fresh checkout. Linux bridge startup still needs acceptance on the old PC.

## Architecture

Start by identifying the installed capture profile and negotiated HID protocol. The D7 figures above
apply to that measured assembly. For the unified host, use the protocol discovery and barrier
contracts to interpret each device response before attributing a change to hardware.
[Wireless protocol v3](wireless-protocol-v3.md)

```text
Target HDMI -> existing HDMI/USB capture -> S3 native USB HOST
                                         |
                                    compressed JPEG
                                         |
                                     Wi-Fi + TLS
                                         |
MCP client <--- stdio ---> old PC: wireless_kvm/mcp.py
                                         |
                                authenticated HID reports
                                         |
                             S3 UART1 GPIO1/2, 38400 baud (250000 on v3 fast builds)
                                         |
                             Pro Micro 5 V / 16 MHz + TX divider
                                         |
                                  USB HID -> target PC
```

The old PC needs Python and network access to the S3. Runtime is Python standard
library plus the existing `kvm.keys` module: no browser, Pillow, OCR, GPU, model,
Go server or image decoding. The screenshot tool base64-encodes the received
JPEG for MCP image content. The HDMI capture stays attached to the S3. Nothing
is installed on the target PC.

Video is a latest-frame buffer served on demand, not an unbounded video queue.
The S3 copies compressed MJPEG to PSRAM and returns JPEG bytes through HTTPS.
Default requested format is 640×480 MJPEG at 10 FPS. Set `WK_WIDTH`, `WK_HEIGHT`
and `WK_FPS` in the private header to request another advertised format. No
automatic fallback silently relabels an unsupported mode as working.

**720p at 7–10 delivered FPS remains an unverified target.** S3 USB host is full
speed, not USB high speed. The capture device must offer usable MJPEG modes at
that speed. Neither its HDMI input specification nor its PC USB 2.0 performance
establishes this. A high-speed-only or YUY2-only capture cannot be fixed by
claiming compression in the bridge: the S3 deliberately does not encode video.
The D7-specific profile is a tested exception to the standard advertised-mode
path: it temporarily reconfigures this exact dongle's Full Speed descriptor,
mode table and active scaler, and checks the dimensions of the encoded JPEG.

## Working baseline and recovery

`backups/wireless-baseline-20261104/manifest.json` (archived since 2026-11-13 in
`Documents\LocalKVM-archive\project-cleanup-2026-11-13\`) contains SHA-256 hashes for 126
baseline files. Its copies include private configuration, token and the original
provisioning header: **keep this directory local and private**. It is a source and
configuration backup, not a verified dump of the installed device flash. The
repository had no `.git` directory when inspected; no existing history was reset.

The new ESP-IDF profile is `firmware/esp32s3_capture`; the old Arduino profile is
`firmware/esp32s3_hid`. The old profile's native USB is a HID device. Using native
USB as a host requires this separate profile; it cannot simultaneously keep the
old S3 USB HID role. The Pro Micro becomes the target's HID endpoint.

Before any first deployment:

1. Identify the S3 board and its programming port positively. Enumeration during
   development showed only COM1; no S3/Pro Micro programming port was established.
   A powered Wi-Fi device can exist without a local serial port.
2. Retain a known-good **provisioned** original application binary and actual
   partition layout. Prefer a full flash backup when a known correct programming
   connection is available. Do not erase flash or alter NVS to discover the board.
3. Check physical reset/bootloader access. The source backup alone does not prove
   that a failed firmware image can be recovered remotely.
4. Compare the actual table with `partitions.csv`. Its offsets match the baseline
   Arduino `default_16MB.csv`: app0 at `0x10000`, app1 at `0x650000`, each `0x640000`.
   This is a source-level match, not a readback from the installed board.
5. Preserve the original ArduinoOTA password/hash and original update command
   locally. If using that working updater for the first application-only
   migration, verify the running table, app size and bootloader compatibility
   first. Do not upload new bootloader/partition images by assumption.

The original ArduinoOTA implementation is unchanged. The capture profile uses
authenticated **HTTPS OTA** (`POST /ota`) for subsequent updates. These are
different update protocols. New firmware stops control, opens a neutral UART
session and requires a confirmed release, writes only the inactive slot, validates the image and its
`wireless_kvm` project name, then selects it and reboots. It does not erase NVS.
Uploads tolerate receive timeouts for up to 15 seconds without progress, with a
120-second overall receive deadline. A paced HTTPS upload using 4 KiB chunks
and 15 ms between chunks was verified with live capture connected.
An interrupted/rejected update retains the selected old boot image but latches
control in update mode until reboot. Dual slots do not establish automatic health
rollback: physical recovery and a saved provisioned binary remain necessary.

## Wiring and power

| Connection | New firmware assignment |
| --- | --- |
| S3 TX to Pro Micro RX | S3 GPIO2 → Pro Micro RXI / pin 0 |
| Pro Micro TX to S3 RX | Pro Micro TXO / pin 1 → 1 kΩ → S3 GPIO1, with 2 kΩ from the GPIO1 junction to common GND |
| Reference | Common GND |
| UART | 38400 baud default (250000 baud negotiated on v3 fast Pro Micro builds; see [protocol v3](wireless-protocol-v3.md)), 8 data bits, no parity, 1 stop bit |
| Target USB | Pro Micro USB → target PC |
| Capture USB | HDMI capture → S3 native OTG USB host port |
| S3 emergency stop | BOOT/GPIO0; latched until S3 reset |

On 2026-11-05, the assembled 5 V Pro Micro and S3 acknowledged the UART OPEN
handshake and neutral keyboard/mouse release with zero UART failures during
the acceptance run. A subsequent application-level test on Fedora verified
French-layout typing of `Wireless KVM works!` in a new editor document, pointer
movement, a right-click context menu and Escape dismissal through fresh frames.
The adapter now reuses a dedicated control TLS connection: opening a connection
for every report had delayed releases enough to cause repeated letters.
The corrected 18-character phrase took 3.829 seconds with 38 acknowledged
reports and no visible repeated letters. The focused suite passed 42 tests,
including connection reuse and no replay after a broken control connection.

The assignments match the operator's wiring reported on 2026-11-05. The selected baud
supports both the 8 MHz and 16 MHz Pro Micro profiles.

Select `promicro8` for **3.3 V / 8 MHz**, or `promicro16` for **5 V / 16 MHz**.
The table uses the measured 5 V Pro Micro and the user's resistor divider,
which gives nominally 3.33 V at GPIO1 for a 5 V TX high. The ATmega32U4's normal
digital inputs have an LVTTL high threshold of 0.2 × VCC + 0.9 V, or 1.9 V at
5 V, so the S3's 3.3 V TX can drive Pro Micro RX directly. See table 29-1 in
the [ATmega32U4 datasheet](https://ww1.microchip.com/downloads/en/devicedoc/atmel-7766-8-bit-avr-atmega16u4-32u4_datasheet.pdf).

Verify the capture dongle's 5 V VBUS supply and the S3 board's OTG power
path; selecting host mode in software does not supply power. Use the existing
hardware's supported power arrangement, check current and avoid feeding two USB
5 V supplies into each other. Do not join VCC pins merely because GND is shared.
The native S3 USB port is occupied by the capture; use the board's separate
programming/UART port for diagnostics if it has one.

## Builds (no upload)

`python -B pocket_setup.py firmware` lists the serial ports and plans each board: it reads a Pro
Micro's clock from its USB IDs (SparkFun `1B4F:9203`/`9204` is 8 MHz, `9205`/`9206` is 16 MHz),
picks the upload port when exactly one board fits and prints the exact `pio` commands. It builds
only with `--board NAME --build` and uploads only with `--board NAME --flash`, after a question or
`--yes`. Boards with Leonardo IDs (most clones) don't say their clock, so pass `--env promicro16`
or `--env promicro8`. It never uploads a `-Check` environment or the capture bridge; the first
capture upload follows the recovery steps above.

For the current Full HD D7 assembly, use
`& .\firmware\esp32s3_capture\build.ps1 -Provisioned -D7Trial -FastUsb`.
This profile boots at 1920×1080. See [capture measurements](d7-hd-experiment.md).

From LocalKVM-Agent on this Windows machine:

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PLATFORMIO_SETTING_ENABLE_TELEMETRY = 'no'
pio run -d firmware/promicro_hid
# For the identified 16 MHz board instead:
pio run -d firmware/promicro_hid -e promicro16
& .\firmware\esp32s3_capture\build.ps1
& .\firmware\esp32s3_capture\build.ps1 -Check
```

The PowerShell helper maps W: to the project and P: to the existing PlatformIO
cache temporarily, because ESP-IDF rejects whitespace in paths. It refuses
already-used drive letters and removes its own mappings in `finally`.

The Pro Micro environments pin Atmel AVR 5.1.0 and boards `sparkfun_promicro8`
and `sparkfun_promicro16`; the default remains the 8 MHz profile.
The S3 pins Espressif32 6.13.0, ESP-IDF 5.5.3 and `usb_host_uvc` 2.6.0, with a
component hash recorded in `dependencies.lock`. OPI PSRAM and 16 MB flash are
configured. The old Arduino platform and dependency pins are unchanged.

USB control transfers allow 512-byte descriptors. The tested `345F:2109` capture
dongle reports a 355-byte configuration descriptor; ESP-IDF's 256-byte default
rejects it before the UVC driver can discover it. A local PC test confirmed this
dongle delivers 640x480 MJPEG at 10 FPS over Full Speed USB. ESP32 capture still
requires its own hardware verification; the PC test alone does not establish it.

On Linux, from a checkout path without spaces, use:

```sh
PLATFORMIO_SETTING_ENABLE_TELEMETRY=no pio run -d firmware/esp32s3_capture -e esp32s3_capture
```

An unprovisioned build disables networking/control. The `-Check` environment
uses synthetic, invalid credentials/certificate strings so all network/control
code is linked. **Neither output is a deployable image. Never flash the Check
environment.** It exists to expose compile/link failures hidden by constant
optimization in an unprovisioned build.

## Local provisioning

Reserve the S3's intended address on the LAN. The certificate must match it.
Run this locally after the recovery steps; replace the documentation address:

```powershell
.\.venv-agentic\Scripts\python.exe -m wireless_kvm.provision --device-ip 192.0.2.20 --reuse-hid-settings
```

This reads only the original private Wi-Fi/static-IP macros locally, generates
an EC certificate and a new random 32-byte bearer token, and creates:

- `wireless.private/device-cert.pem`, `device-key.pem`, `device-token`;
- `firmware/esp32s3_capture/src/settings.local.h`;
- `wireless.private/mcp-client.json` and `codex-mcp.toml` with resolved paths.

It never prints credentials, contacts a device, changes original settings or
flashes. Existing provisioning is refused rather than overwritten. OpenSSL is
needed for this one-time operation; Git for Windows' bundled OpenSSL is detected.
Windows ACLs/POSIX permissions restrict generated secrets. Keep provisioned
firmware binaries private too; they contain credentials and the TLS key.

The certificate is trusted explicitly by `--ca-file`; there is no TLS-disable
flag. Static IP is preserved when present. With DHCP, maintain the reservation
matching the certificate; no DNS/mDNS service is assumed. To build intentionally
after provisioning, use `build.ps1 -Provisioned`. The new board's control bearer
token is separate from the existing LocalKVM API token and ArduinoOTA password.

## MCP startup and restart

For OCR targets, grounding, approvals/autonomy and retrieval on this wireless
hardware, use the [unified compact agent](wireless-agent.md). The instructions
below describe the original low-level wireless MCP interface.

The saved local Codex configuration already uses stdio for `localkvm-agent`.
The new adapter therefore uses stdio, with no listening MCP port and no public
tunnel. The host launches it on demand and restarts it by stopping/restarting
that MCP connection. No extra always-running bridge service is needed.

After provisioning, `wireless.private/codex-mcp.toml` contains the concrete local
launch command. It is generated **disabled** so setup does not automatically
export target screenshots to a hosted client. Keep the old MCP entry intact.
Enable the new entry only for the approved screen/input data route and actual
deployment. Saved configuration is not proof of an active client connection.

For a Windows bridge using its own local MCP host, the command is Python with
the absolute `wireless_kvm/mcp.py` path and `--url`, `--token-file`, `--ca-file`.
The generated JSON offers the same entry to clients using `mcpServers`.

Manual stdio launch, or a command an MCP host can launch:

```powershell
& .\wireless_kvm\start.ps1 -DeviceUrl https://192.0.2.20 -Python .\.venv-agentic\Scripts\python.exe
```

Linux bridge equivalent (requires Python 3.12+; no runtime pip installation):

```sh
sh /absolute/path/LocalKVM-Agent/wireless_kvm/start.sh https://192.0.2.20
```

If the MCP client is on a different computer, it can launch this stdio command
through an already configured, authenticated SSH connection to the old PC. Use
noninteractive SSH and pinned host keys; the token stays on the old PC. Do not
run a stdio process detached from its client or install it as a systemd service
with no stdin. An HTTP-only cloud client cannot reach a private LAN address by
assumption. This extension does not create a public tunnel or Streamable HTTP
endpoint; that client/deployment choice remains to be established.

Transport encryption does not establish cloud-provider training or retention
controls. Screenshots sent as MCP image content leave the bridge for the chosen
client. No real screen or credential was sent through a new route during this work.

## Control and failure semantics

Tools: `status`, `connect`, `screenshot`, `key`, `key_down`, `key_up`, `type_text`,
`move`, `button`, `click`, `drag`, `scroll`, `release_all`.

- `connect` acquires a random control session and confirms neutral reports from
  the Pro Micro. A new connection invalidates earlier network session tokens.
- Every input tool requires `request_id`. Repeating its exact payload returns
  the retained result. Reusing it with different arguments fails. The 4096-entry
  lifetime history refuses new input when full rather than evicting replay
  protection; restart and explicitly reconnect without replaying old requests.
  Neutral `release_all` remains available without a session or free history slot;
  it uses a separate authenticated endpoint and never replays an input report.
- S3 accepts monotonically consecutive network report sequences. Its one-result
  duplicate cache suppresses the latest duplicate; older/skipped/colliding
  sequences are refused. UART has CRC32, session ID, monotonic sequence, bounded
  28-byte parser, 50 ms partial-frame expiry and retained latest-result handling.
- Neither the Python HTTP layer nor S3 UART retries uncertain input. Errors
  report how many component reports were acknowledged. A partially typed string
  is not replayed; observe and reconcile its effects before further input.
- The Pro Micro retries only neutral recovery reports. Its nominal 1500 ms
  watchdog releases held keys/buttons; actual USB release can be delayed or fail
  if the target USB stack is suspended/broken. This is not a hardware hang watchdog.
- Host held-state bookkeeping expires conservatively after 1300 ms, preventing
  a later mouse report from restoring a stale modifier. Use `key` for shortcuts;
  a hold is not a promise to persist across slow agent reasoning.
- MCP reads are bounded to eight queued messages and 32 KiB per line. On EOF or
  cancellation, compound input stops between reports and shutdown attempts the
  authenticated neutral-release endpoint. A blocked network request can take up
  to three seconds to resolve; the Pro Micro watchdog runs independently.
- Compound actions have a 30-second deadline. Long text is limited to 256
  characters and may partially complete on a slow link; errors never mean that
  nothing happened. Cancellation is latched for the MCP process; restart it.
- `type_text` requires target layout `us` or `fr`, reusing existing LocalKVM
  mappings including French dead keys. Unsupported characters fail before any
  typing. Other keyboards/Unicode input methods are not implemented.
- In this low-level wireless MCP profile (`wireless_kvm/mcp.py`), mouse movement
  and dragging use relative counts in [-127,127], **not screen pixels**. Three
  buttons and vertical scroll are supported; horizontal scroll and BIOS
  compatibility are not claimed/tested. For negotiated absolute pointer reports
  and 250000-baud batched timelines used by the unified compact wireless agent
  and engine, see [unified wireless agent](wireless-agent.md) and
  [protocol v3](wireless-protocol-v3.md).

Screenshot freshness uses frame ID plus boot generation. The S3 waits up to
450 ms for a newer frame and rejects unavailable/old video. The bridge rejects
an age upper bound above 750 ms, counting the whole frame GET over an established
TLS connection. Successive screenshots reuse this connection. Input commands
reuse a second TLS connection, which is closed on failure without
retrying the input. Status reads share that connection so the S3's two TLS slots
are not exceeded. Idle control sockets are replaced before writing new input;
only a failed read-only status GET may be repeated. The age
origin is the S3's completed-frame callback, **not HDMI acquisition time**. This
does not measure a capture dongle's internal buffering or glass-to-glass latency.

## Measurement and physical acceptance

Reproduce software checks with:

```powershell
.\.venv-agentic\Scripts\python.exe -m pytest tests -q --basetemp=.tmp/wireless-pytest
.\.venv-agentic\Scripts\python.exe -m ruff check wireless_kvm tests/test_wireless.py tests/test_wireless_tls.py tests/wireless_fixture.py tests/benchmark_wireless.py
.\.venv-agentic\Scripts\python.exe tests/benchmark_wireless.py --seconds 120 --output docs/wireless-synthetic-benchmark-20261104.json
```

Development tests need the existing test environment, Pillow and a native C++
compiler; runtime does not. The synthetic benchmark creates a temporary local
TLS device, runs the actual stdio bridge process, feeds a fixed synthetic JPEG
on a simulated 10 FPS clock, and records metrics only. Its results establish
software overhead on this development PC, not old-PC or capture performance.

After verified provisioning and wiring, collect a local ten-minute video-only
measurement (this receives real screen bytes locally but saves only metrics):

```powershell
python -m wireless_kvm.measure --url https://192.0.2.20 --token-file wireless.private/device-token --ca-file wireless.private/device-cert.pem --seconds 600 --fps 10 --output wireless.private/video-acceptance.json
```

Use a synthetic test screen on the target for acceptance. Record:

1. Actual USB capture VID/PID and its S3-visible formats. `/status` returns up
   to 16 advertised format/resolution/default-interval records and stream-open
   errors. Advertising a mode is distinct from successful sustained streaming.
2. Start at 640×480; then request 1280×720 at 7 and 10 FPS only if advertised.
   Record frame-byte distribution, received FPS, age and errors under both a
   static screen and motion/detail. Do not extrapolate a tiny JPEG to busy video.
3. `frames_dropped` counts known driver/buffer/envelope failures;
   `frames_superseded` counts accepted latest-buffer frames replaced before a
   snapshot copied them. Neither measures drops inside the capture dongle.
4. Verify key down/up, overlapping modifiers, US/French text, all mouse buttons,
   relative movement, drag and scroll on a visible test application. Record UART
   `last_uart_us`/failure counters, whole-tool latency and observed UI effect.
5. Hold a key/button, then break Wi-Fi/UART or stop the bridge. Time physical
   release. Disconnect target USB and reconnect; ensure neutral recovery precedes
   new input. Repeat capture unplug/replug, S3 reboot and bridge restart. Reconnect
   explicitly; verify that no click, typing or relative move replays.
6. Repeat for at least 30 minutes on the actual old PC, recording its CPU/RAM,
   frame age and errors. Test OTA only after the saved recovery image and wiring
   are confirmed. Verify that a failed/interrupted update retains a recoverable
   old boot image and that the control-stop state is understood.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| No network listener | Blank provisioning disables it; Check builds are invalid; confirm device power and Wi-Fi locally |
| Certificate error | Correct IP/SAN, system clock and device CA file; never disable validation |
| 401 | Wrong private wireless token; the old LocalKVM API token is different |
| Connect reports not ready | Crossed RX/TX, common GND, matching 8 MHz/16 MHz Pro Micro build, matching UART baud (38400 default, or 250000 on v3 fast builds; see [protocol v3](wireless-protocol-v3.md)) and target USB enumeration |
| Control stopped after BOOT | Reset S3 physically when safe; reconnect explicitly |
| 409 / unknown input outcome | Do not retry input; inspect the target and reconnect with a new control session |
| No video / stream-open error | Capture power, USB full-speed compatibility, MJPEG availability and exact advertised resolution/FPS |
| Stale/oversized frames | Reduce format/FPS or scene complexity; 512 KiB frame limit is intentional |
| Repeated frames | Wait for a new capture; no cached frame is relabelled as fresh |
| Wrong characters | Select the target OS layout explicitly; physical key names are not translated text |
| Offset mouse | This low-level MCP profile (`wireless_kvm/mcp.py`) uses relative counts only; for absolute pointer targeting use the [unified wireless agent](wireless-agent.md) with [protocol v3](wireless-protocol-v3.md) negotiated `absolute_pointer` capability |
| OTA failure | Control stays stopped until reboot; retain recovery image and check private diagnostics locally |
| ESP-IDF whitespace error | Use the build helper, or a no-space path on Linux |

## Reference review (2026-11-04)

The references were inspected, not copied wholesale:

- [andrewintw's actual Pro Micro sketch](https://github.com/andrewintw/arduino-serial-to-keyboard/blob/main/ProMicro/ProMicro_SerialToKeyboard/ProMicro_SerialToKeyboard.ino)
  forwards Serial1 characters at 9600 baud into `Keyboard.write`; no framed mouse
  protocol or ACK/recovery contract. No license file was found in its current
  recursive repository tree, so no code was borrowed.
- [OpenKVM video factory](https://github.com/allape/openkvm/blob/main/factory/video.go)
  uses server-side shell/dummy video sources; its old USB driver is marked
  deprecated. [Dependencies](https://github.com/allape/openkvm/blob/main/go.mod)
  include Go 1.23.3, Gin, WebSocket, serial and image packages. Its
  [MIT license](https://github.com/allape/openkvm/blob/main/LICENSE) permits reuse,
  but replacing the existing Python bridge adds unnecessary adaptation here.
- [KMChris network task](https://github.com/KMChris/esp32-kvm-ip/blob/main/main/network_task.c)
  queues UDP keyboard/mouse reports to S3 TinyUSB HID. Its
  [component manifest](https://github.com/KMChris/esp32-kvm-ip/blob/main/main/idf_component.yml)
  uses wildcard TinyUSB dependencies. It is
  [MIT licensed](https://github.com/KMChris/esp32-kvm-ip/blob/main/LICENSE), but the
  USB role differs from this project's capture host. No source was copied.
- [Espressif usb_host_uvc 2.6.0](https://components.espressif.com/components/espressif/usb_host_uvc/versions/2.6.0/readme)
  supports bulk/isochronous capture, PSRAM buffers and negotiation. Its API and
  Apache-2.0 license were inspected; it requires IDF >=5.0. There was no existing
  capture implementation to migrate, and the original Arduino core uses IDF 4.4.
- [ESP-IDF 5.5.3 USB host](https://docs.espressif.com/projects/esp-idf/en/v5.5.3/esp32s3/api-reference/peripherals/usb_host.html)
  documents S3 full-/low-speed host support. This is the compatibility boundary
  behind the unverified capture and FPS targets.
- [Current MCP versioning](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning)
  and [stdio binding](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio)
  define per-request metadata and discovery. This adapter supports 2026-07-28
  discovery/tool calls plus 2024/2025 initialization for older clients. It reuses
  the existing adapter's metadata conventions; neither transport implies that
  uncertain HID operations are safe to replay after process restart.
- [Official Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)
  documents stdio command/args and TOML configuration. The generated entry uses
  that existing local-client transport, without changing the active configuration.

No reference publication, external reviewer, additional model provider, cloud
tunnel or real target-screen export was used for implementation or verification.
