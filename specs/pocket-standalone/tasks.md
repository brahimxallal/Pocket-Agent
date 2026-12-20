# Pocket Agent standalone tasks

The original list spans packaging, local tests, remote access and physical acceptance. Track each against its own evidence. The [unified validation record](../../PROJECT_RECONCILIATION.md) records native synthetic phone trials. The [later readiness record](../pocket-tailnet/readiness-20261117.md) covers observed remote operation.

Record the exact command and real result under each task when it is done.
RED means add the tests and see them fail for the missing behavior; GREEN means
implement and rerun. Nobody but the lead commits.

## Lead

- [x] L01 Reconcile the state: live code equals `pocket-speed`; the post-flash
  records and Redmi documents were committed to the shadow repository as `f23c871`.
- [x] L02 Probe the boards and the phone without input, 2026-11-12 16:50.
  - S3: TCP connect to the provisioned address timed out. This PC is on the
    same /24 and the gateway answers; 0 of 3 ping replies; no ARP entry. The
    firmware could not be re-verified. The PC has no Wi-Fi interface, so the
    setup access point could not be looked for.
  - Pro Micro: no SparkFun or Arduino USB device present on this PC.
  - Phone: `selene`, Android 12, MIUI V13.0.16.0.SKUMIXM, arm64-v8a, locked,
    AC powered, 92%, 29.3 C, 1.66 GB of 3.8 GB available, 23 GB free. Termux
    not installed. Staged APK digests match the recorded upstream values.
- [x] L03 Review and merge tracks A and B; full suite and Ruff.
- [x] L04 Apply to the live project from repository blobs with a backup, on
  the operator's word.
  - Applied 27 source/doc/test files (11 existing, 16 new) from reviewed commit
    `a0d798f`; checked every destination against the baseline before writing and
    verified the resulting bytes. Originals and the apply manifest are in
    `C:/Users/Example/herdr-work/localkvm/backup-before-apply-pocket-standalone-2026-11-12`.
    Existing line endings were preserved; new files came from repository blobs.
  - Live verification: `& '.venv-agentic/Scripts/python.exe' -B -m pytest
    tests/test_wireless_accept.py tests/test_phone_bundle.py tests/test_preflight.py
    tests/test_remote_launcher.py tests/test_http_transport.py tests/test_agent_kit.py
    -q -p no:cacheprovider
    --basetemp='C:/Users/Example/AppData/Local/Temp/localkvm-standalone-live-20261112'
    --tb=short --maxfail=1` -> **253 passed, 2 skipped, 19 subtests passed in 12.37s**.
- [x] L05 `docs/remote-access.md`, `AGENTS.md` table, README pointer, handoff.

### Codex takeover and integration verification (2026-11-12)

The operator asked Codex to finish Claude's interrupted work. Both helper commits
(`46ddfaa`, `3762733`) were recovered and merged into `pocket-standalone` in
an isolated local checkout. Claude's review was partial before the usage limit;
Codex reviewed the merged code. No completed independent cross-provider review
is claimed. Hardware, phone and remote-network checks below remain unchecked.

- Review fixes: require a 100-ms post-input frame for typing verification;
  retain a failed-stage record when the release transport raises; name invalid
  argument flags without values; normalize Termux archive text to LF.
- RED: Python 3.12, `pytest tests/test_wireless_accept.py tests/test_phone_bundle.py
  -q -p no:cacheprovider --tb=short -k 'barrier_frame or transport_type_error or
  refusal_names_option or termux_archive'` with a fresh external `--basetemp`:
  7 failed for the expected missing behavior.
- Focused GREEN: `pytest tests/test_wireless_accept.py tests/test_phone_bundle.py
  tests/test_preflight.py tests/test_remote_launcher.py tests/test_http_transport.py
  -q -p no:cacheprovider --tb=short --maxfail=1`, fresh external `--basetemp`:
  225 passed, 2 skipped. The initial full run exposed the fake frame server's
  immediate refusal instead of firmware's bounded wait. The fixture now models
  that wait; the production check uses the firmware barrier without extra sleep.
- Final full command from the isolated checkout:
  `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe'
  -B -m pytest tests -q -p no:cacheprovider
  --basetemp='C:/Users/Example/AppData/Local/Temp/localkvm-standalone-full2-20261112'
  --tb=short --maxfail=1` -> **4408 passed, 8 skipped, 260 subtests passed in 142.26s**.
- Ruff on all ten changed Python source/test files: `All checks passed!`;
  `git diff --check`: exit 0.
- Python 3.14 focused compatibility command: `py -3.14 -B -m pytest
  tests/test_wireless_accept.py tests/test_phone_bundle.py tests/test_preflight.py
  tests/test_remote_launcher.py tests/test_http_transport.py -q -p no:cacheprovider
  --basetemp='C:/Users/Example/AppData/Local/Temp/localkvm-standalone-py314-20261112'
  --tb=short --maxfail=1` -> **225 passed, 2 skipped in 8.86s**.
- Deployment bundle: 104 archive members (103 manifest payloads), deterministic
  bytes across two builds; every payload size and SHA-256 verified. All five
  bundled shell scripts pass Bash `-n`; no script was executed on the phone.
  Archive: `artifacts/pocket-standalone/pocket-agent.tar.gz` in the live project.

## Track A: acceptance tool (`ps-accept`)

- [x] A01 RED/GREEN `status` and `link` stages, refusal on an existing session
  or a latched kill switch, `--take-over`, record format without private values.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py -q -p no:cacheprovider --basetemp=.pt-tmp` -> 28 failed in 0.48s: missing `wireless_kvm.accept` (pytest and fake loaded).
  - GREEN: same exact command -> 28 passed in 0.32s.
  - Lead clarification applied: take-over never overrides a latched kill switch.
- [x] A02 RED/GREEN `neutral`: counts, per-report time, UART failure delta.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 3 failed, 28 passed in 0.40s: neutral behavior/counts absent.
  - GREEN: same exact command -> 31 passed in 0.36s.
  - Missing legacy UART counters are recorded as unavailable, never as a zero delta.
- [x] A03 RED/GREEN `cancel` and `lease` with the fake's clock.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 2 failed, 32 passed in 0.54s: cancellation/lease not implemented.
  - GREEN: same exact command -> 34 passed in 0.41s. Worker cancellation uses Bridge.cancelled; lease uses one neutral POST, 3.2 s silence and one result GET.
- [x] A04 RED/GREEN `frames`, with and without `--fetch`; no image retained.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 4 failed, 34 passed in 0.60s: frame polling/downloads absent.
  - GREEN: same exact command -> 38 passed in 0.53s. Metadata sampling, at most three in-memory JPEG downloads, stale IDs and HTTP 503 covered.
- [x] A05 RED/GREEN `typing` and `pointer`: `--actuate` gate proven by zero
  input requests on the fake, three profiles, T1 and T2 checks, `--verify`
  through an injected reader, legacy firmware fallback, single release on failure.
  - RED (actuation): `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 10 failed, 38 passed in 0.68s: actuation gates/profile execution absent.
  - Actuation implementation: same command -> 48 passed in 0.65s. Timing uses the injected clock; synthetic report time drives timing assertions.
  - RED (verification): same command after verification/failure tests -> 3 failed, 51 passed in 0.80s: --verify not implemented. Operator explicitly approved lazy installed Pillow for --verify in this session. Final code uses that bounded in-memory decoder; no added dependency/install or adapter.
  - Cancel-interrupt regression: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py -k interrupt_during_cancel -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> RED 1 failed, 54 deselected in 0.34s (duplicate release), GREEN 1 passed, 54 deselected in 0.36s.
  - Independent checks: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py -k 'not verify and not verification' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 51 passed, 4 deselected in 0.88s.
  - Ruff: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check wireless_kvm/accept.py tests/test_wireless_accept.py` -> All checks passed!
  - GREEN (verification and failure gates): same full acceptance command -> 55 passed in 0.96s. Verification reads one post-barrier frame per profile, accepts only non-fuzzy matches and records counts only.
- [x] A06 `safe` stage, exit codes, `docs/hardware-acceptance.md`.
  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 4 failed, 60 passed in 0.96s: safe orchestration absent.
  - GREEN: same exact command -> 64 passed in 0.75s. Safe order/early stop, only neutral reports, configuration fallback/pinning (mock reads only), and invalid-limit refusals covered.
  - Guide documents all stages, operator preparation, record interpretation and the explicit statement that the implementer ran no hardware acceptance.
  - Measurement regressions RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py -k 'failed_per_report_counts or failed_frame_download' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 2 failed, 64 deselected in 0.41s. GREEN: full acceptance command -> 66 passed in 0.79s. Request metering retains Device's type/cancellation/resend behavior and counts attempted reports, including failed calls; planned totals remain separate.
  - Terminal/cleanup regressions RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py -k 'refusal_with_failed or cancel_final_result' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 2 failed, 66 deselected in 0.40s. GREEN: full acceptance command -> 68 passed in 1.85s. A stale cancel CRC fails, and failed cleanup takes precedence over a refusal (exit 1).
  - Final affected suite: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_accept.py tests/test_wireless.py tests/test_wireless_tls.py tests/test_wireless_agent.py tests/test_wireless_sequence.py tests/test_timeline.py tests/test_sequence_wire.py tests/test_textreader.py tests/test_engine.py tests/test_agent_kit.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short` -> 686 passed, 19 subtests passed in 40.19s. All synthetic or pytest-local loopback fakes.
  - Final Ruff: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -m ruff check wireless_kvm/accept.py tests/test_wireless_accept.py` -> All checks passed!
  - `git diff --check` -> exit 0. Verified other tasks.md sections unchanged and original CRLF preserved. No existing module edited; no app/device/model services, hardware or external network used; no credentials/runtime data read; no commit.
  - Cleanup: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"` -> exit 0, directory absent.


## Track B: phone controller (`ps-phone`)

- [x] B01 RED/GREEN `phone_bundle.py`: allowlist, deny list with planted
  credential and runtime files, links refused, deterministic archive, manifest.

  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_phone_bundle.py -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> `6 failed, 2 skipped in 0.33s`; missing `wireless_kvm.phone_bundle`, not a missing tool.
  - GREEN: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_phone_bundle.py -k 'not wireless_kvm.preflight' -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> `9 passed, 2 skipped, 1 deselected in 1.90s`. OS symlink creation is
    unavailable; injected Windows reparse refusal passes. Four extracted-tree
    imports pass with isolated Python. Fifth import awaits B02's preflight module.
    No phone verification; bundle tests use planted synthetic files only.

  - Deny-list edge-case RED/GREEN (directory named `token.py` is not Python
    source): `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_phone_bundle.py -k allowlist -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> RED `1 failed, 12 deselected in 0.43s` (the planted file-open guard
    caught the directory bypass); GREEN `1 passed, 12 deselected in 0.16s`.
    Added simulated symlink metadata coverage as well as reparse metadata, so
    link refusal is tested even where actual OS symlink creation is unavailable.
- [x] B02 RED/GREEN `preflight.py`: import report, missing module, memory,
  `--ocr` through an injected reader.

  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_preflight.py -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> `9 failed in 0.36s`; missing preflight module.
  - GREEN: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_preflight.py tests/test_phone_bundle.py -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> `19 passed, 2 skipped in 2.85s`; all five isolated bundle entry-point
    imports now pass. OCR timings use an injected reader and synthetic panel.
    Actual Termux imports, local model availability and phone OCR times remain unverified.
- [x] B03 RED/GREEN `remote.py`: `--bind-route` address classes and refusals,
  configuration fallback without `mcp-client.json`.

  - RED: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_remote_launcher.py -q -p no:cacheprovider --basetemp=.pt-tmp`
    -> `34 failed in 0.64s`; missing route resolver/injection and fallback behavior.
  - GREEN: same command -> `34 passed in 0.24s`. All address classes, public/
    wildcard refusal, mutually exclusive flags, fake unsent UDP route lookup and
    both synthetic configuration paths pass. Explicit --bind uses the same
    private-address restriction, preserving the spec's never-public listener rule.
    No real socket, credentials, controller or listener used by these tests.
