# Implementation plan: wireless absolute pointer

Trace the host side through the [wireless client](../../agent_kit/wireless_client.py) and the device contract through [protocol v3](../../docs/wireless-protocol-v3.md). Record the target, display geometry and build when comparing physical pointer results.

Date: 2026-11-08. Input: [spec.md](spec.md). Status: Phase B host implementation
verified; T16 lead review and user-only T17/T18 pending. No device firmware build
or hardware work performed. Constitution 1.0.0 read during original authoring.

## Technical context and scope

Python synchronous bridge and small stdio MCP adapter; capture ESP32-S3 uses
ESP-IDF/C++, cJSON, HTTPS and UART at 38,400 baud. Pro Micro uses Arduino AVR HID
on ATmega32U4, with `promicro8` (default, 8 MHz) and `promicro16` PlatformIO targets.
The shared wire header and native harness use C++11. No new runtime dependencies.

Verified source facts: UART packets are 28 bytes with version 2, CRC32 and a
12-byte payload; Pro Micro report IDs 1/2 send keyboard/relative mouse and check
returns of 9/5 bytes including the ID. The wired absolute descriptor uses ID 7,
six position/padding bytes and no retained position. Bridge requests are bounded,
serialized, prevalidated and never retried after uncertain delivery.

| File | Planned responsibility |
| --- | --- |
| `firmware/wireless_common/wireless_wire.h` | Opcode/capability constants; absolute payload validation/encoding; small shared, host-testable ACK and typed-command policy helpers. Preserve legacy packet layout/history. |
| `firmware/promicro_hid/src/main.cpp` | AVR absolute descriptor/send; capability ACK; typed dispatch and existing neutral-only recovery. |
| `firmware/esp32s3_capture/src/main.cpp` | OPEN capability negotiation, typed wireless command parsing/dispatch, operation-aware deduplication, ACK checks and status/session invalidation. |
| `wireless_kvm/bridge.py` | Capability state, normalized conversion, typed action steps, compound click and retained outcomes. |
| `wireless_kvm/mcp.py` | Two explicit tools, numeric validation, capability-dependent listing and guarded calls. |
| `tests/wireless_uart.cpp` | Wire, compatibility, shared validation/ACK policies and golden vectors. |
| `tests/wireless_promicro.cpp` | Actual Pro Micro descriptor/loop against fake UART/USB; new cases and failure injection. |
| `tests/test_wireless_promicro_native.py` | Compile/run the expanded host cases only. |
| `tests/test_wireless.py` | In-memory bridge/MCP capability, action, failure and relative regression tests. |
| `tests/wireless_avr_stubs/HID.h` | Only if required: record descriptor bytes and inject per-report short/failed sends without changing default fake behavior. No real USB. |

Wired descriptor/driver and `firmware/promicro_hid/platformio.ini` are references,
not planned edits. Keep all runtime/private settings unread. Capture-specific
validation must call the tested shared helpers; do not invent a second production
protocol implementation in tests or a new HTTP server harness.

## 1. Explicit opcode extension and compatibility

Choose the lead's opcode-bump option: retain frame version 2 and existing opcodes
`OPEN=1`, `REPORT=2`, `RELEASE=3`; add `ABSOLUTE=4`. Version alone must never imply
absolute support. Preserve all old opcode semantics and the existing 28-byte layout:

| Frame bytes | Meaning |
| --- | --- |
| 0..1 / 2 / 3 | Magic `aa 55` / version `02` / explicit operation |
| 4..7 / 8..11 | Big-endian UART session / sequence |
| 12..23 | Operation-specific 12-byte data |
| 24..27 | Big-endian CRC32 over bytes 0..23 |

`ABSOLUTE` data: bytes 0..1 X, 2..3 Y, unsigned big-endian values 0..32767;
bytes 4..11 must be zero. Reject bit 15, incorrect size, nonzero reserved data,
bad CRC/version and unknown operations before USB. Do not use native struct casts
or compiler endianness. Golden example `(0x1234, 0x5678)` has data
`12 34 56 78 00 00 00 00 00 00 00 00`; `(32767, 0)` starts `7f ff 00 00`.

ACK keeps `op | 0x80`, session/sequence and status byte 0. For `OPEN` only, upgraded
Pro Micro adds data[1] = extension revision 1, data[2] bit 0 = absolute support,
and zero data[3..11]. Other bits are reserved in revision 1. Capture accepts
support only after a CRC-valid, correctly matched, successful OPEN ACK with the
exact supported extension layout. A legacy all-zero extension means unsupported;
malformed/unknown extensions disable absolute support without disabling a valid
legacy relative session. Non-OPEN ACKs cannot establish capability.

