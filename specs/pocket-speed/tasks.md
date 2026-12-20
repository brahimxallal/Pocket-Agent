# Pocket Agent speed tasks

The outstanding Fedora typing and capture checks below need their stated environments. The later [unified validation record](../../PROJECT_RECONCILIATION.md) adds simulator and native phone evidence with separate denominators. The [hardware acceptance procedure](../../docs/hardware-acceptance.md) describes the distinct device gates.

Record the exact command and real result under each task when it is done.
RED means add the tests and see them fail for the missing behavior; GREEN means
implement and rerun. Nobody but the lead commits.

## Lead

- [x] L01 Read the project documents, firmware and transport; identify costs.
- [x] L02 Snapshot the live project as `live-20261112`; baseline 3509 passed,
  1 skipped, 260 subtests in 103.90 s from the clone.
- [x] L03 Spec, plan, reference `sequence_wire.py`, vectors and 52 reference
  tests (`tests/test_sequence_wire.py`: 52 passed; Ruff clean).
- [x] L04 Review and merge each track; cross-track integration tests.
- [x] L05 Full suite, Ruff, ESP-IDF `-Check` build, Pro Micro builds.
- [x] L06 Independent Codex review of the input-control changes; fix findings.
- [x] L07 Constitution 1.2.0, AGENTS.md, README and guides; research record.
- [x] L08 Apply to the live project from repository blobs with a backup.

### Lead close-out, checked on 2026-11-12 (second session)

The boxes above were left open when the work was integrated. Evidence read back
on 2026-11-12 at 16:50 and after:

- L04, L06: branch `pocket-speed` contains the merges of all five tracks, R04 and
  the review fixes X01 (`4b635c2`); head `3d06ffd` before the documentation sync.
- L05: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests -q -p no:cacheprovider --basetemp=.pt-tmp --tb=line`
  on branch `pocket-standalone` (this work plus 31 new HTTP transport tests):
  `4280 passed, 6 skipped, 260 subtests passed in 124.87s`. That closes the
  full-suite gate that E07 and X01 left open; R04 had removed its cause. The
  firmware builds are recorded under "Operator-authorized deployment" below.
- L07: constitution 1.2.0, AGENTS.md, README and the guides are in the tree.
- L08: every tracked file of the live project equals its `pocket-speed` blob,
  apart from three later documentation records, now committed as `f23c871`. The
  replaced originals are in `backup-before-apply-pocket-speed-2026-11-12`.

The next phase is `specs/pocket-standalone`.

## Track W: firmware (`pk-wire`)

- [x] W01 RED/GREEN `sequence.h` validator: every line of
  `tests/conformance/sequence_vectors.txt` through the native harness.
  - Command (RED and GREEN): `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  - RED: `1 failed in 0.83s`; compiled harness ran all 34 vectors, all failed against the unimplemented validator. GREEN: `1 passed in 0.75s`; all 34 vectors agree.
- [x] W02 RED/GREEN player state machine with injected send, clock, sleep and
  cancel: per-step gates, delays, stop at first failure, neutral release on
  abort, retained result, duplicate POST, busy, cancel.
  - Command (RED and GREEN): `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  - RED: `7 failed, 1 passed in 1.12s`, missing player acceptance. GREEN: `8 passed in 1.04s`. Covers all gates, ACK-relative delay slices, failure/failed release, cancellation, duplicates/collisions, retained result and zero delay. An initial RED run hit Windows CRT assertion-dialog timeouts (`7 failed, 1 passed in 36.50s`); changed harness assertions to ordinary caught failures, then obtained the valid RED above.
- [x] W03 RED/GREEN UART exchange policy as a testable function: one identical
  retransmission after 60 ms, 250 ms budget, never a new sequence number.
  - Command (RED and GREEN): `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  - RED: `4 failed, 8 passed in 1.16s`, missing retry/ACK/budget behavior. GREEN: `12 passed in 1.17s`; includes byte-identical retry at 60 ms, 250 ms expiry, stale/wrong ACK rejection, late matching ACK, negative ACK and the 40 ms no-retry probe.
- [x] W04 Wire the endpoints in `main.cpp` (`/sequence` POST and GET, features
  in `/status`, TCP_NODELAY on every request, RX threshold, baud probe).
  - Streaming-validator RED/GREEN command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py -q -p no:cacheprovider --basetemp=.pt-tmp`; RED `1 failed, 11 passed in 1.18s`, GREEN `12 passed in 1.12s`. Every vector is also fed bytewise; this keeps duplicate POSTs from overwriting a playing body.
  - Regression command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py tests/test_sequence_wire.py tests/test_wireless_promicro_native.py tests/test_wireless.py -q -p no:cacheprovider --basetemp=.pt-tmp`; `332 passed in 4.53s`. Added validation-order, maximum-count and CRLF-vector coverage.
  - Main wiring source-reviewed only; ESP-IDF build is reserved for the lead. Frame accessors/routes are completed by W05. Ownership-table discrepancy: lead note 4 explicitly authorizes the sole `settings.h` addition, `WK_UART_FAST_BAUD` under `#ifndef`; no other defaults/provisioning changed.
- [x] W05 Frame metadata in `video.cpp` (`X-Frame-Crc`, `X-Frame-Stable`,
  `X-Input-Age-Ms`, `min_input_age_ms`, `GET /frames`).
  - RED command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py -q -p no:cacheprovider --basetemp=.pt-tmp`; `1 failed, 13 passed in 1.29s` for missing metadata history.
  - GREEN/regression command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py tests/test_sequence_wire.py tests/test_wireless_promicro_native.py tests/test_wireless.py -q -p no:cacheprovider --basetemp=.pt-tmp`; `333 passed in 4.75s`. Covers ring rollover, consecutive CRC/size stability, frame interval and exact input-time barrier boundaries.
  - Frame history helpers are additive in `wireless_wire.h`; `video.cpp` computes ROM CRC after copy and valid geometry, publishes metadata under the video mutex, and reads input time atomically. ESP-IDF/real video remains unverified here.
- [x] W06 Pro Micro `WK_UART_BAUD` and the two `_fast` environments; existing
  harness cases unchanged and green.
  - Command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_promicro_native.py tests/test_wireless_sequence_native.py -q -p no:cacheprovider --basetemp=.pt-tmp`. Initial fast-build run: `27 failed, 43 passed in 4.34s`; the fake Serial.begin hard-coded 38400. Made its expected baud configurable and parametrized compilation; all 28 existing protocol cases are unchanged. GREEN: `70 passed in 4.43s`.
  - To verify the new tests actually detect the missing feature, temporarily restored the original hard-coded firmware baud and ran `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_promicro_native.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=no`: `27 failed, 29 passed in 2.94s` (expected fast-baud mismatch). Restored the macro implementation and reran the combined command: `70 passed in 4.26s`. No AVR toolchain build attempted; native builds exercise default and fast defines with synthetic UART/USB.
- [x] W07 `docs/wireless-protocol-v3.md`: endpoints, limits, failure meanings,
  flashing order and rollback. No upload commands are run.
  - Source-reviewed operator guide against Part A, the reference wire layout and implementation. Documents S3 HTTPS OTA first, optional USB-only Pro Micro fast update, reverse rollback order, feature discovery, all result states and input-age semantics. No upload or live operation.
  - Commands: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check tests/test_wireless_sequence_native.py tests/test_wireless_promicro_native.py` -> `All checks passed!`; `git diff --check` -> exit 0, no output.

