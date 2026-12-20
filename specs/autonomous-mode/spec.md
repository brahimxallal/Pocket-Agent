# Autonomous compact MCP mode

The operator chooses reviewed or full mode at startup. In full mode the first valid bound action can execute without review. Resume remains model-callable, including after an operator Pause. The hard stops are terminating the host and the physical kill switch. [Current control contract](../../AGENTS.md)

Date: 2026-11-09. Status: T01–T29 implemented and synthetically verified; final lead review pending.
Feature directory: `specs/autonomous-mode`.

## Overview and authority

The operator decided on 2026-11-08 to support full compact-MCP autonomy without human
approval per action. Default off retains today's reviewed flow. Full mode uses
the existing dispatch path and every non-approval safeguard, with a local audit.

The operator decided on 2026-11-09 that the model may call Resume, process budgets never
reset on Resume, and allowlisted secrets are permitted in full mode with a warning.
Claude's 2026-11-09 review fixes the remaining design choices below. No question
remains open. Implementation follows the reviewed task sequence. Build A and its
lead fixes are committed at 99d88ea; T13–T29 are an uncommitted reviewable diff.
No live operation, full-mode enablement, extra agents or new data route was used.

## Basis and scope

- [Root instructions](../../AGENTS.md), [constitution v1.1.0](../../.specify/memory/constitution.md),
  [workflow](../../docs/spec-kit.md), [compact contract](../../docs/agentic-mcp.md).
- [Upgrade map](../../docs/research/upgrade-map-2026-11-08.md), sections 1 and 2c.
  Historical line numbers are anchors, not substitutes for checking current symbols.
- The inspected baseline includes grounding, wireless absolute pointer, loop
  detection, secret placeholders and approval review. Preserve their merged seams.

Non-goals: autonomy changes for REST, granular MCP, Python client, browser-use,
viewer or wireless; runtime/remote mode changes; new dispatchers; tolerant frame
matching; continuous monitoring; replay; new providers or services. Keep
`agent_kit/remote_tunnel.py` unchanged: it never passes autonomy or stop flags,
and tunnel sessions stay reviewed. No Pause, release, cancel or kill-switch
semantics are changed.

## User scenarios

1. **P1: Default review.** Omitted/off startup sends no input on the first act;
   the existing exact local review and second approved call remain required.
2. **P1: Full execution.** Explicit full startup makes the first valid bound act
   recapture and dispatch once, audit the attempt and distinguish acknowledgement,
   post-observation and unverified application success.
3. **P1: Changed screen.** Changed source bytes abort the consumed attempt with
   zero input; a new observation is needed, without automatic replay.
4. **P1: Local history.** Read-only `recent` lists actions and stop/clear events,
   grouped by random adapter session ID, without images or private payloads.
5. **P1: Allowlisted secret.** Full mode allows send-time resolution with no extra
   enabling flag or refusal. The operator is warned that the model can select any
   field, including an injected phishing field, without human review.
6. **P2: Stop and Resume.** Compact `control resume` stays model-callable in both
   modes. Successful explicit MCP Resume clears only a loop-stop latch and requires
   a fresh observe. Exhausted action/time budgets block all later acts until the
   adapter process restarts, even after Resume. No stop rule is enabled by default.

## Functional requirements

### FR-01: Startup-only mode and protected configuration

Add `--autonomy {off,full}`, default off, compact-only when full. Mode/limits are
immutable startup inputs, not environment/runtime-settings defaults or tools.
No tool argument, screen or retrieved text can enable, disable or widen them.
Reject full with granular and invalid options before constructing client/store/
resolver. Explicit off with granular remains harmless; protocol flags do not
select autonomy. Startup performs no capture/input or secret-value reads.

The mode and limits are only as protected as the MCP host configuration file and
approval database. They must not be writable by the driving model. Instructions
and application checks are not OS isolation. Changing mode/budgets requires an
operator startup/restart, not a screen instruction or automatic host reconfiguration.
`remote_tunnel.py` never forwards these flags and stays reviewed.