The existing old Pro Micro dispatch falls through to `BAD` for unknown opcode 4
and emits no HID; do not pretend old firmware can produce a new status enum. New
firmware may also use existing `BAD` for unsupported/malformed operations. Surface
the cause through the capture/bridge status rather than silently timing out or
claiming success. Wrong frame versions remain parser rejection, never translation.

| Capture / Pro Micro | Absolute result | Relative result |
| --- | --- | --- |
| New / new, matching successful OPEN | Available | Unchanged |
| New / old | Legacy OPEN extension; unavailable with reason | Unchanged |
| Old / new | Capture supplies no capability/typed API; unavailable | New Pro Micro accepts old reports; extra OPEN ACK bytes are ignored by old capture |
| Old / old | Unavailable | Unchanged |
| Any / missing, failed or incompatible evidence | Unavailable; no fallback to relative | Follow existing readiness/failure rules |

Test old-peer behavior using fixed legacy packet/ACK vectors and a narrowly bounded
legacy dispatcher fixture; testing only two upgraded encoders is insufficient.

## 2. Capability and wireless capture contract

Use existing explicit `/connect` and its neutral `OPEN`; add no discovery opcode
that could reset input or advance history unexpectedly. Record Pro Micro support
from the matched OPEN ACK for that UART session and current capture link epoch.
Clear negotiated readiness before connect and on failed/uncertain command, link
epoch change, kill/update state, reconnect or observed USB/UART failure. A peer
reset that has not yet been observed is caught by session/ACK checks on the next
command; there is no claim of continuous hardware presence detection.

New capture `/connect` and `/status` expose `absolute_pointer` containing
`revision: 1`, strict boolean `capture`, `promicro`, `ready`, and a bounded reason
such as `ready`, `reconnect_required`, `legacy_promicro`, `unsupported_revision`,
`invalid_capability`, or `uart_usb_unconfirmed`. New `/connect` also supplies the
existing capture `boot_id` used by status. `ready` requires both support flags and
the current usable control session. Preserve old response keys; keep the existing
`mouse: relative` field for old clients and put the added mode in the new object.
Missing object from old capture maps to `legacy_capture` in the bridge.

Bridge accepts capability only with the supported revision, strict booleans,
valid boot ID and explicit connected session from `/connect`; saved defaults and
tool names are not evidence. `/status` can revoke this evidence but cannot grant a
session or restore capability after failure. Boot change, disconnected status,
inconsistent/missing capability or request failure clears absolute readiness.
Before a new absolute action, validate all arguments and refresh read-only status;
require the same boot and usable negotiated session. No hidden OPEN or auto-resume.
Capture still rechecks its current epoch/readiness under `control_mutex` at dispatch.

Keep the old `/command` JSON shape `{session, seq, report}` exactly for relative
reports. Add an explicitly tagged shape `{session, seq, op: "absolute", report}`
only for the 12-byte absolute data encoded as 24 lowercase hex characters. Require
exact keys and lengths and reject unknown tags. The old handler rejects the extra
field; the new handler dispatches only the explicit tag to opcode 4 after capability
validation. Never guess mode from bytes or reinterpret an untagged report.

Store the last operation with last payload, sequence and outcome: same sequence
with another operation is a collision even for identical bytes. Keep the existing
next-sequence policy and matching UART ACK tuple. Absolute replies additionally
echo `op: "absolute"`; bridge checks it and the exact integer sequence, successful
status and expected session context before advancing. Relative replies stay
compatible. Known unsupported requests get a bounded explicit reason and no UART
input; sent-but-unconfirmed requests invalidate control and remain unknown.

Extract only the small pure decisions needed by both capture production code and
`tests/wireless_uart.cpp`: absolute validation, OPEN extension decoding, typed
command identity and ACK matching. The ESP-IDF HTTP/UART wiring needs source
review and later user acceptance; fake Python responses are not evidence of that
wiring executing. Do not compile a capture firmware target during this task.

## 3. AVR USB and safety behavior

Append ID 7 to the composite descriptor in PROGMEM; retain existing IDs 1/2.
Translate the wired descriptor's semantics into AVR-compatible literal bytes;
do not import the TinyUSB class or its dependencies. The absolute report is six
bytes: zero padding, X low/high, Y low/high, zero padding. Descriptor X/Y are
16-bit Data/Variable/Absolute, logical min 0/max 32767. Both padding fields are
Constant, with no button/wheel ownership. Check the actual descriptor items and
lengths, not only a copy of an expected array. Registration remains before setup
and USB attachment. Test vector above becomes HID `[7, 0, 0x34, 0x12, 0x78, 0x56, 0]`.

