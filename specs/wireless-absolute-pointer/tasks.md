# Tasks: wireless absolute pointer

The user-only deployment and hardware checks below require their own device evidence. The [Pro Micro native tests](../../tests/test_wireless_promicro_native.py) cover the firmware model. The [hardware procedure](../../docs/hardware-acceptance.md) covers the installed board and pointer behavior.

Date: 2026-11-08. Inputs: [spec.md](spec.md), [plan.md](plan.md).
Constitution 1.0.0 read during authoring. Lead review precedes implementation.

Phase A authorized T01 through T07; the lead's Phase B assignment authorizes
T08 through T15. Stop before T16 lead review and user-only T17/T18. Do not start other agents,
build device firmware, flash, open serial ports, use network/services, capture a
screen, send real input or read private configuration/credentials. The host-only
test cases below use synthetic data and native fake UART/USB. T17/T18 are user-only
acceptance checks, never agent actions under this plan.

## Phase 1: setup and review

- [x] [T01] Review `specs/wireless-absolute-pointer/spec.md` and `specs/wireless-absolute-pointer/plan.md` with the lead before code changes. Confirm opcode 4/OPEN extension revision 1, explicit tool/HTTP names, strict normalized bounds and proposed 512 B runtime RAM reserve. Keep `.specify/feature.json` pointed to this feature. Record any agreed changes in these artifacts. Dependencies: none. Covers all requirements' review boundary.

Lead review (Claude, supplied in the phase A assignment, 2026-11-08): approved
opcode 4 (ABSOLUTE) in version-2 framing; OPEN ACK extension revision 1 with
data[1]=1 and data[2] bit 0 indicating support; all-zero legacy extension means
unsupported. Approved `move_absolute`, `click_absolute`, HTTP `op:"absolute"`,
and `absolute_pointer` with the plan's listed reasons. Approved strict `[0,1]`
validation with Python `round(value*32767)` for accepted values, and a 512 B
minimum runtime SRAM reserve as the target for the user's measurement. No design
changes requested. Read spec/plan and verified `.specify/feature.json` still names
`specs/wireless-absolute-pointer`; no pointer edit needed. T08 onward remains
unauthorized, including user-only T17/T18.

## Phase 2: foundational wire and USB contracts

- [x] [T02] Add protocol regressions to `tests/wireless_uart.cpp`: exact legacy OPEN/REPORT/RELEASE vectors, opcode-4 absolute packet/CRC and big-endian bounds, asymmetric coordinates, nonzero reserved data, wrong version/opcode, truncated/bad-CRC frames, sequence/session rejection and same-sequence different-operation collision. Add OPEN capability success/legacy-zero/malformed/unknown-revision vectors and ACK mismatch on operation/session/sequence/status. Include a bounded legacy-peer rejection fixture so old compatibility is tested independently of the new encoder. Verify the new cases fail against the old contract for the expected reason. Dependencies: T01. Covers FR-01/02/03/09/12, SC-01.

- [x] [T03] Extend `firmware/wireless_common/wireless_wire.h` with the explicit ABSOLUTE opcode, capability revision/bit constants, 12-byte absolute validation and endian helpers, plus only the small pure typed-identity/ACK/capability decisions needed by production capture code. Preserve version 2, size, old payloads, CRC, history rules and opcode semantics. Make T02 pass with strict native compiler warnings. Dependencies: T02. Covers FR-01/02/03/09/12, SC-01/04.

- [x] [T04] Extend `tests/wireless_promicro.cpp` and register the cases in `tests/test_wireless_promicro_native.py`: inspect actual descriptor items for IDs 1/2/7, absolute axes/ranges, Constant button/wheel padding, lengths and pre-attach registration; verify absolute report little-endian bytes and ACK tuple. Add invalid/unsupported operation, duplicate/collision, failed/short USB submission and neutral-only release/OPEN/watchdog/recovery cases after position output. Modify `tests/wireless_avr_stubs/HID.h` only if descriptor capture or per-report short-return injection is required; preserve its defaults. Confirm expected failures before implementing the endpoint. Dependencies: T03. Covers FR-06/08/09/10/12, SC-02.

