# Autonomous compact MCP mode: tasks

The original checklist covers compact MCP. REST, the Python client and viewer use their own authorization paths. Consult the [control contract](../../AGENTS.md) for the scope of full mode and its interaction with Pause, process limits and secret typing.

Date: 2026-11-09. Status: T01–T29 complete with recorded synthetic verification; final lead review pending.
T19-T24 now enforce and synthetically verify the stop flags and Resume semantics.
This phase does not authorize live-runtime enablement, capture, input or a smoke test.
T13–T29 are the uncommitted Build B diff. Inputs: [spec.md](spec.md), [plan.md](plan.md), constitution v1.1.0.

T01 records the received review. T02–T29 are checked with phase evidence below;
Build A and its lead fixes were committed at 99d88ea. The original review revision touched only these three
feature artifacts; this implementation touches only the named source/test files
and plan inventory/tasks progress. No other agents.

Use synthetic images, fakes, clocks, temporary SQLite and in-memory stdio. Prohibit
real capture/HID, credentials, browser launch, app/service startup, downloads and
network. The sole final-check exception is tests/test_agent_kit.py's existing
synthetic 127.0.0.1 stub; if sandbox blocks it, record and leave to the lead without
escalation. No other listening server is permitted.

Each RED/GREEN pair writes/runs named behavioral tests first, records actual
missing-contract failure, then implements only that slice and reruns. Missing
tools are not meaningful RED. Keep exact off payload/message assertions.
The overlapping files make all dependencies sequential. No new test modules.
Startup/reporting, risks/secrets and loop/count-duration are now separate pairs.

## Phase 1: Recorded review and baseline

- [x] [T01] Record Claude's 2026-11-09 18-item review and the operator's 2026-11-09 decisions in `specs/autonomous-mode/spec.md`, `plan.md` and `tasks.md`: Resume stays model-callable, whole-process budgets never reset on Resume, and full-mode allowlisted secrets are allowed with warning/no new flag. Record lead choices of 10,000 rows/seven days/insertion sequence/session events; first-commit self.clock start and act-admission/pre-send-only duration enforcement; narrow reporting; constitution 1.1.0. No open questions. Constitution reread before revision; source implementation remains unstarted. Depends: none.
- [x] [T02] Recheck `.specify/memory/constitution.md`, the `plan.md` function inventory and merged seams. Run the import-origin command below and require agent_kit.__file__ inside this clone before testing. Inspect fixtures/guards; then run existing `tests/test_agentic_server.py`, `tests/test_action_safety.py`, `tests/test_mcp_v2.py`, `tests/test_typing_secrets.py`, `tests/test_approval_review.py`, `tests/test_remote_tunnel.py`, `tests/test_adapter_safety.py`, `tests/test_typing_privacy.py`, `tests/test_skill_startup.py` and `tests/test_action_observe.py` with the allowed interpreter/no-cache/basetemp settings. Keep remote_tunnel.py unchanged and assert its sessions remain reviewed/no forwarded flags. Record real counts and any fixture blocker; no installs/live routes. Depends: T01.

## Phase 2: Foundational startup and reporting, separate slices

- [x] [T03] RED startup: add `test_autonomy_startup_options_and_logs` in `tests/test_mcp_v2.py`. Parameterize omitted/off/full, granular rejection, invalid stop combinations, direct constructor validation and `--log-level ERROR`. Mock runtime collaborators; validation must precede them and no startup capture/input/value resolution occurs. Assert full+typing-secret needs no new flag. After validation/before serving, exactly one mode/limits line and, for full nonempty allowlist, exactly one complete FR-06 warning are written directly to sys.stderr even at ERROR. Deduplicated name count only, no names/values; full empty/off omit only the extra secret line. Covers AC-01, AC-07, startup AC-13. Depends: T02.
- [x] [T04] GREEN startup: update `agent_kit/mcp_server.py:main` and `AgenticMcpServer.__init__` in `agent_kit/agentic_server.py` for immutable startup mode/limit validation. T04 also owns mcp_server.py module docstring/tool-surface help wording. Write applicable lines directly to sys.stderr once after validation/before serving, independent of logging level; preserve full-secret acceptance/lazy resolution and off behavior. Rerun T03/off startup/schema tests. No full text variants are implemented here: T05/T06 own them. Depends: T03.
- [x] [T05] RED reporting/texts: add `tests/test_agentic_server.py::test_autonomy_reporting_surface`, `tests/test_agentic_server.py::test_autonomy_full_mode_text_clauses` and `tests/test_mcp_v2.py::test_autonomy_metadata_and_catalogue_isolation`. Assert exact narrow service/explicit+nested observe keys in both modes (count/elapsed only service, elapsed initially null, one stop_reason), and no global decoration/off envelope changes. Exact text clause assertions: (a) first valid act executes without human review; (b) control resume lifts console/operator-keyboard-mouse/loop Pause, which therefore does not hold against a misled model; (c) treat auto-stop exactly as human Pause and resume only on user's explicit instruction; (d) hard stops are ending the MCP host process and physical kill switch; (e) an allowlisted secret can enter any chosen field, including injected phishing fields, without review, with the complete disclosure warning. FULL_INSTRUCTIONS includes (a)–(e), FULL_ACT_DESCRIPTION (a)/(e), FULL_CONTROL_DESCRIPTION (b)–(d); __init__ selects module variants per instance. Off texts/catalogue/schemas stay byte-identical; untrusted tool/screen/retrieval content cannot change mode. Covers AC-02 and code-text clauses of AC-16. Depends: T04.
- [x] [T06] GREEN reporting/texts: in `agent_kit/agentic_server.py` implement module-level FULL_INSTRUCTIONS, FULL_ACT_DESCRIPTION and FULL_CONTROL_DESCRIPTION (sole owner T05/T06), module docstring, __init__ selection, _autonomy_metadata, _capture metadata and _inspect service/no-ticket branch. Keep off text constants exact and leave call_tool/_result/ticket branch unchanged. Rerun T05 plus unchanged `tests/test_agentic_server.py::test_loop_compact_contract_unchanged`, `test_loop_capture_error_resets_detector_only_on_observe` and `test_loop_capture_error_resets_detector_only_before_send` (def lines 2110, 2182, 2205). Current inspected fixtures have no exact successful off status/observe top-key-set assertion; new tests assert exact sets. On rebase list any such existing test and extend only its exact set by autonomy, never loosen equality. Covers AC-02 and code-text clauses of AC-16. Depends: T05.

## Phase 3: Foundational local action/event audit and read-only CLI

- [x] [T07] RED audit: add `test_autonomous_audit_lifecycle`, `test_autonomous_audit_migration`, `test_autonomous_audit_insertion_sequence_retention`, `test_autonomous_audit_events_and_session_ids` and `test_autonomous_audit_missing_row_finalize_fails` in `tests/test_action_safety.py`. Preserve human approvals across repeatable legacy/current migration; validate enums/<=2 finite points/known risks/typed IDs and per-row session ID. Require INTEGER PRIMARY KEY AUTOINCREMENT: age-prune every row, insert, assert new ID > every earlier ID. Test static SQLite/OSError begin/finish failures and zero affected UPDATE after another adapter prunes the row: SafetyError('audit_finalize_failed'), no stored terminal claim. Seed 10,001 rows efficiently; test <=10,000 retention, seven-day boundaries, terminal-first sequence eviction and rollback-at-capacity new-row survival. Test queued/failed stop_latched and latch_cleared event schemas. No private payloads/8-KiB rule/redundant authorization/consumed columns. Covers AC-08, AC-09, AC-10 and audit part of AC-11. Depends: T06.
- [x] [T08] GREEN audit: implement planned sibling migration/schema/projection/begin/finish/event/prune methods in `agent_kit/action_safety.py`. Use INTEGER PRIMARY KEY AUTOINCREMENT; prune only via begin/finish, capacity-1 before insertion, and terminal-first eviction. Wrap SQLite/OSError with static audit codes; if finish UPDATE changes zero rows, raise SafetyError('audit_finalize_failed') instead of reporting persistence. Preserve human lifecycle. Rerun T07, `tests/test_action_safety.py` and `tests/test_approval_review.py`. Depends: T07.
- [x] [T09] RED recent CLI: add `test_autonomous_recent_cli_read_only` and `test_autonomous_recent_cli_failure_and_legacy_commands` in `tests/test_action_safety.py`. Assert newest insertion-sequence action/event summaries with session/reason/pause_delivery; default 20, valid 1/100 and invalid 0/101/noninteger/options. Verify DB bytes/schema/rows remain unchanged, including stale rows and legacy stores without the audit table; no pruning/migration/create/browser/decision. Empty existing/legacy -> []; missing file stays absent; errors are static; existing human CLI required-ID/preview behavior stays exact. Covers AC-09, AC-11. Depends: T08.
- [x] [T10] GREEN recent CLI: update `agent_kit/action_safety.py:main`, internal read_only constructor/connection path and recent/projection methods. Open recent through SQLite read-only mode, skipping constructor mkdir/migration; perform bounded SELECT only. Keep default mutable store/connection behavior and human commands intact. Rerun T09, `tests/test_action_safety.py` and `tests/test_approval_review.py`. Depends: T09.

## Phase 4: P1 full action at the exact existing join

