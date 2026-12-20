# Pocket upgrades implementation plan

Check the slice records before assigning new work. The [icon retirement](retired-icons-20261116.md), [capture deployment](firmware-release.md) and [offline execution gate](offline-work.md) reached different outcomes after the initial plan.

Root integrates and tests; each worker has an explicit file boundary. Implementation
is authorized by the operator's request to carry out the five listed upgrades. This plan
does not authorize firmware flashing or protected phone permission confirmation.

## R: capture health, then a separate recovery experiment

Architecture evidence is saved at adjacent Herdr research/pocket-upgrades-design-20261115.txt.
The installed UVC 2.6.0 close path can free in-flight transfers if the interface is
wedged. The known D7 failure also loses EP0 control. Therefore production work is
truthful health, invalidation and explicit power-cycle guidance. A port reset is
not a proven fix and is not part of the first production build.

Files: new firmware/esp32s3_capture/src/capture_health.h; video.cpp/.h;
d7_trial.cpp/.h; main.cpp; firmware/wireless_common/wireless_wire.h;
agent_kit/wireless_client.py; wireless_kvm/accept.py; native/fake tests and protocol docs.

1. Add pure C++ tests for timestamp-driven no-device/waiting/fresh/late/stalled/
   reconfiguring/power-cycle-required states. Age <=500 ms is fresh; 5 s marks stall,
   30 s marks power-cycle-required; resumed publication returns fresh. Static content
   is never a stall input. Run the new test and record its expected failure.
2. Implement the pure state classifier/supervisor. Keep it free of ESP/USB calls.
3. Test FrameHistory clearing with monotonic IDs, zero stable/interval after clear.
   Implement clear without allowing ID reuse.
4. Test and integrate per-stream capture epochs, stale-callback rejection and
   source invalidation. Preserve existing snapshot freshness/settle semantics.
5. Make status distinguish stream_open from usable streaming, with cause/age/epoch.
   Bound JSON output. Replace D7 task parking with a supervised, pending-mode-aware
   loop so health is observable during normal operation and reconfiguration.
6. Test host pause/new epoch on capture change; old firmware without the field
   remains compatible. Expose health in acceptance summaries, never auto Resume.
7. Run focused native/host tests and Ruff. Root independently reviews/builds default
   and D7 environments, verifies binaries/rollback, then asks only for the flash step.

## V: optional local icon candidates

Files: new agent_kit/icon_candidates.py; vision.py; jev_types.py; engine.py;
startup/phone launcher forwarding; jev_eval.py; synthetic tests.

1. Generate at most eight deterministic contour/component candidates in the existing
   small-target refinement window. Exclude overlapping OCR text, clip, merge/NMS and
   sort deterministically. Missing OpenCV or no useful candidates falls back unchanged.
2. Render a padded contact sheet with numbered labels outside crop pixels, min image
   side 280 px and max 1568 px. Keep original pixel boxes in a local ID table.
3. Replace only the optional small-box refinement with a Choice: none, several,
   candidate IDs. Require >=0.85 selected probability and unchanged ambiguity and
   point verification checks. Never trust model-returned coordinates.
4. Test source immutability, mapping, abstention, thresholds, fallback, regions,
   request accounting and unchanged exact/nth text behavior. Keep flag off by default.
5. Benchmark baseline/new strategy on one synthetic/frozen frame; enable only after
   no wrong acceptances and a useful measured improvement. Root owns all Jev requests.

## O: small local planner

1. Install native Termux llama-cpp 1.0.0 with no unrelated package upgrades and the
   pinned GGUF from spec.md. Check required local-only flags in the actual binary.
2. Start a temporary loopback-only inference process with explicit local model,
   --offline, --no-agent, --no-ui and no logging. Use a small context, one slot and
   two CPU threads. Stop this owned process after each benchmark.
3. Establish model feasibility using synthetic intent/schema prompts and memory,
   load-time and latency measurements before designing automatic dispatch.
4. Implement a separate planner module/CLI with a fixed validated workflow catalog,
   strict schemas, bounded text, explicit abstention, no remote URL/proxy/redirect,
   and no generated code execution. Test malformed/out-of-catalog responses first.
5. Integrate execution through existing observation/epoch/Pause contracts with one
   controller owner. Keep the online profile unchanged. Benchmark gates in spec.md
   determine whether the installed mode is usable or labelled experimental.

## A and I: device-specific enablement

1. Download the official PhoneUse companion release, verify its published hash and
   prepare readiness/setup instructions. Await actual target choice for installation.
2. Use the existing pinned app-only client; pairing and Android permissions remain
   physical operator actions. Acceptance follows only after a live connection.
3. Add a tested iOS target declaration where the engine/launcher enumerate supported
   target OSes, without changing this Windows target's current setting. Document
   compatible USB-C HDMI+USB-data+PD topology with S3 as capture host.
4. Keep all iPhone coordinate/pointer behavior unverified until actual HID and image
   acceptance. Do not add a WDA server, BLE firmware or AirPlay route speculatively.

## Integration

Use the live Python interpreter with -B, pytest tests -q -p no:cacheprovider and
a fresh explicit --basetemp outside application paths. Ruff covers agent_kit,
wireless_kvm, kvm, tests and examples. Review important changes independently.
Commit focused slices, push only local shadow.git, back up changed live files,
verify normalized live diff empty, run affected live/native phone tests and keep
the handoff and tasks current. Preserve old work and never use test success as
evidence of real hardware acceptance.
