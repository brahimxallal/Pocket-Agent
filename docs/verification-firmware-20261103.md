# LocalKVM firmware verification — 2026-11-03

This record covers the November 3 firmware build. For subsequent ESP32-S3/Pro Micro work, identify
the board variant and build first. The November 12 Redmi runs document which wireless capabilities
were physically exercised. [Hardware acceptance record](hardware-acceptance.md)

This is the **pre-deployment verification snapshot**. Source changes and both build
configurations were verified before flashing. The subsequent successful Wi-Fi flash
and neutral-input checks are recorded in the [OTA deployment report](firmware-ota-20261103.md).
No target-PC typing, clicks or screenshots were used for this verification. The reported live click
failure is not yet proven resolved. Follow the
[firmware deployment and acceptance guide](../firmware/esp32s3_hid/README.md).

## Implemented

- Dedicated `firmware/esp32s3_hid`, derived from the provided source, with pinned
  toolchain, credential-free defaults, local configuration example and provenance.
- Checked USB sends, explicit failure replies, cancellation generations, and
  independent keyboard/button neutral-release retries. Recovery never replays an
  uncertain click, keypress or absolute pointer position.
- One mouse-button report owner; position-only absolute descriptor; paced clicks;
  actual held-state watchdog accounting; cancellation-safe modifiers/text; a valid
  500 ms tap no longer trips its own watchdog.
- Exact retained request/result history instead of unconditional duplicate success;
  nonblocking UART parsing; STOP service during long operations; reset/backlog
  handling before ordinary acknowledgements; Wi-Fi disconnect invalidation and OTA
  listener-start retries.
- Host mouse-down/up and drag presses are sent before their tickets complete.
  Explicit releases discard deferred presses. Ordinary quick clicks still use one
  compound command; firmware error replies stop the ticket without replay.
- New installations use the bundled firmware path and 921600 serial baud. Existing
  saved settings are preserved.

## Evidence

| Check | Result |
| --- | --- |
| Full Python suite | **1414 passed; 32 subtests passed** (40.69 s) |
| JavaScript synthetic frame/UI tests | **25 passed** |
| Ruff: `kvm agent_kit tests` | Passed |
| Native firmware tests, included above | Checked release failures, fair neutral retries, mouse ownership, watchdog, tap cancellation, text validation, original nine keyboard-contract cases, replay results/collisions, repeated peers, UART fragmentation/CRC/deadlines/STOP |
| Pinned PlatformIO UART build | Passed; no upload |
| Pinned PlatformIO Wi-Fi/OTA build | Passed with public synthetic settings, separate output; no upload |
| Original baseline source hashes | All 11 reviewed baseline files unchanged |

The native C++ contracts use strict compiler warnings. PlatformIO emits the existing
`ARDUINO_USB_MODE` macro-redefinition warning; the compile-time guard confirms its
effective value is zero. No new compiler warning category was observed.

The full suite's legacy status-string check was updated because the new firmware
returns the retained original result rather than `DUPLICATE_SUPPRESSED`. The fake
device retains its older behavior for host compatibility tests; native tests verify
the new cache's real production code.

Machine-readable verification and SHA-256 hashes (historical local artifact at `../runs/verification-firmware-20261103.json`)
record the source and binary artifacts. The full Python record is
JUnit XML (historical local artifact at `../runs/verification-firmware-20261103-python.xml`).
PlatformIO telemetry was disabled for both builds. Neither binary contains the
operator's Wi-Fi/OTA credentials; **neither is an OTA deployment image for the
existing installation**. Provision locally and rebuild before deployment.

## Evidence limits and remaining work

Independent reviewers inspected the main/RTOS wiring, including USB invalidation,
watchdog ownership, STOP, reconnects and release-ACK ordering. There is no runtime
Arduino/FreeRTOS integration harness: the ACK fence has control-flow review evidence,
not a deterministic main-loop integration test. Native helpers and a successful
build cannot establish real USB delivery, OS descriptor behavior or UI response.

After local provisioning and an OTA deployment, re-enumerate native USB and restart
LocalKVM. Run the guide's 100-click counter test, modifier/drag tests, USB/link-loss
recovery, 100 immediate post-release requests, and STOP timing checks. Keep observations
local. Record ACK latency and visible response separately. Any missing/duplicate
click, stuck input or stale action fails acceptance.

Protocol v1 still has no authenticated session identity. Replay protection is
bounded to retained entries, delayed packets after reconnect remain ambiguous,
and a disconnected USB cable prevents immediate physical release. These are
documented limitations, not guarantees hidden by a successful test result.