- [x] [T11] RED dispatch/results: add `test_autonomy_first_call_shared_dispatch`, `test_autonomy_no_pending_review_or_self_approval` and `test_autonomy_audit_begin_failure_releases_busy` in `tests/test_agentic_server.py`. Parameterize seven actions/visual/OCR/mixed drags/untargeted scroll, exact coordinates/capture counts/no re-grounding. Assert exact FR-05 S success keys, positive integer audit_id, stop_reason always present/null, no separate digest; secret success adds only existing warnings. Reject approval_id before _typing_review and preserve shared reservation/try, no human pending/image/approve. For both click and secret type_text, begin failure returns F with blockers[0].code exactly audit_begin_failed (not approval_or_state_changed), audit_id null, busy False, zero input and later observe succeeds. Busy/duplicate observation guards remain. Stop/latch refusal fixtures belong to T19/T21/T23 after those mechanisms exist. Covers AC-03, AC-08. Depends: T10.
- [x] [T12] GREEN dispatch/results: in `agent_kit/agentic_server.py:_act_checked` keep the exact shared join: reject full approval_id before typing review, skip only pending block, reuse busy reservation and replace only consume with begin inside the existing try. Increment/start clock after commit; reuse dispatcher/revalidation/finally. Build exact S with integer audit_id and stop_reason/null, expose no digest, and return exact F with primary audit_begin_failed for begin errors before _act secret projection. Finalize success after result construction and except before off re-raise; no changed off messages. Rerun T11/action-safety/off regressions. Depends: T11.

## Phase 5: P1 safeguards, risks and secrets, separate slices

- [x] [T13] RED existing safeguards: add `test_autonomy_exact_frame_and_lifetime_guards` and `test_autonomy_priority_controls_during_io` in `tests/test_agentic_server.py`. Cover changed source bytes/equal pixels, ROI/full/export size, source/freshness, elapsed 29.999/30/30.001s and existing Pause/release/cancel/kill/generation interruptions during fake audit/recapture/resolver I/O. Assert zero late input/cache restoration and no I/O under control locks. Test only these existing guards; new autonomy latch checkpoint/publication assertions start in T19, count/time cases in T21. Covers AC-04 and existing-control-race portion of AC-05. Depends: T12.
- [x] [T14] GREEN existing safeguards: make only corrections exposed by T13 in the named `agent_kit/agentic_server.py` seams. Reuse existing exact frame/core/priority control gates and original lifetime/options/interruption helpers, preserving off messages. Do not implement future autonomy-latch or latched-publication behavior in this slice. Rerun T13/existing source/control/loop tests and record already-passing behavior without unnecessary edits. Depends: T13.
- [x] [T15] RED risks: add `test_autonomy_admitted_risk_flags_are_informational` in `tests/test_agentic_server.py` and `test_autonomous_audit_known_risk_codes` in `tests/test_action_safety.py`. Assert admitted full results/audit retain malicious OCR flags without veto and visual uncertainty/independent screening survive. Other generic pre-admission validation keeps current envelopes/no risk_flags; full existing secret error projection adds known flags or []. Off errors remain exact. Do not test loop-trigger/latch behavior before it exists; T19 owns the actual-detector-event assertion and direct refusal shapes. Covers AC-06's risk portion and risk portion of AC-09. Depends: T14.
- [x] [T16] GREEN risks: correct only full action risk/error construction in `agent_kit/agentic_server.py:_act`/_act_checked and planned audit risk projection in `agent_kit/action_safety.py`. No global call_tool/_result decoration or risk veto. Preserve off/generic validation behavior and separate existing warnings; known direct stop refusals are added later, not raised through the secret projection. Rerun T15/screening/off tests. Depends: T15.
- [x] [T17] RED secrets/privacy: add `test_autonomy_secret_resolution_order_and_failures` and `test_autonomy_private_values_never_enter_audit_or_diagnostics` in `tests/test_agentic_server.py`, and explicitly named `test_autonomous_audit_rejects_private_fields` in `tests/test_action_safety.py`. Assert metadata -> audit commit -> exact recapture -> distinct-name value resolution -> send; rotation/unlisted/malformed/layout/length/expiry failures send zero partial text. Instrument digest inputs and fixed-version/different-value cases; reject private/unknown fields and test no secret/image/backend text in audit/events/output/logs. Intentional unmasked synthetic post-observation exposure retains warning. Ordinary text never resolves. Reuse startup warning assertions from T03; do not introduce refusal/flag. Covers AC-07, AC-09. Depends: T16.
- [x] [T18] GREEN secrets/privacy: reuse unchanged `agent_kit/typing_secrets.py` and existing binding/resolution helpers. Correct only the named full admission/error/audit seams in `agent_kit/agentic_server.py` and `agent_kit/action_safety.py` exposed by T17; preserve send-time resolution/static projections/all-path warning and full-secret acceptance. Rerun T17 plus `tests/test_typing_secrets.py` (existing regression, unchanged) and compact secret/visual/loop tests. Depends: T17.

## Phase 6: P2 loop stop, count-duration and Resume, separate slices

- [x] [T19] RED loop/latch: add `test_autonomy_loop_stop_default_and_limits`, `test_autonomy_loop_pause_failure_still_latches` and `test_autonomy_loop_latch_checkpoints` in `tests/test_agentic_server.py`. Only the actual detector event triggers the enabled third-repeat stop; default fourth executes and spoofed risk text/varied targets/release alternation do not stop. For click and secret type_text, stopping success has the exact S+loop_warning set (plus existing secret warnings), stop_reason no_progress_repeat and a non-actionable nested observation whose autonomy.stop_reason reflects that final latch. Later active-loop refusals return exact R with blockers[0].code autonomy_stop_latched, never approval_or_state_changed. Event-control latch races test reservation :618–626, :633–635, :650–652, :664–665, immediately before dispatched=True :666 and final capture publication :431–442. FakeClient.pause raises, then observe/act: no marks/input and failed pause_delivery audit. Covers AC-05's loop-latch portion, refusal portion of AC-06, AC-12 and loop-refusal portion of AC-14. Depends: T18.
- [x] [T20] GREEN loop/latch: implement _latch_autonomy_pause/event hooks and all new latch reservation/recheck/publication gates in `agent_kit/agentic_server.py`. State/invalidation precedes Pause I/O; failed Pause remains latched/non-actionable. Return known loop refusal R directly before _act projection; never raise it. Preserve warning, exact stopping keys and refresh nested final stop_reason. Write event through `agent_kit/action_safety.py` primitives. New state names have no _loop_ prefix (for example _autonomy_loop_latched); rerun unchanged `tests/test_agentic_server.py::test_loop_private_state_retention` as well as T19/default loop tests. No extra Pause/retry/count from events. Depends: T19.
- [x] [T21] RED count-duration/results: add `test_autonomy_process_action_limit` and `test_autonomy_first_admission_clock_and_duration` in `tests/test_agentic_server.py`. N=1/3: count only commits including abort/uncertainty/error/finalize-failure; Nth same-call completion pauses once, stop_reason max_actions, nested non-actionable/final max_actions. Assert exact S keys for each successful stopping fixture, plus only its specified existing loop/secret warnings; failed attempts use F. Start self.clock only at first commit, prior idle is free/null elapsed; status/observe never Pause. Just-below/equal/above time and slow I/O exercise admission/pre-send checkpoints, including the named latch gates from T19 with count/time stops. Both click/secret typing return exact direct R with blockers[0].code max_seconds at first time exhaustion and autonomy_budget_exhausted thereafter, including after Resume; no projection remapping. Begin failure does not count; no separate concurrent-capacity scheme; process limits are independent/restart-only. Covers AC-05's budget-latch portion, AC-13 and budget-refusal portion of AC-14. Depends: T20.
- [x] [T22] GREEN count-duration/results: implement _check_autonomy_limits and admission/pre-send/completion hooks in `agent_kit/agentic_server.py`. Known budget/time refusal returns exact R directly, never raised: first duration detection primary max_seconds; existing exhaustion primary autonomy_budget_exhausted. If already committed, attach integer audit_id and finish aborted_before_dispatch before return. Preserve secret codes/warnings and shared finally. Check count under existing busy reservation; increment/start clock after commit; Nth any-outcome completion pauses once, returns max_actions and refreshes nested final reason/non-actionable state with exact successful S variants. Status/observe only report; no reset/timer/extra capture. Rerun T21/loop/off tests. Depends: T21.
- [x] [T23] RED Resume/refusal codes: add `test_autonomy_resume_never_renews_process_budgets`, `test_autonomy_resume_clears_only_loop_latch`, `test_autonomy_resume_cannot_clear_newer_stop` and `test_autonomy_refusal_codes_survive_secret_projection` in `tests/test_agentic_server.py`. Model Resume is callable in both modes. For both click and secret type_text assert exact direct R key sets/code values: max_seconds when admission first expires, autonomy_budget_exhausted for later exhausted-budget calls even after successful Resume, autonomy_stop_latched for an active loop latch. Secret adds only existing warnings and performs no value resolution. Only successful non-stale MCP Resume clears loop/logs event and requires fresh observe; external/failed Resume/release do not. Failed Pause still blocks marks/input, budgets persist and newer-stop/cancel/kill recovery stays independent. Covers AC-05, direct-refusal part of AC-06 and AC-14. Depends: T22.
- [x] [T24] GREEN Resume: update only `AgenticMcpServer._control` and named latch/capture helpers in `agent_kit/agentic_server.py`. Keep Resume model-callable; clear only a non-stale loop latch on successful explicit MCP Resume and log event; never reset process count/time or permanent exhaustion. Preserve later-stop generation checks, failed Pause latch, fresh-observe requirement and existing cancel/kill behavior. No call_tool/_result/ticket-branch changes. Rerun T23 and existing priority/secret interruption tests. Depends: T23.