- [x] [T05] Update `firmware/promicro_hid/src/main.cpp`: register position-only ID 7 in PROGMEM before attach, decode explicit absolute coordinates, submit six bytes with zero padding and require SendReport return 7. Publish revision/support in successful OPEN ACK while retaining legacy replies. Preserve held state on pure move, refresh only valid successful input, retain USB failures for deduplication and keep all neutral paths free of absolute reports/position state. Keep 1,500 ms watchdog, bounded drain, existing report checks and recovery behavior. Run expanded T04 host cases. Dependencies: T04. Covers FR-02/03/06/07/08/09/10/13, SC-02.

## Phase 3: US-01, P1 — capability and safe migration

- [x] [T06] Update `firmware/esp32s3_capture/src/main.cpp` to collect extension evidence only from the correctly matched successful OPEN ACK, bind it to the UART session/link epoch and invalidate readiness on reconnect or control failure. Add bounded `absolute_pointer` evidence/reason to wireless connect/status and boot_id to connect; preserve old keys and relative connection behavior for legacy peers. Exercise production shared capability/ACK policy helpers from `tests/wireless_uart.cpp`, including partial USB failure, epoch invalidation and stale/unrelated ACKs. Review the unexecuted ESP-IDF wiring explicitly. Dependencies: T03, T05. Covers FR-02/03/08/10/11/12, SC-01/04.

- [x] [T07] Extend the in-memory FakeDevice and capability cases in `tests/test_wireless.py`, then implement session-bound capability in `wireless_kvm/bridge.py`. Cover all four old/new peer combinations, false/missing/non-boolean evidence, unsupported revision, boot mismatch, disconnect and failed requests; no status response may silently establish/recover a session. Preserve `test_no_absolute_capability` for legacy peers and verify existing relative tools still work. Report disabled reason and both peers' evidence; refresh status before a validated new absolute action, never by implicit connect. Dependencies: T06. Covers FR-02/03/11, SC-03.

T07 lead review (Claude, supplied with the Phase B assignment, 2026-11-08):
approved opcode 4 helpers, byte-by-byte ID 7 descriptor, send/ACK checks,
session/link-epoch-bound OPEN capability negotiation, capture status object and
strict bridge evidence parsing. Lead-machine full suite: **1815 passed, 2
environment skips**, no regressions (reported evidence, not rerun here).
Apply in T12: retain fail-closed `control_active()` after a transient outage;
document that relative control also requires explicit reconnect and regress it.
Phase B authorizes T08..T15 only; T16 is lead review, T17/T18 remain user-only.

## Phase 4: US-02, P1 — explicit absolute movement

- [x] [T08] Add typed absolute `/command` parsing/dispatch to `firmware/esp32s3_capture/src/main.cpp`: strict four-key tagged shape, 24 lowercase hex characters, shared absolute validator, capability/epoch check under the control mutex, and opcode 4 forwarding. Keep legacy three-key relative requests unchanged. Include operation in retained HTTP command identity; reject operation/payload collisions at a reused sequence and echo absolute operation in its reply. Extend `tests/wireless_uart.cpp` for production helper decisions and `tests/test_wireless.py` for legacy-handler rejection/absolute response shapes, clearly separating fake HTTP evidence from actual firmware wiring review. Dependencies: T06, T07. Covers FR-01/03/09/12, SC-01/03/04.

- [x] [T09] Add normalized movement tests in `tests/test_wireless.py`, then implement `move_absolute` and explicit typed steps in `wireless_kvm/bridge.py`. Cover endpoints, midpoint, asymmetric point and ties-to-even scaling; reject missing axes, bool/string/null, nonfinite/out-of-range values and extra keys before command output. Check big-endian payload, zero reserved bytes, one command only, preserved held state and exact sequence/operation ACK. Adapt legacy steps without changing emitted relative bytes or JSON. Dependencies: T07, T08. Covers FR-04/05/07/08/12, SC-03.