After argument validation and before serving, write one mode/limits line directly
to `sys.stderr`, with disabled limits explicit and no secrets. Full plus a nonempty
deduplicated allowlist also writes FR-06's warning directly to `sys.stderr`, revealing
only the number of names. Each applicable line appears exactly once regardless of
`--log-level`, including ERROR; do not use a suppressible logger for either line.

### FR-02: Narrow active-mode reporting

Add `autonomy` only to service status (`_inspect` with neither ticket nor request
ID) and observe data constructed by `_capture`, covering explicit and nested
successful observations in both modes. Derive it from adapter state, not a saved
default or backend-supplied mode. Its observation shape is:

```json
{"autonomy":{"mode":"full","operator_review_required":false,
 "stop_rules":{"no_progress_repeat":false,"max_actions":null,"max_seconds":null},
 "stop_reason":null}}
```

Service status adds `actions_admitted` and `session_elapsed_seconds` inside that
same block. Elapsed is null before the first audit-committed full attempt, then
finite and clamped at zero or above. Stop reason is null or one of
`no_progress_repeat`, `max_actions`, `max_seconds`; there is no reasons array or
public latch boolean. Max-actions exhaustion takes precedence if the Nth attempt
also triggers another stop, then max-seconds exhaustion, then a loop stop.

Off reports mode off, review required, disabled limits and null stop reason.
Do not decorate act/retrieve/control results, ticket/request lookups or generic
error envelopes with mode/counters. Off-mode action fields, retrieve/control
payloads, messages and errors remain byte-identical; the sole intentional
observation addition also applies within an action's nested observation.
If an existing exact successful status/observe key-set assertion exists, extend
that exact set by `autonomy` only; never loosen it.

Keep five tools and every public input schema, including optional `approval_id`,
unchanged. Preserve off-mode texts byte-identically. T05/T06 alone own module-level
`FULL_INSTRUCTIONS`, `FULL_ACT_DESCRIPTION` and `FULL_CONTROL_DESCRIPTION` in
`agentic_server.py`; `__init__` selects them per instance without changing defaults.
T05 asserts each clause, not merely generic mention of a topic:
(a) first valid act executes without human review;
(b) control resume can lift console Pause, operator keyboard/mouse automatic Pause
and loop stop, so Pause/auto-stops do not hold against a misled model;
(c) treat an auto-stop exactly like human Pause; resume only on explicit user instruction;
(d) hard operator stops are ending the MCP host process and the physical kill switch;
(e) an allowlisted secret can be typed into any chosen field, including injected
phishing fields, without human review, with FR-06's complete disclosure warning.
Full INSTRUCTIONS contains (a)–(e), full act description (a)/(e), and full control
description (b)–(d). Prose docs are T27's separate review-only responsibility.

### FR-03: Small join into the shared dispatch

Full mode rejects `approval_id` before `_typing_review` (baseline line 595).
Skip only the pending-request block (603–617), reuse the existing reservation
(618–626), and replace only `consume()` at 631 with `begin_autonomous` inside the
same try. Preserve the off branch and all seven dispatch branches.

Return FR-05's exact direct structured refusal for a known autonomy stop/budget
condition, before `_act` can apply its secret-error projection; never raise that
refusal as ToolError/SafetyError. Under the existing reservation, check latch/count <N;
set `_input_busy` and invalidate as today. Commit audit outside the lock, then
increment count and start the duration clock if unset. No separate count-capacity
reservation is added. Audit failure runs the same finally, clearing `_input_busy`;
it sends zero input and a later observe succeeds.

Full mode creates no human pending row, review image or reviewer wait and never
calls approve. Off keeps exact command match, TTL, single-use consumption, image
review and scrubbing. Source/execution IDs and coordinates retain their meaning.

### FR-04: Preserve non-approval safeguards and enforce latches