- [x] W08 Lead-review fixes F1-F4: retained duplicate before readiness/capability gates; persistent confirmed baud with shared probe-open/release recovery; static status buffers; expected probes excluded from failure counts.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> `6 failed, 14 passed in 2.02s` (missing retained-access and baud policy).
  - GREEN: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py tests/test_wireless_promicro_native.py tests/test_sequence_wire.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> `128 passed in 4.61s`.
  - Lead reports prior W01-W07 deployed-configuration ESP-IDF check compiled/linked without warnings in main/video/sequence (1,036,825 bytes). New changes still require the lead build.
  - Additional W08 case distinguishes an acknowledged USB error from an expected baud timeout: native sequence command with `--tb=short` -> RED `1 failed, 20 passed in 1.41s`; the combined W11 regression command after the fix -> `140 passed in 5.15s`. A matched error confirms the baud, counts as a real failure and does not trigger the wrong-baud fallback.
- [x] W09 Pure network plan, clock/event transitions and validation with native tests.
  - RED/GREEN command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_netplan_native.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`. RED: `7 failed in 0.83s`; GREEN: `7 passed in 0.73s`. Covers ordered 12 s attempts, continuous 45 s offline timer, 60 s AP grace, flapping, scan success/timeout, explicit selection, empty networks, 64-bit clocks, compile-policy disable, credential bounds and bounded ordered storage.
- [x] W10 ESP-IDF station/AP lifecycle, NVS storage and compile-out integration.
  - Lead explicitly authorized the one-line manifest addition: added `"netsetup.cpp"` to SRCS in `firmware/esp32s3_capture/src/CMakeLists.txt`, preserving its existing line endings. Verified exactly one manifest line changed; `git diff --check` passed. Lead will build setup enabled and `-DWK_SETUP_AP=0`; no build or commit performed here.
  - Native command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_netplan_native.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`. Persistence/token RED `1 failed, 7 passed in 0.81s` -> GREEN `8 passed in 0.79s`. AP-start-failure scheduling RED `1 failed, 8 passed in 0.82s`.
  - Combined GREEN command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_netplan_native.py tests/test_wireless_sequence_native.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> `29 passed in 2.19s`. ESP-IDF layer remains unbuilt here.
- [x] W11 AP-interface-only setup HTTP form, save/forget/state and bounded input handling.
  - RED command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_netplan_native.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> `2 failed, 9 passed in 0.91s`; GREEN same command -> `11 passed in 0.92s`. Tests percent decoding, duplicate/unknown fields, NUL/control rejection, full credential bounds, HTML/JSON escaping, overflow and local AP address matching.
  - Combined regression: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_netplan_native.py tests/test_wireless_sequence_native.py tests/test_sequence_wire.py tests/test_wireless_promicro_native.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> `139 passed in 5.16s`.
- [x] W12 Operator setup/recovery documentation and final verification.
  - Documented AP setup, SHA-256 passphrase formula/local host command, compiled/stored network behavior, AP-only HTTP endpoints, pinning when the station IP changes, physical provisioned-image recovery, and the W08 retry/baud corrections. No token command was run and no credential file was read.
  - Final command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_netplan_native.py tests/test_wireless_sequence_native.py tests/test_sequence_wire.py tests/test_wireless_promicro_native.py tests/test_wireless.py tests/test_wireless_agent.py tests/test_wireless_tls.py tests/test_wireless_frames_benchmark.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> `431 passed in 17.11s`.
  - Ruff: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check tests/test_wireless_netplan_native.py tests/test_wireless_sequence_native.py tests/test_wireless_promicro_native.py` -> `All checks passed!`. `git diff --check` -> exit 0. Existing CRLF retained; new setup files have no trailing whitespace.
  - New handlers reviewed for stack use: status and setup HTML large buffers are static; setup input is at most 512 bytes, state JSON 320 bytes, frame metadata 1400 bytes. Ordered Wi-Fi events preserve transient connections for the offline timer.
  - W10 completed after the lead authorized the one-line CMake source-list addition. All W08-W12 tasks are checked. Lead will build both setup enabled and `-DWK_SETUP_AP=0`, and perform any separately authorized hardware checks.

### Track W final verification (2026-11-12)

- Command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py tests/test_sequence_wire.py tests/test_wireless_promicro_native.py tests/test_wireless.py tests/test_wireless_agent.py tests/test_wireless_tls.py tests/test_wireless_frames_benchmark.py -q -p no:cacheprovider --basetemp=.pt-tmp`. First broad run: `413 passed in 15.39s`. Final run after aligning all input-age response fields to time since ACK (frame qualification still uses completion time): `413 passed in 15.25s`.
- Ruff command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check tests/test_wireless_sequence_native.py tests/test_wireless_promicro_native.py` -> `All checks passed!`.
- `git diff --check` clean. `git ls-files --eol` confirms all 10 modified existing files retain checkout CRLF (`core.autocrlf=true`; repository blobs use LF). New files use LF.
- Cleanup target resolved inside this workspace; command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"`.
- Lead still must run ESP-IDF 5.5.3 `-Check` and AVR builds, review integration, and perform any separately authorized hardware acceptance. No commit, upload, app/controller/server, real screen capture or input was performed.

## Track H: host transport (`pk-host`)

- [x] H01 RED/GREEN `timeline.py` steps, compiler state and the three profiles.
- [x] H02 RED/GREEN rollover typing rules, layout prevalidation, keepalives.
- [x] H03 RED/GREEN human typing and pointer generators, seeded.
- [x] H04 RED/GREEN `tests/wireless_fake_v3.py` implementing Part A.
- [x] H05 RED/GREEN `Bridge.features`, `run_steps` over `/sequence` with
  chunking, polling, cancellation and deadline.
- [x] H06 RED/GREEN per-report fallback for firmware without features.
- [x] H07 RED/GREEN exactly-once identical resend; idle socket kept; keepalive
  and immediate-ACK options best effort.
- [x] H08 RED/GREEN `frame_meta` and the `min_input_age_ms` barrier with the
  legacy two-frame fallback and the 1500 ms shortcut.
- [x] H09 Synthetic benchmark of requests and reports for T1, T2 and T6.
- [x] H10 Lead review follow-ups: device progress waits, neutral chunk splits, link compensation, certificate pinning, TLS contract and unstubbed regression.

### H01 evidence

- RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_timeline.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> 1 collection error: implementation module `wireless_kvm.timeline` absent; pytest itself ran.
- GREEN: same command -> **12 passed in 0.09s**.

### H02 evidence

- RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_timeline.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **13 failed, 12 passed in 0.31s** (missing text compilation and unbounded waits).
- GREEN: same command -> **25 passed in 0.13s**. Layout event decoder covers shifted keys, French dead keys/AltGr, `ll`, `aA`; robotic counts and held keepalives checked.

### H03 evidence (timeline ready for early merge)

- RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_timeline.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **3 failed, 26 passed in 0.39s** (seed ignored, no modifier lead/lag, direct human pointer).
- GREEN: same command -> **29 passed in 0.17s**.
- `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check wireless_kvm/timeline.py tests/test_timeline.py` -> **All checks passed!**
- Pure generator: isolated Random(seed), clipped log-normal key timings, modifier lead/lag, Fitts duration, minimum-jerk Bezier path and seeded optional overshoot; all reports validated, no I/O.

### H04 evidence

- RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> 1 collection error: new fake module absent (pytest ran).
- GREEN: same command -> **38 passed in 0.19s**. Reference rejection vectors, retained result, duplicate, busy, shared command counter, failed step, release cancellation, lost response and injected-clock frame barrier covered.

