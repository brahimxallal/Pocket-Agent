# LocalKVM ESP32-S3 HID firmware

This directory documents the dedicated native-USB board. The split capture-S3 and Pro Micro arrangement has a separate [wireless v3 protocol](../../docs/wireless-protocol-v3.md). Identify the attached boards before selecting a build. The [acceptance record](../../docs/hardware-acceptance.md) distinguishes tested firmware from host-only simulator results.

This is LocalKVM's dedicated copy of the operator-provided firmware. It keeps the
existing command opcodes and adds checked USB delivery and input recovery. The
original source and flashed device are separate from this folder. `provenance.json`
records the hashes of the source baseline; it contains no network credentials.

## Hardware and build

- ESP32-S3-WROOM-1 N16R8: 16 MB flash, 8 MB OPI PSRAM; PlatformIO board
  `esp32-s3-devkitc-1`, `qio_opi`, `default_16MB.csv`.
- Native USB goes to the target PC as HID. UART0 goes to the controller at
  **921600 baud**, or use Wi-Fi UDP port **6000**. Never attach a text serial monitor
  while LocalKVM owns the UART. A USB cable must carry data, not just power.
- A successful ping proves the controller link responds; it does not prove target
  USB readiness or application input delivery.
- Native USB uses TinyUSB device mode (`ARDUINO_USB_MODE=0`); CDC on boot is disabled.
  The build guard rejects the wrong combination. BOOT/GPIO0 remains the physical
  stop button; reset EN/power clears a latched stop.