Keep exact cached observation/marks, expiry at elapsed >=30 seconds, known source
generation, opaque epoch, source freshness, capture options, crop/full/export size,
pre-send fresh recapture with exact original encoded source-byte SHA-256, execution
observation binding, cancellation, core TTL/queue and final transport/kill checks.
Perceptual hashes never replace exact bytes. Preserve independent OCR flags,
visual guess/provenance labels, advisory loop evidence and no re-grounding during
recapture/post-observation. Acknowledgement is not application success; never replay
uncertain input.

Audit/resolver/recapture time still consumes observation lifetime. Check latch,
generation, cancellation, lifetime and applicable duration after blocking work.
Latch checks are explicit at reservation 618–626, 633–635, 650–652, 664–665 and
immediately before `dispatched=True` at 666. Keep locks out of DB/resolver I/O.
In `_capture`'s final publication block (431–442), a latched adapter stores no marks
and returns `observation_actionable=false`, even if backend Pause delivery failed.

Recapture is not an atomic target-UI lock; pixels may change after it or during a
queued multi-step action. Byte sensitivity and that race remain documented.

### FR-05: Exact full-mode results, risks and failures

Every admitted full-mode act result carries the observation's `risk_flags`. Flags
alone never veto input or request review; retain independent OCR/visual screening
and existing separate loop/secret warnings. Except the explicit autonomy refusals
below, generic pre-admission validation keeps current envelopes without risk flags.
The existing `_act` secret-error projection adds available flags (or []) only in full
mode; off behavior remains unchanged.

Key sets below describe act structuredContent, not the outer MCP envelope.
The exact base key set S for a confirmed full-mode act is:
```json
["ok","action","observation","application_success","replay_permitted",
 "approval_observation_id","execution_observation_id","risk_flags","audit_id","stop_reason"]
```
`audit_id` is a positive integer. `stop_reason` is always present: null ordinarily,
`no_progress_repeat` on loop stop or `max_actions` on the Nth action (with FR-02's
priority if simultaneous). No separate digest field appears in any act result;
the canonical digest stays in the audit row.

Keep only applicable existing fields as exact, fixture-specific additions: an
existing loop warning adds `loop_warning`; a recognized secret template adds the
existing `warnings` field; a failed post-capture adds existing `observation_error`.
Thus a normal click/literal-type success has exactly S; a confirmed loop-stop
click exactly S + {loop_warning}; a secret success exactly S + {warnings}, also
adding loop_warning only when emitted. These are equality assertions, not subset
checks or permission for arbitrary keys. Existing unconfirmed-result blockers
remain in their own failure cases.

On a stopping act, any nested observation has `observation_actionable=false` and
`observation.autonomy.stop_reason` equal to the **final** latch reason; refresh that
field after latching, not the old value captured before the stop.

Known autonomy refusals use exactly this base R, returned directly, never raised:
```json
{"ok":false,"action":null,"observation":null,"risk_flags":[],
 "replay_permitted":false,"application_success":"unverified",
 "blockers":[{"code":"autonomy_budget_exhausted"}],"stop_reason":"max_actions"}
```
Copy available observation flags or use []; substitute the exact codes below.
There is no audit_id before admission. If a pre-send recheck refuses after a committed
admission, R additionally has the integer `audit_id` and that row is finalized
aborted_before_dispatch before return; the shared finally still clears busy.
Recognized secret typing adds only its existing warnings field to the corresponding
exact R/R+audit_id set, without changing blockers[0].code or resolving values.

| Condition | blockers[0].code | stop_reason |
| --- | --- | --- |
| Already exhausted process count/time budget, including after Resume | `autonomy_budget_exhausted` | `max_actions` or `max_seconds` |
| Active loop-stop latch | `autonomy_stop_latched` | `no_progress_repeat` |
| This admission/pre-send check first reaches max_seconds | `max_seconds` | `max_seconds` (or `max_actions` under the Nth-attempt priority) |