### H05 evidence

- RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **11 failed, 38 passed in 0.46s** (features/run_steps absent).
- GREEN: same command -> **49 passed in 0.26s**. Chunk limits, nominal wait choice, cancellable local waits, polling, deadline, completed-count recovery, invalid ACKs, history/collision and compiler final-state bookkeeping covered.
- Regression: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py tests/test_wireless_agent.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **280 passed in 3.97s**.
- Test corrections before GREEN: tail chunks that fit 250ms use a waiting POST; virtual deadline reduced to 50ms so the scripted 100ms polling path actually crosses it.

### H06 evidence

- RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **5 failed, 49 passed in 0.62s** (legacy feature path refused).
- GREEN/regression: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py tests/test_wireless.py tests/test_wireless_agent.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **334 passed in 3.77s**. Each profile emits identical reports on legacy transport, waits locally, checks absolute capability once, and stops/release on unknown or cancellation.

### H07 evidence

- RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **16 failed, 58 passed in 1.17s** (identical resend, idle reuse, sequence GET reuse and socket options absent).
- GREEN: same command -> **74 passed in 0.47s**. OSError/HTTPException during send/headers/body each resend once, identical bytes, HTTP status never resent, second failure stops, seq advances once and peer reports execute once. Socket options tested with fake sockets and a stub Windows ioctl adapter; no real WSAIoctl.

### H08 evidence

- RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **8 failed, 74 passed in 0.68s** (frame_meta/barrier absent, metadata unchecked).
- GREEN/regression: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py tests/test_wireless.py tests/test_wireless_agent.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **362 passed in 3.91s**.
- `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check wireless_kvm/timeline.py wireless_kvm/bridge.py tests/test_timeline.py tests/wireless_fake_v3.py tests/test_wireless_sequence.py` -> **All checks passed!**
- Compatibility interpretation: explicit min_input_age_ms selects the new barrier; None preserves legacy Bridge.screenshot's one-frame primitive because WirelessAgentClient already discards its own first frame. Legacy explicit barriers discard twice unless last acknowledged input >=1500ms old. New firmware fetches once and includes CRC/stability. Request metrics include actual Device resend attempts.

### H09 evidence

- RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **1 failed, 82 passed in 0.57s** (benchmark module absent).
- GREEN: same command -> **83 passed in 0.57s**.
- `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B tests/benchmark_wireless_sequence.py` -> exit 0; JSON has all 12 acknowledged rows. (Requests/reports): robotic typing v3 3/101, legacy 101/101; normal 3/200, 200/200; human 12/206, 206/206. Every profile click: v3 1/3, legacy 4/3 (includes one capability status). Counts only, virtual clock, seed 19; no hardware latency claim.
- `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check wireless_kvm/timeline.py wireless_kvm/bridge.py tests/test_timeline.py tests/wireless_fake_v3.py tests/test_wireless_sequence.py tests/benchmark_wireless_sequence.py` -> **All checks passed!**

### Final review follow-up

- RED/GREEN retained-result and cancellation count edge cases: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **2 failed, 85 passed in 0.69s**, then **87 passed in 0.58s**. A cancellation just between chunks previously double-counted the retained chunk; historical absolute requests now return before current-state validation.
- Extended lost-response fake to /command, with end-to-end Device/Bridge identical resend and actual request-count assertion for both transports: same command -> **1 failed, 88 passed in 0.66s**, then **89 passed in 0.58s**. Windows ioctl adapter tested using an injected DLL function and fake socket.
- Earlier affected-suite command `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_timeline.py tests/test_wireless_sequence.py tests/test_sequence_wire.py tests/test_wireless.py tests/test_wireless_agent.py tests/test_wireless_frames_benchmark.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **450 passed in 4.37s** before the final two added tests. This existing agent suite includes a loopback TLS test; its initial run reached the real Windows socket helper. Subsequent aggregate/TLS verification explicitly stubs that helper to comply with the no-real-WSAIoctl rule.

### Historical H01-H09 verification and ownership blocker (resolved by H10)

**Historical result before H10: Track H implementation H01-H09 was green; final regression gate was OPEN.** No commit. Only assigned files plus this task record changed. Stopped implementation when verification proved an unowned TLS test must change.

- Final aggregate (Windows ACK API runs only with the injected fake socket/DLL test):
  ```powershell
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c 'import pytest; import wireless_kvm.bridge as b; ack = b._windows_immediate_ack; b._windows_immediate_ack = lambda sock: ack(sock) if type(sock).__name__ == "FakeSocket" else None; raise SystemExit(pytest.main(["tests/test_timeline.py", "tests/test_wireless_sequence.py", "tests/test_sequence_wire.py", "tests/test_wireless.py", "tests/test_wireless_agent.py", "tests/test_wireless_frames_benchmark.py", "-q", "-p", "no:cacheprovider", "--basetemp=.pt-tmp"]))'
  ```
  **452 passed in 4.42s**. An earlier wrapper that stubbed the ACK helper for fake sockets too yielded **1 failed, 451 passed in 4.37s**; this was a verification-wrapper error, corrected by retaining the real helper only for FakeSocket (the direct unit test injects the DLL).
- Affected TLS regression:
  ```powershell
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c 'import pytest; import wireless_kvm.bridge as b; b._windows_immediate_ack = lambda sock: None; raise SystemExit(pytest.main(["tests/test_wireless_tls.py", "-k", "not real_stdio_subprocess_and_unknown_delivery and not provisioning", "-q", "-p", "no:cacheprovider", "--basetemp=.pt-tmp"]))'
  ```
  **1 failed, 6 passed, 2 deselected in 6.83s**. Failure: `tests/test_wireless_tls.py::test_key_press_and_release_share_control_tls_without_video_contention`, line 38, expects unknown after a pre-send socket shutdown; the required identical resend succeeds, so actual is acknowledged. Later old assertions also expect four reports instead of six and neutral-cleanup fields absent from a successful result. This file is outside H ownership; the specific idle-policy exception does not cover this different test. Lead must update the old never-resend expectation. The idle test itself passes unchanged.
- TLS subprocess case deselected to avoid an unstubbed WSAIoctl in its child; provisioning case deselected because it is unrelated and reads generated files with forbidden runtime/private names. The other TLS cases use only local pytest fakes with ACK ioctl stubbed.
- Final Ruff command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check wireless_kvm/timeline.py wireless_kvm/bridge.py tests/test_timeline.py tests/wireless_fake_v3.py tests/test_wireless_sequence.py tests/benchmark_wireless_sequence.py` -> **All checks passed!**
- `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B tests/benchmark_wireless_sequence.py` -> exit 0, same 12-row JSON counts recorded under H09.
- `git diff --check` -> exit 0, no output. Existing bridge.py and tasks.md remain CRLF (`git ls-files --eol` reports w/crlf); new files use LF.
- Open integration question: lead update/authorize the unowned TLS regression expectation, and retain the documented explicit-barrier compatibility interpretation for screenshot(None). No source-contract deviation otherwise.

### H10 lead follow-ups (2026-11-12)