## Phase 5: US-03, P1 — move then click and MCP exposure

- [x] [T10] Add `click_absolute` tests to `tests/test_wireless.py` and implementation to `wireless_kvm/bridge.py`. Prevalidate the entire request and held-button rule; emit acknowledged position then relative press/delay/release with zero motion. Cover all three buttons, preserved other keys/buttons and stale-hold clearing. At each of the three stages inject lost/wrong ACK, failure and cancellation: no later step or retry, accurate acknowledged count, invalidated readiness and retained partial/unknown result. Dependencies: T09. Covers FR-04/07/08/09/10, SC-03.

- [x] [T11] Add both tools and finite bounded JSON-number validation to `wireless_kvm/mcp.py`; add tests in `tests/test_wireless.py` for legacy initialization and modern per-request discovery. Verify 13 legacy tools when unsupported and 15 when ready, required coordinates/request ID, strict extra-field/type handling, capability gating even on direct calls, and exact retained-result retrieval after capability loss without input. Keep existing relative names/schemas, update only misleading relative-only descriptive text, and avoid any new compact MCP approval behavior. Dependencies: T07, T09, T10. Covers FR-04/05/11, SC-03.

## Phase 6: US-04, P1 — interruption and regression coverage

- [x] [T12] Complete no-replay and failure regressions in `tests/wireless_uart.cpp`, `tests/wireless_promicro.cpp`, `tests/test_wireless_promicro_native.py` and `tests/test_wireless.py`. Exercise exact success/failed duplicates, cross-operation collisions, all ACK identity mismatches, cancellation/deadline between click steps, absolute USB short writes, press/release partial failures, boot/session loss and reconnect. For RELEASE, OPEN, watchdog expiry, USB recovery and bridge close, assert no absolute position replay, re-press or resumed click. Preserve request-history bounds and legacy keyboard/relative mouse/wheel behavior. Dependencies: T05, T08, T10, T11. Covers FR-01/03/08/09/10/12, SC-01/02/03/04.

## Phase 7: polish and host verification

- [x] [T13] Run the host-only command and direct native harnesses documented in `specs/wireless-absolute-pointer/plan.md` against the expanded `tests/test_wireless.py` and `tests/test_wireless_promicro_native.py`. Use C++11 strict warnings and in-memory devices; exclude stdio serve-loop and TLS/server tests under these constraints. Record exact pass/fail/skip counts and tooling limitations in the plan; missing pytest/compiler is blocked coverage, not success. Do not install dependencies or use network. Remove only verified scratch paths inside this feature directory. Dependencies: T12. Covers SC-01/02/03/04.

- [x] [T14] Review the final diff against `specs/wireless-absolute-pointer/spec.md`: five production files, named tests and narrowly necessary HID fake support only; no wired driver/descriptor, core REST, compact approvals, private config or unrelated refactor. Check the capture HTTP-to-UART wiring and descriptor registration manually, document what host checks do not execute, and confirm all release paths omit ID 7. Dependencies: T13. Covers FR-01..FR-13 and scope constraints.

- [x] [T15] Prepare the user's acceptance record in `specs/wireless-absolute-pointer/plan.md` with empty before/after flash/RAM rows for `promicro8` and `promicro16`, board application limit, runtime headroom, OS/display configuration and manual mapping/safety outcomes. Keep unmeasured results explicitly pending; preparation does not authorize a firmware build or physical action. Dependencies: T14. Covers FR-13, SC-05 preparation.

- [x] [T16] Obtain the lead's implementation review and record host verification evidence/remaining limitations in `specs/wireless-absolute-pointer/plan.md` and task status in `specs/wireless-absolute-pointer/tasks.md`. Stop the agent handoff before user-only acceptance; do not mark T17/T18 complete from host tests or reviewer expectation. Dependencies: T15. Covers review and evidence requirements.