- [x] B04 `wireless_kvm/termux/` scripts. Written from the package evidence in
  the Redmi research; not run.

  - Written only: native package installation, strict data-only env parser,
    foreground launcher, disabled runit service/log service, and Boot hook.
    No shell script, package installation, service or phone operation was run.
    Package names (notably python-onnxruntime and opencv-python) remain unverified.
  - Static verification command (PowerShell, from this checkout):

    ```powershell
    $trackScript = @'
    from pathlib import Path
    files=[p for p in Path('wireless_kvm/termux').rglob('*') if p.is_file()]
    assert len(files)==7
    assert all(b'\r' not in p.read_bytes() for p in files)
    scripts=[p for p in files if p.suffix=='.sh' or p.name in ('run','00-pocket-agent')]
    assert len(scripts)==5
    assert all(p.read_bytes().startswith(b'#!/data/data/com.termux/files/usr/bin/sh\n') for p in scripts)
    print('7 Termux files: LF; 5 script shebangs valid. Static only; not run.')
    '@
    & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c $trackScript
    ```

    Result: `7 Termux files: LF; 5 script shebangs valid. Static only; not run.`
- [x] B05 `docs/phone-controller.md`.


  - Written guide covers install order, bundle/manifest verification, operator-only
    credential provisioning, foreground start, shell review, service/Boot, MIUI,
    first unlock and CPU-only OCR. Every phone verification row is `written`.
    Reviewed against Part B and the scripts; no phone execution claimed.

### Track B final verification (local synthetic fixtures only)

- `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_phone_bundle.py tests/test_preflight.py tests/test_remote_launcher.py tests/test_http_transport.py tests/test_driver.py tests/test_mcp_native_startup.py tests/test_agentic_engine.py tests/test_wireless_sequence.py tests/test_workflow.py tests/test_engine.py tests/test_script.py tests/test_timeline.py tests/test_sequence_wire.py tests/test_textreader.py -q -p no:cacheprovider --basetemp=.pt-tmp`
  -> first broad run `697 passed, 7 skipped in 21.35s`; final run after the
  token-directory fix `697 passed, 7 skipped in 13.89s`. Two skips are actual
  symlink-creation limits in the new bundle tests; five are existing workflow
  link tests. Injected symlink/reparse checks pass. All five isolated entry-point
  imports pass from the extracted real checkout.
- `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache wireless_kvm/phone_bundle.py wireless_kvm/preflight.py wireless_kvm/remote.py tests/test_phone_bundle.py tests/test_preflight.py tests/test_remote_launcher.py`
  -> `All checks passed!`
- `git diff --check` -> exit 0, no output.
- Cleanup: `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"` -> exit 0, no output; a subsequent local assertion confirmed `.pt-tmp removed.`
- Existing `remote.py` and `tasks.md` keep CRLF; all new files use LF.
- No spec deviation requiring another module. Explicit `--bind` is restricted
  along with route-selected binding to uphold the never-public endpoint contract.
  The bundle also refuses hardlinked sources, following the workflow reader.
  Env autonomy durations accept positive integer seconds (direct CLI retains its
  existing floating-point option).
- Phone package availability, OCR/model setup, shell/service execution, restart,
  first unlock, display-off endurance and network/end-to-end acceptance are open
  lead/operator checks, not implementation verification.

Static review of the 25 project modules reachable through the five entry points
and their wireless/engine/HTTP imports found the following Windows constructs.
No module was executed for this audit. No winreg or ctypes.windll match occurs
in that closure; other Windows-only helper modules are not imported on this path.

| Location | Windows construct | Linux status |
| --- | --- | --- |
| wireless_kvm/remote.py:32 | os.name == "nt"; icacls | Guarded; POSIX chmod branch |
| wireless_kvm/bridge.py:26,29 | os.name != "nt"; ctypes.WinDLL("Ws2_32.dll") | Guarded; returns first on Linux |
| agent_kit/approval_review.py:212,215,226,227 | platform=os.name; platform != 'nt'; WinDLL advapi32/kernel32 | Guarded; POSIX permissions branch returns first |
| agent_kit/approval_review.py:295,298 | os.name == 'nt'; WinDLL GetLongPathNameW | Guarded |
| agent_kit/approval_review.py:355,356,358 | os.name == 'nt'; msvcrt import/locking | Guarded; fcntl alternative |
| agent_kit/approval_review.py:438,439,441 | os.name == 'nt'; msvcrt import/locking | Guarded; fcntl alternative |
| agent_kit/typing_secrets.py:220,222 | sys.platform != "win32"; WinDLL advapi32 | Guarded; Windows secret resolver refuses Linux; not enabled by the phone launcher |

## Phone checks (lead over ADB, operator where marked)

- [x] P01 Install Termux and Termux:Boot. Operator: confirm the install prompt
  on the phone, or install the two staged APKs from the phone's file manager.
  - Latest operator decision on 2026-11-12: proceed with native Termux on stock
    Android; rooting/replacement OS deferred. Both APK hashes rechecked against
    the recorded official GitHub digests. `adb install -r
    .tmp/redmi-setup/termux-arm64.apk` returned
    `INSTALL_FAILED_USER_RESTRICTED: Install canceled by user`; the subsequent
    `adb shell pm list packages com.termux` initially returned no packages.
    After the operator installed them, ADB confirmed Termux 0.118.3 and Boot
    0.8.1. Termux bootstrap initialized; ARM64 package tools and `run-as` access
    verified. Boot's activity was already launched. No verifier/security setting
    was changed.
- [x] P02 Run `install.sh`; record each package and import result.
  - Native package names corrected from `python-pyyaml`/`geos` to
    `libyaml`/`libgeos`, with PyYAML built through pip. Added setuptools-scm
    and meson-python from upstream build requirements, and exposed the
    installed NumPy pkg-config directory for Shapely. Shell syntax passes.
  - `adb run-as` setup needed the command-local environment variable
    `TERMUX_EXEC__SYSTEM_LINKER_EXEC__MODE=disable`: otherwise Perl identified
    the Android linker as itself and xdg-utils failed configuration. With the
    variable, `dpkg --configure -a` completed; OS security settings unchanged.
  - After USB reconnected, supplied the missing dbus library for Qt/OpenCV and
    completed native pyclipper/Shapely/PyYAML builds. A one-time phone installer
    completed independently of the intermittent USB session: exit 0.
  - Final phone preflight: Python 3.14.10, NumPy 2.5.4, Pillow 13.0.0, ONNX
    Runtime 1.31.1, OpenCV 5.1.0, pyclipper 1.4.0, RapidOCR 3.10.0, Shapely
    2.2.0 and PyYAML 6.0.3 all import. ONNX providers: NNAPI, XNNPACK, CPU.
    Runtime emits an Android platform warning; CPU inference is verified below.
  - Local bundle/preflight tests: 21 passed, 2 skipped in 2.95s. First sandbox
    run could not access pytest's temporary directory; approved rerun passed.
- [x] P03 Preflight with `--ocr`; record the times.
  - Existing local model hashes verified on the phone. `python -B -m
    wireless_kvm.preflight --ocr` -> exit 0, six generated lines read.
    First pass 3516.684 ms. Warm ROI: [911.026, 863.133, 892.684, 861.348,
    870.864] ms; unchanged cache: [3.740, 3.771, 4.394, 3.680, 3.748] ms.
    ADB-launched process while charging; no real screen or endurance claim.
- [x] P04 Transfer the bundle; verify the manifest on the phone.
  - Archive transferred to `Download/PocketAgent-Setup/pocket-agent.tar.gz`;
    phone `sha256sum` matches reviewed build
    `f34902132f8dd28a895e16cc051bf5bea21761ec92d6fe1e424834c5ff9bf0f4`.
    The installer package-name correction produced validation archive
    `f42681e7f7ce8343242f10d7b28130b76141c0d6b0d35c346cdb369f1bfce41a`.
    It was transferred via base64 over ADB into Termux private home, hashed,
    extracted into `$HOME/pocket-agent`, and all 103 manifest entries verified
    on the phone. Windows ADB binary stdin truncated at byte 0x1a; encoded
    transport avoids that corruption. No credentials or runtime state bundled.
    Later wireless ADB access completed the refreshed archive transfer and all
    105 manifest payload checks in Termux private home.
  - Bundled phone tests: initially 532 passed before a missing legacy fake;
    after extracting that shared fixture, 566 passed before a missing benchmark
    helper. Both omissions corrected; legacy benchmark imports the standalone
    fake. Added an archive test for transitive local test imports: observed RED
    for the missing benchmark. Final affected PC suite: 367 passed, 2 skipped
    in 5.54s; Ruff clean.
  - Final bundled phone command: `python -B -m pytest tests -q
    -p no:cacheprovider --tb=short --maxfail=1` -> 630 passed, 2 skipped,
    1 ONNX Android-platform warning in 20.54s. Android lacks `os.link`; skip
    only the two physical hard-link fixtures and retain metadata refusal coverage.
    Windows verification: `.venv-agentic/Scripts/python.exe -B -m pytest
    tests/test_workflow.py -q -p no:cacheprovider
    --basetemp=artifacts/pocket-standalone/workflow-portability-check --tb=short
    --maxfail=1` -> 38 passed, 5 symlink-privilege skips in 1.75s; Ruff clean.
- [x] P05 Synthetic MCP over loopback on the phone: six tools, 23 workflows,
  refusal without the token, S3 absent.
  - Python probe imported `test_agentic_engine.server` and
    `test_http_transport.running/request/modern`, using a temporary synthetic
    token and fake device. HTTP 401 without bearer; HTTP 200 for `tools/list`
    and `run` with `list=true`; six tools and 23 workflows; autonomy off,
    paused true, zero device calls. Context managers closed the listener and
    temporary directory. No real service or remote network was started.
- [x] P06 Provision device token and certificate locally.
  - the operator explicitly authorized the lead to complete local credential transfer
    and use the saved S3 address on 2026-11-12. Verified identical bytes on the
    phone without printing values. Private directory 700, credential files 600;
    phone-local client paths and a separate new HTTP bearer. No provider export.
- [ ] P07 Display-off run of 30 minutes; MIUI autostart and battery settings.
  - Termux/Boot added to Android device-idle exemptions; background app-op already
    allows execution. MIUI rejected the screen-timeout write; no setting changed.
    Brief scrcpy display-off check ended awake, so no endurance pass is claimed.
  - After first reboot, UI inspection confirmed both MIUI autostart switches
    checked. Termux's separate battery policy was "Battery saver (recommended)";
    it now shows "No restrictions". A direct Boot battery link exposed no separate
    package panel. Thirty-minute screen-off acceptance still has not run.
- [x] P08 Service restart and reboot behavior, including first unlock.
  - Foreground real MCP startup passed, then stopped before enabling runit.
    `sv-enable pocket-agent`, `sv -w 10 up ...`, and `sv -w 10 restart ...`
    passed. Restart changed PID and epoch; startup remained paused, autonomy off,
    zero admitted actions. Boot hook installed; later reboot evidence follows.
  - Reboot was then requested once; the ADB command timed out and the previous
    transport became offline. Initially the phone answered Wi-Fi but the old debug
    port was closed and discovery found no replacement.
    The operator subsequently unlocked/reported the phone; mDNS discovered the
    valid endpoint despite a mistyped port. Boot-completed was 1 and uptime
    394.93 s; runit was absent and MCP refused connections. Running the unchanged
    installed boot hook manually exited 0 and restored all six tools/23 workflows,
    HTTP 401 without bearer, paused/autonomy-off/zero-actions state.
  - After the battery-policy change, the second reboot recovered automatically.
    Verified after operator unlock: boot completed, uptime 323.64 s, runit service
    uptime 257 s. A temporary marker confirmed hook entry and exit 0. Live MCP
    returned six tools, 23 workflows and HTTP 401 without bearer, retaining paused
    state, autonomy off and zero admitted actions. The original boot hook was
    restored byte for byte, mode 700; marker, backup and UI XML scratch files
    removed. Evidence: `artifacts/pocket-standalone/phone-reboot-check-20261112.json`.
    Before-first-unlock startup remains unverified; this is one observed recovery,
    not evidence of unattended cold-boot or long-term reliability.
  - Real MCP loopback and temporary PC ADB-forward probes: six tools, 23 workflows,
    HTTP 401 without bearer; Wi-Fi port 8767 closed. The temporary forward was
    removed. Evidence: `artifacts/pocket-standalone/phone-service-20261112.json`.