These results are built before the `_act` secret projection. Raising and feeding
them through `public_action_error` is forbidden: that helper maps ToolError and
SafetyError to approval_or_state_changed and would erase the refusal code.
The same primary refusal codes are tested for click and secret type_text.

Other execution-try exceptions, including audit begin failure after reservation,
use this exact base F (secret templates add the existing warnings field):
```text
{ok:false, action:public_action_error(...), observation:null, risk_flags,
 audit_id, stop_reason, replay_permitted:false,
 application_success:"unverified", blockers:[{code}]}
```
Audit ID is null if begin failed, otherwise an integer; stop_reason is null or the
actual final latch. Set `blockers[0].code` directly to `audit_begin_failed` or
`audit_finalize_failed` for that audit failure, independently of action.code from
public_action_error. Test both input kinds. Generic exception codes remain static;
no raw backend/DB details or JSON-RPC Internal error.

For an existing committed row, finalize in except before any off-mode re-raise:
not dispatched -> aborted_before_dispatch; dispatched -> delivery_unconfirmed.
Catch finalization failure locally, keep truthful already-known delivery/error
projection, make the primary blocker audit_finalize_failed, and never claim a
stored terminal outcome or retry input/finalization with a changed outcome.
Keep off-mode messages unchanged and use mode-neutral full-only equivalents.

### FR-06: Secrets allowed with the explicit disclosure warning

**the operator's 2026-11-09 decision:** allow `--typing-secret` with `--autonomy full`,
without startup refusal or an extra flag. Keep immutable allowlist/template bounds,
metadata/version/layout binding, exact recapture before distinct-name send-time
resolution, expansion/layout limits, static projections and no partial typing/retry.
Ordinary text never resolves. Values never enter canonical/digest inputs, audit,
loop keys, logs or action/status diagnostics. Preserve the all-path
`secret_may_appear_in_observation` warning and unmasked post-image/OCR behavior.

Put this warning in docs, full-mode instructions and one startup stderr warning
when full starts with nonzero allowlisted names: **In full mode an allowlisted secret
can be typed into any field the model chooses, including injected phishing fields,
with no human review. Combine --typing-secret with --autonomy full only where
disclosure to anything on the target is acceptable.** The stderr line includes only
the count of allowlisted names, never their names or values. Write it directly
to `sys.stderr` once after validation/before serving, even at `--log-level ERROR`.
It is separate from the equally unconditional mode/limits line and grants no new
disclosure route or retention claim. T05/T06 own the full-mode text variants;
T27 owns only the corresponding prose documentation.

### FR-07: Local action and event audit

Use sibling `autonomous_actions` storage in the existing local approval database,
preserving human approval/review rows and idempotent old/current-schema migration.
No full-mode canonical payload or image is persisted. Commit an in-flight action
row before recapture/send; rejected pre-reservation proposals need no action row.

Use an `INTEGER PRIMARY KEY AUTOINCREMENT` insertion sequence and random per-adapter
`session_id` on **every** row. A single `kind='autonomous'` identifies these records;
omit constant authorization/consumed columns. Deleting/pruning every row must not
restart IDs: the next inserted ID exceeds every earlier ID. Distinguish action and event records.
Action metadata: UTC created/updated times, enum action type, at most two ordered
target roles/kinds/full-precision normalized points, risk codes, exact canonical
SHA-256 and typed sanitized outcome/request/ticket/post-observation status. Null
targets are explicit. Preserve constant visual uncertainty labels without storing
OCR/query/model text, images, raw typed text/keys/templates, secret names/versions,
resolved values or arbitrary exception/backend bodies.