## Phase 7: P1 honest outcomes, docs and final verification

- [x] [T25] RED outcomes: add `test_autonomy_full_post_admission_errors`, `test_autonomy_unknown_delivery_never_replays` and `test_autonomy_audit_failures_preserve_delivery_truth` in `tests/test_agentic_server.py`; extend `test_autonomous_audit_lifecycle` in `tests/test_action_safety.py`. Assert exact F/full admitted result variants, audit_id/null rules, always-present stop_reason and literal blockers[0].code audit_begin_failed/audit_finalize_failed for click and secret type_text, never remapped to approval_or_state_changed or Internal error. Cover SQLite/OSError, another adapter pruning the row before finish (zero-row update failure), pending/partial/disconnected/unknown/post-capture/restart. Preserve acknowledgement/no replay/unverified success; failed finalization never claims persistence, retries with a changed outcome or masks delivery. Rerun unchanged `tests/test_agentic_server.py::test_loop_compact_contract_unchanged`, `test_loop_capture_error_resets_detector_only_on_observe`, `test_loop_capture_error_resets_detector_only_before_send` and `test_secret_review_state_failure_keeps_original_message_and_nonsecret_code` (def lines 2110, 2182, 2205, 2731). Covers AC-02's off-envelope boundary, AC-08, AC-09 and AC-15. Depends: T24.
- [x] [T26] GREEN outcomes: fix only named `agent_kit/agentic_server.py:_act`/_act_checked and `agent_kit/action_safety.py` begin/finish/projection defects from T25. Preserve direct R refusals before the secret projection; F failures use literal primary audit_begin_failed/audit_finalize_failed independently of action projection. Zero-row finish raises the static finalize failure. Success finalizes after result construction; exception path before off re-raise. Keep honest delivery, exact full key sets/no digest and unchanged off errors; never retry input/finalize with a different outcome. Rerun T25/focused compact/action-safety/MCP/secret suites. Depends: T25.
- [x] [T27] Prose docs only: update `AGENTS.md` substantive control clauses, `.specify/memory/constitution.md` focused 1.1.0 amendment/Governance, `docs/agentic-mcp.md`, `docs/computer-use.md`, `docs/plan/tech_doc.md` and `README.md`. Review prose against FR-01..FR-10/AC-16 without mirror tests. State truthful model-callable Resume/Pause limits and hard stops; complete secret/phishing warning; unconditional direct-stderr startup lines; protected host-config/DB; reviewed unchanged tunnel; process budgets/clock; read-only recent/session events/AUTOINCREMENT/10,000 rows/seven days and privacy/recapture/uncertainty limits. Record the operator's decisions. Do not edit source text here: T04 owns mcp_server.py docstring/help; T05/T06 own/test module-level full instructions/act/control descriptions and agentic_server.py docstring. Depends: T26.
- [x] [T28] Run `tests/test_agentic_server.py`, `tests/test_action_safety.py`, `tests/test_mcp_v2.py`, `tests/test_typing_secrets.py`, `tests/test_approval_review.py`, `tests/test_remote_tunnel.py`, `tests/test_adapter_safety.py`, `tests/test_typing_privacy.py`, `tests/test_skill_startup.py` and `tests/test_action_observe.py` with allowed interpreter/no-cache/basetemp flags, then perception/grounding fakes excluding installed_rapidocr. Run `tests/test_agent_kit.py` with `C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe` as a deliberate exception: this Codex sandbox cannot access py -3.14's per-user pytest. Record the exception/result; the lead then runs constitution's exact `py -3.14 -m pytest tests/test_agent_kit.py -q` command. Only that synthetic 127.0.0.1 stub listener is excepted; if blocked, report/leave to lead without escalation. No real app/device. Ruff only if already available/configured offline. Inspect exact function/file/off-regression scope and unchanged tunnel, map all ACs to real evidence and path-validate/plain-delete .pt-tmp or report blockage. Depends: T27.
- [x] [T29] Reconcile `specs/autonomous-mode/spec.md`, `plan.md` and `tasks.md` with final behavior, touched functions and evidence. Keep T01's fixed decisions and no open questions. Stop at lead handoff; no commit/publication/full-mode enablement/live smoke test. Distinguish fake/loopback verification from unverified native credentials, physical control, target injection safety and retention controls. Depends: T28.

T01 is the received review. T02..T29 execution evidence is recorded below;
Build A history is followed by Build B's per-task commands/results.
Original combined startup/reporting now maps to T03..T06, risk/secrets to
T15..T18, loop/count-duration to T19..T22. Original outcome/docs/final checks are
T25..T29. Every GREEN depends on its preceding RED; exact dependencies are above.

## Requirement coverage

| Requirement | Tasks | Acceptance criteria |
| --- | --- | --- |
| FR-01 startup/protected config | T03, T04, T27 | AC-01, AC-07 |
| FR-02 narrow reporting/exact success/texts | T05, T06, T11, T12, T19..T26 | AC-02, AC-03, AC-12, AC-13, AC-15, AC-16 |
| FR-03 shared join/direct refusals | T11, T12, T19..T26 | AC-03, AC-06, AC-08, AC-14 |
| FR-04 safeguards/latch checkpoints | T13, T14, T19..T24 | AC-04, AC-05, AC-12, AC-13, AC-14 |
| FR-05 exact success/refusal/failure and risks | T11, T12, T15, T16, T19..T26 | AC-02, AC-03, AC-06, AC-08, AC-09, AC-12, AC-13, AC-14, AC-15 |
| FR-06 secrets/warnings | T03, T04, T17, T18, T27 | AC-07, AC-09 |
| FR-07 action/event/schema/retention audit | T07, T08, T11, T12, T17..T26 | AC-08, AC-09, AC-10, AC-11, AC-12, AC-13, AC-14 |
| FR-08 read-only recent | T09, T10 | AC-09, AC-11 |
| FR-09 process limits/loop/Resume | T03, T04, T19..T24, T27 | AC-05, AC-12, AC-13, AC-14 |
| FR-10 full code texts/prose docs/constitution | T01, T04, T05, T06, T27, T28, T29 | AC-02, AC-07, AC-16 |

## Review-item traceability

Numbers refer to Claude's 2026-11-09 review; task IDs below are the new numbering.
The former reporting GREEN T04 is now T06; former outcome RED T19 is now T25.

| Review item | Applied contract | Tasks |
| --- | --- | --- |
| 1 | FR-09: model-callable Resume; permanent whole-process budgets | T01, T21..T24 |
| 2 | FR-10: honest Pause lifting, model guidance and hard operator stops | T05, T06, T27 |
| 3 | FR-06: full secrets allowed; complete count-only startup warning and full texts | T03..T06, T17, T18, T27 |
| 4 | FR-03/FR-04: reservation/recheck/publication latches, failed Pause | T19..T24 |
| 5 | FR-02: narrow metadata and exact off regressions | T05, T06, T25, T26 |
| 6 | FR-05/FR-07: static audit failures and admitted full projections | T07, T08, T15, T16, T25, T26 |
| 7 | FR-03: exact shared join, early approval-ID rejection, busy cleanup | T11, T12, T25, T26 |
| 8 | FR-07/FR-08: insertion order, 10,000/seven days, schema bounds/read-only recent | T07..T10 |
| 9 | FR-07/FR-09: session IDs and stop/clear audit events | T07, T08, T19..T24 |
| 10 | FR-02/FR-09: first-commit clock, act-only enforcement, null before start | T05, T06, T21, T22 |
| 11 | FR-09: Nth same-call stop and exactly one Pause | T21, T22 |
| 12 | FR-09/FR-10: loop heuristic resets and release-alternation case | T19, T20, T27 |
| 13 | FR-01/non-goals: unchanged reviewed tunnel, no forwarded flags | T02, T27, T28 |
| 14 | Expanded unchanged regressions, sole loopback-stub exception, README/docstrings/help | T02, T04, T06, T08, T10, T27, T28 |
| 15 | FR-10: focused constitution 1.1.0/Governance; substantive AGENTS clauses | T01, T27 |
| 16 | FR-01/FR-10: protected host config/DB and mode/limits startup line | T03, T04, T27 |
| 17 | Named private-field test, unchanged secret regressions, split pairs/import check | T02..T26 |
| 18 | Recorded fixed the operator/lead decisions; no open question | T01, T29 |

## Second lead recheck traceability

Claude's second recheck (2026-11-09) has eleven technical fixes below. Its item 12
is fulfilled by this separate table, coverage/authoring updates and itemized handoff.
Task IDs remain unchanged; the operator's behavior decisions remain fixed.