T16 lead review (Claude, supplied 2026-11-08): **Approved.** Reviewed tagged
absolute `/command` with strict key count, rejection of NUL and `\u0000`,
capability gating under `control_mutex`, retained-outcome duplicates, op-aware ACK
checks, big-endian payload packing, move-then-press-then-release order, hold expiry
with forward-only replanning, and MCP tool gating (13 or 15).
Full repository suite on the lead machine: **1979 passed, 2 environment skips,
no regressions** (lead-reported evidence; no tests rerun for this record).
This approval supersedes the earlier pending-T16 status recorded in the Phase B
handoff below. Per the lead's instruction, only this task file was updated.
T17 and T18 remain unchecked and user-only: AVR size measurement, flashing and
physical acceptance.

## Phase 8: separate manual acceptance — USER ONLY

- [ ] [T17] USER ONLY, not agent-executable: use `firmware/promicro_hid/platformio.ini` targets `promicro8` and `promicro16` to build baseline/changed firmware and measure flash/static RAM. Verify bootloader-adjusted board limits, expected 2,560 B SRAM, proposed >=512 B runtime reserve and stack headroom; record actual sizes/deltas in `specs/wireless-absolute-pointer/plan.md`. Resolve any budget overrun before flashing. No agent builds or flashes firmware under this task. Dependencies: T16. Covers FR-13, SC-05 resource gate.

- [ ] [T18] USER ONLY, not agent-executable: after choosing an authorized safe target, flash the reviewed peer firmware and perform the manual acceptance checks from `specs/wireless-absolute-pointer/plan.md`: USB enumeration, normalized corners/center/asymmetric coordinates, move/press/release, button/wheel independence, duplicates, watchdog/USB recovery without position replay, and both mixed-version directions. Record target OS/display setup and results in that plan; agents perform no real input, serial access or screen capture. Dependencies: T17. Covers SC-05 physical acceptance.

## Traceability and completion boundaries

| Requirement | Principal tasks |
| --- | --- |
| FR-01 / FR-12: explicit protocol, validation and ACK identity | T02, T03, T08, T09, T12 |
| FR-02 / FR-03 / FR-11: peer capability, migration and availability | T02, T05, T06, T07, T11 |
| FR-04 / FR-05: tool schemas and scaling | T09, T10, T11 |
| FR-06 / FR-07: descriptor and move/click behavior | T04, T05, T09, T10 |
| FR-08 / FR-09 / FR-10: uncertainty, deduplication and safety | T04, T05, T08, T10, T12 |
| FR-13: bounded AVR implementation and measured resource gate | T05, T14, T15, T17 |
| SC-01..SC-04: host and capture-policy verification | T02..T14 |
| SC-05: user-only resource/hardware acceptance | T17, T18 |

Authoring completion means `spec.md`, `plan.md`, `tasks.md` and the active feature
pointer exist and agree. It is separate from code completion and physical
acceptance. Phase A covers T01..T07; Phase B covers T08..T15. T16..T18 remain unchecked.

## Phase A execution evidence (2026-11-08)

Executed sequentially, test-first: T02 red -> T03 green; T04 red -> T05
green; T06 shared-policy red -> capture wiring/policy green; T07 bridge red ->
green. Only the named source/test files and this task record were changed.
The supplied Python environment was used offline. Every pytest invocation used
`-p no:cacheprovider --basetemp=.pt-tmp`, with bytecode writes disabled by `-B`.

Exact commands, run from the repository root:

```powershell
# A: authorized host suite (also the baseline and post-T06 check)
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py tests/test_wireless_promicro_native.py -q -p no:cacheprovider -k 'not stdio_lifecycle_and_shutdown_release' --basetemp=.pt-tmp

# B: shared UART protocol/policy
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py -q -p no:cacheprovider -k uart_native_contract --basetemp=.pt-tmp --tb=short

# C: actual Pro Micro loop/descriptor with synthetic USB/UART
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless_promicro_native.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short

# D: bridge capability only, with in-memory peers
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py -q -p no:cacheprovider -k absolute_capability --basetemp=.pt-tmp --tb=short
```