Outcomes: `in_flight`, `aborted_before_dispatch`, `input_acknowledged`,
`delivery_unconfirmed`. A failed post-capture does not erase acknowledgement.
Validate schema bounds (enum actions/outcomes/codes, <=2 finite points in [0,1],
known risk vocabulary, typed IDs); do not add a generic 8-KiB serialized-size rule.
Allowed risk vocabulary is the current screening codes `text_scan_truncated`,
`invalid_screen_text`, `hidden_or_directional_text`, `instruction_override`,
`role_spoofing`, `credential_exfiltration` plus observation codes
`perception_truncated` and `source_generation_unknown`. Loop/secret warnings use
their own known code fields. Unknown/private metadata keys are rejected.

Add metadata-only event rows `stop_latched` (reason code and `pause_delivery`
`queued` or `failed`) and `latch_cleared` for an actually cleared loop latch.
They share session ID, insertion ordering and retention, contain no action payload,
and appear in recent history. Write failure never prevents local latch enforcement
or justifies retrying input; report static audit failure honestly. A stop-event write
failure adds an audit_finalize_failed blocker without replacing any primary stop
code or discarding the truthful action/observation and acknowledged success.

`begin_autonomous` catches `sqlite3.Error`/`OSError` and raises
`SafetyError("audit_begin_failed")`; `finish_autonomous` likewise raises
`SafetyError("audit_finalize_failed")`. Begin failure sends nothing and clears busy.
Finalize success after the result is built; exceptions finalize before returning
the structured full failure. Finalization failure preserves the truthful input
outcome, uses primary blocker audit_finalize_failed and never claims a stored
terminal result. If the update affects zero rows (for example another adapter
pruned the row), finish_autonomous raises `SafetyError("audit_finalize_failed")`;
it cannot report a successful stored outcome. A crash can leave in-flight/unknown
history; it never permits replay.

Retention is **10,000 rows and 7 days (604,800 seconds)** across actions/events.
Prune only on begin and finish, with event appends using the same write-side
begin/finish discipline. Before inserting, prune to capacity-1 so the new row
survives even on wall-clock rollback. Remove age >=7 days, then evict terminal
rows before in-flight rows, oldest insertion sequence within each class.
Do not prune on list. Bounds are logical active-store cleanup, not an idle timer
or forensic-erasure promise; journals/backups/idle data can persist. Human approval
retention is unchanged.

### FR-08: Read-only recent CLI

Add `recent --db PATH [--limit N]` to the review CLI, default 20, integers 1..100.
Return escaped metadata-only action/event summaries newest insertion sequence first,
including session ID and queued/failed stop delivery. The command is genuinely
read-only: no pruning, migration, database creation, decision or preview/browser.
An empty existing/legacy store lists []; a missing store fails without creating it.
Invalid options fail before opening. Keep show/approve/reject/review arguments and
behavior unchanged; limit applies only to recent. Metadata remains private.

### FR-09: Optional process limits and loop stop

All stop flags remain off by default: `--autonomy-stop-on-loop`,
`--autonomy-max-actions N` (positive integer), `--autonomy-max-seconds S` (finite >0).
Reject supplied stop settings outside compact full mode. Limits are per adapter
process, not shared across adapters, and reset only on process restart.

**the operator's 2026-11-09 decision:** compact `control resume` remains model-callable
in both modes. Max-actions and max-seconds cover the whole adapter process and
Resume never resets them. Once exhausted, that act latches, invalidates and requests
Pause. Every later act returns FR-05's exact direct structured refusal with
primary blocker `autonomy_budget_exhausted`, no input, until restart even after
successful Resume. An active loop latch returns `autonomy_stop_latched`; the act
first detecting duration exhaustion returns `max_seconds` as its primary blocker.
Neither click nor secret typing may turn those codes into approval_or_state_changed.
Successful explicit MCP Resume clears only a loop latch; external unpause observed
through status never clears it. Cancel and physical kill recovery stay unchanged.

Count an audit-committed attempt once, including pre-send abort or uncertain send.
Check count <N under the existing busy reservation; increment only after commit.
When the Nth attempt finishes **whatever its outcome**, the same act latches,
invalidates and requests Pause **exactly once**, makes any nested observation
non-actionable, refreshes its nested autonomy.stop_reason to the final max_actions
latch and returns the always-present top-level `stop_reason="max_actions"` with
FR-05's exact success/failure key set. Invalid proposals, audit-begin
failure, observe/status/control and event rows do not increase action count.