| Recheck item | Applied change | Contract / tasks |
| --- | --- | --- |
| 1 | One owner for module full variants and exact clause assertions; T27 prose only | FR-02/FR-06/FR-10; T05, T06, T27 |
| 2 | Direct exact R refusal codes before secret projection; literal primary audit failures for click/secret | FR-03/FR-05/FR-09; T11, T12, T19..T26 |
| 3 | Exact S success keys, integer audit_id, always stop_reason/no digest and final nested latch | FR-02/FR-05/FR-09; T11, T12, T19..T22 |
| 4 | Latch checkpoints/publication in T19/T20; budget cases T21/T22; T13 only existing guards | FR-04/FR-09; T13..T16, T19..T22 |
| 5 | Direct sys.stderr writes once regardless of log level, including ERROR assertions | FR-01/FR-06; T03, T04 |
| 6 | INTEGER PRIMARY KEY AUTOINCREMENT and complete age-prune/nonreuse case | FR-07/AC-10; T07, T08 |
| 7 | Zero-row finish raises audit_finalize_failed, no persistence claim | FR-07/AC-08; T07, T08, T25, T26 |
| 8 | New state avoids _loop_ prefix; unchanged test_loop_private_state_retention | Plan state/regression inventory; T20 |
| 9 | Tests cited by name or def lines, never assertion lines | Plan regression anchors; T06, T25 |
| 10 | Deliberate .venv-agentic sandbox exception; lead runs exact constitution command | Verification policy; T28 |
| 11 | File-paired T05 functions and precise T06 AC-02/code-text AC-16 coverage | T05, T06; coverage table above |

## Authoring progress and verification record

Initial authoring read the requested root guidance/map/example, used repository
Lean skills, and reread the constitution for stages. It created the three artifacts
and active feature pointer, with 23 then-unchecked tasks. Global denied .codex
skills were not read; supplied minimal-change guidance was applied.

Historical authoring baseline on 2026-11-09 (before this review revision):

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_typing_secrets.py -q -p no:cacheprovider --basetemp=.pt-tmp
```

Actual historical result: exit 0, **689 passed in 14.59s**, no skips/failures.
Original artifact validation passed and .pt-tmp was path-validated/deleted (exit 0).
This is historical baseline evidence, not a current autonomy acceptance result.

Revision progress (2026-11-09):
- Second lead recheck: constitution reread before editing; eleven technical fixes
  applied to only these three artifacts, with a separate traceability table.
  It identified original items 2/3 as partial; full text ownership and per-clause
  tests now resolve those gaps. Source/tests/other docs/pointer and Git history
  remain untouched.
- Full code-text ownership/clause tests, exact S/R/F results and static codes,
  lifecycle-ordered latch tests, unconditional stderr output and AUTOINCREMENT/
  missing-row audit cases are now concrete. State regression anchors and sandbox
  interpreter exception are explicit. the operator's decisions are unchanged.
- Second-recheck validation: PowerShell artifact checks exited 0. Confirmed all
  relative links/test paths and FR/AC/T references, 10 FRs, 16 ACs, 29 sequential
  tasks (T01 checked; 28 unchecked), 12 RED/GREEN pairs, requirement coverage and
  separate 18-row original/11-row second-recheck traceability tables. Parsed the
  JSON examples and checked exact success S (10 keys) and refusal R (8 keys),
  including null action/observation and the literal primary refusal code.
  Verified T06's narrow coverage, unchanged private-state regression, corrected
  test anchors and deliberate sandbox interpreter exception. `git diff --check`
  exited 0; no tracked file changed; status lists only these three feature files;
  `.pt-tmp` is absent. No runtime suites, source implementation, scratch artifacts
  or commits were run/created for this document-only second recheck.
- Reread constitution before any edit; received and recorded all 18 review items.
- Revised spec/plan for fixed the operator/lead decisions and exact reporting/join/latch/
  audit/read-only semantics. No open question remains.
- Inspected relevant existing tests to name unchanged envelope/message regressions;
  found no exact successful off status/observe top-key-set assertion in the compact
  fixtures. New reporting tests must retain exact-set checks.
- Split/renumbered to 29 tasks: T01 checked as actual review; T02..T29 unchecked.
  No source/test/other-doc edit or pointer change; no app, network, credential,
  capture, HID, service, browser, agent dispatch or commit.
- First-revision verification (historical): import-origin command exited 0 and printed this clone's
  `agent_kit/__init__.py`, not the live checkout. PowerShell artifact checks exited
  0: all relative links/test paths exist; FR/AC/T references are valid; 10 FRs,
  16 ACs, 29 sequential tasks (T01 checked, 28 unchecked), 12 RED/GREEN pairs and
  complete requirement coverage. Narrow function table and removal of superseded
  contract text were checked. `git diff --check` exited 0; no tracked file changed,
  Git status contains only these three feature files, and `.pt-tmp` remains absent.
  Runtime suites were not rerun for this document-only revision; the 689-pass
  result above is explicitly historical. No scratch artifacts were created.

Before future T02/T28 tests, require this import check to resolve inside the clone:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c "import agent_kit; print(agent_kit.__file__)"
```

Expanded T02/T28 fake baseline (all files listed explicitly):

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_typing_secrets.py tests/test_approval_review.py tests/test_remote_tunnel.py tests/test_adapter_safety.py tests/test_typing_privacy.py tests/test_skill_startup.py tests/test_action_observe.py -q -p no:cacheprovider --basetemp=.pt-tmp
```

T28 also runs perception/grounding fakes (-k 'not installed_rapidocr') and the
established test_agent_kit.py loopback suite, separately, with the same interpreter/
cache/basetemp settings. Report actual counts/blockers, never infer success.

## Original review handoff (before implementation)

Original 18 review items and second-recheck eleven technical fixes are applied;
the recheck's item 12 traceability request is recorded separately. No disagreement
or open question. the operator's
2026-11-09 decisions are fixed: model-callable Resume without budget renewal,
and full-mode allowlisted secrets permitted with the explicit warning. Lead
choices are fixed: whole-process budgets, first-commit clock/admission/pre-send
enforcement, 10,000 rows/seven days/insertion ordering/session events and
constitution 1.1.0. T01 records this review; implementation has not started.

## Phase-1 implementation evidence (2026-11-09)

T02: reread constitution, spec/plan inventory, current shared dispatch/startup/store
seams and fixture guards. Import origin command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c "import agent_kit; from pathlib import Path; p=Path(agent_kit.__file__).resolve(); print(p); assert p.parent.parent == Path.cwd().resolve()"`
Exit 0; resolved this clone's agent_kit/__init__.py. Git branch feat/autonomous-mode;
initial tracked working tree clean. All existing Python files are CRLF; feature
artifacts LF. No denied skills read; supplied minimal-change/TDD guidance applied.

For every pytest command below, the exact shell prelude is
`$env:PYTHONDONTWRITEBYTECODE='1'; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'; & 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest`
and the exact suffix is `-q -p no:cacheprovider --basetemp=.pt-tmp`.

T02 arguments: `tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_typing_secrets.py tests/test_approval_review.py tests/test_remote_tunnel.py tests/test_adapter_safety.py tests/test_typing_privacy.py tests/test_skill_startup.py tests/test_action_observe.py -k 'not ClientSafetyTests'`.
Result: exit 0, **929 passed, 5 deselected in 17.77s**.
Deviation: ClientSafetyTests inherits a real HTTP listener from StubTestCase;
its five tests were deliberately deselected because this phase prohibits network
and listeners. No test or assertion changed. remote_tunnel tests passed unchanged,
including exact isolated command assertions (no autonomy/stop flags forwarded).
Ruff is already installed offline. No app, device, credential store, network,
service, browser, delegation or commit used.

T03 RED arguments: `tests/test_mcp_v2.py -k autonomy_startup`.
Result: exit 1, **24 failed, 15 passed, 38 deselected in 1.30s**.
Missing behavior: omitted mode emits no line; new flags are unrecognized;
direct constructor lacks autonomy validation keywords (TypeError rather than
ValueError). Runtime guards remain intact; no missing tools. Invalid parser cases
already fail safely. Rechecked constructor/main seams before T04.

T04 GREEN arguments: `tests/test_mcp_v2.py`. Exit 0,
**77 passed in 1.01s**. Startup/direct validation, ERROR-level count-only warning,
off defaults, granular rejection, secret laziness and existing wire/schema tests
pass. Shared option validator added to plan inventory before implementation;
startup options held in immutable tuple. Python line endings preserved as CRLF.

T05 RED arguments: `tests/test_agentic_server.py tests/test_mcp_v2.py -k 'autonomy_reporting_surface or autonomy_full_mode_text_clauses or autonomy_metadata_and_catalogue_isolation' --tb=short`.
Exit 1, **5 failed, 455 deselected in 1.62s**: service lacks autonomy;
full module text variants absent. No tool/fixture failure. Rechecked __init__,
_capture data and _inspect service branch before T06. Existing named off
assertions remain unchanged; no additional preexisting exact status set found.

T06 GREEN arguments: `tests/test_agentic_server.py tests/test_mcp_v2.py -k 'autonomy_reporting_surface or autonomy_full_mode_text_clauses or autonomy_metadata_and_catalogue_isolation or loop_compact_contract_unchanged or loop_capture_error_resets_detector_only' --tb=short`.
Initial run: exit 1, 3 failed, 9 passed, 448 deselected in 1.71s. New tests had two
fixture assumptions wrong: generic errors have no structuredContent; compatibility
initialize requires protocolVersion. Corrected those new fixtures, without touching
existing tests or production error/protocol behavior. Same command then exit 0,
**12 passed, 448 deselected in 1.47s**. Narrow exact reporting and each full text
clause pass, including unchanged catalogue/loop/error reset regressions. call_tool,
_result and _inspect ticket/request branch untouched.

