# Capture-health implementation record — 2026-11-15

Capture-health metadata has native fixture coverage in the [capture health tests](../../tests/test_capture_health_native.py). The [separate deployment record](firmware-release.md) identifies the image actually deployed in this experiment and the limits of that acceptance.

Branch: `pocket-capture-health-20261115`.
Assignment: adjacent Herdr `tasks/pocket-capture-health-20261115.txt`, approved
`spec.md`/`plan.md` R scope and the complete architecture report
`research/pocket-upgrades-design-20261115.txt` (capture sections only).
Root additionally authorized `tests/test_agentic_engine.py` in its review follow-up.
No commit. Main `tasks.md` is untouched. Initial tracked worktree was clean.

## Implemented changes and decisions

- `capture_health.h`: pure C++11 timestamp/publication classifier. Fresh through
  500,000 microseconds inclusive; first-frame/stall threshold 5 seconds;
  power-cycle guidance at 30 seconds. States are no-device, waiting-first, fresh,
  late, stalled, reconfiguring and power-cycle-required. Causes distinguish no
  first frame, stopped callbacks and callbacks without successful publication.
  CRC/stability is not a health input. Ages clamp to zero. Resumed publication
  returns to fresh and counts spontaneous recovery; a new lifecycle clears that
  recovery latch while preserving its counter.
- `video.cpp/.h`: separate stream-open from usable streaming. Invalidate bytes,
  timestamps, dimensions and history on disconnect, new open and D7 transitions;
  advance capture epochs and retain increasing frame IDs. Malformed D7 JPEG
  geometry no longer clears the last successfully published frame. Callbacks use
  immutable integer handle tokens, never pointers to disposable storage. Check
  token before/under the mutex and capture epoch across mutex acquisition, rejecting
  callbacks that overlap an in-place transition. Old-handle events are ignored.
  Discovery callbacks only queue metadata work; camera task calls the USB APIs.
- No automatic USB reset/recovery experiment. No stop/start/close/reopen on a
  detected wedge. Close only after device-gone; retain a partially failed-start
  handle because transfers may already be submitted. `recoveries:0` and
  `auto_recovery:"off"` are explicit. HID/UART logic is unchanged.
- `/status`: stream-open, health/cause, epoch, publication/open ages, published
  count and recovery fields. Frame age is -1 until current-epoch publication.
  HTTP classifies a supervisor copy without mutating lifecycle state. `/frame`
  adds `X-Capture-Epoch`; `/frames` adds `capture_epoch`. Existing freshness/input
  barrier checks remain, with the 500 ms boundary checked in microseconds.
- `wireless_wire.h`: clear frame history without resetting its ID counter;
  stability/interval evidence restarts after clear.
- `d7_trial.cpp/.h`: consume each startup/operator request once, using an atomic
  mode-plus-request-serial snapshot. Explicit same-mode requests may run again;
  completed/failed requests never replay. Remove the parked default-mode loop
  and automatic default-mode fallback. A later request remains pending. Tick
  camera health during the trial's frame-wait loop; report reconfiguring around
  USB transitions and gate publication until those operations finish. Expose
  pending-mode and conservative hook-installed accessors.
- `main.cpp`: advertise `features.capture_health:1`. Reserve 6144 bytes for video
  status, 8192 for outer status and 640 for D7 details. Native tests exercise the
  entire format-list allowance and large counters; bounded video formatting
  falls back to `{}` rather than returning truncated JSON.
- `wireless_client.py`: capture epoch changes pause, change control epoch and
  invalidate source state. Both `screenshot()` and engine `frame()` use shared
  source-identity, fresh-video and post-download epoch checks. The extra status
  read applies only when the epoch field is present, because the unchanged
  shared Bridge drops optional frame headers. Old firmware without the field
  retains its boot/geometry identity and request behavior. Neither path resumes
  automatically or replays input. Power-cycle-required errors give physical
  dongle power-cycle guidance.
- `accept.py`: report numeric/boolean health evidence and allowlisted state/cause
  strings, without copying arbitrary device text. Synthetic v3 peers support
  optional epochs. Update protocol and hardware-acceptance documentation.

## Verification

Interpreter for every pytest/Ruff invocation:
`C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe`.
All pytest runs used `-B -m pytest ... -q -p no:cacheprovider` and a distinct
explicit `--basetemp` below. Native tests compile with g++ C++11, `-Wall -Wextra
-Werror`. Video tests copy only named source files into their test directory and
provide synthetic settings/ESP/USB/RTOS headers, never real provisioning.