Start duration through `self.clock` at the first admitted audit-committed full-mode
attempt, not construction. Elapsed is null before that and thereafter nonnegative.
Idle before the first act costs no budget. Enforce elapsed >=S only at act admission
and pre-send rechecks after blocking work. Status/observe report only; they never
send Pause, even after the deadline. A later act enforces elapsed idle time.
No timer/polling thread, extra image or retroactive physical cancellation is implied.

The optional loop rule latches after the existing third consecutive identical
confirmed unchanged input, preserving its warning and returning stop_reason
no_progress_repeat. Its nested observation is non-actionable with the same final
autonomy.stop_reason and the exact S+loop_warning keys in FR-05 (plus existing
secret warnings when applicable). It catches only those
runs: release, epoch/viewport changes and varied targets reset evidence.
`act, release, act, release, act` does not trigger it. It is not a general runaway
bound. Absent flags leave the fourth repeat advisory and executable.

Set a local stop latch/invalidate before Pause I/O. Failed Pause still prevents
mark publication and input; never equate queued Pause with physical release.
Successful model-callable MCP Resume may clear the loop latch and requires fresh
observe, never renews budgets and cannot clear a newer stop/cancel. Stop/clear events
are audited. Instructions tell the model to treat an auto-stop exactly as human
Pause: stop, report, and resume only on the user's explicit instruction. This is a
model instruction, **not an enforced operator-only Resume condition**.

### FR-10: Honest docs, instructions and constitution

Future implementation updates `AGENTS.md` control clauses (baseline 53–55, 68) with
the substantive full/off contract. Constitution changes are limited to version
**1.0.0 -> 1.1.0**, amendment date, one principle-3 clause (compact full is operator
startup-only; all non-approval safeguards apply; screen text is untrusted; auto-stops
are treated as human Pause), and the 2026-11-08 decision under Governance.
Record the two 2026-11-09 decisions in feature/operator docs.

T27 updates only prose `docs/agentic-mcp.md`, `docs/computer-use.md`,
`docs/plan/tech_doc.md`, `README.md` (104–106), AGENTS and constitution, reviewed
without mirror tests. Source wording belongs to its implementation slice:
`mcp_server.py` docstring/tool-surface help in T04, and `agentic_server.py` docstring
and module-level full text variants in T06, with clause assertions in T05.
Explain startup lines, private host-config/DB
write access, audit/events/read-only recent, process limits, reviewed remote tunnel,
unmasked-secret and recapture/uncertainty limitations without other-interface changes.

Docs, full-mode INSTRUCTIONS and full-mode control description state plainly:
**The model can lift Pause using control resume**, including console Pause,
automatic Pause from operator keyboard/mouse activity (`kvm/agent.py:820`), and
loop stop. Pause and auto-stops do not hold against a misled or injected model;
auto-stops guard against runaway loops, subject to the loop detector's limits.
Exhausted budgets remain adapter-local blockers after Resume. Hard operator stops
are ending the MCP host process and the physical kill switch; physical reset is
still needed after kill. No new kill tool is exposed.

Screen text is untrusted and can attempt prompt injection. Full mode belongs only
on targets where mistaken action is acceptable. Include FR-06's complete secret
warning and FR-09's stop/report/user-instruction guidance without pretending
Resume is operator-gated. Preserve confidentiality/authorization distinctions;
startup full does not itself authorize capture, input or a data route.

## Measurable acceptance criteria

