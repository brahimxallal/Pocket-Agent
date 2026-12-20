# Wireless absolute pointer

A negotiated absolute-pointer capability describes the active backend. Physical accuracy still depends on the capture geometry and target. Use the [firmware protocol](../../docs/wireless-protocol-v3.md) and [hardware acceptance guide](../../docs/hardware-acceptance.md) when interpreting capability reports.

Status: Phase B host implementation verified; T16 lead review and T17/T18 user
resource/physical acceptance pending. No device firmware build or hardware action.
Date: 2026-11-08. Feature directory: `specs/wireless-absolute-pointer`.

## Overview

Add explicit absolute movement and move-then-click to the wireless bridge/MCP
path: Python bridge -> capture ESP32-S3 -> UART -> Pro Micro USB HID. Normalized
coordinates address the target's absolute HID coordinate space. Existing relative
movement remains measured in HID counts, not screen pixels.

The lead's six design decisions are binding. Choose an explicit new UART opcode,
preserving version-2 relative packets byte for byte. Enable absolute tools only
after both firmware peers positively report compatible support. Add a
position-only Pro Micro report like the wired descriptor; the existing relative
report retains exclusive ownership of buttons and wheel.

## Scope and constraints

- Implementation scope: `firmware/wireless_common/wireless_wire.h`,
  `firmware/esp32s3_capture/src/main.cpp`, `firmware/promicro_hid/src/main.cpp`,
  `wireless_kvm/bridge.py`, and `wireless_kvm/mcp.py`, with the named wireless tests.
- Reference `firmware/esp32s3_hid/include/USBHIDAbsoluteMouse.h` and
  `kvm/drivers/pockethid.py` for behavior only; do not change the wired path.
- Non-goals: core REST API, compact MCP approvals, observation/epoch adapters,
  absolute drag tools, calibration/multi-monitor management, firmware deployment.
  The capture firmware's existing wireless HTTP interface is in scope.
- The original authoring task was restricted to this feature directory and
  `.specify/feature.json`. Subsequent assignments authorized Phase A T01..T07 and
  Phase B T08..T15 in the named source/tests. No other agents.
- No network, servers/services, firmware target builds, flashing, serial access,
  screen capture, real input or credential reads. Tests use in-memory fakes and
  native host executables only. Physical acceptance belongs to the user later.

## Functional requirements

| ID | Requirement and observable result |
| --- | --- |
| FR-01 | Existing version-2 `OPEN`, relative `REPORT`, `RELEASE`, framing, CRC and relative data semantics remain unchanged. Absolute data uses a distinct opcode; no relative payload can be interpreted as absolute. Golden packet and regression tests prove this. |
| FR-02 | Capability negotiation establishes capture support and Pro Micro support for the same absolute extension. Missing, malformed, unsupported, stale or failed evidence yields `absolute_mouse: false` and a clear reason. No optimistic default or automatic reconnect. |
| FR-03 | Unsupported peer combinations reject absolute operations without HID movement. Old capture/new Pro Micro and new capture/old Pro Micro retain existing relative behavior. An unsupported absolute call is explicit failure, never conversion to relative counts or a successful no-op. |
| FR-04 | Add bridge/MCP `move_absolute(x, y, request_id)` and `click_absolute(x, y, button?, request_id)`. Both axes are required finite JSON numbers in inclusive `[0, 1]`; reject booleans, strings, null, nonfinite values, unknown arguments and out-of-range numbers before input. Default button is left; right and middle are supported. |
| FR-05 | For accepted coordinates use `round(clamp(value, 0, 1) * 32767)`, matching the wired driver scaling. Since inputs outside the range are rejected, the clamp changes no accepted value. Endpoints map to 0/32767; midpoint 0.5 maps to 16384. X increases rightward, Y downward; exact OS/display mapping requires manual verification. |
| FR-06 | Pro Micro registers an additional absolute USB report before USB attachment, with X/Y logical range 0..32767 and position-only input. Buttons and wheel in that report are constant zero padding, as on the wired path. Existing keyboard/relative descriptors, report IDs and payloads remain compatible. |
| FR-07 | A pure absolute move submits exactly one position report and preserves existing held keyboard/buttons without reasserting expired holds. A click-at-point validates the whole operation first, then submits absolute move, relative-button press, relative-button release, in that order. Reject a click whose requested button is already held. Preserve other owned keys/buttons. |
| FR-08 | Each click step waits for matching successful acknowledgement before the next. Wrong/missing ACK, USB failure, cancellation or deadline stops later steps, retains a partial/unknown outcome and requires explicit reconnect for new input. No retries or automatic replay of position, press or click. ACK means USB submission, not target application success. |
| FR-09 | Retain duplicate suppression at request ID, wireless HTTP session/sequence and UART session/sequence/opcode/payload layers. An exact duplicate returns its retained success or failure without HID output; changed payload or operation at the same identifier is rejected. Do not evict existing bounded request history to permit replay. |
| FR-10 | Retain the 1,500 ms held-input watchdog, bounded UART drain, USB configuration/send-size checks, neutral recovery and session invalidation. Absolute movement must not bypass these checks. Recovery, release, reconnect and watchdog expiry emit no absolute position report and retain no coordinates for later replay. |
| FR-11 | Only positively negotiated support makes the two new tools available in `tools/list` and callable for new actions. Direct bridge calls also enforce capability. In unsupported/unknown states, existing relative tool names, arguments and availability remain unchanged. An outage observed by status or a command latches control inactive for both relative and absolute input: even after a transient offline condition clears, new input requires explicit reconnect. Status alone cannot restore the session. Status reports both peers' capability evidence and a reason when absolute input is disabled. |
| FR-12 | Validate absolute payload length, reserved bytes, integer bounds, byte order, CRC and operation before input. Keep ACK matching on UART session/sequence/op and HTTP sequence; extend typed absolute HTTP acknowledgement checks without changing legacy relative request bodies. |
| FR-13 | Keep implementation bounded and AVR-compatible: descriptor in flash, small fixed payloads, no retained absolute position or dynamic allocation in the new firmware path. Plan an explicit user-run flash/RAM budget check for both configured Pro Micro targets before hardware acceptance. Host compilation alone does not prove AVR fit. |