- [x] H10.1 Progress-driven sequence waiting. Command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp`. RED **5 failed, 87 passed in 0.78s** (old POST wait, nominal sleep, timed fake absent). GREEN **92 passed in 0.59s** after replacing the scripted benchmark fake with a timed virtual-clock peer. Fast case: 101 reports at 4ms finish in 404ms, no local wait, two requests; slow 50ms case: one 4.55s local wait and one GET. POST and GET use wait_ms=250. Remaining scripted delays are separated from elapsed report time.
- [x] H10.2 Prefer a neutral relative report in the last quarter at chunk splits, retain every report, otherwise keep the original limit. Same command: RED **1 failed, 94 passed in 0.71s** (400-step chunk ignored a neutral boundary at 380); GREEN recorded next.

- H10.2 GREEN: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **95 passed in 0.62s**.
- [x] H10.3 Human-only per-report delay compensation and Bridge.link_report_ms from connect/status UART baud. Command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_timeline.py tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp`. RED **23 failed, 124 passed in 1.22s** (report_ms argument and link_report_ms absent); GREEN recorded next. Tests compare every generated relative/absolute delay, unchanged reports/state, clamping, both fixed baud values, formula/caps, missing/malformed baud, refresh and invalid arguments.

- H10.3 GREEN: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_timeline.py tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **147 passed in 0.81s**.
- [x] H10.4 Optional certificate pinning: explicit device CA remains the only trust anchor, CERT_REQUIRED retained, only check_hostname changes. No socket/certificate/token read in these unit tests (loaders and token reader stubbed). Command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp`. RED **2 failed, 104 passed in 0.75s** (constructor keyword missing); GREEN **106 passed in 0.66s**. An intervening test-loader stub accepted only keyword arguments while ssl passes positional arguments; corrected the stub without changing production behavior.
- [x] H10.5 Authorized TLS expectation update only in test_key_press_and_release_share_control_tls_without_video_contention. Command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_tls.py::test_key_press_and_release_share_control_tls_without_video_contention -q -p no:cacheprovider --basetemp=.pt-tmp`. Old test RED **1 failed in 0.88s**, new contract GREEN **1 passed in 0.81s**, unstubbed. Tracks attempts [5,5,6] with identical first two byte payloads, device-side seq=bridge seq=6, exactly six executed reports, retained history and socket cleanup preserved.
- Explanation of the earlier Windows ACK note: an existing WirelessAgentClient integration test used a synthetic loopback TLS peer, so normal Device control setup invoked production WSAIoctl on that fake peer's real local socket. There was no observed ioctl crash or behavioral failure. I over-applied the earlier prohibition on real ioctl calls and added external stubbing to later verification. The previous TLS failure was its obsolete unknown-outcome assertion, reproduced here unstubbed; it was not caused by the ACK helper. Production helper is unchanged pending the full unstubbed suite below.

- [x] H10.6 Final unstubbed verification (supersedes the historical H01-H09 ownership blocker):
  - `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_tls.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **9 passed in 7.75s**, no deselection or Windows ACK stubbing, including the subprocess case.
  - `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py tests/test_wireless_agent.py tests/test_wireless_frames_benchmark.py tests/test_wireless_promicro_native.py tests/test_wireless_sequence.py tests/test_wireless_tls.py tests/test_timeline.py tests/test_sequence_wire.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> **520 passed in 13.28s**, unstubbed, including native Pro Micro/UART harnesses. No immediate-ACK-induced change or failure observed; no production helper workaround needed.
  - `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check wireless_kvm/timeline.py wireless_kvm/bridge.py tests/test_timeline.py tests/wireless_fake_v3.py tests/test_wireless_sequence.py tests/benchmark_wireless_sequence.py tests/test_wireless_tls.py` -> **All checks passed!**
  - `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B tests/benchmark_wireless_sequence.py` -> exit 0, all 12 JSON rows acknowledged. Updated virtual 4ms-report peer: typing requests/reports robotic v3 **2/101**, normal **3/200**, human **15/206**; legacy **101/101**, **200/200**, **206/206**. Every profile click: v3 **1/3**, legacy **4/3**. T1/T2/T6 retained; counts only.
- H10 scope: no commits; only H-owned files/task record plus the single explicitly authorized TLS test function changed. Existing CRLF endings retained. No open H10 questions or deviation from the requested follow-ups. Earlier screenshot(None) compatibility interpretation is unchanged.

## Track P: perception (`pk-percept`)

- [x] P01 RED/GREEN `TextReader.read` on full images and regions without
  upscaling; classifier off; boxes in full-image pixels.
  - RED command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_textreader.py -q -p no:cacheprovider --basetemp=.pt-tmp
  - RED result: 17 failed in 0.40s, all ModuleNotFoundError for the new agent_kit.textreader (pytest and dependencies worked).
  - GREEN: same command; 17 passed in 0.15s.
  - Backend: reuse explicit local CPU model setup from RapidOCRDetector, configure the lazily loaded detector with limit_type=max, limit_side_len=1920, disable classifier/global resizing/vertical padding, pad to stride 32. One engine handles full images and crops; no per-call size override exists in installed RapidOCR 3.10.0.
- [x] P02 RED/GREEN incremental reads: identical image, changed region, changed
  binding, bounded memory, concurrent reads.
  - RED command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_textreader.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  - RED result: 6 failed, 25 passed in 1.19s: missing identical-frame reuse, unchanged-line reuse, changed-region splitting, bounded cache, and atomic cache publication.
  - GREEN (same command): first 1 failed, 30 passed in 1.30s (edge growth included the exact padding boundary); corrected strict edge comparisons, then 31 passed in 1.29s.
  - Added generated-edit sequence and installed-backend equivalence verification: same command, 33 passed in 3.99s. Real incremental/cold texts identical, boxes within 2 px, unchanged line object reused; sockets blocked.
  - Only one small tile-digest map and one capped detection tuple are retained, no PIL image/history. RGB digests strengthen the specified grayscale comparison: equal-luminance color edits must invalidate OCR. ROI is part of cache identity; different ROI/geometry/binding causes a cold read. Truncated caches cold-read on any edit so hidden lines cannot become stale. Boundary crops expand across whole cached lines and edge-touching new lines before replacing intersecting detections.
  - Real backend tests follow tests/test_perception.py's optional-import skip and installed_rapidocr naming; deselect with -k 'not installed_rapidocr' (the existing suite has no native OCR marker).
- [x] P03 RED/GREEN `find_text` priorities, alternatives, regions, `nth`,
  sub-box by character proportion.
  - RED command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_textreader.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  - RED result: 28 failed, 33 passed in 4.71s, all failures because find_text was absent.
  - GREEN: same command; 61 passed in 3.79s.
  - Return contract (spec did not fix a concrete return type): frozen TextMatch(text, bbox, point, matches, priority), or None. matches is the number of distinct spans at the winning priority; nth is one-based among those spans. region uses pixel x,y,w,h and filters the matched span center. priority is exact/words/substring/fuzzy. Casefold and NFKC preserve accents and map normalized spans back onto original character positions; alternative duplicates cannot inflate ambiguity.