Use synthetic images, injected OCR/grounding, fake clients/resolvers/native APIs/
clocks, temporary SQLite and in-memory stdio. Prohibit live credentials, browser,
real capture/HID and network. The **only loopback-stub exception** is the existing
`tests/test_agent_kit.py` established check: synthetic local stub only. Codex
deliberately uses .venv-agentic because its sandbox cannot access py -3.14's
per-user pytest; the lead separately runs the constitution's exact
`py -3.14 -m pytest tests/test_agent_kit.py -q` command. This interpreter exception
does not change the constitution or claim its exact command passed here.
If sandbox blocks its 127.0.0.1 listener, record it and leave the run to the lead;
do not request escalation. No application or hardware-connected server is started.

| ID | Pass condition | Test files / review evidence |
| --- | --- | --- |
| AC-01 | Off/default preserves review; full is compact-only; invalid settings fail before runtime construction. Mode/limits and applicable count-only secret warning are written directly to sys.stderr exactly once even with --log-level ERROR. Unchanged tunnel stays reviewed with no forwarded flags. | `tests/test_mcp_v2.py`, `tests/test_agentic_server.py`, `tests/test_remote_tunnel.py` |
| AC-02 | Only service status and captured explicit/nested observations gain autonomy; count/elapsed only in service status. Exact full success sets S and their specified existing-field variants pass. Off envelopes/texts and five schemas stay exact. T05 asserts each full text clause (a)–(e) in its specified owner/description; T06 selects module variants per instance. | `tests/test_agentic_server.py`, `tests/test_mcp_v2.py` |
| AC-03 | Seven full actions use the exact shared first-call dispatch and S success keys, integer audit_id, always-present stop_reason and no digest. Approval ID rejects before typing review; busy/duplicate input refuses. Begin failure has blockers[0].code audit_begin_failed for click and secret typing, clears busy, sends zero and permits later observe. | `tests/test_agentic_server.py`, `tests/test_action_safety.py` |
| AC-04 | Exact bytes (even equal decoded pixels), crop/full/export size, epoch/source/freshness and 29.999/30/30.001-second lifetime retain guards and zero failed-case input. | `tests/test_agentic_server.py` |
| AC-05 | Pause/release/cancel/kill/generation races during audit/recapture/secret I/O stop late input. Each named latch recheck holds; failed FakeClient.pause followed by observe/act stores no marks, reports non-actionable and sends zero input. | `tests/test_agentic_server.py` |
| AC-06 | Admitted full results preserve non-veto risk flags; FR-05's known stop refusals return exact R/R+audit_id directly before secret projection, with codes intact for click/secret typing. Other generic pre-admission validation envelopes remain unchanged; full existing secret projection adds risks. Visual/OCR screening persists. | `tests/test_agentic_server.py`, `tests/test_action_safety.py` |
| AC-07 | Full secrets require no extra flag/refusal. Startup warning reveals count only and still appears once at --log-level ERROR; T05 asserts its full instruction/act-description clause. Resolution ordering, zero partial typing/static warnings and ordinary no-resolver behavior hold. | `tests/test_agentic_server.py`, `tests/test_mcp_v2.py`; `tests/test_typing_secrets.py` (existing regression, unchanged) |
| AC-08 | Action audit precedes dispatch; begin/finish SQLite/OSError and zero-row finalization use the exact primary audit_begin_failed/audit_finalize_failed blocker, including click and secret typing, never Internal errors. Pruned-row finalization never claims a stored outcome; truthful delivery/no replay/busy cleanup hold. | `tests/test_action_safety.py`, `tests/test_agentic_server.py` |
| AC-09 | Audit/events/output/log/digest inputs exclude private payload/value/image/backend sentinels; intentional unmasked synthetic observation exposure remains warned. Named schema/private-field tests reject unsafe metadata. | `tests/test_agentic_server.py`, `tests/test_action_safety.py`; `tests/test_typing_secrets.py` (existing regression, unchanged) |
| AC-10 | Idempotent migration preserves approvals; INTEGER PRIMARY KEY AUTOINCREMENT never reuses IDs after complete age-pruning. 10,001 -> <=10,000, seven-day boundaries, schema bounds, terminal-first insertion order and rollback-at-capacity new-row survival pass. Every action/event has session ID. | `tests/test_action_safety.py` |
| AC-11 | Read-only recent lists actions/stop_latched/latch_cleared newest sequence first, with session/reason/queued-or-failed delivery. Default 20, limits 1/100, invalid 0/101/noninteger, empty/legacy/missing/error behavior pass without writes/pruning/migration/creation; human preview/decisions unchanged. | `tests/test_action_safety.py`, `tests/test_approval_review.py` |
| AC-12 | Optional third identical confirmed repeat triggers only from detector event; exact stopping set S+loop_warning (plus secret warnings if applicable) has stop_reason no_progress_repeat and matching final non-actionable nested observation. Default fourth repeat executes; release alternation/varied targets reset. New autonomy state has no _loop_ prefix; test_loop_private_state_retention is unchanged. | `tests/test_agentic_server.py` |
| AC-13 | N=1/3 counts committed attempts; Nth same-call stop has exactly one Pause, stop_reason max_actions and final nested reason/non-actionable state, with exact S/existing-field sets. First commit starts clock; prior idle is free; only admission/pre-send checks enforce time. First time exhaustion directly returns max_seconds, later attempts autonomy_budget_exhausted, for click/secret typing. Status/observe never Pause; process budgets survive Resume. | `tests/test_agentic_server.py`, `tests/test_mcp_v2.py` |
| AC-14 | Resume is model-callable in both modes. Count/time budget and loop refusals use exact direct R shapes and primary autonomy_budget_exhausted/autonomy_stop_latched codes for click and secret typing, never approval_or_state_changed. Resume clears only a loop latch and requires fresh observe; failed/external unpause and failed Pause preserve refusal/no marks. Cancel/kill/newer-stop recovery stays unchanged. | `tests/test_agentic_server.py` |
| AC-15 | Pending/partial/disconnected/unknown/exceptional send and post-capture failure preserve typed reconciliation, no replay and unverified success. Off messages and exact payload/error regressions stay unchanged. | `tests/test_agentic_server.py`, `tests/test_action_safety.py`, `tests/test_mcp_v2.py`; `tests/test_typing_secrets.py` (existing regression, unchanged) |
| AC-16 | T05/T06 own/test module full instructions and act/control description clauses; T27 owns only prose docs reviewed without mirror tests. All describe truthful Pause/hard stops/secret disclosure/config/budgets/audit/tunnel limits; focused constitution 1.1.0. Source docstrings/help belong to T04/T06. | T05 tests above plus lead review of FR-10's prose file list |