| Task/check | Command | Real result and interpretation |
| --- | --- | --- |
| Baseline | A | Exit 0: `29 passed, 1 deselected in 1.58s`. |
| T02 red | B | Exit 1: `1 failed, 24 deselected in 0.21s`; compiler identifies missing `ABSOLUTE`, endian/absolute validation, ACK and capability helpers. No implementation had been added. |
| T03 green | B | Exit 0: `1 passed, 24 deselected in 0.31s`; fixed legacy/new packets, independent legacy dispatch, payload/ACK/capability/history assertions run. |
| T04 red | C | Exit 1: `12 failed, 9 passed in 1.24s`; runtime assertions identify missing ID 7, zero legacy OPEN extension, BAD instead of successful/failed absolute USB dispatch, and absent position output. |
| T05 green | C | Exit 0: `21 passed in 1.16s`; descriptor parsing, exact HID bytes/ACK tuple, invalid inputs, duplicate/collision, negative/short USB returns, and neutral-only OPEN/RELEASE/watchdog/recovery run against actual endpoint source. |
| T06 red | B | Exit 1: `1 failed, 24 deselected in 0.21s`; missing `AbsoluteCapability` and bounded reason helper. |
| T06 green/regression | A | Exit 0: `45 passed, 1 deselected in 2.28s`; shared production policy covers matched OPEN, stale/unrelated/failed ACKs, session/epoch binding, invalidation and partial USB failure evidence. |
| T07 red | D | Exit 1: `44 failed, 1 passed, 24 deselected in 0.94s`; missing capability status/refresh guard plus unchanged session after failed status. Legacy no-capability case still passes. |
| T07 green | D | Exit 0: `45 passed, 24 deselected in 0.15s`; all four peer combinations, invalid/missing/false/nonboolean evidence, unsupported revision, invalid boot, boot/disconnect revocation, failed requests, no status-based recovery and unchanged relative request shape. |
| Phase A regression | A | Exit 0: `89 passed, 1 deselected in 1.85s`. No skips. |
| Final verification | A | Exit 0: `89 passed, 1 deselected in 1.88s` after freezing the independent legacy ACK CRC. No skips. |

Both pytest wrappers compile native host executables with
`g++ -std=c++11 -Wall -Wextra -Werror`. The UART harness includes
`firmware/wireless_common`; the Pro Micro harness includes that directory and
`tests/wireless_avr_stubs`. The wrappers execute the resulting binaries;
neither compiles a device firmware target.

Test-harness adjustments: the first T02 attempt also lacked `<initializer_list>`;
that test include was corrected before the recorded red run. The first T04 red
run produced `12 failed, 9 passed in 62.85s (0:01:02)` because Windows held failed
assertion processes until the subprocess timeout. A trial `_set_abort_behavior`
call was unavailable in this MinGW runtime (`21 errors in 1.09s`) and was removed.
The final Windows-only harness setup directs CRT assertions to stderr and exits
on SIGABRT, yielding the real assertion failures above without interactive error
handling. Production behavior is unaffected. The HID fake now records descriptor
bytes and permits per-report short returns; its original default returns remain.

T06 source review, **not executed ESP-IDF evidence**: `/connect` clears evidence
under `control_mutex` and alone opts into negotiation. The CRC-valid parser feeds
the shared exact operation/session/sequence matcher; only successful OPEN records
revision/support. Connect checks link epoch and stop states before assigning the
HTTP session. Status/commands check usable control under the mutex; link/kill/update
and UART failures revoke readiness, including failed RELEASE. Maintenance OPEN
does not negotiate. `/connect` adds boot ID and both responses add bounded
capability JSON while preserving legacy keys and `mouse:"relative"`. HTTP command
parsing/dispatch remains relative-only for T08. Shared helpers execute in native
tests; these tests do not execute ESP-IDF UART/HTTP integration.