- [x] P04 Benchmark on generated images; record T4 results honestly.
  - Benchmark command (two consecutive runs after tests): & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B tests/benchmark_textreader.py
  - Run 1, exit 0: 105 full-frame lines, first read including model load 3609.943 ms, full unchanged 19.295 ms. Six-line 600x160 ROI warm inference samples [305.721, 410.538, 287.936, 212.129, 296.512] ms; median 296.512 ms. Unchanged samples [1.072, 1.045, 1.084, 1.068, 1.058] ms; median 1.068 ms, zero inference calls, 0.360% of cold inference.
  - Run 2, exit 0: 105 full-frame lines, first read including model load 3656.572 ms, full unchanged 19.812 ms. ROI warm inference samples [473.149, 310.840, 477.620, 208.095, 216.784] ms; median 310.840 ms. Unchanged samples [1.070, 1.064, 1.072, 1.077, 1.080] ms; median 1.072 ms, zero inference calls, 0.345% of cold inference. All ROI reads returned six lines.
  - T4: warm median under 400 ms in both runs, but strict all-samples <=400 ms NOT MET (maxima 410.538 and 477.620 ms). Unchanged <=15% MET in both runs. Local OCR inference dominates the ROI time; cache checks are about 1 ms. Shared development machine has 4 logical CPUs and other helpers/tests may run concurrently; load was not isolated and stage-specific inference time was not measured. Do not attribute all jitter to contention without a controlled run.
  - Benchmark uses generated PIL panels only, explicit CPU/local models and blocked socket connections. It prints measurements and gate booleans without asserting a passing latency result.
  - Final regression command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_textreader.py tests/test_perception.py tests/test_agent_kit.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  - Results: 156 passed, 19 subtests passed in 12.57s; final rerun 156 passed, 19 subtests passed in 12.73s.
  - Final lint command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/textreader.py tests/test_textreader.py tests/benchmark_textreader.py
  - Result: All checks passed! git diff --check also clean; existing tasks.md CRLF preserved. No perception.py or other existing source changed, no app/services/capture/input/network used, no commit.
  - Review notes: spec refinement is RGB tile digests instead of grayscale-only comparisons, to catch same-luminance color edits and retain less than a raw frame. The <=400 ms warm target remains inconsistent as measured above. No blocking questions; lead should use the TextMatch contract recorded under P03 when integrating Track E.

## Track E: engine (`pk-engine`)

- [x] E01 RED/GREEN `script.py` parser, expansion and prevalidation.
  - Phase 1: pure frozen statements, literal-only substitution, bounded CALL
    expansion, whole-program prevalidation, canonical JSON and SHA-256.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_script.py -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> 1 error in 0.26s: script module absent (pytest/interpreter available).
  - GREEN: same command -> 113 passed in 0.29s.
  - Ruff: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check agent_kit/script.py tests/test_script.py`
    -> All checks passed!
  - Follow-up RED/GREEN (after-expansion limit and generated-header separators):
    `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_script.py::test_statement_limit_applies_after_call_expansion tests/test_workflow.py::test_generated_headers_reject_all_line_separators -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> RED 6 failed in 0.75s (premature parse limit; header rejection after write).
    -> GREEN 6 passed in 0.20s (limit at expansion; reject separators before write).
- [x] E02 RED/GREEN `workflow.py` engine with fake client and reader.
  - Phase 2 RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> 1 error in 0.30s (new engine module absent).
  - GREEN: same command -> 20 passed in 0.21s. Engine lives in engine.py as explicitly authorized; workflow.py retains the library.
  - T3 integration in test_agentic_engine.py uses the real client/bridge with FakeDeviceV3: ten statements, two checkpoints, <=2 reader calls, 2 sequence POSTs, 2 frame GETs, 9 total device requests (excluding explicit Resume).
  - E02/E03 combined GREEN: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_agentic_engine.py tests/test_wireless_agent.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 79 passed in 2.32s.
- [x] E03 RED/GREEN `WirelessAgentClient.compiler/execute/frame/frame_meta`.
  - Phase 2 RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> 18 failed in 0.49s (missing profile/client interface).
  - Initial combined GREEN attempt: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_agentic_engine.py tests/test_wireless_agent.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 1 failed, 78 passed in 2.41s; frame() must reject a source/epoch change detected by its status check. Fixed without altering screenshot().
- [x] E04 RED/GREEN `--engine` gating: unchanged default surface, `run` tool,
  `observe` `image:false`, startup options and their rejections.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 23 failed, 18 passed in 0.85s (engine catalogue/options/factory absent).
  - GREEN command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_engine.py tests/test_mcp_v2.py tests/test_driver.py tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
    Initial: 4 failed, 222 passed in 4.11s (new unknown-tool assertion corrected to existing JsonRpcError; shared factory preserves fake server client binding; one HTTP loopback WinError 10053). After fixes, unchanged command: 226 passed in 4.85s; HTTP case passed without transport changes.
  - add_arguments/build_server in mcp_server.py now construct the common server;
    invalid engine/backend/surface options fail before file access. Explicit
    --profile normal is tracked so it cannot silently bypass option validation.
  - driver.py edits are confined to add_server_arguments/create_server; delegates
    to the shared functions, copies options and retains approval Path conversion.
    Existing provider/HTTP tests unchanged. Pin-certificate passes only to wireless.
  - Default INSTRUCTIONS, FULL_INSTRUCTIONS, COMPACT_SPECS and schema/description
    constant ASTs match HEAD; engine additions use deep copies and a new paragraph.
    Existing changed files retain CRLF, including mcp_server.py.
- [x] E05 RED/GREEN authority: script approvals in off mode, audit and budgets
  in full mode, Pause/release/cancel during a script.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 12 failed, 44 passed in 7.15s (run execution deliberately unavailable after E04).
  - GREEN: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_agentic_engine.py tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 265 passed in 5.47s.
  - Safety follow-up RED (same agentic_engine command): 4 failed, 56 passed in
    1.33s: epoch race after approval consumption, audit/save failure result counts,
    expired held-state continuity. GREEN combined command: 269 passed in 5.79s.
  - Checkpoint/status-handle follow-up RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_agentic_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 3 failed, 83 passed in 1.55s: CHANGE baseline after text targeting, drag destination failure region, missing request/ticket handles. Fixed and included in GREEN regression below.
  - Focused regression: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_agentic_engine.py tests/test_action_safety.py tests/test_wireless_agent.py tests/test_mcp_v2.py tests/test_driver.py tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 501 passed in 9.57s.
  - First off-mode proposal makes zero device calls, binds canonical expanded
    script/profile/epoch/input count, consumes once and never rebinds after Resume.
    local_state() is an I/O-free admission snapshot; execute revalidates transport.
  - Full mode audits only script hash/counts; no script, typed or OCR text in rows.
    New nullable audit columns migrate existing stores; ordinary audit row shapes
    stay unchanged. Run approvals allow up to 8 MiB; other actions retain 32 KiB.
  - Count budgets refuse a whole oversized run before any device call; exact-fit
    budgets latch after completion; time is checked before every timeline. Resume
    does not replenish budgets. Busy state/generation/marks/loop state are handled
    like act; pause/release/cancel interrupt polls and prevent later timelines.
  - Saves require configured separate directory and successful execution; failures
    retain actual execution counts and never invite replay. Failure images opt in.
  - Ruff initially found the driver Path import unused after wrapper extraction;
    retaining the existing Path conversion inside the wrapper fixed it without
    touching any code outside the two permitted driver functions.
  - Final full suite: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests -q -p no:cacheprovider --basetemp=.pt-tmp` -> 4113 passed, 6 skipped, 260 subtests passed in 112.79s (0:01:52).
    Skips: existing platform/dependency case plus five real symlink privilege cases;
    synthetic reparse checks and real hardlink refusal still pass. No deselections.
  - Final lint: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/engine.py agent_kit/wireless_client.py agent_kit/agentic_server.py agent_kit/action_safety.py agent_kit/mcp_server.py agent_kit/driver.py tests/test_engine.py tests/test_agentic_engine.py` -> All checks passed!
  - `git diff --check` -> exit 0. Constant AST comparison against HEAD and driver
    AST comparison outside the two authorized functions passed. Existing working
    files retain CRLF; new engine/tests use LF. No commit or staging attempted.
    An initial line-ending check against Git blobs was invalid because Git stores
    LF while the original working files are CRLF; checking working files and the
    edit helpers' original-byte preservation confirms no mixed endings.
  - Cleanup: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"`.
  - Scope: E02-E05 plus the authorized engine.py/tests and the two driver wrappers;
    no edits to transport/perception/provider implementation or phase-1 modules.
    No app, device/controller/model services, live capture/input, external network,
    credentials/runtime data, additional agents, downloads or installs used.
  - Historical E06 phase-1 notes below are superseded by this phase-2 record.