## Recorded decisions; no open questions

The operator, 2026-11-09: the model may Resume; count/time budgets cover the entire
adapter process and never renew on Resume. Allowlisted secrets are allowed in full
mode with the complete warning and no extra enabling flag or startup refusal.

Claude's 2026-11-09 review fixes 10,000 rows/seven days, insertion-sequence ordering,
session/event audit, duration starting on the first committed attempt and checked
only at act admission/pre-send, narrow reporting and constitution 1.1.0.
The original 18 items and the second lead recheck's eleven technical fixes are
encoded here and in plan/tasks, with separate traceability. No disagreement or
open question; the operator's decisions are unchanged.


## Implementation verification handoff (2026-11-09)

T13–T29 execution commands, RED/GREEN results and AC-to-test mapping are recorded
in [tasks.md](tasks.md). Existing frame/control/secret guards already passed their
new tests, so those slices needed no speculative production edits. Full loop and
process-budget stops, direct refusal codes, failed-Pause publication guards,
non-stale loop-only Resume and typed full diagnostics are now implemented.
The native credential store, physical capture/HID, live target prompt-injection
safety and provider retention controls were not tested. The authorized existing
synthetic loopback stub passed using .venv-agentic; the lead still runs the exact
constitution interpreter command and the five deselected ClientSafetyTests.
No commit or live smoke test was performed; final lead diff review remains.