T07 leaves movement/click planning and MCP exposure for T09..T11. The refresh guard
is installed after full action validation and before transmission; it is tested
directly while those future planners are absent. It only reads status for an
already negotiated capability and never connects. Retained request lookup still
precedes planning/refresh. No new absolute action is usable end to end in phase A.

No feature-design deviations. The assignment's readable virtual environment and
root-local `.pt-tmp` override the authoring plan's unavailable Python 3.14 pytest
and feature-local temporary path. Global `.codex` skills remain inaccessible under
the hard deny; the supplied Karpathy principles were applied without claiming the
skill file loaded. No agents, network, services, firmware builds, serial, physical
input, capture or credential/runtime-data reads were used. T08..T18 were not run.
Lead diff review, measured AVR flash/SRAM/runtime reserve, physical enumeration
and OS/display mapping remain pending in their later tasks; no new design question
blocks this phase.

Cleanup: resolved `.pt-tmp` to the exact repository-local path and removed it;
no original files were deleted. `git diff --check` reports no whitespace errors.

## Phase B execution evidence (2026-11-08)

T08..T15 completed in order, with one T14-discovered stale-hold correction folded
back into T12's required safety coverage before handoff. T16 remains for Claude;
T17/T18 remain user-only. No commit, firmware target build, flash, real I/O,
network, service or agent dispatch occurred. Only assigned source/test/doc files
changed. This is host implementation evidence, not physical acceptance.

Exact pytest commands from the repository root (A is the full authorized suite):

```powershell
# A
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py tests/test_wireless_promicro_native.py -q -p no:cacheprovider -k 'not stdio_lifecycle_and_shutdown_release' --basetemp=.pt-tmp
# B08
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py -q -p no:cacheprovider -k 'typed_http or uart_native_contract' --basetemp=.pt-tmp --tb=short
# B09
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py -q -p no:cacheprovider -k move_absolute --basetemp=.pt-tmp --tb=short
# B10
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py -q -p no:cacheprovider -k click_absolute --basetemp=.pt-tmp --tb=line
# B11-red
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py -q -p no:cacheprovider -k absolute_mcp --basetemp=.pt-tmp --tb=no
# B11-green
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py -q -p no:cacheprovider -k absolute_mcp --basetemp=.pt-tmp --tb=short
# B12
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py tests/test_wireless_promicro_native.py -q -p no:cacheprovider -k 'not stdio_lifecycle_and_shutdown_release' --basetemp=.pt-tmp --tb=short
# B14 safety regression (red and green)
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_wireless.py -q -p no:cacheprovider -k 'expired_during_request or slow_ack' --basetemp=.pt-tmp --tb=short
```