T07 RED arguments: `tests/test_action_safety.py -k autonomous_audit --tb=short`.
Exit 1, **31 failed, 108 deselected in 1.45s**: missing sibling table and begin/
finish/event methods, not a missing tool. Cases cover all requested lifecycle,
migration, enums/IDs/points, SQLite/OSError, seven-day/capacity/rollback, complete
age-prune AUTOINCREMENT and two-adapter missing-row cases. Rechecked __init__,
_connect and human lifecycle seams before T08; no helper rename required.

T08 GREEN arguments: `tests/test_action_safety.py tests/test_approval_review.py --tb=short`.
Runs: exit 1, 3 failed/248 passed in 5.33s (new fixtures used digest instead of
human action_digest and incremental floats missed exact day boundary); exit 1,
2 failed/249 passed in 6.27s (digest fixture correction still incorrect); then
exit 0, **251 passed in 5.91s**, after correcting new fixtures only. No existing
assertion loosened. Sibling schema/action/event validation, AUTOINCREMENT,
terminal-first retention, static write failures and missing-row finalization pass;
human approval/review lifecycle remains green.

T09 RED arguments: `tests/test_action_safety.py -k autonomous_recent_cli --tb=short`.
Exit 1, **7 failed, 3 passed, 139 deselected in 2.10s**: recent command is
unrecognized; no tool failure. Tests guard read-only URI and SELECT-only trace,
bytes/schema/rows and stale/legacy stores, default/valid/invalid limits, static
failures and unchanged human required-ID/options. Rechecked constructor/_connect/
CLI main before T10; only inventoried helpers are needed.

T10 GREEN arguments: `tests/test_action_safety.py tests/test_approval_review.py --tb=short`.
Exit 0, **261 passed in 5.91s**. CLI recent opens mode=ro, SELECT only, no
constructor mkdir/migration; missing/corrupt stores and errors stay static. Exact
bytes/schema/rows preserved including stale rows/legacy stores, and existing human
CLI/review tests pass unchanged. No unplanned helper or file added.

T11 RED arguments: `tests/test_agentic_server.py -k 'autonomy_first_call_shared_dispatch or autonomy_no_pending_review_or_self_approval or autonomy_audit_begin_failure_releases_busy' --tb=short`.
Exit 1, **19 failed, 381 deselected in 4.95s**. Missing full dispatch: first calls
request human review, supplied approval IDs reach typing review, begin-failure
results still have pending shape. Cases cover seven action branches, visual/OCR/
mixed drags, untargeted scroll, exact coordinates/capture counts, no re-grounding,
secret success, busy/duplicate guards and begin-failure cleanup. No missing tool.
Rechecked the current _act_checked reservation/consume/try/dispatch/result/except/
finally seams before T12; use the already inventoried _autonomous_audit_fields.

T12 focused GREEN arguments (same as T11): initial exit 1, 15 failed/4 passed,
381 deselected in 2.56s. New dispatch fixture omitted explicit ROI/options while
expecting identical option dictionaries; fixed that fixture to supply exact
options (kept equality assertion). Rerun: exit 0, **19 passed, 381 deselected in
1.26s**. Full first-call dispatch uses shared reservation/try/dispatcher/finally;
positive audit IDs, exact S/F, count/first-clock commit and begin cleanup pass.

First expanded regression command (T02 arguments plus `--tb=short`): exit 1,
**2 failed, 1031 passed, 5 deselected in 20.09s**. Investigation found accidental
Windows default-encoding corruption of Unicode in original test prefixes and
feature artifact text during local edits. Restored original prefixes/artifact
text exactly from HEAD, retaining only new tests/progress/inventory and applying
explicit UTF-8 thereafter. No assertion or production behavior changed to hide
these failures. Same expanded command then exit 0, **1033 passed, 5 deselected
in 20.54s**. Existing test prefixes are now identical to HEAD.

Supplemental T07/T08 audit acceptance check during final review: added invalid
outcome enum/type cases and a synthetic SQLite trigger to exercise an actual
zero-row UPDATE (alongside the two-adapter pruned-row case). Arguments:
`tests/test_action_safety.py -k 'autonomous_audit_lifecycle_rejects_invalid_metadata or autonomous_audit_missing_row_finalize_fails' --tb=short`.
RED exit 1, **1 failed, 22 passed, 128 deselected in 0.92s**: list-valued outcome
raised TypeError instead of static SafetyError. Zero-row UPDATE already passed.
Rechecked _validate_autonomous_metadata before its minimal type guard correction.

Supplemental audit GREEN: same arguments; exit 0, **23 passed, 128 deselected
in 0.50s**. Only added isinstance guard for the outcome enum. No future-phase
stop/secret/privacy mechanism or unrelated task was implemented.

T12 final expanded regression arguments:
`tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_typing_secrets.py tests/test_approval_review.py tests/test_remote_tunnel.py tests/test_adapter_safety.py tests/test_typing_privacy.py tests/test_skill_startup.py tests/test_action_observe.py -k 'not ClientSafetyTests' --tb=short`.
Using the exact interpreter/prelude/suffix recorded above: exit 0,
**1035 passed, 5 deselected in 19.95s**. The five listener-based ClientSafetyTests
remain deferred to the lead; none ran, and their code/assertions are unchanged.
All new T03/T05/T07/T09/T11 and supplemental enum/zero-update cases pass alongside
all allowed off-mode, secret, review, tunnel and action-observation regressions.

Ruff command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/agentic_server.py agent_kit/action_safety.py agent_kit/mcp_server.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py --no-cache`
Exit 0: **All checks passed!** No download, formatter or unrelated fixes used.

Scope verification (local Python AST/text comparison against HEAD), exit 0:
existing production function changes stay within the plan inventory; all three
original test-file prefixes are identical to HEAD; six Python files retain CRLF,
feature artifacts retain LF; remote_tunnel.py is identical to HEAD. Off
INSTRUCTIONS/COMPACT_SPECS and the unchanged ticket/request branch remain intact.
Only the eight named files are changed. No commit or live operation performed.

Implementation handoff: T02-T12 complete; stop here for Claude's diff review.
T13-T29 are intentionally untouched. In particular the optional stop-rule flags
are validated/reported but their loop/budget/latch/Resume enforcement is the next
phase, so this is not the completed feature or authorization for full-mode use.
No open design question; remaining work is the already reviewed second phase.

Cleanup: verified resolved .pt-tmp is this workspace's direct child, then ran
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"`.
Exit 0; subsequent existence assertion confirms .pt-tmp absent. T01-T12 checked,
T13-T29 unchecked. No generated scratch artifacts remain.

Final `git diff --check`: exit 0, no whitespace errors. Git emits only its
existing LF-to-CRLF advisory for feature artifacts and denied global-ignore read
warning; neither required extra access. Final status has exactly the eight named
modified files and no untracked artifacts. All changes remain uncommitted.

## Build A review fixes (2026-11-09)

Scope: items 1-11 only; T13-T29 untouched. Lead reports 3147 passed, 2 skipped
on Build A (lead evidence, not a local rerun). Supplied minimal-change guidance
applied; denied global skills remain unread. Import-origin check again resolved
this clone, exit 0. Python edits use explicit UTF-8/CRLF; tasks.md stays LF.
All pytest commands below use the exact prelude and suffix recorded above;
selectors include --tb=short. No network/listeners/devices/credentials/services,
new agents, downloads or commits are authorized or used.
Item 11: deployment status line added above before review implementation.

1 RED: `tests/test_action_safety.py -k autonomous_audit_events_and_session_ids --tb=short`:
exit 1, 12 failed, 147 deselected in 1.04s (second transaction, remapped begin
failure and accepted non-null event outcome). Rechecked begin/record/validator.

1 GREEN: same command, exit 0, 12 passed, 147 deselected in 0.45s.
2 RED: `tests/test_action_safety.py -k 'test_autonomous_audit_lifecycle and not rejects' --tb=short`:
exit 1, 1 failed, 2 passed, 156 deselected in 0.45s (terminal row overwritten).
Rechecked UPDATE/rowcount seam; constrain action updates to in_flight rows.

2 GREEN: same command, exit 0, 3 passed, 156 deselected in 0.35s.
3 RED: same lifecycle command, exit 1, 3 failed, 156 deselected in 0.53s
(expired finish returned normally). Rechecked transaction context: commit pruning
before raising for a missing row, otherwise the error rolls the deletion back.

3 GREEN: same lifecycle command, exit 0, 3 passed, 156 deselected in 0.38s.
4 RED: `tests/test_agentic_server.py tests/test_action_safety.py -k 'non_database_begin_failure or invalid_clock_begin_failure' --tb=short`:
exit 1, 2 failed, 559 deselected in 1.18s (canonical bound and NaN clock exposed
non-audit codes). Rechecked begin validation/encoding/clock exception boundary.

4 GREEN: same two-file command plus `or autonomous_audit_lifecycle_rejects_invalid_metadata`
in the selector: exit 0, 24 passed, 537 deselected in 1.17s. Metadata rejection
codes stay unchanged; encoding/clock SafetyError now maps to audit_begin_failed.
5/6 RED: `tests/test_agentic_server.py -k autonomy_finalize_paths --tb=short`:
exit 1, 2 failed, 6 passed, 401 deselected in 1.21s. Both dropped post-observation
IDs remained actionable; pre-dispatch/dispatched/except-finalize paths already
passed. Rechecked success-path finalize catch; remove only its dropped cache entry.

