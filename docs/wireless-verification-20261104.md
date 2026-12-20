# Wireless KVM verification — 2026-11-04

Historical checkpoint. The 2026-11-05 wiring uses S3 RX GPIO1 through a 1 kΩ /
2 kΩ divider from the 5 V Pro Micro TX, and S3 TX GPIO2 to Pro Micro RX.
Current HD results and build instructions are in [D7 capture](d7-hd-experiment.md)
and [wireless wiring](wireless-kvm.md).

Implementation is additive in LocalKVM-Agent. The original app, firmware, command
map, runtime configuration and private credentials retain their baseline hashes.
Only the original README and `.gitignore` changed. The 126-file private recovery
copy's manifest was verified. No Git repository was present, and no commit/reset
was performed. No hardware was flashed, no real target screenshot was captured,
and no live target input was issued.

## Delivered

- S3 ESP-IDF USB-host capture profile with pinned UVC component, bounded PSRAM
  MJPEG buffering, fresh-frame HTTPS endpoint, format/status counters, encrypted
  authenticated control, UART forwarding, Wi-Fi recovery, physical stop and OTA.
- 3.3 V / 8 MHz Pro Micro firmware with raw keyboard/relative-mouse HID reports,
  CRC/session/sequence framing, duplicate suppression, neutral recovery and timeout.
- Standard-library Python bridge reusing the original US/French keyboard mapper;
  stdio MCP for both 2026 per-request metadata and older initialization clients.
- Local provisioning, generated client configurations, Windows/Linux launchers,
  video-measurement command and [setup/recovery/acceptance guide](wireless-kvm.md).

## Verified software

| Check | Result | Scope |
| --- | --- | --- |
| Baseline Python suite | 1714 passed, 1 skipped, 32 subtests | Before implementation; global pytest temp cleanup permission warning |
| Final complete suite | 1749 passed, 1 skipped, 32 subtests | Project-local temp directory; 53.22 seconds, no failing tests |
| Ruff | Passed | Added Python implementation, tests, fixture and benchmark |
| Original S3 HID build | Passed | Temporary public-source copy without private header; original untouched |
| Pro Micro AVR build | Passed | 7094 bytes flash, 435 bytes static RAM; correct 8 MHz board |
| S3 full link-check profile | Passed | 1,005,801 bytes flash, 43,084 bytes static RAM; synthetic invalid credentials, NOT deployable |
| Native firmware contracts | Passed | CRC/parser/replay plus actual Pro Micro loop with fake USB/UART |
| TLS/stdio integration | Passed | Actual subprocess, synthetic JPEG, token/CA rejection, uncertain ACK, restart and freshness |
| Original partition offsets | Matched | Compared new table to installed baseline Arduino table; NOT device readback |

The S3 unprovisioned build also compiled successfully. Its networking/control is
disabled, so full link coverage was separately tested with the Check profile.
Static RAM figures exclude runtime allocations, PSRAM frame buffers and TLS.
Firmware compilation does not demonstrate capture, USB HID, UART or OTA operation.

## Synthetic runtime measurement

The machine-readable final measurement is
[wireless-synthetic-benchmark-20261104.json](wireless-synthetic-benchmark-20261104.json).
It runs a real headless MCP subprocess against a loopback TLS simulator, with a
fixed 1280×720, 28,216-byte JPEG and a simulated 10 FPS producer. It exercises
modern MCP discovery, twenty simulated relative-input acknowledgements and a
two-minute screenshot run. No model or hardware participates.

Final MCP 2026-07-28 run: 120.09 seconds, 1041 fresh frames, **8.668 FPS**, zero
errors; peak RSS **23,330,816 bytes (22.25 MiB)** and **1.68% of one CPU core**.
RSS increased by approximately 104 KiB between first and final samples. Median
video request time was 62 ms, p95 110 ms; maximum frame-age upper bound was
392 ms. Twenty synthetic relative-input commands had median 15.5 ms and maximum
328 ms acknowledgement time. Firmware compilation and regression testing were
running concurrently on the development PC during this measurement.

The benchmark measures the real Python interpreter, not Windows' venv redirector.
Video request latency includes waiting for the producer's next 100 ms frame;
it is not HID latency. Command timings are fake-endpoint TLS round trips, not
UART or target-application timing. These figures do not establish performance on
the old PC, with realistic capture frames, or across Wi-Fi.

## Not yet verified

The list below records open items on November 4. Subsequent November 12 runs on the Redmi and real
boards covered French typing, pointer delivery and a scratch-editor sequence. Match any acceptance
claim to its dated target and transport. [Later hardware results](hardware-acceptance.md)

- Physical S3/Pro Micro identification and UART wiring; only COM1 was enumerated
  on this development host during inspection.
- The actual capture dongle's full-speed MJPEG compatibility and sustainable
  formats; 720p at 7–10 FPS remains a target.
- Real USB keyboard/mouse delivery, French layout, pointer behavior and nominal
  1500 ms watchdog release timing (including suspend/disconnect conditions).
- Wi-Fi/USB loss, reboot, cable/power behavior and OTA recovery on the boards.
- Sustained CPU/RAM and video performance on the unspecified low-resource old PC.
- Actual MCP host UI/Inspector adoption and an approved real-screen data route.
  Saved local Codex stdio configuration was inspected; it was not replaced or
  treated as evidence of an active connection. Generated configs remain disabled.

## Exact next physical steps

1. Identify/connect the S3 programming interface and save a known-good provisioned
   firmware/full-flash recovery image and actual partition table before changing
   its working application. Confirm physical reset/bootloader access.
2. Verify 3.3 V / 8 MHz Pro Micro, then wire GPIO1 → RXI/0, GPIO2 ← TXO/1 and
   common GND. Connect its USB to the target. Check the S3 OTG VBUS power path
   before attaching the capture to native USB. Target HDMI feeds that capture.
3. Reserve the S3 LAN address and provision locally using the guide. Select the
   old-PC OS/client deployment; no AI inference environment is required.
4. Deploy only after the recovery gate, start with 640×480 MJPEG, and run the
   video measurement and explicit HID acceptance sequence in the guide. Attempt
   720p only after descriptor and stream evidence supports it.

No new live service, tunnel, cloud connection or automatic firmware upload was
enabled. The remaining boundary is physical acceptance and deployment, not a
claim that a compiled binary already works with the untested hardware.

Scratch cleanup was attempted after validation, but the execution policy rejected
the recursive removal command without a more specific reason. Generated synthetic
test/build staging directories and verification logs remain in ignored `.tmp`;
the private recovery baseline was never targeted for deletion.
