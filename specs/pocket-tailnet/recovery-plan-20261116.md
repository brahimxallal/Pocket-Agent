# Tailnet disconnect recovery implementation plan

Use the [implementation record](recovery-20261116.md) for host behavior and the [flash record](recovery-flash-20261116.md) for the installed image. A recovery test must preserve uncertainty about an input whose delivery was interrupted.

> **For agentic workers:** Use the executing-plans skill to implement these steps in order. Codex implements; Claude reviews the important design and final change.

**Goal:** Revoke the old control session when the existing running-sequence lease detects a lost controller, preserving explicit reconnect and read-only outcome retrieval.

**Architecture:** Keep Tailscale, the pinned MicroLink revision, pinned HTTPS and the existing hardware. Use the existing 2.5-second sequence lease; do not add an idle heartbeat that could interrupt long OCR/model work. Centralize expiry handling under the control mutex, retain the cancelled result, and prevent deferred cleanup from touching a replacement owner. An idle peer outage remains undetected without a session-wide liveness protocol; do not mark the broader loss requirement or hardware acceptance complete on the basis of this patch.

**Tech stack:** ESP-IDF C++, Python/pytest, native C++ fake-device tests, existing PlatformIO check profiles.

## Tasks

- [x] Compile the actual firmware lifecycle/HTTP functions into a fake-device harness. Reproduce a running tailnet sequence expiring while its old session remains active. Check player, GET and POST expiry paths, retained results, LAN isolation and reconnect races.
- [x] Add the smallest shared expiry/revocation operation. Every expiry path uses it; revocation is visible before the control mutex is released; no old input is resent. Keep 750/3000 ms frame bounds and the AVR 1500 ms watchdog unchanged.
- [x] Run native and Python regression suites, build the LAN and tailnet HD check images with synthetic provisioning, and obtain Claude's review. Address concrete findings and rerun affected checks.
- [x] Record verified software behavior and remaining deployment/acceptance work. Prepare a narrow Tailscale policy example with acceptance/denial tests using synthetic addresses and current official syntax; account policy is not verified merely by writing an example.
- [x] Copy reviewed source/test/docs changes into the live source tree while preserving existing work. Firmware flashing, real target input and hours-long hardware acceptance remain separate operator actions.

Results: [recovery report](recovery-20261116.md), [independent review](recovery-review-20261116.md). Final integrated regression suite: 316 passed. Both check builds succeeded. No deployment or live acceptance performed.

## Verification

The new harness must fail on the unmodified firmware because `control_active()` remains true after lease expiry, then pass after the fix. Existing `test_wireless_tailnet_native.py`, `test_wireless_tailnet_source.py`, `test_wireless_sequence_native.py`, `test_wireless_promicro_native.py`, `test_wireless_sequence.py` and phone transport/freshness tests must pass. Check builds are build-only, never uploads. Baseline: 209 existing native/bridge tests passed on 2026-11-16 before implementation.