## Board checks (operator present)

- [x] H01 Operator: power the S3, plug the Pro Micro into the target, give the
  capture dongle a live HDMI signal.
- [x] H02 `python -m wireless_kvm.accept safe`.
  - Phone command: `python -B -m wireless_kvm.accept safe --output
    .tmp/acceptance/phone-live-20261112.jsonl` -> exit 0, all six stages pass.
    Negotiated 250000 baud, absolute ready; 5120/5120 neutral reports, UART failure
    delta 0; cancellation and lease release verified. Mean batch 3.661 ms/report.
    13 distinct frame IDs in 3.001 s, last interval 243 ms, 1920x1080; no fetch.
    Sanitized PC artifact: `artifacts/pocket-standalone/phone-acceptance-20261112.json`.
- [ ] H03 Operator's word, an empty text editor focused on the target:
  `typing --actuate --verify` for both layouts in use, then `pointer --actuate`.
  - Explicit live-test authorization on 2026-11-12: detected GNOME Linux and `fr`
    from the screen, created a separate scratch document, then ran both stages
    from the Redmi. All three typing profiles passed 3/3 OCR fragments: 100
    characters plus Enter in 416.177/2747.306/23442.869 ms (robotic/normal/human).
    Five pointer moves per profile were acknowledged; release passed. A separate
    click-and-type engine checkpoint passed. US layout and independent cursor
    coordinate verification are not covered. Evidence: hardware-acceptance guide
    and `artifacts/pocket-standalone/live-profiles-20261112.json`.
- [ ] H04 Engine acceptance through the MCP host with `--engine`: one terminal
  workflow and one read-only diagnostic per target OS.
  - The existing Engine/WirelessAgentClient passed a scratch-editor sequence and
    click checkpoint in an operator-authorized harness with the MCP service stopped.
    This does not establish execution through MCP's review/approval path. The
    unmodified `gnome.terminal` workflow stopped at its first EXPECT: 5284 ms OCR
    exceeded its 3000 ms checkpoint budget. No Enter or diagnostic was sent by
    that failed run; later continuation results are recorded separately.
  - The inspected continuation opened a terminal but failed its output marker;
    a fixed launch delay was insufficient. A subsequent fresh observation
    confirmed a ready blank prompt. A new prompt-guarded `free -h` sequence passed
    both prompt/output checkpoints: 10 reports, 136.646 ms input, 13236.755 ms total
    (11097.517 ms OCR). No failed sequence was replayed. H04 stays open because
    the unmodified workflow and MCP approval execution are not established.
- [ ] H05 Compare the measured figures with the synthetic counts and estimates;
  update the findings document.
  - Neutral results compared with the estimated 4 ms/report and historical
    101-report/359-ms run in the speed findings. Actuating/profile comparisons
    are now recorded for the French editor: robotic met T1 (103 reports/two
    requests) and was 6.60x faster than normal. Broader acceptance remains open
    with H03/H04.

## Remote checks (operator signs in)

2026-11-13 scope update: N01-N03 are optional remote-client acceptance, not
prerequisites for the phone-local Codex route selected by the operator. A separate
Windows-off check still matters for the phone-local route; it does not require
a second Tailscale peer.

- [ ] N01 Install the selected VPN on the phone and on one client; operator signs in.
  - Official Tailscale 1.104.6 ARM64 archive hash verified; version/help commands
    execute natively in Termux and expose no-logs and userspace flags.
  - the operator explicitly approved activation and device/network metadata sharing
    with client logging disabled. `pocket-tailscale` now runs under runit, with
    active logging opt-out flag/environment verified and state directory 700.
    Account sign-in now completed: backend `Running`, online, zero peers.
    Do not ask for provider approval again. Second-client enrollment remains open.
  - Fixed the missing Termux `ALLOW_HOST` forwarding using synthetic shell tests:
    RED: 10 failed, 1 passed (unknown setting); GREEN: launcher plus HTTP suite
    142 passed in 4.82 s on the phone. Ruff clean. Launcher installed with its
    prior copy backed up privately. The exact tailnet IPv4 Host is now configured;
    loopback binding and autonomy off retained through a deliberate MCP restart.
  - Diagnosed the false login failure: server registration succeeded, then the
    daemon received SIGSYS at `faccessat2` during automatic-update detection.
    `tailscale ... set --auto-update=false --update-check=false` before approval
    avoided the crashing path. Updates are manual. Enrollment then passed, and
    a deliberate daemon restart retained the addresses and recovered without
    sign-in. No binary replacement or Android security change.
- [ ] N02 Start the endpoint with `--bind-route`; from the client: refusal
  without the token, `tools/list` with it; confirm no wildcard listener.
  - Phone-side checks passed after MCP restart: six tools, 23 workflows, paused,
    autonomy off, zero actions. Exact tailnet Host over loopback: 200 with bearer,
    401 without; invalid Host and Origin: 403. This is not a second-peer test.
- [ ] N03 Windows PC off: repeat N02, then the S4 end-to-end check.


## F-TAIL — typing completion and verification (2026-11-12)

Scope: assigned host files and synthetic tests only; no services, network, capture,
input, downloads, firmware changes or commits. Live evidence is supplied by the
lead; all timings produced here are **PC, synthetic**, not phone/hardware results.
The sandbox denies the external skill paths, so their files could not be loaded;
the brief's Karpathy rules are applied directly. Existing line endings retained.
`P` below means `& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe'`.
All pytest commands use `P -B -m pytest <arguments>` from this checkout.

- F1 RED: `tests/test_wireless_accept.py -k typing_three_profiles -q -p no:cacheprovider --basetemp=.pt-tmp`
  → **2 failed, 71 deselected in 0.41s**. Existing suffix occurs six times on the screen.
- F1 repeat RED: `tests/test_wireless_accept.py -k typing_repeat -q -p no:cacheprovider --basetemp=.pt-tmp`
  → **2 failed, 2 passed, 73 deselected in 0.41s**. Valid repeat options refused (option missing).
- F1 GREEN: `tests/test_wireless_accept.py -k 'typing_repeat or typing_three_profiles' -q -p no:cacheprovider --basetemp=.pt-tmp`
  → **6 passed, 71 deselected in 0.44s**. All 25-character windows unique across 30 lines;
  lowercase/digit/space markers, per-line/per-profile counts, repeat bounds and T1 checked.
- F2 RED: `tests/test_wireless_accept.py -k 'verify_requires or verify_collapses or verify_reads' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **5 failed, 75 deselected in 1.53s**. Extra suffix accepted; exact diagnostics and repeat batching absent.
- F2 split-box RED: `tests/test_wireless_accept.py -k separate_extra -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **1 failed, 80 deselected in 0.72s**. Extra same-row OCR box accepted.
- F2 GREEN: `tests/test_wireless_accept.py -k 'verify_requires or verify_collapses or verify_reads or separate_extra' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **6 passed, 75 deselected in 1.42s**. Exact normalized rows, missing/extra tail,
  fuzzy substitution, split-box suffix, one barrier/read per repeated profile;
  no typed/OCR text in records/stdout. Record version raised to 2; fragments retired.
- F3 RED: `tests/test_timeline.py tests/test_keys.py -k 'french_shortcuts or layout_shortcuts or layout_combo' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **9 failed, 13 passed, 53 deselected in 0.33s**. US-position shortcuts and missing resolver.
- F3 GREEN: `tests/test_timeline.py tests/test_keys.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **75 passed, 6 subtests passed in 0.36s**. Added resolver only in keys.py;
  Compiler KEY/HOLD/RELEASE uses its existing layout. No wireless_client change needed:
  its Compiler construction already passes layout. US and legacy parse_combo unchanged.
- Shortcut search: `rg -n 'parse_combo|Compiler\(' wireless_kvm agent_kit -g '*.py'`.
  Unchanged: Bridge._plan explicitly accepts physical key names (has no target layout);
  WirelessAgentClient.key and script prevalidation validate syntax, not compile HID.
  Those existing legacy/validation paths retain their contracts. Timeline compiler is
  the layout-aware wireless engine path. No engine, workflows or textreader edits.
- F4 RED: `tests/test_wireless_sequence.py -k delivery_barrier -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **6 failed, 106 deselected in 0.46s**. No barrier metadata/report; failure on missing barrier falsely acknowledged.
- F4 first implementation check hit a mechanical over-broad replacement in the
  unrelated release branch (SyntaxError); removed that accidental line immediately.
  The short barrier command reported **6 failed, 106 deselected in 0.52s**;
  the chained integration invocation's initial output was truncated, so no footer claim.
- F4 GREEN: `tests/test_wireless_sequence.py -k delivery_barrier -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **6 passed, 106 deselected in 0.27s** after correction.
- F4 integration: `tests/test_wireless_accept.py tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **14 failed, 179 passed in 3.00s**. Expected extra-report counts/timing, T2,
  and cancellation identity needed barrier-aware assertions. T2 now four reports
  in one request; T1 unchanged. Cancellation identity includes the neutral barrier.
- F4 count integration rerun: `tests/test_wireless_accept.py tests/test_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **1 failed, 192 passed in 3.33s**. Benchmark transport order assumption corrected
  by comparing named transports instead of their positions.
- Broad import-consumer command (all paths listed in the final verification entry)
  → **3 failed, 1031 passed, 6 subtests passed in 22.16s**. One stale bridge
  keepalive count; two stale engine-test assertions expect two reports instead of
  three. Requested explicit scope for only those two engine-test count updates;
  no engine production code change is needed or authorized.
- F1 assumption: "fragment" means the old 25-character verification windows,
  strengthened to every contiguous 25-character window. Single-character
  fragments necessarily repeat in 100-character lowercase/digit/space lines.
- F1 abort-record RED: `tests/test_wireless_accept.py -k repeat_transport_failure -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **1 failed, 81 deselected in 0.41s**. Failed repeated line was absent from
  per-line results. Preserve the attempted line and partial totals before aborting.
- Integration after abort-record fix: `tests/test_wireless_accept.py tests/test_wireless_sequence.py tests/test_pocket_speed_review.py tests/test_timeline.py tests/test_keys.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **301 passed, 6 subtests passed in 3.27s**.
- Ruff: `P -m ruff check wireless_kvm/accept.py wireless_kvm/bridge.py wireless_kvm/timeline.py kvm/keys.py tests/test_wireless_accept.py tests/test_wireless_sequence.py tests/test_pocket_speed_review.py tests/test_timeline.py tests/test_keys.py`
  → **All checks passed!**
- F2 diagnostic tie RED: `tests/test_wireless_accept.py -k exact_screen_line_wins -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **1 failed, 82 deselected in 0.55s**. A near-match row preceding a complete
  exact row won a prefix tie. Exact row equality now takes precedence; prefix
  comparison is used only for failure diagnostics.
- F5 docs now describe the deliberate lines, repeats, exact verification and v2
  records; note the historical la/laz/lazy and weak 3/3 result. New live result
  table is pending live run. Protocol explains done/endpoint/barrier limits;
  engine Limits describes target-layout shortcuts and new acceptance pending.