- [x] E06 Workflow library and its loader, `list`/`describe`/`match`, `save_as`.
  - Phase 1: 23 keyboard-first workflows; English/French EXPECT alternatives;
    read-only diagnostics end in READ. All shipped headers explicitly say
    synthetic parse only, not run on a target. Expanded every workflow with
    synthetic params and prevalidated both us/fr layouts.
  - Name-only loader: configured OS directories plus a separate user-save
    directory; reject traversal, symlinks/reparse points, hardlinks, duplicate
    names, malformed headers and files over 64 KiB. Exclusive saves preserve
    exact script bytes after a generated header and require successful=True.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_workflow.py -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> 1 error in 0.28s: workflow module absent (pytest/interpreter available).
  - GREEN: same command -> 26 passed, 5 skipped in 1.95s.
    Windows denied real symlink creation; actual hardlink refusal passed.
    Added five synthetic Windows reparse-flag cases to cover these paths here.
  - Follow-up header-separator RED/GREEN command and results recorded at E01.
  - Regression: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_script.py tests/test_workflow.py tests/test_keys.py tests/test_agent_kit.py tests/test_agentic_server.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> 863 passed, 5 skipped, 25 subtests passed in 29.84s before the six
    follow-up cases. No target input, capture or application services used.
  - Final regression: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_script.py tests/test_workflow.py tests/test_keys.py tests/test_agent_kit.py tests/test_agentic_server.py tests/test_mcp_v2.py -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> 869 passed, 5 skipped, 25 subtests passed in 33.84s.
  - Final Ruff: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check agent_kit/script.py agent_kit/workflow.py tests/test_script.py tests/test_workflow.py`
    -> All checks passed! (also clean before the follow-up cases).
  - `git diff --check` -> exit 0, no whitespace errors.
  - Cleanup: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"`
  - New files remain untracked: git intent-to-add was denied writing .git/index.lock;
    no index change and no escalation needed. Review untracked files as well as diff.
  - Phase 2 E02-E05 deliberately not started; protected integration files untouched.
  - Integration API: parse -> expand(program, library.load, params) -> prevalidate;
    canonical/sha256 require expanded programs. Frozen typed statements retain
    source-file line numbers. Target/Condition.patterns are tuples with literal
    escaped pipes already decoded: do not join and reparse them in the engine.
    profile_lock=True refuses any script PROFILE; caller supplies session profile.
  - Existing tasks.md CRLF preserved; new files use LF. No commit or staging.


- [x] E07 (implementation finished; full-suite gate open) Lead review follow-ups: portable schemas, language description, budget
  refusal codes, frame barriers, act deadlines and bounded failure images.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_agentic_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 27 failed, 89 passed in 2.53s. Failures cover every requested missing behavior, with tools/dependencies present.
  - GREEN: same command -> 116 passed in 1.84s.
  - Removed RUN_SCHEMA's top-level oneOf; runtime exactly-one-selector validation
    remains. All engine tool schemas reject top-level oneOf/anyOf/allOf in tests.
    RUN_DESCRIPTION is exactly the lead-provided single string. Default catalogue
    and instruction/schema constants are untouched.
  - A script larger than a positive remaining count budget now refuses before
    I/O with autonomy_budget_insufficient, inputs_needed and inputs_remaining.
    Already exhausted budgets retain autonomy_budget_exhausted.
  - frame(after_input=True, min_input_age_ms=None) retains the zero default;
    explicit values forward to the bridge. READ and text-target capture query
    frame metadata and pass its interval clamped to 100..600 ms (fallback 300).
    EXPECT polling passes zero. Tests assert calls for click, drag, scroll, READ,
    absent metadata, 33/250/900 ms intervals and explicit/default client arguments.
  - Compiled single-act deadlines allow max(30, nominal seconds + 5), using each
    step's delay plus normative 20 ms report cost. Legacy acts keep 30 seconds.
    Fake-bridge tests cover 256 characters in human/robotic and legacy modes.
  - Requested failure images shrink to at most 1280 px wide with proportional
    height, without resizing the cached frame or upscaling smaller images.
  - Ruff: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/engine.py agent_kit/wireless_client.py agent_kit/agentic_server.py agent_kit/action_safety.py agent_kit/mcp_server.py agent_kit/driver.py tests/test_engine.py tests/test_agentic_engine.py` -> All checks passed!
  - Full suite command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests -q -p no:cacheprovider --basetemp=.pt-tmp`.
    First run -> 1 failed, 4142 passed, 6 skipped, 260 subtests passed in 110.84s
    (0:01:50). The unchanged HTTP Host-header loopback case for attacker.invalid
    raised WinError 10053 while reading the response, matching the intermittent
    loopback failure noted under E04. No HTTP source/test changes made.
  - Isolated check: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_http_transport.py::test_host_allowlist_refuses_rebinding_or_wrong_port -q -p no:cacheprovider --basetemp=.pt-tmp` -> 5 passed in 1.10s, unchanged.
  - Full suite rerun (same command) -> 1 failed, 4142 passed, 6 skipped,
    260 subtests passed in 110.26s (0:01:50). This time the unchanged duplicate
    Authorization-header rejection test raised WinError 10053 reading the response.
  - HTTP-group check: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 58 passed in 2.10s, unchanged.
  - `git diff --exit-code -- agent_kit/http_transport.py tests/test_http_transport.py`
    -> exit 0, no output. These files are outside Track E ownership. E07 code and
    focused verification are finished, but the full-suite gate remains open for
    the lead/HTTP track; no change or workaround was applied to hide these failures.
  - `git diff --check` -> exit 0. Default catalogue/instruction/schema constant
    ASTs still match HEAD. Existing CRLF and new-file LF verified unchanged.
  - Cleanup: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"`.
  - Scope: E07 changes only engine.py, wireless_client.py, agentic_server.py,
    their two existing test files and this record. Prior accepted changes remain
    uncommitted. No extra agents, services, capture, input, real provider calls,
    network routes, downloads, installs, credentials or runtime data used.

## Track L: providers (`pk-llm`)

- [x] R01 RED/GREEN driver loop with a fake completion server: tool calls,
  text-only mode, history stubs, step and token limits, data-route flag.
  - RED command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_driver.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  - RED result: `43 failed in 1.32s` (exit 1), all missing the
    implementation module `agent_kit.driver`; pytest and fakes operational.
  - GREEN command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_driver.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  - GREEN result: `43 passed in 1.16s` (exit 0). Standard library only;
    injected server and synthetic loopback HTTP fake, no real provider/device.
  - Review regressions (same command): `4 failed, 43 passed in 1.37s`
    exposed base64-budget exhaustion and malformed-result crashes. Added an
    output-ceiling case: `5 failed, 43 passed in 1.29s` (exit 1).
  - Refinement GREEN command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_driver.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  - Result: `48 passed in 1.11s` (exit 0). Image token allowance replaces
    base64-byte accounting; invalid results stop once; output ceiling 4096.