`ABSOLUTE` sends only ID 7, only while configured and out of recovery, and ACKs OK
only if `SendReport` returns 7 including its ID. Preserve IDs 1/2 return checks.
Successful absolute input refreshes the existing last-input time but leaves the
held-key/button state unchanged; it neither creates nor restores a hold. Invalid
input does not refresh the watchdog. Failed USB submission enters existing neutral
recovery and retains USB_FAILED in history, preventing duplicate replay.

Keep `WATCHDOG_MS=1500`, 50 ms recovery cadence and bounded UART drain. `neutral`,
OPEN, RELEASE, USB reconfiguration and watchdog paths submit only neutral keyboard
and relative reports. No cached coordinates, zero-position reset, or absolute
report during recovery. Never add a combined position+button report.

## 4. Bridge and MCP behavior

Add `move_absolute` and `click_absolute`, keeping all relative tools' names,
schemas and behavior. Prevalidate finite numbers with `type(value)` checks that
exclude bool; accept int/float in `[0, 1]` and use Python `round(value * 32767)`.
Golden rounding checks include 0, 1, 0.5, 0.25/0.75 and a half-step such as
`0.5 / 32767` (ties-to-even -> 0). Reject invalid input rather than silently clamp
out-of-range user requests; this does not alter scaling on the accepted domain.

Represent internal action steps with explicit operation, payload and delay, adapting
all existing steps to relative REPORT without changing their emitted JSON/bytes.
Absolute move is one position-only step. Absolute click is position, relative press
(existing 25 ms delay), relative release. Relative click reports use current held
keyboard/other buttons, zero dx/dy/wheel and no coordinates. Preserve the existing
1.3-second stale-hold cleanup. Reject already-held requested button before sending
any step. Reuse existing bounded lock, history, cancellation and 30-second deadline.

Check retained request outcomes before capability/status work: retrieving a known
outcome never reexecutes or requires a new connection, including after capability
loss. For a new request, unavailable capability is a pre-send error. After the
first transmission, failures stop the sequence, count only matching acknowledged
steps and retain partial/unknown outcome. Do not retry missing ACKs, even for an
absolute move that appears idempotent. Reconnect/release never resumes a click.

Add a JSON `number` schema branch in MCP validation that accepts int/float but
rejects booleans/nonfinite values and applies numeric bounds. Keep a full registry
for validation and retained-result lookup; `tools/list` filters new tools using the
bridge's cached negotiated readiness, with no implicit connect or HID side effects.
Guard fresh absolute tool calls in the bridge even if a caller bypasses listing.
A previous result remains retrievable by the exact ID/payload after capability
loss; that exception returns history only, never new input. Re-list after explicit
connect/status; modern replies retain existing zero-TTL/private discovery behavior.
Update the relative-only global instructions and misleading unsupported wording,
while preserving the explanation that relative deltas are not screen pixels.
Do not change core compact MCP or its approval model.

## 5. Verification and resource budgets

Expand all four named test files. Cover the spec's SC-01..SC-04 with shared golden
vectors, actual descriptor/loop execution, mixed peers, missing/invalid capability,
session/boot changes, each ACK mismatch component, cancellation between steps,
partial USB failures, exact duplicates and cross-operation collisions. Test both
success and failed duplicate retention and no position report after every neutral
path. Keep old relative regressions and assert legacy MCP lists still have the
existing 13 tools; upgraded ready sessions expose exactly two additional tools.

Host-only command after implementation, with available offline tooling:

```powershell
py -3.14 -B -m pytest tests/test_wireless.py tests/test_wireless_promicro_native.py -q -p no:cacheprovider -k 'not stdio_lifecycle_and_shutdown_release' --basetemp=specs/wireless-absolute-pointer/.test-tmp
```

Exclude the stdio lifecycle test because it runs the serve loop. Do not run
`tests/test_wireless_tls.py`, its certificate-generating/server fixture, or the
benchmark under the current no-server/no-network constraint. Native harnesses use
`g++ -std=c++11 -Wall -Wextra -Werror`; UART includes `firmware/wireless_common`,
Pro Micro additionally includes `tests/wireless_avr_stubs`. These produce host
executables, not AVR/ESP firmware images. Remove scratch artifacts within this
feature directory after checks. No dependency installation or network fallback.