5/6 GREEN: same finalize command, exit 0, 8 passed, 401 deselected in 0.96s.
7: initial test authoring hit a pytest.param/usefixtures collection restriction
(exit 2, 160 deselected, 1 error in 1.15s); replaced it with an explicit risky
parameter, not counted as behavioral RED. RED command:
`tests/test_action_safety.py tests/test_agentic_server.py -k 'shared_risk_vocabulary or autonomy_first_call_shared_dispatch' --tb=short`:
exit 1, 1 failed, 16 passed, 554 deselected in 1.50s (shared constant absent;
adversarial OCR case already dispatched and retained the real flags).
Rechecked risk set; define tuple once and derive audit membership from it.

7 GREEN: same risk command, exit 0, 17 passed, 554 deselected in 1.41s.
8: replaced trigger with deterministic _connect proxy. Command:
`tests/test_action_safety.py -k autonomous_audit_missing_row_finalize_fails --tb=short`:
exit 0, 1 passed, 160 deselected in 0.31s. Mutation proof temporarily deletes only
the rowcount guard, runs that exact command, and restores source bytes in finally.

8 mutation RED: same command, pytest exit 1, 1 failed, 160 deselected in 0.39s
(DID NOT RAISE). Guard restored byte-for-byte in finally. Restored GREEN:
exit 0, 1 passed, 160 deselected in 0.29s. No production change needed for item 8.
9: `tests/test_mcp_v2.py -k test_autonomy_startup_options_and_logs --tb=short`:
exit 0, 39 passed, 40 deselected in 0.45s. Existing production already logs before
serve and omits names; strengthened tests only. In-memory main mutation moves
mode output after serve to prove the new timing assertion fails (source unchanged).

9 timing mutation RED: same startup selector, pytest exit 1, 7 failed, 32 passed,
40 deselected in 0.56s; in-memory mutation ended with that process.
10: pinned HEAD INSTRUCTIONS SHA-256 to
866736017308f4a81b67422b5abe38cfb43cc7bce484a942920c7403fb0246ed.
`tests/test_mcp_v2.py -k autonomy_metadata_and_catalogue_isolation --tb=short`:
exit 0, 2 passed, 77 deselected in 0.93s. In-memory instruction-string mutation
proves the pin fails; no source text changed. Combined restored 9/10 command:
`tests/test_mcp_v2.py -k 'test_autonomy_startup_options_and_logs or autonomy_metadata_and_catalogue_isolation' --tb=short`.

10 mutation RED: pytest exit 1, 2 failed, 77 deselected in 0.92s. Combined
restored 9/10 GREEN: exit 0, 41 passed, 38 deselected in 1.03s.

Final requested suite arguments (exact prelude/suffix above):
`tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_typing_secrets.py tests/test_approval_review.py tests/test_remote_tunnel.py tests/test_adapter_safety.py tests/test_typing_privacy.py tests/test_skill_startup.py tests/test_action_observe.py -k 'not ClientSafetyTests' --tb=short`.
Exit 0: **1055 passed, 5 deselected in 29.32s**. Listener tests remain for lead.
Ruff command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/action_safety.py agent_kit/agentic_server.py tests/test_action_safety.py tests/test_agentic_server.py tests/test_mcp_v2.py --no-cache`.
Exit 0: **All checks passed!** `git diff --check` exit 0, no whitespace errors.
Scope/hash checks passed: mcp_server.py/plan.md unchanged this turn, original test
prefixes identical to HEAD, CRLF Python/LF tasks preserved, T13-T29 unchecked.
Items 1-11 are complete. No commits, extra agents or live operations.

Cleanup: resolved target checked as this workspace's .pt-tmp, then
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"`:
exit 0; subsequent assertion confirms .pt-tmp absent. No scratch artifacts remain.


## Build B execution evidence (T13–T29, 2026-11-09)

All pytest commands below use these PowerShell environment settings:
`$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'; $env:PYTHONDONTWRITEBYTECODE='1'`.
No other agent, network, real capture/input, credential store, app or service used.
The denied global skills were not read; supplied Karpathy guidance applied and
repository `.agents/skills/speckit-implement/SKILL.md` read. Import-origin command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c "import agent_kit; print(agent_kit.__file__)"`
returned this clone's `agent_kit/__init__.py`, exit 0. Constitution reread.

### T13 / T14 — existing safeguards

T13 first run had two fixture errors (a test-only extra capture lacked options;
missing source was rejected during perception before act). Corrected the fixtures,
without relaxing behavioral assertions. Command for both first/corrected runs:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_exact_frame_and_lifetime_guards or autonomy_priority_controls_during_io'`.
First footer: **2 failed, 24 passed, 410 deselected in 1.60s**, exit 1;
corrected footer: **26 passed, 410 deselected in 1.47s**, exit 0.
Deviation: no meaningful missing-behavior RED exists here; inherited guards already
pass. Rechecked `_act_checked` lifetime/exact recapture/interruption and `_capture`
publication seams before T14; no production correction necessary.
T14 regression command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_exact_frame_and_lifetime_guards or autonomy_priority_controls_during_io or source or control or loop'`.
Footer: **177 passed, 259 deselected in 8.43s**, exit 0.

### T15 — risk RED

`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_admitted_risk_flags_are_informational or autonomous_audit_known_risk_codes'`
returned **2 failed, 11 passed, 597 deselected in 1.55s**, exit 1: missing
`risk_flags` on full secret errors. Corrected one fixture to use an unlisted
placeholder through `_act` rather than a layout rejected at schema validation.
T16 next: recheck `_act` and add flags only in its full secret-error projection.

T15 corrected RED rerun, same command: **2 failed, 11 passed, 597 deselected in 1.48s**, exit 1.

### T16 — risk GREEN

Rechecked `_act` and audit vocabulary; changed only full secret-error projection
(available flags or []), leaving generic/off envelopes and informational flags.
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_admitted_risk_flags_are_informational or autonomous_audit_known_risk_codes or screen or secret_review_state_failure or loop_compact_contract'`
Footer: **35 passed, 575 deselected in 1.85s**, exit 0.

### T17 / T18 — secrets/privacy

T17 command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_secret_resolution_order_and_failures or autonomy_private_values_never_enter_audit_or_diagnostics or autonomous_audit_rejects_private_fields'`.
Footer: **32 passed, 610 deselected in 1.47s**, exit 0. Deviation: no missing-behavior
RED; inherited metadata/commit/recapture/distinct resolution/send order, rotation,
malformed/unlisted/layout/length/expiry atomic failures, digest independence and
private-field rejection already pass. Synthetic unmasked post-observation exposure
is intentional and carries the existing warning. No real credential reads.
Rechecked T18 admission, `_resolve_typing_text`, error and audit seams; no changes
needed; typing_secrets.py stays unchanged.
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_typing_secrets.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'secret or visual or loop or private_fields'`
Footer: **459 passed, 348 deselected in 11.58s**, exit 0.

### T19 — loop/latch RED

`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_loop' --tb=short`
Footer: **12 failed, 12 passed, 453 deselected in 3.89s**, exit 1. Missing behavior:
enabled detector event never latches/pauses, failed Pause cannot block later input,
and reservation/I/O/final-send/publication lack local latch gates. Default/release/
varied cases pass. Planned-helper fallback is deliberately a no-op so RED proves
late input/publication, rather than merely AttributeError. Plan inventory updated
before GREEN for direct-refusal and completion helpers.

### T20 — loop/latch GREEN

Rechecked current admission, post-I/O/final-send and final publication seams.
Added local latch-before-I/O, exact direct R with committed abort finalization,
failed-Pause publication guards and same-call detector stop/nested refresh/events.
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_loop or loop_private_state_retention' --tb=short`
Footer: **25 passed, 452 deselected in 2.18s**, exit 0.
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'loop or autonomy_priority_controls or autonomy_exact_frame' --tb=short`
Footer: **164 passed, 313 deselected in 9.30s**, exit 0. Detector-owned private-state
test unchanged. Count/time and Resume remain next; no live enablement.

### T21 — count/duration RED

`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_process_action_limit or autonomy_first_admission_clock_and_duration' --tb=line`
Footer: **38 failed, 22 passed, 477 deselected in 3.22s**, exit 1. Budgets report
but do not enforce count or elapsed time. Below-boundary/free-idle/begin-failure
cases pass. T22 rechecks completion, reservation and each current I/O checkpoint.

### T22 — count/duration GREEN

Rechecked T20 completion/reservation and pre-send checkpoints, added planned
`_check_autonomy_limits`, process-permanent budget state and priority selection.
Count remains under the existing busy reservation and starts/increments only on
commit. Nth success/error/abort/finalize failure completes with one stop; duration
checks return direct R (including committed audit ID/aborted finalization).
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_process_action_limit or autonomy_first_admission_clock_and_duration or autonomy_loop' --tb=short`
Footer: **84 passed, 453 deselected in 4.48s**, exit 0. Resume coverage follows.

### T23 — Resume RED

`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_resume or autonomy_refusal_codes or autonomy_budget_precedence' --tb=short`
Footer: **1 failed, 19 passed, 537 deselected in 1.83s**, exit 1: successful explicit
Resume never clears loop latch. Permanent budgets, direct click/secret codes,
independent adapters and one-Pause precedence already pass. T24 next: recheck
`_control` generation snapshot and helper's same-reason stop handling.

### T24 — Resume GREEN

