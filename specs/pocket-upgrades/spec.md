# Pocket capability upgrades — 2026-11-15

Each capability has a different acceptance boundary. The icon candidate experiment was [retired](retired-icons-20261116.md), the [iOS declaration](ios-work.md) has synthetic coverage, and the [offline planner](offline-work.md) retains its execution gate. Use the linked records for the status of each slice.

**Scope update, 2026-11-16:** the optional V icon contact-sheet strategy was
removed at the operator's request after it failed to demonstrate a phone improvement.
The V design below is historical; do not restore it as unfinished work.
See [retirement evidence](retired-icons-20261116.md).

The operator requested orchestrated implementation of the five remaining capabilities
listed in the conversation: unattended reliability, visual targeting, Android
control, offline operation and iPhone control. This authorizes the development,
review, reversible installation and tests below. The prior explicit boundaries
still apply: no firmware flash before concrete operator review, no automatic
Android accessibility/pairing confirmation, no uncertain input replay, and no
new provider for private data. The existing Terra 6.1/medium profile stays primary.

## Outcomes and acceptance

### R — Capture reliability

The ESP does not intentionally power off when idle. The observed fault is a
capture stream that remains reported as streaming after successful frame
publication stops. Health must use monotonic time of the last valid, published
JPEG, not CRC changes, callbacks alone or a stream-open flag. A static or black
but fresh image is healthy. Existing 500 ms frame freshness semantics remain.

Expose stream-open state separately from usable/fresh video and report a specific
reason for no first frame, stale capture and disconnect. Prepare bounded recovery
owned by the camera task if the installed UVC API supports safe lifecycle handling.
Recovery must invalidate stale frame history without reusing frame identities,
never Resume or replay input, and never loop indefinitely. If recovery cannot be
made bounded or fails, report that physical power cycling is required. Do not claim
that software can restore removed electrical power.

Acceptance: synthetic native tests cover fresh identical frames, first-frame wait,
boundary age, failed publication, disconnect, resumed callbacks and bounded recovery.
Build the actual S3 firmware; prepare identity/rollback artifacts. Flash and real
stall/endurance acceptance remain separate operator steps.

### V — Visual targeting

Improve difficult small/nontext targets with locally generated bounded candidate
crops and Jev choice selection, while preserving none/multiple abstention,
original-frame coordinates, click-point verification and observation/epoch guards.
Prefer a one-image contact sheet if it avoids widening the shared Asker contract.
Do not relax confidence thresholds or change exact text/nth selection behavior.

Acceptance: synthetic extraction/mapping/abstention tests; comparison of baseline
and new path on ONE frozen frame per benchmark. Record accepted correct targets,
abstentions, wrong acceptances, request count and latency. Keep a new strategy
experimental unless measured evidence supports enabling it. No real input is needed.

### A — Android UI operation

Use the reviewed, app-only Phone Use client already installed. Prepare a verified
companion APK and a simple local readiness/pairing path. Same-phone operation can
use HTTPS loopback, subject to the app allowlist and Android background survival.
Operator chooses the target, grants Accessibility, compares all eight pairing
digits and approves on the phone. No ADB fallback or automatic protected-UI input.

Acceptance: package hashes, readiness without credentials in output, client tests,
then a user-selected harmless live task after pairing. Preparing a client or APK
does not establish live Android control.

### O — Offline operation

Use a separate local-only entry point and native llama.cpp runtime with a pinned,
licensed small GGUF. Start with Qwen2.5-0.5B-Instruct Q4_K_M (491400032 bytes),
revision 9217f5db79a29953eb74d5343926648285ec7e67, SHA256
74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db.
The phone had about 1.8 GB available RAM when inspected. Inventory found no existing
GGUF or llama runtime in its model/runtime folders. Larger PC vision assets do not
establish a usable phone offline model.

The first mode selects validated workflows/arguments with constrained output and
explicit abstention. Model output is never arbitrary shell or executable code.
Execution must use existing observation-bound control semantics and one controller
owner. No implicit online fallback, remote provider, new telemetry, or changes to
the primary Codex profile. Expose honest capability limits and a useful manual path
if the model does not meet accuracy/memory/latency gates.

Acceptance: pinned assets, local endpoint validation, strict output validation,
synthetic adversarial/ambiguous prompts, measured phone load/RSS/latency, no unexpected
network destinations. Aim for at least 90% correct selection on a published synthetic
catalog benchmark, zero out-of-catalog dispatch, no OOM and at least 512 MiB available
RAM. Label any unmet gate experimental; do not claim cloud-model parity.

### I — iPhone as a hardware target

Prefer the existing portable route: supported iPhone USB-C multiport adapter ->
HDMI capture input + Pro Micro USB HID + charging. The UVC capture USB host is the
ESP32-S3; the Android controller talks to it over Wi-Fi. Do not connect two USB
hosts together. This avoids making the development PC a runtime dependency.

Prepare an iPhone target profile and setup/acceptance guidance based on Apple
display, AssistiveTouch, accessory-unlock and keyboard support. Do not assume all
USB-C iPhones support display output or that PC absolute-pointer reports work on
iOS. Lightning HDMI adapters do not establish simultaneous USB data; a new BLE or
AirPlay backend would be a separate unverified extension. Do not copy upstream
GPL AirPlay firmware as though it were MIT.

Acceptance needs actual model/adapter information and hardware: concurrent image
and HID, orientation/letterboxing, pointer calibration, keyboard layout, drag/scroll,
Home mapping, release and reconnects. WDA/Windows bridging is an alternative only
if the hardware route cannot meet the user's devices; it is not the default.

## Coordination and completion

Root owns integration, device operations and reporting. Sol workers own disjoint
implementation files; Claude reviews hard design and important changes. Only one
HC helper runs at a time. Public research helpers may work independently; no helper
uses real hardware, secrets, private logs or another provider. Work in trusted
shadow clones, preserve pre-existing work, test behavior first and commit conventionally.

Each track is reported as implemented, synthetically verified, installed or hardware
accepted. A task is not complete merely because tests pass or a helper exits.