Final command (exit 0):

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_capture_health_native.py tests/test_wireless_sequence_native.py tests/test_wireless_agent.py tests/test_wireless_accept.py tests/test_d7_hd_trial.py tests/test_wireless.py tests/test_wireless_sequence.py tests/test_agentic_engine.py tests/test_pocket_speed_review.py -q -p no:cacheprovider --basetemp=.pt-tmp-capture-engine-green-20261115-b4 --tb=short
```

Result: **659 passed in 26.23s** after the final source changes.

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit wireless_kvm kvm tests examples
git diff --check
```

Results: **All checks passed!**; whitespace check exit 0.

Tests cover threshold boundaries and clock guards, identical frames, no first
frame, callbacks versus publication, spontaneous recovery, lifecycle/history
invalidation, old callbacks and the mutex-acquisition race, D7 reconfiguration
and request consumption, no USB operations on a stall or under the frame mutex,
failed-start retention, bounded status JSON, host pause/no replay, both capture
paths, observe-to-engine identity, mid-download epoch changes and old firmware.

### Test-first evidence and retained test folders

All folders below are relative to this worktree and intentionally retained at
root's instruction. A cleanup command was interrupted before deletion; a later
read-only check confirmed all first eleven directories still existed. No cleanup
retry, permission request or escalation followed.

| Folder | Result/purpose |
| --- | --- |
| `.pt-tmp-capture-red-20261115-a1` | Initial red: 4 failed, 128 passed, 23 setup errors; missing classifier/history clear and missing host/report behavior. |
| `.pt-tmp-capture-video-red-20261115-a2` | Native video red: 2 failed, 1 passed; missing lifecycle integration. |
| `.pt-tmp-capture-mid-20261115-a3` | D7 red: 2 failed, 162 passed; parked trial and missing pending-mode integration. |
| `.pt-tmp-capture-green-20261115-a4` | 164 passed in 8.55s. |
| `.pt-tmp-capture-d7-20261115-a5` | 4 native cases passed in 2.76s, including actual D7 source with fake USB RAM. |
| `.pt-tmp-capture-affected-20261115-a6` | 1 failed, 654 passed; test placed a rejected-geometry callback before the stopped-callback assertion, causing a native assertion timeout. Corrected probe order; test checks now exit directly instead of triggering modal assertion handling. |
| `.pt-tmp-capture-final-20261115-a7` | 655 passed in 26.71s. |
| `.pt-tmp-capture-replug-red-20261115-a8` | 2 failed, 2 passed; reconnect incorrectly counted as spontaneous recovery. |
| `.pt-tmp-capture-replug-green-20261115-a9` | 4 native cases passed in 4.77s after clearing the lifecycle recovery latch. |
| `.pt-tmp-capture-callback-red-20261115-b1` | 2 failed, 2 passed; same-handle callback overlapping an epoch change was accepted. |
| `.pt-tmp-capture-verified-20261115-b2` | Final 655-test run accepted by root before the next review request; completion output was interrupted in this worker turn, so no elapsed time is recorded. |
| `.pt-tmp-capture-engine-red-20261115-b3` | Root review red: 3 failed, 155 passed in 17.63s; screenshot/frame identity mismatch, unchecked frame download transition and missing engine-frame power-cycle guidance. Old-firmware identity case passed. |
| `.pt-tmp-capture-engine-green-20261115-b4` | Final 659 passed in 26.23s after sharing source/epoch binding across screenshot and engine frame paths. |

## Git/change summary and remaining work

20 source/document/test files: 16 modified tracked files, plus new
`capture_health.h`, `tests/capture_health.cpp`,
`tests/test_capture_health_native.py` and this record. Before adding this record,
tracked diff summary was 479 insertions / 76 deletions across 16 files; ordinary
`git diff --stat` does not count the four untracked new files. All are owned by
the assignment or root's explicit engine-test extension. Git warned it could not
read the global ignore file; no access change was attempted.

Root owns independent review, real ESP-IDF default/D7 builds, binary hashes,
sdkconfig comparison, rollback artifacts and any operator flash decision. No
deployable firmware build, flash/OTA, real capture/input, service, network,
download, model call, extra agent, credential/runtime-data read or commit was
performed for this assignment.

Remaining hardware risks: real UVC transfer/callback ordering across in-place D7
format changes, USB/device failure timing and stack/memory behavior, and long-idle
stall/endurance behavior. Integer tokens reject old-handle callbacks; epoch
rechecks reject callbacks overlapping reconfiguration, but synthetic stubs do not
prove the installed driver's ordering for queued old-mode buffers. Software
recovery is deliberately not promised: a wedge may require physical power cycling.

Root independent review follow-up: metadata-only polling also needs to invalidate
known capture epochs. Five new regression cases failed before the fix (changed,
negative, boolean, string and null epochs); same-epoch and legacy-absence controls
passed. `frame_meta()` now latches Pause and clears the source for those invalid
transitions, without input or automatic Resume. Original epoch-absent firmware
remains compatible.