- F2 diagnostic tie GREEN: `tests/test_wireless_accept.py -k exact_screen_line_wins -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **1 passed, 82 deselected in 0.61s**.
- Broad import-consumer command (both runs used exactly these arguments):
  `tests/test_wireless_accept.py tests/test_wireless_sequence.py tests/test_timeline.py tests/test_keys.py tests/test_wireless_agent.py tests/test_engine.py tests/test_agentic_engine.py tests/test_pocket_speed_review.py tests/test_wireless_tls.py tests/test_wireless_frames_benchmark.py tests/test_server.py tests/test_wireless.py tests/test_typing_secrets.py tests/test_script.py tests/test_typing_privacy.py tests/benchmark_input_latency.py tests/benchmark_wireless_sequence.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → latest **2 failed, 1034 passed, 6 subtests passed in 18.62s**.
  Only failures: `test_finalize_failure_retains_executed_input_counts` and
  `test_save_collision_retains_execution_result_and_does_not_overwrite`, both in
  `tests/test_agentic_engine.py` (lines 453/465), each expecting reports == 2,
  actual == 3 (key down, key up, delivery barrier). These assertions were not
  edited because that engine-test file is outside the named bridge/timeline scope.
  A scope-extension question is pending; the engine track/lead can change those
  two expectations to 3. No production engine change is needed.
- Import search: `rg -l 'wireless_kvm\.(bridge|timeline|accept)|from wireless_kvm import (.*\b)?(bridge|timeline|accept)|from kvm(\.keys)? import|import kvm.keys' tests -g '*.py'`.
  All 17 returned files are included in the broad command above. Wireless-client
  coverage is in test_wireless_agent.py and test_agentic_engine.py; there is no
  test_wireless_client.py file. No benchmark command contacting hardware ran.
- Additional shortcut search included `resolve_key`/`parse_keys`: script's
  `resolve_key` only validates alias statements; kvm.agent's parsers serve the
  separate core REST path, outside the wireless Compiler track. Neither changed.
- Decisions: sequence-only barrier, one report, zero delay, original state and
  request digest preserved. Empty timelines stay no-ops; per-report legacy avoids
  the extra HTTPS request. Barrier acknowledgement is USB collection of original
  reports, never application success. Added count is explicit even on failure.
- Current limitation: scoped checks pass, but whole acceptance is not declared
  complete while the two out-of-scope engine assertions remain stale. New live
  phone/board acceptance belongs to the lead and remains pending live run.

