# Redmi Dedicated Controller Implementation Plan

The setup approvals quoted below applied to the November 12 deployment. The November 23 validation exercised a candidate in temporary phone storage. Check the installed controller’s revision before choosing a packaging or deployment task. [Phone controller](../../phone-controller.md) · [Codex on the phone](../../codex-on-phone.md)

> **For agentic workers:** Use executing-plans inline. One agent owns hardware. The operator authorized the dedicated phone setup for the November 12 run.

**Goal:** Prepare the dedicated Redmi 21061119AG to run PocketAgent independently of Windows, preserving paused input and local OCR.

**Current direction (latest operator update, 2026-11-12):** the operator chose to proceed with native Termux on stock Android after reviewing Xiaomi's possible unlock wait: "lets just installtermux". This supersedes the earlier hold on Termux. Rooting and replacement-OS work are deferred. On that date the operator authorized direct phone setup and routine reversible installation for that run. Credentials remain off-limits and no additional model/data route is authorized.

**Architecture target:** Stock Android plus native Termux, the existing wireless Python engine and local CPU OCR. Verify packages and measure performance on the phone before claiming suitability or speed gains. No PRoot layer or replacement ROM is needed for this first deployment. Preserve the S3/Pro Micro firmware.

**Verified device:** Redmi 21061119AG, codename `selene`, ARM64, Android 12, MIUI `V13.0.16.0.SKUMIXM`, 4 GB physical RAM. The later ADB check found bootloader locked, verified boot green and OEM unlock permission enabled (`sys.oem_unlock_allowed=1`). OEM permission does not unlock the bootloader. A/B, dynamic partitions and Treble do not prove GSI compatibility.

## Deferred OS migration prerequisites

- [x] Verify actual identity, bootloader properties and the OEM unlocking UI without reading accounts or credentials.
- [x] Check official LineageOS/Ubuntu Touch support and primary sources for device-specific community ROMs and Linux ports; record findings in the linked research report.
- [x] Check Google's ARTEMIS repository. It is an automation stack, not an OS or a bootloader-unlock mechanism. No Artemis installation, global rule/config change or external model dispatch was performed.
- [ ] Select one exact ROM/build only after verifying device support, maintenance, required firmware/recovery and known networking/charging issues. Neither the old unofficial LineageOS 20 build nor the recent unofficial /e/OS candidate has cleared this gate.
- [ ] Stage a matching stock recovery route and verified artifacts before any wipe/flash. A generic ARM64 image or similarly named Redmi model is insufficient.
- [ ] Complete official Xiaomi unlock prerequisites. Account authentication/binding is operator-controlled. Xiaomi may impose a wait; only its tool establishes this phone's actual eligibility and wait. Successful unlocking erases user data.
- [ ] Present the concrete selected image and recovery procedure before the irreversible operation. No wipe, reboot to fastboot, unlock or flash has been performed.

## Setup evidence and continuation

Official GitHub Termux 0.118.3 ARM64 and Termux:Boot 0.8.1 are now installed and initialized, verified over ADB after the operator's manual installation. The APK hashes match upstream. Earlier USB installation attempts were refused by Android; no verification protection was disabled. The incomplete stock firmware download was stopped; no unlock or flash was attempted.

The controller is extracted into Termux's private `$HOME/pocket-agent`. Wireless ADB restored access after USB disconnected; all 105 payload hashes in the refreshed manifest passed on the phone. Use the current PC artifact in `artifacts/pocket-standalone`, not the older copy in Android Downloads. Windows ADB binary stdin corrupted compressed bytes; base64 transport with a phone SHA-256 check worked. Do not execute the controller from shared storage.

The corrected installer exited 0 on the phone. Python 3.14.10, NumPy 2.5.4,
Pillow 13.0.0, ONNX Runtime 1.31.1, OpenCV 5.1.0, pyclipper 1.4.0, Shapely
2.2.0, PyYAML 6.0.3 and RapidOCR 3.10.0 import successfully. CPU OCR reads all
six generated lines: first pass 3.517 s, median warm ROI 870.864 ms, median
unchanged-image cache 3.748 ms. Existing local model hashes match.

Both omitted test helpers are fixed in the source bundle; a regression verifies
local test-import dependencies. Android Python lacks `os.link`, so only physical
hard-link fixtures are skipped; simulated metadata still verifies refusal.
The full bundled phone suite passes 630 tests with 2 skips in 20.54 s. Targeted
Windows workflow tests pass 38 tests with 5 symlink-privilege skips; Ruff is clean.
Synthetic MCP on phone loopback returns six tools and 23 workflows, rejects a
missing bearer with HTTP 401, and starts paused with autonomy off and zero fake
device calls. The temporary listener stopped after verification. No real
controller service, hardware input, credential provisioning or private network
was enabled during those synthetic checks.