Rechecked `_control` and latch generation; successful non-stale MCP Resume clears
only loop state and records an event outside locks. Same-reason newer stops make
a racing Resume stale without another Pause/event. Budget/time/cancel/kill state
is preserved, and fresh observe is mandatory.
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_resume or autonomy_refusal_codes or autonomy_budget_precedence or priority or interruption or loop_private_state_retention' --tb=short`
Footer: **44 passed, 513 deselected in 2.27s**, exit 0. Updated the initial stop-flag
restriction note to reflect enforcement; no live authorization is implied.

### T25 — outcomes RED

`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_full_post_admission_errors or autonomy_unknown_delivery_never_replays or autonomy_audit_failures_preserve_delivery_truth or autonomous_audit_lifecycle' --tb=short`
Footer: **6 failed, 47 passed, 721 deselected in 2.78s**, exit 1. Full ordinary
results leaked backend diagnostics/post-capture messages; secret projection already
passed. Real SQLite/OSError boundaries, other-adapter pruning, no replay/restart,
terminal-row immutability and delivery truth already pass. T26 next: reuse typed
projection/static post-capture errors for full ordinary actions only; off stays exact.

### T26 — outcomes GREEN

Rechecked dispatch-result and post-capture construction. Full ordinary acts now
reuse existing typed action projection/static post-capture errors; off remains
unchanged. Existing audit begin/finish handling already passed T25.
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_typing_secrets.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short`
Initial GREEN footer: **1018 passed in 23.82s**, exit 0.
Added a cached-risk regression and a real Event/thread blocked-fake-Pause test.
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_duration_refusal_retains_cached_risks or autonomy_stop_precedes_blocked_pause_io' --tb=short`
RED footer: **2 failed, 1 passed, 585 deselected in 1.65s**, exit 1: first time-stop
invalidated marks before risk projection. Rechecked initial admission; snapshot
available flags before latching. Thread test already passed: stop publication
precedes blocking Pause I/O, no control lock held, later observe/input stay blocked.
Repeated the full four-file GREEN command above: **1021 passed in 23.66s**, exit 0.
The four named unchanged off regressions were included and passed unchanged.

### T27 — prose documentation

Updated only the six named prose files: substantive AGENTS control clauses,
focused constitution 1.1.0 principle/Governance amendment, full/off setup and
honest warnings/limits/history in MCP guide, computer-use/technical contracts and
README summary. Recorded the operator's fixed choices; no source text variants changed.
Reviewed `git diff -- AGENTS.md .specify/memory/constitution.md docs/computer-use.md docs/plan/tech_doc.md README.md`
and `git diff -- docs/agentic-mcp.md` against FR-01..FR-10/AC-16 (both exit 0).
`git diff --check` exit 0, no whitespace errors. No mirror tests added for prose.
Documented model-callable Resume/Pause limits/hard stops, complete secret/phishing
and prompt-injection warnings, direct stderr output, protected config/DB, reviewed
unchanged tunnel, process timing, private action/event history/retention/read-only
recent, exact recapture race and uncertain delivery/no replay limits.

### T28 — final verification and scope

Final main-suite command (the five loopback-listening ClientSafetyTests are
intentionally deselected exactly as instructed):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_typing_secrets.py tests/test_approval_review.py tests/test_remote_tunnel.py tests/test_adapter_safety.py tests/test_typing_privacy.py tests/test_skill_startup.py tests/test_action_observe.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not ClientSafetyTests' --tb=short`
Initial footer: **1261 passed, 5 deselected in 27.68s**, exit 0.
Final scope review removed ten inapplicable parameter combinations that had
returned without exercising behavior (nine literal-text/secret-only duration
seams and one literal resolver case). No original assertion was changed.
Repeated exact command: **1251 passed, 5 deselected in 27.00s**, exit 0.

`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_perception.py tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr' --tb=short`
Footer: **312 passed, 1 deselected, 228 subtests passed in 1.96s**, exit 0.
The installed RapidOCR case is excluded as required; no downloads/provider calls.

`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agent_kit.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short --maxfail=1`
Footer: **28 passed, 19 subtests passed in 7.53s**, exit 0. The authorized synthetic
127.0.0.1 stub was available; no escalation was requested. This is the deliberate
.venv-agentic interpreter exception. The lead still runs the constitution's exact
`py -3.14 -m pytest tests/test_agent_kit.py -q` and the five ClientSafetyTests.
No real app, service, capture or input was started; only the authorized fake stub.

`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/agentic_server.py tests/test_agentic_server.py tests/test_action_safety.py --no-cache`
Footer: **All checks passed!**, exit 0 (also repeated after parameter cleanup).
`git diff --check`: exit 0, no whitespace errors; Git's LF/CRLF advisory is not
an error. Existing Python CRLF and each document's original line endings retained.
`git diff --exit-code -- agent_kit/remote_tunnel.py agent_kit/mcp_server.py agent_kit/action_safety.py agent_kit/typing_secrets.py tests/test_mcp_v2.py`:
exit 0, no output; these Build A/unchanged files are untouched in Build B.

Inline AST comparison against local HEAD (exit 0) verified production changes
only to __init__/_capture/_act/_act_checked/_control and the four inventoried
helpers. All original module constants/texts/schemas and compact test functions
are identical; only the named audit lifecycle has additional assertions. No
call_tool/_result/ticket/request/detector changes. No unrelated files/modules.

Cleanup target was resolved and asserted to be this workspace's `.pt-tmp`, then:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"`
Exit 0; subsequent `Path('.pt-tmp').exists()` assertion confirmed absence.
No generated scratch files were kept. Original user files remain untouched.

### Acceptance evidence (all in the final suites above unless noted)

| AC | Concrete evidence |
| --- | --- |
| AC-01 | test_autonomy_startup_options_and_logs; unchanged remote-tunnel regressions |
| AC-02 | test_autonomy_reporting_surface; test_autonomy_full_mode_text_clauses; test_autonomy_metadata_and_catalogue_isolation; four unchanged off regressions |
| AC-03 | test_autonomy_first_call_shared_dispatch; test_autonomy_no_pending_review_or_self_approval; test_autonomy_audit_begin_failure_releases_busy |
| AC-04 | test_autonomy_exact_frame_and_lifetime_guards |
| AC-05 | test_autonomy_priority_controls_during_io; test_autonomy_loop_latch_checkpoints; test_autonomy_stop_precedes_blocked_pause_io; duration/process/Resume cases |
| AC-06 | test_autonomy_admitted_risk_flags_are_informational; test_autonomous_audit_known_risk_codes; test_autonomy_refusal_codes_survive_secret_projection; test_autonomy_duration_refusal_retains_cached_risks |
| AC-07 | startup/text clauses plus test_autonomy_secret_resolution_order_and_failures and unchanged typing-secret regressions |
| AC-08 | test_autonomy_audit_failures_preserve_delivery_truth; test_autonomous_audit_lifecycle; test_autonomous_audit_missing_row_finalize_fails; Build A finalize paths |
| AC-09 | test_autonomy_private_values_never_enter_audit_or_diagnostics; test_autonomous_audit_rejects_private_fields; full-error/unknown-delivery typed diagnostics |
| AC-10 | test_autonomous_audit_migration; test_autonomous_audit_insertion_sequence_retention; audit schema/event/session regressions |
| AC-11 | test_autonomous_recent_cli_read_only; test_autonomous_recent_cli_failure_and_legacy_commands; unchanged approval-review tests |
| AC-12 | test_autonomy_loop_stop_default_and_limits; test_autonomy_loop_pause_failure_still_latches; unchanged test_loop_private_state_retention |
| AC-13 | test_autonomy_process_action_limit; test_autonomy_first_admission_clock_and_duration; test_autonomy_budget_precedence_and_no_idle_enforcement |
| AC-14 | test_autonomy_resume_never_renews_process_budgets; test_autonomy_resume_clears_only_loop_latch; test_autonomy_resume_cannot_clear_newer_stop; direct refusal-code tests |
| AC-15 | test_autonomy_full_post_admission_errors; test_autonomy_unknown_delivery_never_replays; audit-delivery tests and exact unchanged off regressions |
| AC-16 | existing full text clause tests plus T27 prose diff review; constitution 1.1.0; final lead review pending |

### T29 — reconciled handoff, no open questions

Updated spec/plan/tasks status to the verified implementation and constitution
1.1.0, retained all fixed the operator/lead choices and reconciled the function inventory
with actual scope. The plan's former finalize-before-prune sentence was stale:
recorded Build A lead fixes and unchanged tests explicitly require expired finish
to fail after committing its age pruning. The plan now describes that committed
behavior; no audit production code or old assertion was changed in this phase.
Historical Build A unexecuted/unchecked statements above remain historical only.