**User-run AVR resource gate, not an agent task:** once implementation is reviewed,
the user builds baseline and changed `promicro8`/`promicro16` with installed pinned
PlatformIO tooling and records `.text + .data` flash and `.data + .bss` static RAM
from linker/size output. Check flash against the board's bootloader-adjusted
application limit (expected 28,672 B; verify the installed board definition) and
SRAM against the ATmega32U4 2,560 B limit. Proposed acceptance budget: at least
512 B remains beyond static RAM for stack/heap (static RAM <= 2,048 B), with stack
headroom checked during manual stress acceptance; static size alone is insufficient.
Record before/after totals and delta for both targets. No dynamic allocation or
retained position is added. Over budget or unmeasured means resource acceptance is
pending, not a reason to remove safety checks. Threshold is a review default.

**User-only physical acceptance:** after those gates, the user explicitly chooses
safe hardware/target and builds/flashes both peers; verifies enumeration of IDs
1/2/7, corners/center/asymmetric point mapping, three-step click behavior, buttons
and wheel ownership, duplicate suppression, watchdog/release/USB recovery and both
mixed firmware directions. The user controls any serial, input or screen inspection.
No agents flash or exercise real hardware under these tasks. Multi-monitor behavior
and OS scaling remain unverified until the user records the target configuration.

## Authoring verification, limitations and review questions

Actual baseline checks on 2026-11-08, before any feature implementation:

- Python 3.14 pytest command above: exit 1 before collection,
  `C:\Python314\python.exe: No module named pytest`; zero pytest tests ran.
- Native `tests/wireless_uart.cpp`: compiled with strict warnings, ran with exit 0.
- Native `tests/wireless_promicro.cpp`: compiled with strict warnings; `duplicate`,
  `watchdog`, `usb_recovery`, `failed_submission`, `malformed` each exited 0.
- Temporary native executables removed. No AVR/ESP build, physical I/O, network,
  service or screen operation occurred. Passing baseline cases do not verify the
  proposed feature. Expanded tests and hardware checks remain pending.

Constitution check: confidentiality preserved; bounded source/test scope; no core
control-contract change, no uncertain replay; synthetic verification and explicit
hardware limits; generated skills untouched and no workflows/agents dispatched.
The three project-local Spec Kit skills were loaded. Global `.codex` skills are
unreadable under the sandbox's hard deny, so their loading is not claimed; the
supplied minimal-change rules were applied directly.

No disagreement with the lead's six decisions. Review defaults needing the lead's
confirmation before implementation: opcode 4 plus OPEN revision-1 capability bytes,
the tool/HTTP names above, and the proposed 512 B minimum SRAM headroom. These are
concrete choices for review, not reasons to stop authoring. Offline pytest must be
available for the full planned host regression run; physical mapping and measured
AVR size can only be resolved by the separate user acceptance step.

## Phase B host verification: T13 (2026-11-08)

The supplied Phase B Python environment replaces the unavailable authoring-time
Python 3.14 pytest. The assignment explicitly selects root-local `.pt-tmp` in
place of the original feature-local scratch directory. No dependencies installed.
All host checks use synthetic/in-memory devices. No stdio serve loop, TLS fixture,
network, service, serial port, real capture/input, credential or runtime-data read.

Exact commands from the repository root:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py tests/test_wireless_promicro_native.py -q -p no:cacheprovider -k 'not stdio_lifecycle_and_shutdown_release' --basetemp=.pt-tmp

g++ -std=c++11 -Wall -Wextra -Werror -I firmware/wireless_common tests/wireless_uart.cpp -o .pt-tmp/wireless-uart.exe
if ($LASTEXITCODE -ne 0) { throw 'UART native compilation failed' }
Write-Output 'UART native compile: exit 0'

g++ -std=c++11 -Wall -Wextra -Werror -I tests/wireless_avr_stubs -I firmware/wireless_common tests/wireless_promicro.cpp -o .pt-tmp/wireless-promicro.exe
if ($LASTEXITCODE -ne 0) { throw 'Pro Micro native compilation failed' }
Write-Output 'Pro Micro native compile: exit 0'

& ./.pt-tmp/wireless-uart.exe
if ($LASTEXITCODE -ne 0) { throw 'UART native harness failed' }
Write-Output 'UART native harness: exit 0'