| Task/check | Command | Actual footer / interpretation |
| --- | --- | --- |
| Baseline | A | Exit 0: `89 passed, 1 deselected in 2.02s`. |
| T08 red | B08 | Exit 1: `13 failed, 1 passed, 68 deselected in 0.56s`; fake HTTP lacks tagged reply and strict rejection. Existing shared production helpers already pass. |
| T08 green | B08 | Exit 0: `14 passed, 68 deselected in 0.39s`; typed fake HTTP contract plus production shared identity/validation/capability/ACK decisions. Capture wiring source-reviewed only. |
| T09 red | B09 | Exit 1: `15 failed, 28 passed, 82 deselected in 0.64s`; missing planner rejects valid moves and ACK exercises. Negative validation cases already reject. |
| T09 green | B09 | Exit 0: `43 passed, 82 deselected in 0.18s`; endpoints, ties-to-even, invalid values/keys, holds, exact payload and ACK identity. |
| T09 regression | A | Exit 0: `145 passed, 1 deselected in 2.11s`; legacy bytes and behavior retained. |
| T10 red | B10 | Exit 1: `23 failed, 9 passed, 125 deselected in 0.22s`; missing click planner. |
| T10 green | B10 | Exit 0: `32 passed, 125 deselected in 0.47s`; buttons, delay, state and each-stage lost/wrong/failed ACK or cancellation. |
| T11 red | B11-red | Exit 1: `44 failed, 157 deselected in 0.29s`; tools/schemas/discovery absent. |
| T11 green | B11-green | Exit 0: `44 passed, 157 deselected in 0.34s`; 13/15 tools, both protocol modes, bounded finite numbers, direct gating and retained results. |
| T11 regression | A | Exit 0: `221 passed, 1 deselected in 3.21s`. |
| T12 harness registration check | B12 | Exit 1: `7 failed, 239 passed, 1 deselected in 3.58s`; seven newly registered native case bodies were not yet installed (native exit 2). This is missing harness coverage, not evidence of a production defect. New Python/shared-policy regressions already pass. |
| T12 complete cases | B12 | Exit 0: `246 passed, 1 deselected in 2.74s`; all native case bodies installed. Actual Phase A endpoint passes without firmware changes. |
| T12 strict-string follow-up / T13 gate | A | Exit 0: `248 passed, 1 deselected in 3.61s`; NUL-suffix fake contract cases added and capture parser source guard reviewed. |
| T13 direct native checks | Exact compiler/run commands in plan.md | Both C++11 strict builds exit 0; `UART native harness: exit 0`; `28 Pro Micro native cases passed`. No warnings, failures or skips. |
| T14 stale-hold red | B14 | Exit 1: `5 failed, 221 deselected in 0.83s`; slow status/position ACK/press ACK/delay could restore expired holds, including after a pure move. |
| T14 stale-hold green | B14 | Exit 0: `5 passed, 221 deselected in 0.32s`; conservative expiration also applies around absolute waits, with no retransmission or extra report. |
| Final host gate | A | Exit 0: `253 passed, 1 deselected in 3.23s`. No skips. |
| T14 scope/source review | `git diff --check`; scoped `git diff -- ...` | Exit 0, no whitespace errors. Reviewed HTTP-to-UART wiring, unchanged descriptor registration and all neutral paths; details and execution limits recorded in plan.md. |
| T15 acceptance preparation | Manual review of plan.md tables against FR-13/SC-05 | Empty before/after/delta rows for both boards, limits/runtime headroom, OS/display configuration and manual safety/mapping outcomes prepared. All actual measurements/outcomes remain pending. |

T08 retained HTTP identity now includes the operation; exact failed duplicates
remain retrievable after revocation without dispatch. Fresh input is still gated
under the mutex. Absolute replies echo their operation; legacy bodies/replies stay
unchanged. The small Phase A production helpers were reused without header edits.
Python FakeDevice checks do not execute cJSON, ESP-IDF, mutexes or real UART.

T12 applies Claude's note in FR-11 and tests status-observed and command-observed
transient outage followed by recovery: relative input still needs explicit connect.
No-replay coverage includes neutral close/release, final-step cancellation,
deadline boundaries, boot/session/capability loss, history bounds, cross-operation
collisions, expired holds and native press/release partial USB submissions.

Scope/tooling notes: the supplied virtual environment and root-local `.pt-tmp`
override the older authoring command/path. The globally installed Karpathy skill
is under the non-escalatable `.codex` read deny; no attempt to bypass it was made,
and the principles supplied in the assignment were applied. The accessible
`verify-before-complete` skill was read and used. No additional provider/agent was
used. No missing tool coverage, no new design question. The only implementation
follow-up during final review was the reproduced stale-hold fix described above.

T16 lead review, AVR fit/runtime headroom and real USB/display/safety acceptance
remain open gates. The lead's reported 1815-pass Phase A suite is separate evidence;
this phase only ran the explicitly authorized host suite and native harnesses.
