# Wireless KVM implementation plan

The S3/Pro Micro design below explains the origins of the two-board path. Use the current protocol guide for pairing, frame authentication and retry behavior before changing the bridge or diagnosing duplicate input. [Wireless KVM guide](../../wireless-kvm.md) · [Wireless protocol v3](../../wireless-protocol-v3.md)

Goal: extend the existing LocalKVM project with S3 USB-host MJPEG capture and a
3.3 V / 8 MHz Pro Micro HID endpoint, preserving the original application.

Architecture: an additive `wireless_kvm` Python package reuses `kvm.keys` for US
and French typing. The old PC runs a headless stdio MCP adapter; authenticated
TLS requests retrieve fresh JPEGs and transmit full keyboard/relative-mouse
reports to the S3. The S3 forwards reports over CRC-protected UART to a Pro Micro.
No image decoding, OCR, browser or inference is needed on the bridge.

The existing Arduino/IDF 4.4 HID firmware cannot host usb_host_uvc 2.6.0 (IDF >=5).
Keep it intact and add a separately built ESP-IDF 5.5.3 capture-host profile.
Preserve the old provisioned configuration and binary in local recovery storage;
never automatically provision or flash the new profile. New firmware uses
authenticated HTTPS OTA with the original dual-slot partition layout.

Baseline: `backups/wireless-baseline-20261104`, 126 files with SHA-256 manifest.
This includes private configuration and credentials: local recovery only.
Existing suite: 1714 passed, 1 skipped, 32 subtests; pytest's global temporary
directory cleanup produced an unrelated permission error. Use a project-local
temporary directory for subsequent verification.

- [x] Inventory and recovery copy; verify existing suite.
- [x] Add portable UART framing/replay-state tests, then shared firmware code.
- [x] Add bridge tests for freshness, validation, layout, uncertain results,
      duplicate IDs, TLS configuration and stdio MCP lifecycle; implement.
- [x] Add Pro Micro reports/watchdog/recovery and compile for 8 MHz.
- [x] Add S3 UVC/PSRAM, TLS/UART gateway, status/metrics and OTA; compile.
- [x] Exercise synthetic end-to-end flow and resource/latency benchmark.
- [x] Document wiring, provisioning, startup, recovery and physical acceptance.
- [x] Run regression tests and inspect all changes against saved baseline.

Software validation is complete. Physical deployment, device/capture acceptance,
old-PC benchmarking and activation in the selected live MCP client remain pending
operator hardware access and the authorized data route. Do not equate this
checklist with a hardware-complete KVM.

Only synthetic screens and fake input endpoints are used during development.
No additional agent/provider dispatch, live target input, flashing or cloud route.
Hardware capabilities, capture compatibility, physical wiring and final MCP client
remain unverified. The user can choose the bridge OS; Python stdio is portable.