From the repository root, with PlatformIO already installed:

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PLATFORMIO_SETTING_ENABLE_TELEMETRY = 'no'
pio run -d firmware/esp32s3_hid
py -3.14 -m pytest tests/test_firmware_hid_native.py tests/test_firmware_protocol_native.py tests/test_conformance.py -q
```

`platformio.ini` pins the same platform/core/toolchain as the provided baseline.
The build command does **not** upload. Output is
`.pio/build/esp32-s3-devkitc-1-n16r8/firmware.bin`.

The public build has blank Wi-Fi and OTA credentials. It is for compilation and
UART bench testing; **do not deploy it over the only working OTA connection**.
It would remove that connection after reboot. To provision locally, copy
`include/wifi_config.local.h.example` to `include/wifi_config.local.h` and enter the
existing Wi-Fi and OTA settings locally. Leave static-IP fields blank for DHCP.
No credentials from the original project are copied automatically.

Keep the local header, overrides and provisioned `.bin`/`.elf` files private.
Ignored files are not a security boundary, and compiled firmware can contain
credentials. Build output from custom flags may also reveal them; prefer the local
header and do not publish provisioning logs.

## Delivery, recovery and errors

The old Arduino keyboard/mouse wrappers hide the return value of `SendReport`.
The checked path uses that result. The pinned core waits for the TinyUSB transfer
completion callback, but this is still **not evidence that an application reacted**.
See [Espressif's USBHID implementation](https://github.com/espressif/arduino-esp32/blob/2.0.17/libraries/USB/src/USBHID.cpp).
Verify real actions using fresh frames or an application counter.

Mouse buttons have one report owner; absolute reports position the pointer.
The absolute descriptor now marks its former button/wheel fields as constant
padding. After updating, reconnect native USB so the target re-enumerates the
descriptor; include absolute drags in acceptance testing.
Click down/up events use a short, interruptible hold. Keyboard ownership retains
modifiers for overlapping keys and cancels interrupted taps/text without restoring
old state. The 500 ms watchdog tracks actual held inputs, so releasing an unheld
button cannot erase a held Ctrl key from its accounting.

After a failed report or USB lifecycle change, firmware cancels active work and
keeps a neutral keyboard/mouse release pending. New input is refused until neutral
reports succeed. Only neutral reports are retried; uncertain clicks and typing are
not replayed. If USB is disconnected, software cannot deliver a release until the
link works again. A hung target OS or broken USB stack can still prevent recovery.

| Reply | Meaning and next step |
| --- | --- |
| `OK` | Required reports completed through the USB API; inspect the target result. |
| `ERR_HID_NOT_READY` | HID cannot currently submit input; check target USB enumeration. |
| `ERR_HID_REPORT` | USB submission/completion failed; the action may have partially occurred. Do not blindly repeat it. |
| `ERR_HID_RECOVERY` | Neutral releases are still pending. Restore USB and allow recovery before new input. |
| `ERR_LINK_DOWN` | Wi-Fi is down; UDP commands are refused until connectivity recovers. |
| `ERR_CANCELLED` | Stop, release, link loss or recovery invalidated the operation. |
| `ERR_BUSY` | Another compound operation owns the input state; do not overlap controllers. |
| `ERR_PENDING` | This exact request is still running; it is not a successful duplicate. |
| `ERR_SEQ_COLLISION` | A retained sequence was reused for different content; no new input is executed. |
| `KILLED` / `STOPPED` | Emergency stop is latched; reset physically when ready. |

Malformed keyboard/text commands are rejected before typing. Firmware text is
US-layout ASCII; use LocalKVM's host layout-aware typing for French/AZERTY. The raw
text command is not a Unicode paste mechanism.

## Transport and privacy limits

CRC catches corruption; it does not authenticate a sender. The firmware UDP port
is not protected by the LocalKVM HTTP bearer token. Use a trusted isolated LAN or
UART, and one controller at a time. Do not forward the UDP or OTA ports to the
Internet. USB/serial input and the network protocol are not encrypted by this
firmware. OTA password authentication does not provide a general encrypted tunnel.

Duplicate results use a 32-entry result cache in RAM, including command payloads
(potentially typed text), until entries are overwritten or the board resets. This
is not a secure-erasure guarantee or a transaction system. Protocol v1 has no
authenticated controller session identifier; controller restarts, cache eviction,
sequence wrap and transport changes limit replay protection. Never infer
exactly-once application behavior from it. Invalid/truncated UART frames are parsed
without the old one-second blocking read; STOP latency still includes polling,
partial-frame expiry, task scheduling and USB calls.
Receive buffers are drained after cancellation/recovery before ordinary replies
resume. Packets delayed in the network until after reconnection cannot reliably be
distinguished from new commands by this legacy protocol. Under sustained input
flooding, work can be dropped or time out; silence never proves an action failed.

The firmware sends no screenshots to a model. Screenshots and typed text can still
leave the controller through its AI client; this firmware cannot enforce the
client's privacy or retention settings.

## Deployment and rollback

Use the existing **OTA-only** update procedure for the provisioned board; this
folder deliberately supplies no automatic upload script. Before updating, keep a
known-good *provisioned* application image locally, confirm the installed partition
layout matches, and ensure physical reset access. Stop controller input during the
update. OTA enters a latched input-stop state before writing; a failed update can
leave it stopped until reset.
After deployment, restart LocalKVM Agent to load the host-side fixes, select this
firmware folder in Settings if an older path is saved, and reconnect native USB.
Do not infer the running firmware version from the source folder alone.

Two OTA slots do not by themselves guarantee automatic rollback. Espressif requires
bootloader rollback support and application validation; neither a source build nor
a successful upload proves target input works. See the
[ESP-IDF OTA requirements](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/system/ota.html#app-rollback).
If the new image boots and OTA remains reachable, restore the known-good application
through OTA. If it loses Wi-Fi/OTA or fails to boot, recovery may need a separate
physical service procedure; do not promise remote recovery in that situation.
The pinned core enables rollback support but normally validates the image during
Arduino startup, before this firmware's hardware checks. That does not validate
clicking, keyboard release, or OTA reachability on your board.

## Hardware acceptance test — still required after deployment

Use a disposable local page or editor on the target, with unrelated private windows
closed. Keep screenshots/recordings local. Record firmware hash, transport, USB
enumeration, target OS, screen geometry, and fresh-frame age. Do not test in email,
customer tools or any application where stray input has consequences.

| Test | Pass criterion |
| --- | --- |
| 100 single clicks on a local counter, including corners/centre | Exactly 100 application events; zero missing/doubled clicks. Inspect results, not just ACKs. |
| 20 double-clicks and 20 drags | Correct selections/drags; release outside the origin; no button remains down. |
| Ctrl/Shift/Alt chords, overlapping keys, interrupted typing | Expected text/shortcuts; after cancellation a plain `a` types `a`, with no modifier held. |
| Hold Ctrl, release an unheld mouse button, then cease keepalives | Modifier releases via watchdog; target confirms no held input. |
| USB unplug during a hold, then reconnect | Error reported; no uncertain action replay; neutral state restored before new input. |
| Controller link loss and repeated reconnects | Held inputs clear, stale queued work does not run, ordinary reconnects do not require reboot. |
| 100 `release_all` → immediate next action sequences | Once release is acknowledged, the next fresh command is not discarded by receive-buffer draining. |
| BOOT and protocol STOP during text/drag | Held input clears; new input is rejected until reset. Measure worst-case latency. |
| Truncated UART frame followed by STOP | No one-second parser stall; record latency rather than assuming a 5 ms bound. |
| Latency over at least 100 actions | Record ACK and visible-response p50/p95 separately; target ACK p95 under 60 ms for single clicks on a healthy link. |

Any lost/duplicate click, stuck modifier, false success or stale action is a failed
acceptance test. A successful software suite/build alone does not close this gate.