- Scoped final rerun: `tests/test_wireless_accept.py tests/test_wireless_sequence.py tests/test_pocket_speed_review.py tests/test_timeline.py tests/test_keys.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
  → **302 passed, 6 subtests passed in 7.05s**. Ruff on the nine changed Python
  files listed above → **All checks passed!**
- Scope extension explicitly authorized by the operator: "Allow the two count updates".
  Updated ONLY the two report-count assertions in tests/test_agentic_engine.py
  from 2 to 3. Earlier pending-scope notes are superseded by this authorization.

- FINAL broad verification (same 17-file command recorded above):
  → **1036 passed, 6 subtests passed in 25.71s** (exit 0).
- FINAL Ruff:
  `P -m ruff check wireless_kvm/accept.py wireless_kvm/bridge.py wireless_kvm/timeline.py kvm/keys.py tests/test_wireless_accept.py tests/test_wireless_sequence.py tests/test_pocket_speed_review.py tests/test_timeline.py tests/test_keys.py tests/test_agentic_engine.py`
  → **All checks passed!** (exit 0).
- `git diff --check` → exit 0 (only Git's existing LF-to-CRLF advisory for the two
  originally LF timeline files). Byte check confirmed no mixed endings in the 14
  changed files. Original LF/CRLF styles retained; no commit or index change.
- Cleanup command:
  `P -B -c "import pathlib, shutil; p = pathlib.Path('.pt-tmp'); assert p.resolve().parent == pathlib.Path.cwd().resolve(); shutil.rmtree('.pt-tmp', ignore_errors=True); assert not p.exists(); print('.pt-tmp removed')"`.
  No Remove-Item or escalation used. Only synthetic pytest scratch is removed.

Final track state (supersedes intermediate failures/pending scope above):
- [x] F1 deliberate 100-character lines, unique 25-character windows, repeat 1–10,
  per-line records including partial failures and per-profile totals.
- [x] F2 exact complete normalized rows; one read/profile; private v2 diagnostics.
- [x] F3 target-layout Compiler shortcuts, unchanged legacy/US parser behavior.
- [x] F4 sequence-only zero-delay delivery barrier, counts/state/failure tests.
- [x] F5 docs, dated historical correction and pending-live result table.
- [x] All affected tests and Ruff pass, including the two explicitly authorized
  engine-test expectation updates. No production engine/wireless-client change.
- [ ] Lead reviews diff, commits and performs fresh live phone/board acceptance.

No unresolved implementation questions. Live acceptance is not claimed. The only
scope extension was the explicitly authorized pair of engine-test count updates;
external skill files remained unreadable under sandbox policy.

## F-OCR — fx-ocr implementation (2026-11-12)

Scope: synthetic-only checkpoint/OCR fix; no app, services, network, hardware,
screen capture, real input, credentials or runtime records accessed. No commit.
Only assigned files are changed; preserve their existing newline conventions.
Required project guidance read in order. Installed skills under .codex are
permission-denied, so the supplied Karpathy principles are applied directly.
fx-common.txt is outside the permitted folder and was not included in the visible
paste; no outside read attempted. The pasted assignment governs this track.

Commands/results below use PowerShell from this checkout. All measured speed
figures in this section are **PC, synthetic**, never phone/hardware acceptance.

### O1 — final fresh look

- Added injected-clock tests: appearance at 1 s with 5 s OCR/3 s budget,
  never-appearing conditions, NOT, STOP/CONTINUE, and cancellation inside OCR.
- First targeted invocation had a test-source newline typo (collection error,
  not a valid RED); corrected it before implementation.
- RED: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py -k 'slow_read or final_look or cancellation_during' -q -p no:cacheprovider --basetemp=.pt-tmp
  -> 5 failed, 1 passed, 39 deselected in 0.34s; failures: missing final capture.
- Implementation: unsuccessful text/NOT readings get exactly one capture requested
  at/after the deadline. No timeout passes. Unchanged exact-frame cache reuse is
  retained. CHANGE/STABLE, binding/epoch checks and cancellation are unchanged.
- GREEN: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp
  -> 45 passed in 0.34s.
- Timing clarification: synchronous OCR cannot be preempted. The required two
  5 s reads finish at 10 s with a 3 s budget, so a strict budget + one-read wall
  bound (8 s in that example) is impossible. Work is bounded to the in-flight
  read plus one final capture/read after expiry; there is no second poll budget.

### O2 — post-input settle

- RED: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py -k 'settle or animation or final_look_preserves' -q -p no:cacheprovider --basetemp=.pt-tmp
  -> 6 failed, 2 passed, 45 deselected in 0.35s; missing settle/read reduction.
- Poll frame metadata only after acknowledged input and before a text/NOT
  checkpoint's first capture. Require advancing frame IDs plus equal CRC or
  stable >= 2; a frozen metadata ID cannot satisfy settling. Bound wait by
  min(600 ms, remaining budget), report settle_ms, fall back with missing metadata.
  Guard cancellation around every metadata request and before capture/read.
- GREEN: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py -q -p no:cacheprovider --basetemp=.pt-tmp
  -> 53 passed in 0.29s. Animation costs one read; deadlines and cancel preserved.

### O3 — measurement and OCR threads

- Verified installed RapidOCR 3.10.0 and its lazy configuration's
  EngineConfig.onnxruntime.intra_op_num_threads (-1 by default).
- Tests added before implementation. Initial invalid-value fake lacked the
  engine stub (AttributeError); corrected the fake and reran before implementation.
- RED: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_textreader.py -k 'ocr_threads or resolution_benchmark' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=line
  -> 13 failed, 1 passed, 61 deselected in 0.35s. Configuration remained -1,
  invalid values did not raise, and the synthetic size-sweep helper was absent.
- Implemented POCKET_OCR_THREADS validation (one digit 1..8; unset unchanged),
  applied before lazy model creation. No perception.py change needed.
- Added --sizes / --repeats to tests/benchmark_textreader.py. Existing default
  benchmark preserved. 26 generated cases, Pillow's bundled font only:
  dark/light x 13/14/15/16 px x 6/40/120 lines plus two GNOME-like overviews.
  Genuine inference uses warm models and a fresh cache binding per sample.
  Exact-match recall does not use fuzzy matching. A smaller size must retain
  every baseline-recalled label in every case.
- GREEN: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_textreader.py -q -p no:cacheprovider --basetemp=.pt-tmp
  -> 75 passed in 4.74s.
- Measurement command (PC, synthetic):
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B tests/benchmark_textreader.py --sizes --repeats 2 > .pt-tmp/ocr-resolution.json

### O4 — optional early exit: skipped

Incremental OCR grows edge-touching regions, closes them over old lines, then
publishes one complete bounded cache atomically. Returning early would need a
separate partial-result/cache API and engine cache rules, or risk treating an
incomplete read as complete. This is outside a small safe change. Cache
publication, detection bounds and full-image coordinates remain unchanged.

### O5/O6 — stock workflows and documentation

- RED: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_workflow.py -k 'linux_workflows_use_phone' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  -> 1 failed, 43 deselected in 0.24s; missing regional/budget/readiness changes.
- GNOME terminal search uses top/12000 ms; shell readiness now checks $/#/> with
  12000 ms rather than trusting an application title before the prompt exists.
  No fixed coordinates are invented for terminal output.
- All seven linux.* diagnostics retain their existing 1 s device wait and add
  EXPECT STABLE WITHIN 12000 ELSE STOP before READ. STABLE retains its existing
  semantics (equal frames, not command success) and cannot take an IN region.
  Whole diagnostic READs intentionally stay uncropped to avoid losing output.
- GREEN: & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_workflow.py -k 'linux_workflows_use_phone or shipped_workflows' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  -> 2 passed, 42 deselected in 3.09s; both layouts prevalidated. All verified
  headers still say synthetic parse only. No phone/target result claimed.
- docs/pocket-engine.md covers final-look timing, settle_ms, thread validation,
  exact phone benchmark commands, workflow assumptions and synthetic-only scope.

### O3 — completed size sweep (PC, synthetic)

RapidOCR 3.10.0; existing local CPU ONNX models; POCKET_OCR_THREADS unset;
two samples per case; warm models, cold frame cache. CPU load is not isolated.
Benchmark exit 0. Median read times below are **PC, synthetic**, in ms.
Each cell is read_ms / exact labels matched; ground truth count is in the case name.

| Generated case | 1920 | 1600 | 1280 | 960 |
| --- | ---: | ---: | ---: | ---: |
| dark-13px-6lines | 1672.740 / 1/6 | 1100.454 / 1/6 | 860.213 / 1/6 | 766.147 / 4/6 |
| dark-13px-40lines | 2499.869 / 40/40 | 2031.229 / 40/40 | 1937.688 / 40/40 | 1178.097 / 40/40 |
| dark-13px-120lines | 5015.248 / 120/120 | 3452.146 / 120/120 | 3199.328 / 120/120 | 2742.737 / 120/120 |
| dark-14px-6lines | 1501.283 / 1/6 | 1409.968 / 2/6 | 862.147 / 3/6 | 640.034 / 6/6 |
| dark-14px-40lines | 2120.538 / 40/40 | 2192.553 / 40/40 | 1572.314 / 40/40 | 1132.262 / 40/40 |
| dark-14px-120lines | 4169.868 / 120/120 | 4051.515 / 120/120 | 2658.902 / 120/120 | 2318.417 / 120/120 |
| dark-15px-6lines | 1740.316 / 1/6 | 1293.879 / 5/6 | 942.762 / 3/6 | 613.075 / 6/6 |
| dark-15px-40lines | 2377.184 / 40/40 | 1964.973 / 40/40 | 2097.990 / 40/40 | 1112.738 / 40/40 |
| dark-15px-120lines | 3781.761 / 120/120 | 4036.163 / 120/120 | 2985.408 / 120/120 | 2424.943 / 120/120 |
| dark-16px-6lines | 1480.148 / 2/6 | 1286.581 / 6/6 | 972.731 / 5/6 | 674.907 / 6/6 |
| dark-16px-40lines | 2221.661 / 40/40 | 1819.851 / 40/40 | 1685.490 / 40/40 | 1231.692 / 40/40 |
| dark-16px-120lines | 4117.513 / 120/120 | 3502.981 / 120/120 | 3475.827 / 120/120 | 3170.972 / 120/120 |
| dark-overview | 1673.254 / 6/6 | 1108.472 / 6/6 | 853.938 / 6/6 | 644.401 / 6/6 |
| light-13px-6lines | 1552.890 / 1/6 | 1078.463 / 2/6 | 1071.503 / 5/6 | 668.937 / 6/6 |
| light-13px-40lines | 2379.820 / 40/40 | 1873.639 / 40/40 | 1483.335 / 40/40 | 1460.631 / 40/40 |
| light-13px-120lines | 3508.261 / 120/120 | 3337.120 / 120/120 | 2714.028 / 120/120 | 2549.128 / 120/120 |
| light-14px-6lines | 1816.711 / 3/6 | 1581.759 / 3/6 | 803.934 / 6/6 | 551.215 / 6/6 |
| light-14px-40lines | 2208.047 / 40/40 | 2022.378 / 40/40 | 1499.305 / 40/40 | 1147.174 / 40/40 |
| light-14px-120lines | 3500.123 / 120/120 | 3709.561 / 120/120 | 2645.160 / 120/120 | 2232.918 / 120/120 |
| light-15px-6lines | 1407.081 / 3/6 | 1220.372 / 5/6 | 858.191 / 6/6 | 634.691 / 6/6 |
| light-15px-40lines | 2131.187 / 40/40 | 1921.489 / 40/40 | 1534.275 / 40/40 | 1112.686 / 40/40 |
| light-15px-120lines | 3610.003 / 120/120 | 3894.869 / 120/120 | 3007.778 / 120/120 | 2211.164 / 120/120 |
| light-16px-6lines | 1508.818 / 6/6 | 1225.519 / 6/6 | 798.408 / 6/6 | 665.952 / 6/6 |
| light-16px-40lines | 2105.265 / 40/40 | 2022.575 / 40/40 | 1504.554 / 40/40 | 1270.216 / 40/40 |
| light-16px-120lines | 3330.602 / 120/120 | 3907.378 / 120/120 | 3463.153 / 120/120 | 2443.790 / 120/120 |
| light-overview | 1494.588 / 6/6 | 1462.815 / 6/6 | 1220.740 / 6/6 | 531.114 / 6/6 |

| Max side | Sum of case medians, ms | Exact matches |
| --- | ---: | ---: |
| 1920 | 64924.779 | 1310/1340 |
| 1600 | 58508.702 | 1322/1340 |
| 1280 | 46709.102 | 1327/1340 |
| 960 | 36130.038 | 1338/1340 |

Initial choice (SUPERSEDED by the real-frame correction below): 960, preserving baseline labels
in all 26 cases (including 13–16 px text); 1338/1340 exact matches
versus 1310/1340 at 1920. This is PC, synthetic evidence only.
RapidOCR performs detection resizing internally and recognizes original-image
crops; returned boxes remain in full-image coordinates. No two-stage API added.

Additional behavior RED, before changing the default:
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_textreader.py -k 'selected_detector' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
-> 1 failed, 75 deselected in 5.01s; 1920 missed four of six 16 px lines.

Phone repeat command from the updated checkout (helper must be deployed by lead):
env -u POCKET_OCR_THREADS python -B tests/benchmark_textreader.py --sizes --repeats 2
POCKET_OCR_THREADS=2 python -B tests/benchmark_textreader.py --sizes --repeats 2
Repeat with 1, 4, 8; record those as phone, synthetic. No phone result here.

### Integration corrections and final verification

- After changing the detector default, updated the existing backend contract
  assertion from 1920 to 960. The new small-text test recognized all six lines;
  its initial top-edge tolerance was too tight for expanded detector boxes.
  Changed that assertion to compare full-image box centers to rendered line
  centers (within 16 px), still rejecting accidentally scaled coordinates.
- Kept generated benchmark fixture/accounting tests in the new
  tests/test_textreader_benchmark.py; bundled test_textreader.py remains
  self-contained. The optional phone bundle does not currently include
  benchmark_textreader.py: lead must deploy the benchmark helper separately for
  the documented phone measurement. No out-of-track phone_bundle.py change.
- First broad command:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_textreader.py tests/test_script.py tests/test_workflow.py tests/test_agentic_engine.py tests/test_wireless_accept.py tests/test_phone_bundle.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  -> interrupted, exit 1, no final pytest footer. Had reported failures at the
  stale 1920 assertion, box tolerance, and old total request count. It later
  blocked in the frozen injected-clock test described below.
- Isolated coordinate diagnosis:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_textreader.py -k selected_detector -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  -> 1 failed, 75 deselected in 2.60s; six labels matched, box tolerance failed.
- Corrected reader/benchmark tests:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_textreader.py tests/test_textreader_benchmark.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  -> 76 passed in 7.39s.
- Integration RED:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_textreader.py tests/test_textreader_benchmark.py tests/test_script.py tests/test_workflow.py tests/test_agentic_engine.py tests/test_wireless_accept.py tests/test_phone_bundle.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short --maxfail=1
  -> 1 failed, 299 passed, 5 skipped in 10.30s. T3 still required exactly nine
  total HTTP requests; metadata settling now adds /frames requests. Updated it
  to require the same nine non-metadata requests, two captures/timelines, at most
  two reader calls and added metadata polls.
- Repeating that exact command after the count correction was interrupted,
  exit 1 with no final footer: the autonomy-budget test injected a frozen clock
  that previously advanced only inside OCR. New settling legitimately waits
  before OCR. Its test now advances the injected clock through mocked sleep.
  No production timeout/cancellation/epoch guard was weakened.
- Targeted integration GREEN:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_engine.py -k 'time_budget_is_checked or t3_real' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  -> 2 passed, 75 deselected in 1.70s.
- Import search:
  rg -l 'textreader|agent_kit.engine|from agent_kit import engine' tests -g 'test*.py'
  -> engine, textreader, agentic_engine, wireless_accept, phone_bundle tests;
  added the new benchmark test plus required script/workflow and HTTP tests.
- Final affected suite, after all code changes:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_textreader.py tests/test_textreader_benchmark.py tests/test_script.py tests/test_workflow.py tests/test_agentic_engine.py tests/test_wireless_accept.py tests/test_phone_bundle.py tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  -> 542 passed, 7 skipped in 20.00s. Skips: five existing workflow
  symlink-privilege fixtures and two existing phone-bundle symlink fixtures.
- Initial Ruff found two closure references marked undefined after explicit del;
  captured reader/backend as lambda defaults. Subsequent Ruff passed. Final
  command and result, plus cleanup, recorded below after execution.

Open acceptance questions: lead must validate GNOME search in top half and the
conventional shell-prompt alternatives on the real target; measure threads on the
phone; deploy the standalone benchmark helper there; complete live MCP/terminal
acceptance. No phone, hardware, or end-to-end MCP success is claimed by this track.
No commit made; no app/service/controller started; no external access requested.

- Final Ruff:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/engine.py agent_kit/textreader.py tests/test_engine.py tests/test_textreader.py tests/test_textreader_benchmark.py tests/test_workflow.py tests/test_agentic_engine.py tests/benchmark_textreader.py
  -> All checks passed! (exit 0).
- Cleanup precheck:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c "from pathlib import Path; p = Path('.pt-tmp'); assert p.resolve().parent == Path.cwd().resolve() and not p.is_symlink() and not p.is_junction(); print('Scratch target verified inside checkout.')"
  -> Scratch target verified inside checkout. (exit 0).
- Required cleanup:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
  -> exit 0, no output.
- Removal verification:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c "from pathlib import Path; assert not Path('.pt-tmp').exists(); print('.pt-tmp removed.')"
  -> .pt-tmp removed. (exit 0).
- git diff --check -> exit 0, no output.

Additional failed-attempt accounting: the first O1 targeted command (same as
O1 RED above) returned one collection error in 0.31 s before fixing the escaped
newline; this was not counted as behavior RED. The first O3 targeted command
(same as O3 RED without --tb=line) returned 13 failed, 1 passed, 61 deselected
in 0.69 s before correcting the fake engine; the subsequent valid RED is above.
A collect-only diagnostic piped into Select-Object stopped reading stdout early
and Python reported a broken-pipe/invalid-argument flush; no test ran in that
diagnostic and it is not verification evidence.

F-OCR implementation/checks complete for lead review; O4 explicitly skipped as
permitted. Remaining work is live acceptance and phone measurements by the lead.

### Lead follow-up — real-frame correction (2026-11-12)

This supersedes the earlier 960 selection. The synthetic size comparison did
not transfer to a real captured frame and MUST NOT be used to pick a detector
size. Previous synthetic measurements remain historical fixture evidence only.

Evidence supplied by the lead, not measured by this implementer: on the phone,
one real 1920x1080 maximized editor frame had 51 lines of 100 characters, with
41 lines known exactly. At 1920: 51 lines read, 41/41 exact, 31.8/32.5 s. At 960:
344 detections split into word fragments, 0/41 exact, 40.5/41.1 s. No real image,
expected text or other private screen content was read by this implementer.

Changes:
- Restored Det.limit_side_len = 1920 and the backend contract assertion.
  Replaced the prior sparse synthetic selection test with a 40-line generated
  whole-line/full-coordinate regression; it does not recommend any size.
- Removed the automatic size recommendation from the synthetic report. Added
  the explicit non-transfer warning to benchmark_textreader.py and pocket-engine.md.
- Added --image PATH, optional --expected JSON string array, --repeats N.
  Without --sizes it measures 1920; with --sizes it measures all four limits on
  the same supplied image. Outputs per-sample lines read, exact whole-line
  matches, read ms and median ms. Word fragments are not joined; duplicate
  expectations are counted by occurrence. With no expected list, exact counts
  are null. Warm models and fresh bindings prevent unchanged-image cache hits
  from replacing measured inference.
- The image helper reads only the supplied local image. Reports omit its path,
  image pixels, recognized text and expected strings. CLI network calls remain
  blocked. Tests use locally generated images and fake OCR, not private frames.
- Added EXPECT STABLE WITHIN 12000 ELSE STOP immediately before the existing
  $/#/> prompt check. The workflow header and docs call that pattern a heuristic
  that may match stray OCR glyphs. Verified header remains synthetic parse only.
- O1, O2, POCKET_OCR_THREADS, and other workflow changes remain intact.
  No commit, service, capture, input, network, model download or hardware test.

Follow-up test-first commands/results:
- RED:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_textreader.py tests/test_textreader_benchmark.py tests/test_workflow.py -k 'default_backend or local_image or image_cli or synthetic_size_report or linux_workflows_use_phone' -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  -> 7 failed, 118 deselected in 0.62s. Expected failures: default still 960,
  missing file benchmark/CLI, missing synthetic warning and missing STABLE.
- Same targeted command after implementation:
  -> 1 failed, 6 passed, 118 deselected in 0.71s. A new test incorrectly expected
  FastDetector stride-padding dimensions from its direct fake-detector factory.
  Corrected the assertion to count both original-size file reads, verifying
  fresh bindings without assuming a fake performs real detector padding.
- Same targeted command after that fixture correction:
  -> 7 passed, 118 deselected in 0.63s.
- Full same affected suite:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_engine.py tests/test_textreader.py tests/test_textreader_benchmark.py tests/test_script.py tests/test_workflow.py tests/test_agentic_engine.py tests/test_wireless_accept.py tests/test_phone_bundle.py tests/test_http_transport.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short
  -> 547 passed, 7 skipped in 21.04s. Existing Windows link-privilege skips.
- Ruff:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check --no-cache agent_kit/engine.py agent_kit/textreader.py tests/test_engine.py tests/test_textreader.py tests/test_textreader_benchmark.py tests/test_workflow.py tests/test_agentic_engine.py tests/benchmark_textreader.py
  -> All checks passed! (exit 0).

Phone repeat commands for the lead, from the updated checkout:
  env -u POCKET_OCR_THREADS python -B tests/benchmark_textreader.py --image LOCAL_IMAGE.png --repeats 2
  POCKET_OCR_THREADS=2 python -B tests/benchmark_textreader.py --image LOCAL_IMAGE.png --sizes --expected '["known whole line 1", "known whole line 2"]' --repeats 2
Expected text stays local. The helper still needs to be deployed separately if
using the existing optional phone bundle. No new phone timing is claimed here.

- Follow-up scratch precheck:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c "from pathlib import Path; p = Path('.pt-tmp'); assert p.resolve().parent == Path.cwd().resolve() and not p.is_symlink() and not p.is_junction(); print('Scratch target verified inside checkout.')"
  -> Scratch target verified inside checkout. (exit 0).
- Follow-up cleanup:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"
  -> exit 0, no output.
- Follow-up removal verification:
  & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c "from pathlib import Path; assert not Path('.pt-tmp').exists(); print('.pt-tmp removed.')"
  -> .pt-tmp removed. (exit 0).
- Follow-up git diff --check -> exit 0, no output.

## Lead: investigation, integration and live checks (2026-11-12 and 2026-11-13)

- [x] L01 Reproduce the report. Original `typing --actuate --layout fr --verify`
  from the Redmi: three complete 100-character lines ending `la`, `laz`, `lazy`;
  all checks PASS. Cause of the report: text cut at 100 characters, plus a
  fragment check that cannot fail on a missing tail.
- [x] L02 Baseline soak, code before the fixes, exact comparison of every line:
  robotic 30/30 (3064 reports, 10932 ms), normal 8/8 (1616 reports, 22267 ms),
  human 3/3 (230 reports each; 23835, 24274, 24721 ms). One phone read of the
  full editor: 30683 ms for 51 lines.
- [x] L03 Shortcut defect isolated with frames after each step: `KEY ctrl+a` on
  the French target dims the editor (quit dialog); the next line loses its
  characters up to the first space. Workaround used until the fix: `ctrl+q`.
- [x] L04 Review fx-tail (commit 2aec632). Added by the lead, test first:
  letter names are case-insensitive in the layout resolver (RED 1 failed, GREEN
  574 passed in the affected set).
- [x] L05 Review fx-ocr (commit 05776fa). Rejected detector max side 960 after
  the real-frame measurement (0/41 exact, slower); 1600 and 1280 fragment lines
  too. Threads measured: leave unset. Figures in docs/pocket-engine.md.
- [x] L06 Merge both tracks into `pocket-standalone`. Full suite on the PC:
  `4485 passed, 19 skipped, 260 subtests passed in 132.61s`; Ruff clean.
  Phone test copy (installed tree plus the changed files):
  `211 passed, 1 skipped` for keys, timeline, acceptance and engine tests.
- [x] L07 New stage live, robotic only: 5 lines, 520/520 reports acknowledged,
  104 per line with the barrier, 371.4 to 387.7 ms per line. Verification did
  not run: no video. These lines were sent without observing the target first.
- [x] L08 Preflight added, test first: `typing --verify` refuses before
  connecting when video is not fresh (RED 1 failed, GREEN 84 passed in
  tests/test_wireless_accept.py).
- [x] L09 Capture availability rechecked on 2026-11-13: a fresh 1920x1080
  labeled frame was obtained and used for J5 measurement. Earlier D7 failure
  note is historical; no power cycle was performed by Codex in this continuation.
- [ ] L10 After L09: `typing --actuate --layout fr --verify --repeat 5` in a
  maximized empty editor; fill the table in docs/hardware-acceptance.md.
- [ ] L11 After L09: `KEY ctrl+a` then `KEY delete` clears the editor on the
  French target.
- [ ] L12 After L09: run `linux.memory` (calls `gnome.terminal`) through the
  engine on the phone; record settle, capture and read times per checkpoint.
- [x] L13 Phone source bundle rebuilt and installed with backup on 2026-11-13
  under the operator's current continuation instruction. Includes typing/OCR/Jev
  fixes and strict crop guard. L10-L12 live input acceptance remains separate
  and is not implied by installation; see the continuation record below.
- [ ] L14 Proposal recorded in ../jev-router/followup-notes.md: firmware
  capture-stall detection and honest status. No implementation or flash;
  flashing remains the operator's decision.


## Codex continuation: updated phone and measured J5 (2026-11-13)

Source integration d9754c9 is installed on PC and phone with backups. Phone
staged suite: 1158 passed, 2 skipped; installed affected tests: 417 passed.
All 114 source payloads match their archive manifest. Service restart confirmed
new PID/epoch, Jev enabled, paused, autonomy off, zero admitted actions, six
tools and unauthenticated 401. Existing address/layout/Host/autonomy values were
preserved; only the requested Jev pair was added. No input or flashing occurred.

Same frozen frame, eight targets, actual phone Engine selection: full OCR
median 6853.95 ms; Jev crop/fallback median 1662.36 ms; seven crop hits, one
fallback; 8/8 points inside full-frame OCR reference boxes. Excludes capture/HID
and is not live-click or workflow acceptance. Full method/results are recorded
in specs/jev-router/tasks.md. Old linux.memory acceptance is not automatically
applicable to the currently reported Windows target; identify the actual target
OS/layout on a fresh observation before any future input.

Phone Tailscale remains online with logging opt-out flags verified and zero peers.
Second-client choice/enrollment and real remote/Windows-off testing (N01-N03)
remain open. The operator was asked for an idle target window before L10/L11 or
equivalent harmless workflow input acceptance. Do not silently resume the service.

## Phone-local Codex, selected by the operator (2026-11-13)

- [x] P01 Install the official ARM64 Codex client in Termux. Version 0.169.0;
  release archive digest verified. Native binary version/help work. The Codex
  shim supplies Termux's CA bundle and maps existing DNS/tmp paths through
  Termux proot (537 kB including libtalloc; no distribution/Node/fork/root).
  Device authorization and ChatGPT account sign-in are now verified.
- [x] P02 Connect Codex to Pocket Agent locally. Source cdd7fe8 adds explicit
  TRANSPORT=stdio and PROTOCOL_COMPATIBILITY=1 startup settings, preserving
  HTTP defaults. The background HTTP controller is stopped and disabled;
  Codex starts the existing stdio server as its child. HTTP bearer credentials
  are no longer loaded into Codex's environment. Engine/Jev/layout settings
  remain in the controller's operator settings; autonomy remains off.
  Official Codex app-server initialization and ephemeral thread startup passed
  in repeated fresh sessions, each discovering all six Pocket Agent tools.
- [x] P02a Actual Codex discovery exposed a compatibility bug: tools/list sends
  `_meta: {progressToken: 0}`. Fixed in 0ab508b, test first (three failing
  regressions), by removing validated request metadata before legacy parameter
  dispatch. Modern per-request validation and unknown-parameter rejection stay
  enforced. No action authorization or observation-binding changes.
- [x] P03 the operator completed `codex login --device-auth`; login-status confirms
  ChatGPT authentication. A real Codex turn called pocket.status exactly once
  with empty arguments and succeeded in 17.33 s total: paused=true, autonomy
  off, zero admitted actions, Jev enabled/zero requests. Only status was exposed
  for this acceptance turn; no credential copying/printing, capture or input.
  Launch the controller profile with `pocket-codex`. Its initial model is
  gpt-6.1-sol/xhigh; analytics, feedback, extra apps/plugins and shell tools are
  disabled. This is not a verified Android sandbox or an OS isolation boundary.
  The first authenticated turn exposed a missing official helper that MCP
  discovery alone did not exercise. Installed Codex 0.169.0's ARM64 musl
  codex-code-mode-host beside the main executable; archive SHA-256 verified:
  059397e4d5beda7a7acc7441a6a56457d0f79e1001d129976ac0d26b0e6ee04c.
  Updated the local configuration to agents.enabled=false and
  features.multi_agent_v2=false, with features.code_mode_host=true. Configuration
  backup is ~/.local/state/pocket-agent/backup-before-code-host-20261113/.
  The successful turn had no startup errors and left no controller running.
  One earlier model-driven status call returned the known intermittent offline
  error; direct native/proot reads then passed in 0.534/0.484 s. The subsequent
  successful model turn does not establish a fix for that intermittent issue.
- [ ] P04 Verify phone-local operation with the development PC off, followed by
  screen-off endurance. N01-N03 remain optional remote-access checks; no second
  Tailscale client is required for the selected local route.

Verification: full PC suite 4938 passed, 8 skipped, 260 subtests (191.30 s);
Ruff clean. Live launcher/HTTP/bundle 222 passed, 2 skipped; live MCP/adapter
124 passed. Native phone launcher/HTTP 209 passed; native affected MCP/adapter/
engine/HTTP 326 passed. Staging initially omitted test helper files; these were
supplied and the run passed without production changes for those failures.

All 115 installed source payloads match the final archive manifest. Archive
SHA-256: 7f2db8fcdc4b34d74334f06f80f57c1c98a6eed29d4f01aaed920f1ee07f2923.
Phone backup: ~/.local/state/pocket-agent/backup-before-codex-20261113/.
PC backups: backup-before-apply-phone-codex-2026-11-13 and the adjacent
backup-before-apply-phone-codex-metadata-2026-11-13 under herdr-work/localkvm.

Two initial stdio status reads returned offline; subsequent native and stdio
status reads succeeded with paused=true, autonomy off, zero admitted actions,
Jev enabled and zero Jev requests. This preserves the earlier intermittent
status finding; its cause is not fixed or proven. No screenshots, typing,
clicks, Resume, firmware updates or model turns occurred during this setup.
All verification controllers exited; the disabled HTTP service must not be
started alongside `pocket-codex`. See docs/codex-on-phone.md for operation.

Tailscale independence verified: temporarily stopped pocket-tailscale, then two
fresh Codex sessions each discovered all six tools and two stdio status reads
passed (paused/off/zero actions/Jev enabled). Restored Tailscale's previous
running state afterward. No extra device or VPN peer was used. This establishes
the local route; it is not a Windows-off or long screen-off endurance test.

### Phone Codex interface freeze recovery (2026-11-13)

- [x] Confirmed wireless ADB connected at 192.168.100.29:36831 during the freeze.
  Codex 0.169.0's UI thread spun at about 100% of one core; its visible
  pocket.observe timer stopped, while controller workers were idle. Stopped
  only the hung Codex process; its child controller exited. Restored terminal
  input and mouse modes. No target input, Resume or uncertain-action replay.
- [x] Reproduced the same UI failure with a synthetic 2,012,368-byte PNG in a
  56-column terminal: fullscreen image completion alone was healthy (zero CPU
  ticks/2 s), but F4/Enter activity expansion froze (201 ticks/2 s). The same
  synthetic image and keys under --no-alt-screen completed and idled (zero
  ticks/2 s). The synthetic server never starts the hardware controller.
- [x] Installed --no-alt-screen in the phone's pocket-codex launcher, preserving
  arguments and model/permission settings. Backed up the prior launcher under
  ~/.local/state/pocket-agent/backup-before-tui-workaround-20261113/.
  Shell syntax, exact argument forwarding, and actual 0.169.0 startup passed.
  No application source or bundle changed; no full application test rerun was
  needed for this operator launcher workaround.
- [ ] Confirm the visible reopened Termux session and a deliberate real-screen
  observation. Android rejected ADB key injection with INJECT_EVENTS, so the operator
  was asked to type pocket-codex himself. Do not re-run the old Notepad attempt.

See docs/codex-on-phone.md for the bounded finding and recovery procedure.

Post-workaround connectivity: one model status call failed; a direct read then
passed in 0.470 s with paused=true, and a fresh real model turn completed its
single status call in 10.98 s. No input or observation tools were exposed to
those model turns. This does not close the earlier intermittent transport item.

### Complete direct phone profile (2026-11-14; deployed, hardware offline)

The operator explicitly requested that normal target-PC tasks execute without routine
approval questions and that required guidance be migrated to the phone. Main
model: gpt-6.1-terra, medium reasoning. This supersedes the initial review-mode
setup for the selected phone profile; human Pause and uncertain-input handling
remain intact.

- [x] PCF01 Portable normal-control/Karpathy skills and phone AGENTS are bundled.
  A read-only pocket_guides server supplies nine allowlisted operating guides
  with pagination. No arbitrary paths, credentials, hardware ownership or
  Windows-only file dependencies. Guide regressions failed first, then passed.
- [x] PCF02 Repeatable operator installer creates a separate pocket.config.toml,
  installs the launcher/skills/instructions, selects Terra/medium and direct
  controller execution, preserves global configuration, authentication,
  network/Jev paths and existing stop limits. Backs up originals before writing,
  restores files on a write failure, and is idempotent. Starts no hardware.
- [x] PCF03 Added startup_pause metadata, test first, to distinguish untouched
  initial readiness from explicit stop/recovery. Status and installation never
  Resume. Only an explicit requested target task may use the initial marker;
  absent/false markers, human Pause and auto-stops require explicit continuation.
- [x] PCF04 All six controller tools, engine, Jev and OCR remain present. Added
  missing guide files and exact native-test support to the deterministic bundle.
  Independent Codex review's native-fixture omission was reproduced and fixed.
  Re-review found no remaining blockers. Extracted-bundle checks: 134 manifest
  payloads verified; installer/guide/native-contract tests 19 passed, 1 skipped
  (Windows symlink privilege). Native Android symlink check remains pending.
- [x] PCF05 Installed PC Codex 0.167.2 accepted the generated profile under strict
  configuration validation. Separate-profile loading verified through actual
  `debug prompt-input` with fake/missing hardware servers disabled. model/list
  confirmed Terra 6.1 supports medium. These are PC checks, not phone acceptance.
- [x] PCF06 Reconnected the phone and installed with source/operator backups.
  All 190 focused native checks passed in staging (20.62 s) and installed
  (23.62 s). Real Terra/medium session read the guide and executed exactly one
  synthetic action without approval prompts in 12.83 s; active CLI header
  confirmed model, effort and approval policy never. Installer preview then
  reported zero changes. No capture, Resume or target input occurred.
- [ ] PCF07 Restore configured board reachability, then perform a separately
  requested real target task. All six tools are discovered, but direct status
  (4.653 s) and model status (16.10 s) returned offline. TCP check: no route to
  host, errno 113. Asked the operator to check board power and shared Wi-Fi; no
  network scanning or speculative configuration changes.

Local focused checks: 187 passed, 3 skipped. Full suite: 4959 passed, 9 skipped,
260 subtests (182.28 s, final rerun after review); Ruff clean. The dependency correction separately
passed all 14 bundle tests (2 platform skips) and the extracted native test.
The actual stdio guide process successfully served all nine guides from the
extracted bundle. It never constructed a hardware client.
Installed archive: artifacts/pocket-standalone/pocket-agent-direct-profile-20261114.tar.gz,
135 members / 134 manifest payloads, SHA-256
bb9e2b2002882dae216ddd1e9e360bf7ecd087eaf182e1becb0b1db7a772e856.
The older pocket-agent.tar.gz remains a historical installed-state record.
See phone-profile-plan.md and docs/codex-on-phone.md for installation and limits.

ADB reconnected with the operator's current endpoint. The initial native run found
189 passes and one TLS fixture failure because the OpenSSL command was absent.
Installed only Termux openssl-tool 1:3.6.5 (279 kB download, about 1 MB installed,
zero upgrades); all 190 then passed. No test or production workaround was needed.
Source backup: ~/.local/state/pocket-agent/backup-before-direct-source-20261114T163916Z/.
Operator backup: ~/.local/state/pocket-agent/backup-before-direct-profile-20261114T163916Z-2df41b03/.
The old HTTP service remains disabled. Phone Codex 0.169.0, sign-in and the
inline-interface workaround are preserved. No new provider or Jev request.

Implementation committed/fast-forwarded as 3cc52a3 on jev-router and applied to
the live PC tree with backup-before-apply-phone-profile-2026-11-14 (18 files).
Normalized live diff empty. Affected live checks: 187 passed, 3 skipped in
23.65 s. The archive was rebuilt after the Windows checkout normalized line
endings; final digest above supersedes the pre-merge staging digest. Re-extracted
prepared archive: all 134 payload hashes verified, 19 passed/1 skipped in 1.13 s.
After phone acceptance, only the two operating guides and manifest changed to
record installed/offline status. Final archive digest is above; all 134 installed
phone payload hashes and all nine guides were reverified, installer changes=0.
The initial prepared archive (7c969dfb...) is preserved in the PC deployment-records
backup. Source/operator backups on the phone remain intact.

### Operator-enabled coordinate scripts (2026-11-14)

- [x] PCF08 the operator explicitly requested enabling coordinate scripts after the
  visible mouse-demo failure. Added ENGINE_RAW_POINTS=0|1 to the Termux launcher,
  default off, requiring ENGINE=1 and forwarding --engine-raw-points only when
  enabled. Invalid/duplicate/injected values fail before Python. Ten new cases:
  eight failed first, all then passed. Portable guidance now explicitly requires
  normalized 0..1 coordinates and avoids unnecessary OCR for plain mouse motion.
- [x] Committed/pushed implementation 36bbd33. Full PC: 4969 passed, 9 skipped,
  260 subtests in 185.91 s; Ruff clean. Focused PC 432/1; phone stage 433/0 in
  16.36 s. Corrected two-point human-profile script passed using fake devices on
  PC and phone; no real input. Live PC affected 140/1 in 27.42 s; installed phone
  affected 141/0 in 13.44 s.
- [x] Applied PC source with backup-before-apply-phone-coordinates-2026-11-14.
  Phone source/settings backup: backup-before-coordinate-scripts-20261114T170551Z;
  installed-guidance backup: backup-before-direct-profile-20261114T170552Z-e6cd477b,
  both under ~/.local/state/pocket-agent/. Operator setting ENGINE_RAW_POINTS=1
  installed; actual launcher tested with a recording stub forwards the flag once
  without starting hardware. Installer is idempotent; all 134 payloads verified.
- [x] PCF09 During the operator's subsequent feature-inventory question, the restarted
  controller's actual argv confirmed --engine-raw-points, --engine, --autonomy
  full and paired Jev flags. Active Codex selected --profile pocket with no
  command-line config overrides. Coordinate support is now active. No replay,
  Resume or target input was performed during verification.

Installed archive: artifacts/pocket-standalone/pocket-agent-coordinate-profile-20261114.tar.gz,
SHA256 a6a74162334bfe33efbe671a1a4b0ff51adbf8a8d4e562f22b3ce1398c5afc88.
This supersedes the earlier direct-profile archive as installed phone source.
Network follow-up to PCF07: authenticated board status later succeeded in 0.430 s
with video streaming and no control session; the earlier no-route blocker cleared.
Actual target demo acceptance remains separate from synthetic verification.

### Expanded phone capabilities and password enrollment (2026-11-14)

- [x] PCF10 the operator explicitly authorized a capable/fast phone, password use and
  direct ordinary task execution. Separate pocket profile now enables native
  shell/files, image files, live public web and one Sol 6.1/xhigh helper. Main model
  remains Terra 6.1/medium. Analytics, feedback, shell snapshots, external apps,
  plugins and automatic history-derived memories remain off. No new provider.
- [x] PCF11 Added persistent workflow-save and dedicated local knowledge folders,
  preserving custom operator settings and existing notes. Launcher validates
  optional directory paths and secret aliases without eval/source. Guide pack
  explains phone versus target tools, saved procedures, secrets and one owner.
- [x] PCF12 Named POSIX credentials use private files, bounded UTF-8, handle-bound
  identity checks, rotation versions and existing redacted typing dispatch.
  `pocket-secret set NAME` uses native Termux and hidden TTY confirmation; `list`
  returns aliases only. The operator enrolls real passwords locally, never in chat.
  Password grants in the phone launcher require stdio. Existing Windows backend
  remains the default. Store is app-private, not Android Keystore isolation.
- [x] PCF13 Test-first regressions covered startup/paths, Android search-only
  ancestor directories (O_PATH), Python 3.14 platform="android", untouched notes,
  alias grants and empty store listing. Windows POSIX fake normalizes its ctime
  representation; real native filesystem tests retain complete metadata checks.
  Full PC suite: 5087 passed, 10 skipped, 260 subtests, 175.76 s; subsequent
  Android-platform guard regression/focused check: 105 passed, 1 skipped.
  Ruff on agent_kit/wireless_kvm/kvm/tests/examples and git diff --check clean.
- [x] PCF14 Native phone acceptance: 426 passed, 1 skipped in 27.51 s, then final
  credential/platform tests 105 passed, 1 skipped in 2.28 s. Hardlink creation API
  is unavailable in Termux; synthetic metadata rejection remains covered. Owned
  test PTY confirmed two hidden password prompts, no echo and local enrollment;
  synthetic store removed. No real passwords or target input used.
  Actual Terra shell/file test: 8.71 s; public web query: 10.02 s. Helper completed
  independent file task in 14.76 s, verified on disk, one synthetic MCP process
  start. Ephemeral Codex sessions cannot load helper context; normal sessions work.
- [x] PCF15 Claude Opus/high independent review recorded at adjacent Herdr
  research/phone-capability-review-20261114.txt. Addressed Android traversal,
  local-only phone credential transport and empty listing. Verified one shared
  MCP startup for parent/helper. Instructions still govern helper hardware use;
  this is not an OS isolation promise. Private settings backups are intentional;
  same-UID hostile renames and Windows file-resolver late failure remain documented
  limitations. Explicit workflow-save settings require ENGINE=1.
- [x] PCF16 Committed as cf4fb74 + 9f0a905 on jev-router and pushed only to local
  shadow.git. Applied PC source with backup-before-apply-capable-phone-2026-11-14;
  live tracked diff empty and live affected tests 509 passed, 3 skipped (31.15 s).
  Phone source backup: backup-before-capable-source-20261114T181704Z; profile
  backup: backup-before-direct-profile-20261114T181704Z-c46e0619, both under
  ~/.local/state/pocket-agent/. All 140 installed payload hashes match. Installed
  native affected tests: 246 passed, 1 skipped (18.10 s). Fresh actual profile
  executed shell/file test in 7.37 s; guide + single synthetic action passed in
  12.57 s with active Terra/medium/approval=never. Real launcher tested with a stub
  forwards full autonomy, engine/raw points, Windows target, Jev, workflow saving
  and corpus; zero enrolled aliases. User's existing session was left intact and
  must reopen pocket-codex to activate the expanded profile. No real target login
  acceptance, capture, Resume, or input. Evidence in artifacts/pocket-standalone/
  phone-capable-profile-20261114.json. Implementation/review helper terminals closed.

Release archive: artifacts/pocket-standalone/pocket-agent-capable-profile-20261114.tar.gz,
141 members / 140 payloads; SHA256
5b657f1518fcce37e42abe3f053ed5b650867a3b9081609deeacb0334d3c4231.

### Requested credential display clarification (2026-11-14)

- [x] PCF17 the operator clarified that asking to show his own identified password/token
  authorizes that read and direct reply, without blanket refusal or another
  permission question. This supersedes older no-print wording for the specific
  requested disclosure; routine typing stays redacted. Updated root/portable
  AGENTS and docs. Added `pocket-secret show NAME` using the existing bounded
  resolver, with no settings reads, sibling-secret reads or interactive prompt.
  Tests cover exact named output, invalid/missing aliases, permission checks and
  missing alias in an existing store. No real credential read during this work.
- [x] PCF18 Independent Claude Opus/high review had no code blockers; tightened
  scope and ordinary-login wording, added existing-store missing-alias test and
  explicit precedence over older absolute no-print documentation. Full suite:
  5095 passed, 10 skipped, 260 subtests (172.97 s); final live affected tests:
  297 passed, 2 skipped (2.69 s); installed phone: 133 passed, 1 skipped (2.98 s).
  Ruff and diff checks clean. Native Terra display acceptance: one successful
  shell command, requested invented value returned, 9.06 s, no hardware.
- [x] PCF19 Implementation 7290af6 on jev-router/local shadow.git, installed with
  PC backup-before-apply-credential-display-2026-11-14. Phone backups under
  ~/.local/state/pocket-agent/: backup-before-capable-source-20261114T182951Z and
  backup-before-direct-profile-20261114T182952Z-9c113411. All 140 payload hashes
  verified. User's older phone session was left intact; reopen pocket-codex for
  the expanded profile plus corrected credential instructions. At initial check
  active controller still lacked workflow-save/corpus and had TARGET_OS=unknown;
  do not confuse installed settings with that older process. No real credential
  was enrolled or disclosed, and no target capture/Resume/input occurred.

Current phone archive: artifacts/pocket-standalone/pocket-agent-credential-display-20261114.tar.gz,
SHA256 285200a7c3c3de48916a9d11bbb6b4547b32236ec739f9a515bdc1fdc155dcf8.
Evidence: artifacts/pocket-standalone/phone-credential-display-20261114.json.

### Computer-use and Android skills (2026-11-14)

- [x] SK01 the operator reports real drawing and general PC control working. Public
  primary-source comparison recorded in docs/research/phone-skills-20261114.md,
  with dated stars, licenses and Termux dependency checks. Retained the working
  Pocket PC tools; added compact browser/drawing recipes to the normal-control
  skill instead of installing an unusable desktop browser stack.
- [x] SK02 Pinned MIT Phone Use skill/client at 275da270074c626fc34899a44968d6c5c884966b,
  included all dependencies/license/provenance in the bundle and an explicit
  installer allowlist. Guide android supports discovery. Installer verifies the
  entire source pack before mutation, preserves pairings/unrelated skills, backs
  up replaced files and starts no device/service. Tests first: missing runnable
  client and incomplete-source atomicity both failed before implementation.
- [x] SK03 Claude Opus/high static review identified unsafe optional ADB fallback
  after app revocation/accessibility denial and an implicit voice helper. Disabled
  new CLI/MCP ADB attachment and saved ADB routes before device access; three
  regression cases failed first then passed, with subprocess sentinels. Overrode
  upstream self-update guidance; private screenshots stay in Termux. Review at
  adjacent Herdr research/phone-use-review-20261114.txt. Pairing remains an operator
  action, and code/instructions are not an OS isolation boundary.
- [x] SK04 Focused PC tests: 38 passed, 3 skipped (4.90 s). Native staged bundle:
  41 passed (10.23 s), Python 3.14.10. Ruff and diff whitespace checks clean.
  Model baseline already handled the PC scenario correctly; no new PC framework.
- [x] SK05 Final suite: 5101 passed, 10 skipped, 260 subtests (185.13 s); Ruff
  clean. Claude follow-up review found no blockers. Implementation dfa1823 on
  jev-router/local shadow.git, applied with PC backup-before-apply-phone-skills-2026-11-14.
  Live affected tests: 38 passed, 3 skipped (5.09 s); installed native: 41 passed
  (9.99 s). All 152 phone payload hashes verified. Native Terra skill acceptance:
  18.34 s, two successful shell operations, empty isolated registry correctly
  reported unpaired, ADB disabled, valid unexecuted browser script from guide.
  No real pairing, capture, input, Resume or service start. Existing user session
  left intact; reopen pocket-codex for new skill/guide discovery.
  Phone backups: backup-before-capable-source-20261114T190058Z and
  backup-before-direct-profile-20261114T190058Z-fed4f901 under ~/.local/state/pocket-agent/.
  Archive: pocket-agent-skills-20261114.tar.gz, SHA256
  b8c06a56c5ad408a41762008357c5e59e0b45d84a7f91d4db3a3a89b07087093.
  Evidence: artifacts/pocket-standalone/phone-skills-20261114.json. Both HC review
  terminals closed/removed. Owned PC test scratch directories remain uncommitted.
- [ ] SK06 Choose target Android, install compatible companion, operator grants
  accessibility and compares pairing code, then observe/harmless-action/verify.
  Same-phone use needs background survival verified. iPhone is outside this driver.

### 2026-11-15 upgrade installation and remaining device gates

Reviewed source `4edacba` installed on PC and Redmi with backups. The release
archive SHA256 is 3b787b353d447a18b903e3734b49bf989301663dd4561de9720f6b3cadc34ca5;
166 payload hashes verified. Final full suite 5281 passed/11 skipped/260 subtests,
live affected 396 passed/4 skipped, native staged 402 passed, installed 251 passed.
Terra 6.1/medium remains primary; 12 guides and two offline wrappers now available.
Existing user/controller session was preserved; reopen pocket-codex for new code.

Offline exact commands produce manual workflow plans. Local 0.5B and 1.5B model
trials fail the semantic gate; suggestions cannot execute and standalone execution
is blocked pending an exclusive controller protocol. The new icon option stays
OFF after no phone gain. iOS target declaration is prepared, hardware unverified.

SK06 remains open: Android rejected the verified PhoneUse APK installation with
INSTALL_FAILED_USER_RESTRICTED (install canceled by user). No retry or bypass.
Operator installation, Accessibility and pairing remain required. Capture-health
firmware and a prior-source rollback candidate are built; no flash performed.
Full measurements, backup identities and next actions:
[Pocket upgrades](../pocket-upgrades/tasks.md),
[firmware release](../pocket-upgrades/firmware-release.md).

2026-11-15 later deployment: after explicit approval and operator USB/power-cycle
recovery, capture-health firmware4edacba flashed successfully over Wi-Fi. HTTP200,
new boot847b891a,capture_health:1; fresh1920x1080 and advancing metadata verified
over15.625s with zero UART failures. Phone source/profile unchanged. Control remains
paused/unconnected; no target input or Resume. Reopen pocket-codex for a fresh
session before the next operator-directed task. Full idle/stall tests remain open.

## Phone image investigation (2026-11-15, later)

- [x] IMG01 Inspect operator-requested historical phone tool evidence with image
  payloads and credentials omitted. Latest complete session:27 image observations,
  11 stale rejections,1 capture timeout,13 deliberate text-only,3 other,1 offline.
  No image-file-view calls found across18 sessions; details in the diagnosis.
- [x] IMG02 Native Terra synthetic vision probe: one image correctly read in11.28s
  (actual effort max). Metadata-only live capture:8/8 valid fresh frames. No input,
  Resume, controller takeover, screen export or settings change.
- [x] IMG03 Opus5.5 xhigh source review and synthetic phase reproducer; independently
  rerun6 tests, Ruff clean. Capture/transfer timing is a supported hypothesis, not
  a proven attribution of every old failure. Both freshness checks use the same
  error reason; the historical record cannot distinguish them.
- [ ] IMG04 Remaining reliability work: diagnose initial connection failures and
  validate sustained operation with one controller. Download/processing diagnostics
  and bounded read-only refetch are now implemented in IMG07;750/3000ms limits
  remain. [Original investigation](image-diagnosis-20261115.md).

## Authorized repair (2026-11-15, after investigation)

- [x] IMG05 Test-first explicit image-only observe, ROI OCR compatibility, preserved
  action revalidation and image-only post-action observation. Phone guidance chooses
  the fast path. Source in integration; deployment not yet complete.
- [x] IMG06 Validate robotic drawing batches, held-button endpoint moves, release
  between strokes and no replay on unconfirmed delivery. Actual rendered drawing
  quality remains unverified. Guide requires focus and result checks.
- [x] IMG07 Opus capture diagnostics plus one error-only250ms stale-download
  refetch.18 synthetic tests passed independently;3 timing cases recovered, a
  fourth remains mostly stale. No freshness-limit change or universal claim.
- [x] IMG08 Independent Opus review, full integration suite5402 passed/11 skipped,
  260 subtests; Ruff clean. Final staged phone bundle verified,237 phone tests pass.
- [x] IMG09 After native task completion20:13:53UTC, measured8 read-only observes
  (6 successful; median1.209s,worst3.317s;2 initial failures near6s). Same frozen
  frame: full OCR median11.737s/worst16.088s; crop5.302s/11.539s. No input.
- [x] IMG10 Applied desktop source with backup and exact tracked equality;
  live314 passed/3 skipped,Ruff clean. Phone source/instructions backed up,
  172 payloads verified,23 files changed,31 installed-code tests passed.
- [ ] IMG11 Reopen the idle phone Codex session (`pocket-codex resume --last`) to
  activate installed code; native processes preserved. Verify actual drawing
  quality and long-running capture stability separately.

Current design and progress: [fast observe](fast-observe-20261115.md).

## OCR review and upgrade (2026-11-16)

- [x] OCR01 Inspect the existing local models and both OCR paths with Claude
  Opus5.5/xhigh. PC synthetic ROI comparison shows possible native-pixel gains,
  but no dense full-frame gain and an orientation regression with classifier off.
  Keep deployed preprocessing, model assets and thread settings unchanged.
- [x] OCR02 Test-first remove repeated inference of an identical crop while a
  separate region expands during the same read. RED3 failed; GREEN84 passed,
  including existing real-model synthetic equivalence tests. New cases reduce
  4 calls to3 and7 to5 while matching cold results; no cross-read batch cache.
- [x] OCR03 Claude reviewed the patch: no blockers. Review is static; synthetic
  analysis is separate from root-run tests and does not establish phone gains.
- [x] OCR04 Full integration checks:5475 passed,11 skipped,260 subtests in210.78s;
  Ruff clean. Real-model synthetic edits confirm duplicate inference removal and
  identical detections; variable PC wall times do not prove a general speedup.
- [x] OCR06 Code/review committed as`eb31610`, pushed to local shadow repo and
  applied with`backup-before-ocr-reuse-20261116`. Tracked live equality verified;
  affected live360 tests passed22.41s. Phone bundle prepared,173 payload hashes
  verified. Claude helper t8d closed after its report was committed.
- [x] OCR05 User supplied reachable ADB; native controller absent. Phone generated
  edit medians808.57->622.84ms and1293.99->810.65ms (23%/37% faster),3 repeats per
  variant, identical detections and3/3 known labels each. One frozen real1080p
  image:38 identical detections, full OCR11061.53->10668.35ms median,2 repeats;
  no claimed full-frame gain. Installed with source backup,173 hashes verified,
  native354 tests passed42.50s. Settings/instructions/model assets unchanged.
  No input, Resume or controller restart; next Pocket Codex launch loads it.

[Design and evidence](ocr-upgrade-20261116.md),
[Claude review](ocr-upgrade-review-20261116.md).