## User scenarios

1. **US-01, P1: capability and safe migration.** A controller connects to two
   upgraded peers, receives affirmative compatible capability evidence, then sees
   absolute tools. With either legacy peer, unsupported revision or USB/UART
   failure, it sees a reason and cannot send absolute input. Relative tools still
   use their existing contract when the relative session is usable.
2. **US-02, P1: move to a normalized point.** A connected controller requests
   `(0.25, 0.75)`. The bridge emits absolute integers `(8192, 24575)` and the USB
   endpoint sends one position-only report. Duplicate request retrieval causes no
   movement. Invalid coordinates cause no command transmission.
3. **US-03, P1: click at a point.** An authorized controller requests a right click
   at `(1, 0)`. Movement must be acknowledged before button press, and press before
   release. Release never contains position. A lost ACK after movement stops the
   click, reports the acknowledged prefix and does not retry under the same ID.
4. **US-04, P1: interruption and recovery.** After an absolute move or partial
   click, release, watchdog expiry, USB disconnect/recovery and a new session only
   clear held input. None restores the last point, re-presses a button or resumes
   a pending click. Legacy keyboard, wheel and relative motion tests still pass.

## Success criteria and acceptance evidence

| ID | Acceptance evidence |
| --- | --- |
| SC-01 | `tests/wireless_uart.cpp`: golden legacy/new packets; exact big-endian coordinate encoding; bounds/reserved bytes; CRC/version/opcode rejection; duplicate/collision handling and old-peer rejection with no input. |
| SC-02 | `tests/wireless_promicro.cpp` plus `tests/test_wireless_promicro_native.py`: actual descriptor byte semantics, report IDs/lengths, little-endian HID positions, pre-attach registration, USB short/error returns, matched ACKs, no absolute replay across release/watchdog/recovery/open and retained failure on duplicate. |
| SC-03 | `tests/test_wireless.py`: two-peer capability matrix, normalized conversion, all invalid input classes, exact move/press/release order, ACK mismatch/loss at every step, cancellation, deduplication, tool discovery/call gating, and unchanged relative behavior. Tests use in-memory devices, not TLS servers. |
| SC-04 | Capture validation and dispatch, typed sequence collision detection, capability invalidation and ACK matching have host-testable coverage of the production logic. Fake-device assertions alone must not be described as capture-firmware verification. |
| SC-05 | User later records flash and static RAM sizes for `promicro8` and `promicro16`, with bootloader allowance and runtime RAM headroom, then verifies enumeration, target coordinate mapping, click ordering, mixed peers and release safety on authorized hardware. Until then, memory fit and physical mapping remain unverified. |

## Assumptions and review boundary

The explicit opcode option satisfies the requested protocol migration; a wholesale
version bump is unnecessary. Tool names and the capability wire layout are concrete
defaults detailed in `plan.md`. Strict range rejection is the wireless API policy;
accepted-value scaling matches the wired driver. No disagreement with the lead's
decisions. The lead reviews these artifacts before implementation begins.