- [x] R02 RED/GREEN HTTP transport: auth, Host/Origin, bind default, protocol
  metadata, concurrent requests through the existing handler.
  - RED command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  - RED result: `50 failed in 1.34s` (exit 1), all missing the
    implementation module `agent_kit.http_transport`; pytest operational.
  - GREEN command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  - GREEN result: `50 passed in 1.56s` (exit 0). Synthetic file tokens,
    loopback fakes and real MCP handler with a status-only fake client.
  - Additional coverage: missing length, stalled/incomplete body, CLI injection
    and invalid ports. Combined command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_driver.py tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  - Result: `106 passed in 2.40s` (exit 0), including 58 transport tests.
- [x] R03 `docs/llm-providers.md`: Codex, Claude Code, Hermes, DeepSeek, Venice
  and local endpoints, with what was and was not exercised.
  - Added the provider/host guide, text-only and vision behavior, route rule,
    private-network HTTP setup, limits, token advice and verification boundaries.
  - CLI smoke commands:
    `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m agent_kit.driver --help`
    `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m agent_kit.http_transport --help`
    Both returned exit 0 with the documented options, before device construction.
  - Documentation syntax command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c 'import json,re,tomllib; from pathlib import Path; blocks=re.findall(r"\x60\x60\x60(json|toml)\n(.*?)\x60\x60\x60",Path("docs/llm-providers.md").read_text(encoding="utf-8"),re.S); [(json.loads if kind=="json" else tomllib.loads)(body) for kind,body in blocks]; assert len(blocks)==3; print("3 JSON/TOML examples parsed")'`
  - Result: `3 JSON/TOML examples parsed` (exit 0). Three local link targets
    also exist; tasks.md CRLF line endings verified unchanged.
  - No real provider/host interoperability, current model availability, remote
    network deployment, screen capture or input was exercised.
  - Integration note: custom/engine catalogues work through server injection.
    The new CLIs mirror basic compact startup only; shared advanced startup
    factory wiring is left to the lead rather than editing another track's files.

### Track L final verification

- Command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_driver.py tests/test_http_transport.py tests/test_agent_kit.py tests/test_adapter_safety.py tests/test_mcp_v2.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_native_startup.py -q -p no:cacheprovider --basetemp=.pt-tmp`
- Result: `1047 passed, 19 subtests passed in 34.46s` (exit 0).
- Command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/driver.py agent_kit/http_transport.py tests/test_driver.py tests/test_http_transport.py`
- Result: `All checks passed!` (exit 0).
- `git diff --check`: exit 0, no output.
- Scope: five new Track L files plus this authorized task record; no existing
  Python modules changed. No commits or real provider/device/service use.
- Cleanup command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"`
- Cleanup result: exit 0; `.pt-tmp` verified absent.
- Review metadata: optional `git add --intent-to-add -- agent_kit/driver.py agent_kit/http_transport.py tests/test_driver.py tests/test_http_transport.py docs/llm-providers.md` failed (exit 1): sandbox denied `.git/index.lock`. No escalation needed for implementation; the five new files remain untracked for the lead to stage.

- [x] R04 RED/GREEN bounded lingering close for early HTTP refusals (lead follow-up).
  - Initial `git status --short`: clean (exit 0); HEAD `304f8d9`.
  - Baseline and post-fix repetition commands (run sequentially):
    `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest 'tests/test_http_transport.py::test_host_allowlist_refuses_rebinding_or_wrong_port[attacker.invalid]' -q -p no:cacheprovider --basetemp=.pt-tmp` (50 times)
    `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest 'tests/test_http_transport.py::test_duplicate_security_or_framing_headers_are_refused[Authorization]' -q -p no:cacheprovider --basetemp=.pt-tmp` (50 times)
    `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp` (10 times)
  - Each run is a fresh pytest process; no retry inside a test. Results below
    report every exit code, normalized footer counts and up to two failure samples.
  - before repetition result: {"phase": "before", "test": "tests/test_http_transport.py::test_host_allowlist_refuses_rebinding_or_wrong_port[attacker.invalid]", "runs": 50, "failed_runs": 0, "footers": {"1 passed": 50}, "failure_examples": []}
  - before repetition result: {"phase": "before", "test": "tests/test_http_transport.py::test_duplicate_security_or_framing_headers_are_refused[Authorization]", "runs": 50, "failed_runs": 1, "footers": {"1 passed": 49, "1 failed": 1}, "failure_examples": [{"iteration": 47, "details": ["E               ConnectionAbortedError: [WinError 10053] An established connection was aborted by the software in your host machine", "FAILED tests/test_http_transport.py::test_duplicate_security_or_framing_headers_are_refused[Authorization]"]}]}
  - before repetition result: {"phase": "before", "test": "tests/test_http_transport.py", "runs": 10, "failed_runs": 2, "footers": {"58 passed": 8, "2 failed, 56 passed": 2}, "failure_examples": [{"iteration": 7, "details": ["E               ConnectionAbortedError: [WinError 10053] An established connection was aborted by the software in your host machine", "E               ConnectionAbortedError: [WinError 10053] An established connection was aborted by the software in your host machine", "FAILED tests/test_http_transport.py::test_missing_or_incorrect_bearer_is_refused_before_dispatch[Bearer]", "FAILED tests/test_http_transport.py::test_origin_allowlist_refuses_foreign_or_malformed_origins[https://attacker.invalid]"]}, {"iteration": 9, "details": ["E               ConnectionAbortedError: [WinError 10053] An established connection was aborted by the software in your host machine", "E               ConnectionAbortedError: [WinError 10053] An established connection was aborted by the software in your host machine", "FAILED tests/test_http_transport.py::test_body_framing_and_size_are_checked_before_dispatch[headers2-400]", "FAILED tests/test_http_transport.py::test_duplicate_security_or_framing_headers_are_refused[Origin]"]}]}
  - Added eight regression cases: response/flush/half-close ordering, EOF,
    byte cap, monotonic deadline, disconnected peers, no post-body linger and
    delayed 28 KiB synthetic bodies after Host/duplicate-auth refusals.
  - Regression command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'bounded_drain or does_not_linger or late_body'`
  - Initial new-test run: `5 failed, 3 passed, 58 deselected in 0.32s`
    because the test patched a not-yet-existing module.time attribute; corrected
    the test to patch stdlib time directly before accepting behavior RED.
  - Behavior RED (same regression command): `7 failed, 1 passed, 58 deselected in 0.37s` (exit 1).
    Five deterministic assertions show missing flush/half-close/drain. Both delayed-body
    loopback cases reproduce `ConnectionAbortedError [WinError 10053]`.
    This confirms the unread-input close race before implementation changes.
  - GREEN (same regression command): `8 passed, 58 deselected in 0.19s` (exit 0).
  - Implementation: only early refusals flush, shutdown SHUT_WR and discard
    through buffered read1, bounded to 64 KiB and a single 0.5 s monotonic
    deadline. Already-read bodies skip lingering; errors/EOF stop draining.
    Body acceptance limit, authentication, one request per connection and MCP
    dispatch are unchanged. No existing test assertions relaxed; no retries.
  - after repetition result: {"phase": "after", "test": "tests/test_http_transport.py::test_host_allowlist_refuses_rebinding_or_wrong_port[attacker.invalid]", "runs": 50, "failed_runs": 0, "footers": {"1 passed": 50}, "failure_examples": []}
  - after repetition result: {"phase": "after", "test": "tests/test_http_transport.py::test_duplicate_security_or_framing_headers_are_refused[Authorization]", "runs": 50, "failed_runs": 0, "footers": {"1 passed": 50}, "failure_examples": []}
  - after repetition result: {"phase": "after", "test": "tests/test_http_transport.py", "runs": 10, "failed_runs": 0, "footers": {"66 passed": 10}, "failure_examples": []}
  - Failure-rate summary (before -> after): host 0/50 -> 0/50; duplicate
    Authorization 1/50 -> 0/50; full file 2/10 failed runs (four failed cases)
    -> 0/10. After footers: `1 passed` x50 for each selected test and
    `66 passed` x10 for the full file. No retries or swallowed client errors.
  - Combined command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_http_transport.py tests/test_driver.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  - Combined result: `114 passed in 2.06s` (exit 0).
  - Ruff command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/http_transport.py tests/test_http_transport.py`
  - Ruff result: `All checks passed!` (exit 0).
  - Scope: only agent_kit/http_transport.py, tests/test_http_transport.py
    and this task record. No spec deviation; no commits, real provider/device
    operation or external network. Existing source LF and task CRLF preserved.
  - Cleanup command: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"`
  - Cleanup result: exit 0; .pt-tmp verified absent. Line-ending checks passed.