$cases = @(
'duplicate', 'watchdog', 'usb_recovery', 'failed_submission', 'malformed',
'descriptor', 'open_capability', 'open_failed', 'absolute', 'absolute_invalid',
'absolute_duplicate', 'absolute_failed', 'absolute_short', 'absolute_usb_off',
'absolute_release', 'absolute_open', 'absolute_watchdog', 'absolute_recovery',
'absolute_invalid_watchdog', 'relative_short_keyboard', 'relative_short_mouse',
'absolute_click_press_keyboard_short', 'absolute_click_press_mouse_short',
'absolute_click_release_keyboard_short', 'absolute_click_release_mouse_short',
'absolute_session_reconnect', 'absolute_stale_duplicate', 'absolute_relative_buttons_wheel'
)
foreach ($case in $cases) {
    & ./.pt-tmp/wireless-promicro.exe $case
    if ($LASTEXITCODE -ne 0) { throw "Native case failed: $case" }
}
Write-Output "$($cases.Count) Pro Micro native cases passed"
```

| Check | Real output footer | Exit |
| --- | --- | --- |
| Full authorized host suite | `248 passed, 1 deselected in 3.61s` | 0 |
| Final host gate after T14 stale-hold correction | `253 passed, 1 deselected in 3.23s` | 0 |
| UART strict native compilation | `UART native compile: exit 0` | 0 |
| Pro Micro strict native compilation | `Pro Micro native compile: exit 0` | 0 |
| UART direct execution | `UART native harness: exit 0` | 0 |
| Pro Micro direct execution, every registered case | `28 Pro Micro native cases passed` | 0 |

Zero skips, no missing compiler/pytest coverage in this authorized suite. The one
deselection is the prohibited stdio lifecycle/serve-loop test. TLS/server tests
and the full repository suite were not run. Claude's reported Phase A full-suite
result is recorded under T07 in tasks.md and is not claimed as a Phase B run.
The native compilers produce host executables only, not device firmware images.
Task-by-task red/green output is recorded in [tasks.md](tasks.md).

## Phase B scope and source review: T14

- Three of the five authorized production files changed in Phase B: capture
  `main.cpp`, bridge and MCP. Phase A's shared header and Pro Micro source remain
  unchanged. Only the four named test files and the three feature documents also
  changed. No further HID fake changes were necessary. Wired code, core REST,
  compact MCP approvals, runtime/private files and feature pointer are untouched.
- Capture parses exactly the three-key legacy shape or four-key explicit absolute
  shape. It rejects unknown tags, malformed hex, invalid coordinates/reserved
  bytes and NUL-hidden suffixes before dispatch. It calls shared `valid_absolute`
  and `same_command`; no alternate absolute validator or identity implementation
  was introduced in production. Untagged bytes always follow relative validation.
- Under `control_mutex`, session identity is checked and `control_active()` latches
  outages. A new absolute sequence must also pass `AbsoluteCapability::ready`
  against the current UART session/link epoch. Only then does `uart_command(op,...)`
  send opcode 4. That existing sender matches ACK operation/session/sequence and
  requires OK. A post-send control check can still invalidate a delivered result.
- The retained HTTP identity includes operation, session, sequence and payload.
  An exact duplicate can retrieve its original success/failure even after control
  revocation, without UART output; fresh input still needs explicit reconnect.
  Reconnect clears that HTTP identity. Collisions, old/skipped sequence numbers and
  UINT32 overflow do not dispatch. Only absolute replies add `op:"absolute"`.
- The bridge validates the entire request before capability refresh/input, emits
  explicit typed steps, preserves relative JSON/bytes, and checks strict integer
  sequence plus the absolute operation echo. It retains acknowledged prefixes
  after cancellation/deadline/failure, including interruption during the final ACK.
  Request-history lookup precedes readiness checks; capacity remains 4096 without
  eviction. The existing 1.3-second pre-action stale-hold cleanup remains in place;
  absolute actions also recheck it around status/ACK/delay waits so later relative
  click steps cannot restore holds that expired during the action. Replanning
  changes only unsent steps; the execution index never moves backward.
- MCP's full registry supports retained-result retrieval while discovery filters
  absolute tools using cached readiness. Number schemas exclude booleans and
  nonfinite/out-of-range values. The 13 legacy schemas remain unchanged; two tools
  appear when ready. Relative-only wording was corrected without changing compact
  approvals or introducing any implicit connection.
- Pro Micro source review confirms PROGMEM ID 7 registration before USB attach,
  six-byte position-only data and exact return-size check. `neutral()` submits
  only IDs 1/2; RELEASE, OPEN, watchdog and USB recovery all use that path. Neither
  endpoint recovery nor bridge close retains/resumes a position or click. Native
  tests execute the actual Pro Micro loop/descriptor with fake USB/UART, including
  press/release partial USB failures and success/failed duplicate retention.
- FR-11 now documents the lead's relative reconnect note. Both status-observed and
  command-observed transient outage regressions require explicit reconnect before
  fresh relative input. The capture latch itself was source-reviewed.

**Evidence boundary:** native tests execute shared production policy and the
Pro Micro source against stubs. FakeDevice HTTP tests validate only the in-memory
contract. No ESP-IDF HTTP parser/mutex/driver integration was compiled or executed;
its wiring above is manual source review. Host checks do not prove AVR linking,
bootloader fit, runtime stack headroom, USB enumeration on a real host, OS/display
mapping or physical acknowledgement/application behavior. T16 lead review remains
pending; this implementer review does not replace it.

T14 review follow-up: five synthetic slow-status/ACK/delay regressions initially
failed because a preplanned click could reassert an expired modifier/other button,
or a slow pure move could leave expired holds cached for the next relative action.
T12's stale-hold/no-replay coverage was extended before the correction. All five
then passed, followed by the final 253-test authorized gate above. The correction
uses the existing conservative 1.3-second threshold and sends no extra reports.

## User-only acceptance record prepared by T15

All measurement cells below are intentionally empty. Every row is **pending**;
preparation grants no permission to build, flash, capture or send input. The user
fills this only after T16 review and their separate safe-target authorization.

Expected values to verify, not measurements: ATmega32U4 SRAM 2,560 B; proposed
minimum runtime reserve 512 B (static RAM <= 2,048 B); expected bootloader-adjusted
flash application limit 28,672 B. Verify the installed board definition and actual
bootloader allowance for each target. Runtime stress/stack evidence is required
in addition to static size. An over-budget or unmeasured target stays pending.

| Target | Image | Flash `.text+.data` (B) | Static RAM `.data+.bss` (B) | SRAM left after static (B) | Result |
| --- | --- | --- | --- | --- | --- |
| promicro8 | Before | | | | Pending |
| promicro8 | After | | | | Pending |
| promicro8 | Delta | | | | Pending |
| promicro16 | Before | | | | Pending |
| promicro16 | After | | | | Pending |
| promicro16 | Delta | | | | Pending |

| Target | Verified application limit (B) | Bootloader allowance (B) | Measured minimum stack/heap headroom (B) | Stress method/duration | Resource gate |
| --- | --- | --- | --- | --- | --- |
| promicro8 | | | | | Pending |
| promicro16 | | | | | Pending |

| Configuration/evidence | User record | State |
| --- | --- | --- |
| Baseline/changed commit IDs and build toolchain versions | | Pending |
| Safe target and explicit user authorization/date | | Pending |
| Capture and Pro Micro board/firmware versions | | Pending |
| Target OS/version | | Pending |
| Display count, arrangement and primary display | | Pending |
| Display resolutions/scaling/orientation | | Pending |
| Target pointer acceleration/settings | | Pending |
| User reviewer and local evidence references | | Pending |

| Manual check after resource gate | Observed outcome / local evidence | State |
| --- | --- | --- |
| USB enumeration: keyboard ID 1, relative ID 2, absolute ID 7 | | Pending |
| Corners `(0,0)`, `(1,0)`, `(0,1)`, `(1,1)` | | Pending |
| Center `(0.5,0.5)`, asymmetric `(0.25,0.75)`; X right, Y down | | Pending |
| Single absolute move preserves live holds; expired holds stay released | | Pending |
| Left/right/middle move -> press -> release; other keys/buttons preserved | | Pending |
| Relative motion/wheel and button independence; no position on release | | Pending |
| Exact success/failed duplicates and changed-payload/operation collisions | | Pending |
| Lost ACK/cancellation: no replay, reconnect required, no resumed click | | Pending |
| Watchdog, RELEASE, OPEN and USB recovery: neutral only, no position replay | | Pending |
| Transient offline observed by status/command: relative input needs reconnect | | Pending |
| New capture/old Pro Micro: relative works, absolute unavailable | | Pending |
| Old capture/new Pro Micro: relative works, tagged absolute rejected | | Pending |
| Final user acceptance decision/date | | Pending |

No unresolved implementation-design question was identified in Phase B. Remaining
gates are T16 lead review, T17 measured resource acceptance and T18 physical mapping
and safety acceptance. No host result checks off either user-only task.