Final artifact validation command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c "from pathlib import Path; import re; s=Path('specs/autonomous-mode/tasks.md').read_text(); ids=re.findall(r'(?m)^- \[x\] \[T(\d{2})\]',s); assert ids==[f'{n:02}' for n in range(1,30)]; assert not Path('.pt-tmp').exists(); assert '**Version**: 1.1.0' in Path('.specify/memory/constitution.md').read_text(); print('29/29 tasks checked; constitution 1.1.0; cleanup verified')"`
Expected/recorded result: **29/29 tasks checked; constitution 1.1.0; cleanup verified**,
exit 0. Final `git diff --check` exit 0; `git diff --stat` and `git status --short`
show only the twelve named task files. No commit/publication/full-mode enablement.

Deviations: inherited T13/T17 safeguards were already passing, so no fabricated
RED or unnecessary GREEN patch; initial fixture errors are explicitly recorded.
Ten inapplicable new parameter combinations were removed at scope review. Required
global skills are denied by policy, so their files were not read; supplied
Karpathy guidance and the repository implementation skill were followed. The
required venv interpreter exception passed its synthetic loopback suite; the five
ClientSafetyTests stay deselected for the lead. Native credentials, physical
capture/HID, live target injection safety and provider retention controls remain
unverified, as required. No design question remains. Stop here for Claude's final
diff review and commit; the lead runs the exact constitution interpreter check.


## Build B review fixes

Claude final review received 2026-11-09: approved with fixes; no merge blocker.
Lead evidence (reported, not rerun here): 3363 passed, 2 skipped; constitution
interpreter agent-kit check 28 passed. Only the named review files are edited;
no agents, commit, live app/hardware, credentials or new data route. Constitution
reread; import origin verified inside this clone. Initial UTF-8 strict decode
passed for all twelve existing changed files. Baseline styles: CRLF for Python,
AGENTS/README/docs/constitution; LF for spec/plan/tasks. All writes use explicit
UTF-8. Required global skills remain policy-denied; supplied guidelines apply.

Review commands below use the required interpreter and environment:
`$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'; $env:PYTHONDONTWRITEBYTECODE='1'`.

### Review item 1 - Resume event failure retains the latch

RED:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_resume_event_failure_keeps_latch' --tb=short`
**2 failed, 578 deselected in 1.25s**, exit 1: event failure cleared loop state.
Rechecked `_control`; re-arm loop state under marks lock, preserve budget reason,
return the backend control result with static failure/blocker and observe_again.
GREEN:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_resume_event_failure_keeps_latch or autonomy_resume_clears_only_loop_latch or autonomy_resume_cannot_clear_newer_stop' --tb=short`
**11 passed, 569 deselected in 1.31s**, exit 0. Real spent-budget variant included;
independent coexisting loop state is seeded only in that synthetic fixture.

### Review item 2 - stop-event failure is secondary

RED:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_stop_event_failure_preserves_result' --tb=short`
**6 failed, 580 deselected in 2.09s**, exit 1: time code replaced, acknowledged
count/loop action rebuilt as failure. Rechecked stop/check/refusal/completion seams.
Latch now returns an event-failure boolean; limit checks return code plus flag.
Refusals keep primary FR-05 code and append the audit blocker; completion preserves
ok/action/non-actionable observation/images and adds only the audit blocker.
FR-07 and the MCP guide document that result. Count/time code mismatch unchanged.
GREEN:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_stop_event_failure_preserves_result or autonomy_process_action_limit or autonomy_first_admission_clock_and_duration or autonomy_loop' --tb=short`
**81 passed, 505 deselected in 4.17s**, exit 0.

### Review item 3 - cancellation precedes limits

RED:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_cancel_precedes_limit_check' --tb=short`
**2 failed, 586 deselected in 1.33s**, exit 1: cancelled act returned a duration
refusal and could Pause/log another stop. Moved existing cancellation guard before
the first limit check; click and secret direct checked path retain its exact text.
GREEN:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_cancel_precedes_limit_check or autonomy_resume or priority_controls' --tb=short`
**38 passed, 550 deselected in 2.00s**, exit 0.

### Review item 4 - truthful count backstop outside the lock

RED:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_count_backstop_latches' --tb=short`
**1 failed, 1 passed, 588 deselected in 1.19s**, exit 1. Requested once-only
completion failure already recovers through exception completion. Added a second
variant where exception completion also fails to exercise the actual backstop;
it returned autonomy_stop_latched/null reason with no Pause. Rechecked reservation;
compute count_exhausted under marks lock, skip reservation, latch max_actions and
return budget refusal outside the lock. Removed the input-busy exception to count.
GREEN:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_count_backstop_latches or autonomy_process_action_limit or autonomy_no_pending_review' --tb=short`
**28 passed, 562 deselected in 2.00s**, exit 0. Fake Pause explicitly checks that
_marks_lock is free; no input replay and busy is false.

### Review item 5 - cancellation remains unconditional during latched capture

RED:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_latched_capture_preserves_cancellation' --tb=short`
**2 failed, 590 deselected in 1.27s**, exit 1: session/request cancellation during
perception was suppressed by an existing stop. Rechecked both publication guards;
kept cancellation unconditional, suppressing only stale generation/loop context
when latched. Non-actionable expiry/stop publication remains unchanged.
GREEN:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_latched_capture_preserves_cancellation or autonomy_loop_latch_checkpoints or cancelled or cancellation' --tb=short`
**10 passed, 582 deselected in 1.28s**, exit 0; publish checkpoint still passes.

### Review item 6 - test hygiene

Used a real one-action process budget for the count refusal fixture, replaced the
planned-helper fallback with a direct latch call, and checked Resume counter/time
invariants through public service status. No production change.
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_refusal_codes_survive_secret_projection or autonomy_loop_latch_checkpoints or autonomy_resume_never_renews_process_budgets' --tb=short`
**16 passed, 576 deselected in 1.46s**, exit 0; these stronger fixtures already pass.

### Review item 7 - coverage gaps

Added click and secret variants for audit/recapture priority controls (resolver
I/O exists only for secret typing), failed-Pause success count stops and failed-
Pause admission duration stops with exact event delivery/reason assertions. Added
exact pending keys, report-only observe/actionability and no-Pause assertions.
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_priority_controls_during_io or autonomy_process_action_limit or autonomy_first_admission_clock_and_duration' --tb=short`
First: **6 failed, 70 passed, 526 deselected in 4.40s**, exit 1: the new test
indexed observation_actionable, but successful OCR metadata omits that false-only
optional field. Preserved existing exact envelopes: assert its implicit True and
that the observation is cached. This was a fixture assumption, not missing behavior.
Same command corrected: **76 passed, 526 deselected in 3.67s**, exit 0.
No production edits required by the added coverage; no old assertion loosened.

### Review item 8 - optional cleanup

Reworded the repeated-stop comment to name completion/duration/admission callers.
Full audit finalization reuses its already projected result. No behavior change.
Existing regression command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'autonomy_first_call_shared_dispatch or autonomy_audit_failures_preserve_delivery_truth or autonomy_stop_event_failure_preserves_result or autonomy_full_mode_text_clauses' --tb=short`
**33 passed, 569 deselected in 1.85s**, exit 0. No mirror/implementation-only test.

### Review item 9 - operator target warning

Added the requested warning beside prompt-injection wording in all five named
prose files: AGENTS.md, README.md, docs/agentic-mcp.md, docs/computer-use.md and
docs/plan/tech_doc.md: run full autonomy only on targets where a mistaken action
is acceptable. Full-mode instruction constants remain unchanged/pinned. Prose
review only; no mirror test. `git diff --check` exit 0, no whitespace errors.

### Review item 10 - encoding and final verification complete

All review writes explicitly encode UTF-8 and retain each file's baseline CRLF/LF.
Final strict decode/style and focused suites/Ruff results follow below.

Final main suite:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py tests/test_typing_secrets.py tests/test_approval_review.py tests/test_remote_tunnel.py tests/test_adapter_safety.py tests/test_typing_privacy.py tests/test_skill_startup.py tests/test_action_observe.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not ClientSafetyTests' --tb=short`
**1275 passed, 5 deselected in 26.18s**, exit 0. The five listener tests remain
excluded exactly as instructed; unchanged exact off-mode regressions passed.

Perception/grounding fakes:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_perception.py tests/test_grounding_client.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr' --tb=short`
**312 passed, 1 deselected, 228 subtests passed in 2.23s**, exit 0.

Authorized existing synthetic loopback stub:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agent_kit.py -q -p no:cacheprovider --basetemp=.pt-tmp --tb=short --maxfail=1`
**28 passed, 19 subtests passed in 7.23s**, exit 0; no escalation. The lead already
reported the exact py -3.14 constitution command passed; this is the allowed venv
check, not a claim that this sandbox ran that interpreter command.

Ruff on all changed Python files (including the prior phase's audit test):
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m ruff check agent_kit/agentic_server.py tests/test_agentic_server.py tests/test_action_safety.py --no-cache`
**All checks passed!**, exit 0.

Inline strict UTF-8/baseline style validation passed all twelve changed files:
CRLF for source/tests/AGENTS/README/docs/constitution; LF for spec/plan/tasks.
AST checks against HEAD confirmed unchanged module constants/instructions/schemas
and no direct _latch_autonomy_pause call inside a _marks_lock block. No new helper
or function rename. The required spec count/time code distinction is unchanged.
The prior tasks.md encoding mistake was due to default-encoding reads/writes; the
lead's UTF-8 correction is preserved and every review read/write is explicit UTF-8.

Path-validated this workspace's .pt-tmp, then ran the requested cleanup command:
`& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -c "import shutil; shutil.rmtree('.pt-tmp', ignore_errors=True)"`
Exit 0; subsequent assertion printed **.pt-tmp absent**. No generated scratch files.

All ten review items are addressed. Final UTF-8/line-ending recheck after this
record and git diff --check are required before reporting. No commit, other agent,
real capture/input, real credentials, live app/service or new data route. No open
question; return the review fixes to the lead for diff review and commit.