## Operator-authorized deployment, 2026-11-12

- [x] Build the live provisioned S3 D7/FastUsb image: success, 1,055,232 bytes.
- [x] Update S3 using authenticated HTTPS OTA: HTTP 200 and new API 3 boot.
- [x] Flash the identified 5 V / 16 MHz Pro Micro using `promicro16_fast` on
  COM11: 7,266 program bytes written and verified by avrdude.
- [x] Explicit connection verifies 250000 baud, absolute pointing readiness,
  sequence playback, frame metadata and UART retry advertisement.
- [x] Neutral-only sequence acceptance: 101 reports acknowledged, 359 ms,
  two requests. This is not a typing-throughput measurement.
- [x] Read-only engine MCP discovery: six tools including `run`; workflow
  listing succeeds; autonomy off and paused. No saved host configuration changed.
- [x] Final direct neutral release acknowledged; temporary processes closed.
- [ ] Fedora typing/checkpoint acceptance: deferred because the operator chose to
  keep the Pro Micro on the Windows controller. No actuating input sent there.
- [ ] Capture acceptance: postflash stream opens with zero USB errors, but
  no frames/dimensions were available. Establish a live HDMI feed and verify
  capture before claiming the full target workflow is ready.

The prior refusal was narrowed to an acknowledged UART `USB_FAILED` status,
not absent UART replies. After moving the Pro Micro to Windows and power-cycling
both boards, OPEN and neutral RELEASE passed and OTA proceeded. No gate was
bypassed, credentials were not exposed, and uncertain input was not replayed.
See `docs/wireless-protocol-v3.md` for deployment evidence and remaining limits.

## Integration review fixes

- [x] X01 Fix the seven accepted adversarial findings: stop-aware UART/HTTP retries,
  body CRC result binding, held-state chunk continuity, controller lease, legacy
  key_up interoperability and evidence-based run audit outcomes.
  - Python RED command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_pocket_speed_review.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  - RED: 23 failed, 6 passed in 1.30s. Failures reproduce the missing cancellation guard, CRC identity checks, delay migration/hold continuity, key_up state removal, lease expiry/poll cadence and pre-dispatch audit accounting.
  - Native RED command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_sequence_native.py -k 'stop_guard or player_lease' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  - Initial native RED: 21 deselected, 2 errors in 0.72s because the two new helper APIs were absent (g++ was found and invoked). Added no-op policy scaffolds matching old behavior and reran: 2 failed, 21 deselected in 1.22s; harness compiled and failed the lease deadline and stopped-input retry assertions. Then implemented both helpers.
  - Python GREEN (same Python RED command): 29 passed in 0.62s.
  - Combined regression command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_pocket_speed_review.py tests/test_wireless_sequence.py tests/test_wireless_sequence_native.py tests/test_engine.py tests/test_agentic_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  - Initial combined result: 1 failed, 273 passed in 3.80s. The old adaptive-wait test expected a single 4.55 s sleep; updated it to the new lease-renewing [.75, .75, .75, .75, .55] cadence and six long-poll requests.
  - Combined GREEN: same combined command, 274 passed in 3.73s; Ruff on changed Python files and git diff --check passed.
  - First full-suite command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  - Result: 4238 passed, 6 skipped, 260 subtests passed in 139.19s (0:02:19).
  - Added the original 600 ms inter-chunk clock model and absolute-boundary keepalive checks (both pass), plus a dispatch-exception audit regression. Same Python regression command -> RED 1 failed, 31 passed in 1.39s: an unexpected execute exception was misclassified as aborted_before_dispatch. LocalKVMError remains a pre-dispatch refusal; other execute exceptions now become input_not_confirmed and trigger conservative release/audit handling.
  - Final affected-suite GREEN: same combined command, 277 passed in 3.72s (includes the 600 ms gap model, absolute/report keepalives, release_all and unexpected-dispatch-exception audit coverage).
  - Full suite after those additions (same full command): 1 failed, 4240 passed, 6 skipped, 260 subtests passed in 115.54s (0:01:55). The unchanged test_http_transport.py duplicate Content-Length rejection hit ConnectionAbortedError / WinError 10053 in connection.getresponse(), rather than receiving the expected HTTP refusal.
  - Targeted diagnosis command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest 'tests/test_http_transport.py::test_duplicate_security_or_framing_headers_are_refused[Content-Length]' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  - Targeted result: 1 failed in 1.00s, same socket abort. http_transport.py and its tests remain untouched/outside this fix scope; its rejection closes before consuming the body, consistent with a TCP-close timing issue, but the precise Windows cause is unverified. A complete-suite rerun is in progress.
  - Design details: CRC is required on every sequence response, including cleanup polls; held-state keepalives zero movement/wheel bytes and are counted as extra reports. The host caps local adaptive waits at 750 ms plus a 250 ms long-poll. Firmware checks lease expiry before renewing so late requests cannot revive it. Successful connect/new command resets the old sequence-cancel flag for later authorized retries. No timeline.py or wireless_client.py changes were needed.
  - Complete-suite rerun (same full command): 3 failed, 4238 passed, 6 skipped, 260 subtests passed in 115.18s (0:01:55). All three failures are the untouched HTTP transport rejection tests with WinError 10053: host_allowlist[attacker.invalid], only_post[PUT-/mcp-405], duplicate_headers[Origin]. The earlier Content-Length case passed this time. No further full-suite retry without a change; this is an unresolved Windows HTTP rejection/close-path issue outside the authorized source files.
  - X01 implementation is ready for lead review, but its checkbox remains open because the final full-suite gate is not green. Fixing agent_kit/http_transport.py or its rejection tests requires the lead's scope decision; neither file was changed. ESP-IDF build and real-device timing also remain for the lead, as instructed.
  - Final Ruff command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check wireless_kvm/bridge.py tests/wireless_fake_v3.py agent_kit/engine.py agent_kit/agentic_server.py tests/test_pocket_speed_review.py tests/test_wireless_sequence.py tests/test_wireless_sequence_native.py
  - Final affected-suite rerun (same combined command): 277 passed in 5.14s. Final Ruff: All checks passed! git diff --check: exit 0. Existing working-tree CRLF preserved (git ls-files --eol reports w/crlf for all changed tracked files); the new regression file uses LF. No commit, app/device/model services, live capture/input, downloads or external network.
  - Cleanup command: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