Later operator authorization explicitly covered completing the local setup and
using the saved S3 address. Credentials were transferred privately to the phone,
with mode 700 on the directory and 600 on the files; no values were exposed.
Real `accept safe` passed all six stages from the phone, including 5120 neutral
reports, cancellation, lease expiry, physical-release acknowledgement and frame
progression. The real loopback service is enabled under runit; foreground startup
and deliberate restart passed with autonomy off, paused state and zero actions.
The boot hook is installed. Termux/Boot have Android device-idle exemptions.
Automatic recovery after reboot/unlock and MIUI autostart are now verified.
Thirty-minute screen-off endurance, actuating acceptance and private Internet
access remain open. The official Tailscale 1.104.6 ARM64
binary is running online with client logging disabled under explicit approval.
The automatic-update probe needed an Android compatibility workaround, recorded
in the remote-access guide; daemon restart and authenticated local Host checks pass.

Latest continuation point: reconnect after the first reboot confirmed completed
Android boot but no runit/MCP process. Manual execution of the unchanged boot
hook restored the paused service. Both MIUI autostart switches were checked;
Termux's additional battery mode changed from recommended saver to verified
"No restrictions". After the second reboot and operator unlock, automatic startup
passed: phone uptime 323.64 s, service uptime 257 s, hook exit 0, six MCP tools,
23 workflows, unauthenticated HTTP 401, paused/autonomy-off/zero-actions state.
The original hook was restored byte for byte and temporary diagnostics removed.
Before-first-unlock startup remains unverified. The S3 address and local credential
transfer are already resolved and authorized; do not ask for those again.

Earlier UI inspection: MIUI rejected ordinary ADB key injection with `INJECT_EVENTS` permission errors. A temporary scrcpy 3.3.4 session with UHID keyboard, audio disabled and clipboard synchronization disabled navigated Developer options. That session ended with OEM permission off and was closed. The later ADB result above supersedes its OEM state. Do not repeat uncertain actions or change verification protections to force an installation.

Research and sources: [Redmi controller assessment](../../research/pocketagent-redmi-controller-20261112.md).

## Runtime tasks (native Termux selected)

- [x] Verify the single connected phone using selected system properties, memory/storage and battery status; do not inspect personal content.
- [x] Obtain official ARM64 Termux and matching Termux:Boot releases and verify upstream digests.
- [x] Install and initialize the selected runtime on the selected OS.
- [x] Install native Python/OCR dependencies using Termux package recipes. Verify imports and report actual versions; resolve only demonstrated compatibility issues.
- [x] Create an allowlisted transfer bundle from agent_kit, wireless_kvm, kvm and required workflow assets. Exclude private settings, credentials, runs, logs, caches and historical trees.
- [x] Launch synthetic MCP checks and verify tool inventory, workflow listing, review mode and paused startup without attaching to the S3.
- [x] Measure OCR using a generated image, preserving existing local model paths and avoiding downloads of replacement models.
- [x] Prepare an explicit foreground/operator launcher and supervised service recipe. Startup must stay paused; no uncertain workflow replay or silent resume. Installed and enabled; real restart verified.
- [ ] Verify the display-off process behavior and bounded clean restart; record first-unlock/reboot limitations separately.
- [x] Document exact installed state, proportional verification and remaining phone provisioning, lifecycle and remote-tunnel dependencies in the phone guide and standalone tasks.

## Approved Tailscale activation, 2026-11-12

The operator approved the Tailscale device/network metadata route with client logging
disabled. Use the existing userspace-daemon design and keep MCP on loopback.
The daemon is supervised by runit; account sign-in stays on the phone. The
remaining launcher wiring accepts one optional `ALLOW_HOST` and passes it as
one `--allow-host` argument. The existing Python HTTP validator remains the
authority for exact host syntax; shell expansion/evaluation stays prohibited.

- [x] Demonstrate the missing launcher argument with a synthetic shell test.
  RED: 10 failures, 1 pass; valid hosts rejected as unknown setting.
- [x] Add optional `ALLOW_HOST` to the strict env parser and launcher; verify
  default behavior, exact argument forwarding and refusal of unsafe env syntax.
  GREEN: 142 launcher/HTTP tests passed on the phone in 4.82 s; Ruff clean.
- [x] Install the verified launcher, then use the enrolled phone's exact tailnet
  address as the allowed host. Verify authentication and paused state again.
  Launcher/config originals backed up privately. Phone online, active logging
  opt-out verified, MCP restart and 200/401/403 local Host/auth probes passed.
  Tailscale also recovered after its own service restart without another sign-in.
- [ ] Verify access from a second enrolled device, including missing-bearer and
  invalid-Host refusal. Keep Windows-off acceptance separate until measured.

## Verification boundaries

No existing full firmware/repository test suite rerun is required for package installation. Any behavioral code change receives targeted tests. Phone checks use synthetic images and fake devices until explicit hardware handover. A local runnable runtime is distinct from Internet/ChatGPT connectivity and from a completed 24-72 hour endurance run.

