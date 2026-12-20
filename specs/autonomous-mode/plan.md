# Autonomous compact MCP mode: implementation plan

Follow the shared dispatch path in the [compact server](../../agent_kit/agentic_server.py) before changing an autonomy branch. [Compact server tests](../../tests/test_agentic_server.py) cover its behavior with a fake client. The operator selects the live mode when starting the process.

Date: 2026-11-09. Status: reviewed plan implemented through T29; final lead review pending.
Inputs: [spec.md](spec.md), constitution v1.1.0,
upgrade-map sections 1/2c and the 18-item 2026-11-09 review.

## Technical context and constitution check

Use existing agent_kit Python, Pillow, local SQLite and compact MCP seams. No
dependency, dispatcher, provider, service or idle worker is added. Use the allowed
offline interpreter:
`C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe`.
Verify imports resolve into this clone before tests; the interpreter's source
checkout is not authority for the code under test.

The constitution was reread before implementation and amended in T27
from **1.0.0 to 1.1.0**: one principle-3 clause (compact full is startup-only, all
non-approval safeguards apply, screen text is untrusted, auto-stops are treated as
human Pause), amendment date and Governance record of the operator's 2026-11-08 decision.
Put substantive control-contract edits in `AGENTS.md:53–55` and `:68`. No change to
underlying Pause, cancel, release, kill switch, secrecy or data-route authorization.

The original review revision edited only spec/plan/tasks. The implementation now
touches the named source/tests/prose below, plus this inventory and task evidence.
The active pointer, managed skills, unrelated work, live runtime and credentials
remain untouched. No commit or extra agent. Global .codex skills remain denied;
supplied minimal-change guidance and repository-local Spec Kit instructions apply.

## Baseline and sequence

Existing `_act_checked` prepares command/secret metadata, optionally requests
review, reserves input, consumes approval, revalidates and dispatches. Preserve the
merged loop-detection, secret-placeholder and approval-review seams; use current
symbols, with review line anchors only to identify the join/check sites.

The original authoring baseline was 689 passed in 14.59s, exit 0. It predates this
revision and does not validate proposed autonomy. That documentation-only revision
used artifact/coverage/scope checks; current implementation evidence is in tasks.md.
T01 records the actual received lead review. T02–T29 are checked with real evidence
in tasks.md; final lead review is the remaining handoff, not runtime authorization.

## Complete implementation file surface

| File | Task ownership |
| --- | --- |
| `agent_kit/agentic_server.py` | T06 owns module docstring and module-level full instruction/act/control text constants selected per instance; narrow reporting, full shared admission/results, audit/errors and process stops are owned by their GREEN slices. |
| `agent_kit/action_safety.py` | Sibling action/event audit with session IDs, schema validation, retention, static errors and genuinely read-only recent CLI. Preserve human approval/review behavior. |
| `agent_kit/mcp_server.py` | T04 owns main/startup validation and direct sys.stderr lines, module docstring (:11) and tool-surface help (:1045). |
| `tests/test_agentic_server.py` | RED/GREEN reporting/admission/risks/secrets/controls/budgets/outcomes; exact off regressions. |
| `tests/test_action_safety.py` | RED/GREEN audit schema/events/retention/read-only CLI/private-field rejection. |
| `tests/test_mcp_v2.py` | RED/GREEN startup/log lines, full/off instruction isolation and unchanged wire/schema behavior. |
| `AGENTS.md` | Substantive compact default/full control clauses (:53–55, :68), truthful Resume/Pause and host-config authority. |
| `.specify/memory/constitution.md` | Focused principle-3 clause, Governance decision and 1.1.0 version/date. |
| `docs/agentic-mcp.md` | Full/off setup, secret/Pause warnings, protected config/DB, process budgets/events/read-only recent and reviewed remote tunnel. |
| `docs/computer-use.md`, `docs/plan/tech_doc.md` | Align compact scope and operator-control limitations without changing other interfaces. |
| `README.md` | Align compact approval/full-mode summary (:104–106). |
| `specs/autonomous-mode/spec.md`, `plan.md`, `tasks.md` | Reviewed contract, task progress and actual verification evidence. |

Unchanged production: `agent_kit/remote_tunnel.py` (never forwards autonomy/stop
flags, tunnel stays reviewed), `typing_secrets.py`, `observation.py`,
`perception.py`, `kvm_client.py`, `approval_review.py`, core kvm/, firmware,
wireless, UI, dependencies and runtime settings. No new production/test module.
The existing `.specify/feature.json` pointer remains untouched in this revision.

Unchanged regression files to run: `tests/test_typing_secrets.py`,
`tests/test_approval_review.py`, `tests/test_remote_tunnel.py`,
`tests/test_adapter_safety.py`, `tests/test_typing_privacy.py`,
`tests/test_skill_startup.py`, `tests/test_action_observe.py`, plus perception and
grounding-client fakes at final verification. Also keep
`test_loop_private_state_retention` in `tests/test_agentic_server.py` unchanged.
Codex runs `tests/test_agent_kit.py` with .venv-agentic as a deliberate interpreter
exception because its sandbox cannot access py -3.14's per-user pytest. The lead
then runs the constitution's exact `py -3.14 -m pytest tests/test_agent_kit.py -q`.
Only this synthetic suite is the local loopback-stub exception.

## Exhaustive expected production function/symbol surface

| File | Existing functions expected to change | Expected new functions |
| --- | --- | --- |
| `agent_kit/agentic_server.py` | `AgenticMcpServer.__init__`, `_capture`, `_act`, `_act_checked`, `_inspect` **service/no-ticket branch only**, `_control` | `_autonomy_metadata`, `_check_autonomy_limits`, `_latch_autonomy_pause`, `_autonomous_audit_fields`, `_autonomy_refusal`, `_complete_autonomy_result`; module `_validate_autonomy_options` |
| `agent_kit/action_safety.py` | `ApprovalStore.__init__`, `_connect` (read-only recent connection only; default behavior unchanged), module `main` | Store `_migrate_autonomy_schema`, `_prune_autonomous`, `begin_autonomous`, `finish_autonomous`, `record_autonomy_event`, `recent_autonomous`; module `_validate_autonomous_metadata`, `_public_autonomous_record` |
| `agent_kit/mcp_server.py` | module `main` | None |

No changes to `call_tool`, `_result`, `_inspect` ticket/request branch, `_prepare`,
`_typing_review`, `_resolve_typing_text`, `_invalidate`, `_interrupted`,
`_observe`, `handle`, `cancel`, grounding/retrieval/loop detector helpers, standalone
semantic/fingerprint functions or the human approval methods. Reuse them. Keep
`_encode_action`, human request/inspect/review/review_status/approve/reject/consume,
review migration, expiry scrub and other existing store helpers unchanged.
If implementation needs another function, update this inventory before the edit.

T05/T06 are the sole owners of module-level `FULL_INSTRUCTIONS`,
`FULL_ACT_DESCRIPTION` and `FULL_CONTROL_DESCRIPTION` in agentic_server.py;
__init__ selects those variants on its existing deep copy. T06 also updates that
module docstring. T04 owns mcp_server.py docstring/help and startup output. T27
owns only prose docs, reviewed without mirror tests. Off `INSTRUCTIONS`,
`COMPACT_SPECS` text, catalogue and input schemas remain byte-identical.

New private autonomy state uses names without the `_loop_` prefix, for example
`_autonomy_loop_latched`, `_autonomy_actions_admitted` and `_autonomy_first_admitted_at`.
Do not expand existing detector-owned `_loop_` state or weaken
`test_loop_private_state_retention`; T20 reruns that unchanged regression.

## Mode, instructions and startup output

Validate mode/stop arguments before client/store/resolver construction. Full
secrets remain accepted without an extra flag/refusal (the operator, 2026-11-09). Keep
mode/limits immutable; mutable process count/first-admission time and independent
loop/budget stop state never become a tool setting.

After argument validation and before serving, write one mode/limits line directly
to `sys.stderr`, not through logging. With nonempty full-mode allowlist, write one
additional warning directly to sys.stderr with only the deduplicated count, not
names/values. Each applicable line appears exactly once at every log level,
including `--log-level ERROR`; T03 asserts this. The warning says:
an allowlisted secret can be typed into any chosen field, including injected
phishing fields, without review; combine --typing-secret and --autonomy full only
where disclosure to anything on the target is acceptable. Full instructions and
future docs carry the same complete warning. Resolver construction stays lazy.

T05 tests each exact required text clause, with concrete file ownership:
- `tests/test_agentic_server.py::test_autonomy_full_mode_text_clauses` asserts
  FULL_INSTRUCTIONS includes (a) first valid act executes without human review;
  (b) control resume lifts console Pause, operator keyboard/mouse automatic Pause
  and loop stop, so Pause/auto-stops do not hold against a misled model;
  (c) treat auto-stop exactly as human Pause and resume only on explicit user instruction;
  (d) hard stops are ending the MCP host process and physical kill switch;
  (e) full secret disclosure warning including arbitrary/injected phishing fields,
  without review, and only where target-wide disclosure is acceptable.
  FULL_ACT_DESCRIPTION asserts (a)/(e); FULL_CONTROL_DESCRIPTION asserts (b)–(d).
- `tests/test_agentic_server.py::test_autonomy_reporting_surface` tests only the
  narrow result surface; `tests/test_mcp_v2.py::test_autonomy_metadata_and_catalogue_isolation`
  tests per-instance selection/discovery/initialization and unchanged off defaults.
T06 implements these module constants and selects them in __init__. T27 repeats
the contract in prose, without editing these code texts or mirror-testing docs.
The explicit-user Resume wording is model guidance, not a new permission gate.

Mode/limits are only as protected as host-config/approval-DB write access; the
driving model must not be able to write those files. Do not promise OS isolation.

## Narrow reporting surface and off-mode regression boundaries

`_autonomy_metadata` builds {mode, operator_review_required, stop_rules, stop_reason}.
Call it only for `_capture` data and the no-ticket/no-request service branch of
`_inspect`. The latter alone also adds actions_admitted and session_elapsed_seconds.
Before first successful audit admission, elapsed is null; afterwards use
`max(0, self.clock() - first_admitted_at)`. Status/observe do not enforce time limits,
send Pause, clear latches or include a reasons array. Full/off both report this block.

Do not add mode metadata to `_result`/`call_tool`, action/retrieval/control payloads,
ticket/request projections or any error envelope. Off action fields/messages/errors
stay identical, apart from the explicitly required autonomy block in a successful
nested observation built by `_capture`. Full admitted acts instead add their own
risk/audit/stop fields in their existing result construction, not a global decorator.
Use FR-05's exact success base S (existing seven fields plus risk_flags, positive
integer audit_id and always-present stop_reason); expose no separate digest.
Assert exact S for ordinary confirmed actions, S+loop_warning for the loop-stop
case and the specified existing secret-warning/post-capture fields only in their
own fixtures. Stopping acts refresh nested observation_actionable=false and
observation.autonomy.stop_reason to the final latch, after _capture's earlier snapshot.

Known stop/budget refusals return FR-05's exact R directly, with action/observation
null, risks, stop_reason and one literal primary blocker. An already committed
pre-send refusal additionally has integer audit_id and finalizes aborted_before_dispatch.
Secret typing adds its existing warnings field but never changes that blocker.
Use autonomy_budget_exhausted for an existing permanent budget stop,
autonomy_stop_latched for an active loop latch, and max_seconds for first duration
exhaustion at admission/pre-send. Do not raise these through _act's secret projection:
public_action_error remaps ToolError/SafetyError to approval_or_state_changed.
Full execution exceptions use exact F; audit begin/finalize failures keep their
own literal primary blocker code even when action comes from public_action_error.

Preserve unchanged regressions:
`test_loop_compact_contract_unchanged` (def `tests/test_agentic_server.py:2110`),
`test_loop_capture_error_resets_detector_only_on_observe` (def `:2182`),
`test_loop_capture_error_resets_detector_only_before_send` (def `:2205`), and
`test_secret_review_state_failure_keeps_original_message_and_nonsecret_code`
(def `:2731`)
also remain exact. No successful off status/observe exact top-key-set assertion
was found in the inspected compact tests; the new reporting tests assert exact
sets. If rebasing reveals one, list its name in T06 and extend that exact set by
autonomy only, never replace equality with a subset check.

## Admission and shared dispatch

1. On full act, check permanent budget exhaustion before observation lookup:
   every later act directly returns exact R with primary autonomy_budget_exhausted,
   even after Resume. Active loop latch directly returns R/autonomy_stop_latched;
   first admission duration exhaustion returns R/max_seconds, not an exception.
   These direct results bypass _act's secret projection. Other generic pre-admission
   validation keeps current envelopes/no risk fields.
   Reject full `approval_id` before `_typing_review` (:595), then reuse preparation
   and reference-version binding. Check elapsed at act admission if clock started.
2. Skip only pending-request block :603–617 in full mode. Reuse reservation
   :618–626, adding stop-latch refusal and count <N under the existing _input_busy
   lock, without a second count-capacity mechanism. Return any known refusal
   directly with its exact code rather than raise it. Retain invalidation/generation.
   Inside the existing try, replace only :631's consume with begin_autonomous for
   full. Off consumes exactly as before. All DB I/O stays outside control locks.
   After commit increment count, and set first_admitted_at via self.clock if null.
3. Preserve lifetime and interruption checks. Explicitly recheck latch at :633–635,
   :650–652, :664–665 and immediately before dispatched=True (:666), alongside
   generation/cancel/lifetime and duration. Keep fresh source-byte/crop/size checks,
   execution observation, distinct-secret send-time resolution and current dispatcher.
4. Build the normal result and post-observation first. Finalize audit on success
   after result construction. In except, finalize an existing row before any off
   re-raise: dispatched false -> aborted_before_dispatch; true -> delivery_unconfirmed.
   Full mode turns every execution-try exception into the structured FR-05 result
   using public_action_error, known risk flags, audit_id (null on begin failure),
   stop_reason, no replay, unverified success and static blockers. Preserve literal
   blockers[0].code audit_begin_failed/audit_finalize_failed, independently of
   action.code; assert click and secret typing. Off rethrows/
   secret-projects exactly as before. _act's existing secret projection adds risk
   flags only in full mode. Do not expose arbitrary exception text.
5. Initial begin/finalize catch sqlite3.Error/OSError as static SafetyError codes
   audit_begin_failed/audit_finalize_failed. No Internal error or replay. Begin
   failure reaches existing finally so _input_busy becomes false and later observe
   works. Finalize failure never erases honest known input delivery or claims a
   stored terminal outcome. Catch finalization failure around that finalization,
   keep the already built action projection and use audit_finalize_failed as the
   primary blocker plus its static warning;
   never attempt a second finish with a different delivery outcome. On an exception
   path, a failed finish likewise preserves the original projected action error
   while setting blockers[0].code to audit_finalize_failed. Zero affected update
   rows are this same failure, never a stored terminal success.
6. Complete an Nth admitted attempt, including abort/error/uncertainty, by latching,
   invalidating and requesting Pause exactly once in that same call; return
   always-present stop_reason max_actions, mark any nested observation non-actionable
   and replace its autonomy.stop_reason with that final latch. Loop-stopping acts
   similarly return no_progress_repeat with exact S+loop_warning keys. Preserve
   a triggering loop warning despite invalidation resetting detector state. For
   simultaneous rules use one reason: max_actions, then max_seconds, then loop.
   Keep permanent budget state independent of a clearable loop latch.
7. In _capture's final publish block :431–442, any latch means no mark storage and
   observation_actionable=false, including failed backend Pause delivery. No late
   work may restore actionable marks or clear a newer stop. Retain the existing
   finally reset of input-busy and all core final-send gates.

Full actions reuse source/execution IDs and expose only a positive integer audit ID;
the digest stays in the audit row and never appears separately in an act result.
No human pending/preview row, self-approval or separate dispatch path is introduced.
Failed pre-send work does not renew observation TTL. Exact off-mode messages stay;
use mode-neutral wording only for full-mode equivalents.

## Local audit schema, events and read-only CLI

Use sibling autonomous_actions storage without changing human lifecycle. A random
per-adapter session_id accompanies every action/event row. Use
`INTEGER PRIMARY KEY AUTOINCREMENT`, not timestamp/UUID ordering or plain INTEGER
PRIMARY KEY. After every row is age-pruned, the next ID still exceeds all earlier
IDs; T07 tests this exact empty-table case. Keep only kind='autonomous' rather
than redundant authorization/consumed columns. A typed discriminator separates
action and stop_latched/latch_cleared event rows.

Action schema: sequence ID, session ID, UTC created/updated time, enum action,
zero-to-two ordered role/kind/normalized points, exact canonical SHA-256, known
risk codes, optional known loop/secret warning codes, outcome enum and typed
request/ticket/post-observation fields. Events hold reason and, for stop_latched,
pause_delivery queued/failed; no canonical command/digest is required for events.
No templates/text/keys/labels/model text/secrets/images/arbitrary diagnostic objects.

_autonomous_audit_fields projects approved server-owned context.
_validate_autonomous_metadata enforces enums, <=2 finite points in [0,1], known
risk vocabulary listed in FR-07, known code fields, typed sequence/session/request/
ticket IDs and absence of private/unknown keys. Do not add an 8-KiB JSON-size rule.
Digest uses transient existing canonical encoding before any resolved value exists.

begin_autonomous commits in_flight before recapture and catches SQLite/OSError
as SafetyError("audit_begin_failed"). finish_autonomous records terminal typed
outcome and catches the same errors as SafetyError("audit_finalize_failed").
If its UPDATE affects zero rows because another adapter pruned the row, raise
that same static SafetyError and never claim a stored terminal outcome. T07 tests
two store instances and the missing-row update; T25 checks the returned primary code.
Failed finalization leaves unknown/in-flight or missing history, never permits
replay, and preserves known acknowledgement in the returned result.

record_autonomy_event writes through the same begin/finish write primitives:
stop_latched records the reason and result of the one Pause request (queued/failed);
latch_cleared records an actual successful MCP loop-latch clear. Event failure
reports static audit-finalization failure without undoing a local stop or retrying
input. No event increments count or resets process time.

Prune only inside begin/finish, including their event-write use. Constants:
10,000 rows, 7 days (604,800 seconds). Before every insert prune to capacity-1:
expire by age, then terminal-first/oldest-sequence before in-flight eviction.
Protect the new row even if wall time rolls back at full capacity. As fixed by
the committed Build A lead review, age-prune before loading a finish row; a missing, expired or already terminal action fails with audit_finalize_failed.
Preserve that exact existing regression: expiry never returns a claimed stored
terminal outcome, and pruning of an expired missing row is committed before raising.
No cleanup on reads, no idle purge/secure-erasure claim;
human approval's separate limits stay unchanged.

recent_autonomous(limit=20) performs read-only bounded SELECT, newest sequence
first, for action/events. To avoid constructor migration/creation, main opens
ApprovalStore with an explicit internal read_only=True path for recent; __init__
validates existing file and skips mkdir/migration, and _connect uses SQLite's
read-only URI mode for that instance. Legacy stores without the table return [];
missing file fails, no migration/prune/write. Default mutable store construction
and _connect behavior stay unchanged for human commands/server. Tests prove
database bytes/schema/rows are unchanged by recent, including stale rows.

## Optional stops and process budget timing

All rules disabled by default. Check count <N only under existing input reservation;
increment after successful audit commit. First commit starts self.clock-based
duration, before which elapsed is null and arbitrary idle time is free. Each adapter
owns its own counters/session ID; they are not shared even with a common database.
Only process restart resets them; Resume does not.

Enforce max_seconds only at act admission and pre-send rechecks. At equality or
greater, that act latches/invalidate/requests Pause; later acts return the permanent
autonomy_budget_exhausted blocker. Status/observe only report and never Pause.
No timer, idle enforcement, extra capture or attempt to retract already sent input.

When Nth committed attempt finishes, whatever its outcome, request Pause exactly
once within the same act and return max_actions. A failed begin does not count.
If loop/time/count coincide, do not send duplicate Pause requests.

Loop stop uses only detector's third identical confirmed unchanged repeat.
Release, epoch/viewport changes and varied targets reset it; it is not a general
runaway bound. Audit its stop and preserve the existing advisory warning.
_latch_autonomy_pause sets latch/invalidation before I/O; failed pause still blocks
reservation, every pre-send checkpoint and final _capture publication. Implement
and test those new latch checkpoints in T19/T20, when the latch first exists; add
count/time refusal cases in T21/T22. T13/T14 retain only existing Pause/release/
cancel/kill/generation/byte/lifetime safeguards. T15/T16 contain no detector-trigger
assertion; T19 owns "only the detector event triggers loop stop."

_control keeps resume model-callable in both modes. Successful non-stale explicit
MCP Resume clears only an active loop latch and logs latch_cleared; it requires
fresh observe, never resets count/time, never clears permanent budget exhaustion,
and cannot override a newer stop/cancel. External status unpause cannot clear it.
Human console/keyboard/mouse Pause can be lifted by this same model-callable
Resume; instructions constrain conduct, not permission. Cancellation needs adapter
restart and physical kill still needs physical reset.

## Test-first slices and validation

Split startup/reporting, risk/secrets and loop/count-duration into separate
RED/GREEN pairs. The renumbered tasks name tests/files and exact evidence.
Keep named off envelope/message assertions unchanged; new exact status/observe
sets include only the documented autonomy addition.

T02 and T28 run existing fake regressions for compact, action-safety, MCP, secrets,
approval-review, remote-tunnel, adapter-safety, typing-privacy, skill-startup and
action-observe. T08 and T10 also rerun approval-review. T28 adds perception/grounding
fakes (exclude installed_rapidocr) and tests/test_agent_kit.py. That last suite is
the only authorized 127.0.0.1 synthetic stub listener exception. T28 deliberately
uses the .venv-agentic interpreter: this Codex sandbox cannot access py -3.14's
per-user pytest. Record that exception and its actual result; the lead separately
runs the constitution's exact `py -3.14 -m pytest tests/test_agent_kit.py -q`.
If sandbox denies the listener, record and leave to the lead without escalation.
Do not run real app/hardware.

Use the exact allowed interpreter with -B, -p no:cacheprovider and
--basetemp=.pt-tmp, disable plugin autoload/bytecode, inspect fixtures first and
mock startup collaborators. No installation. Validate .pt-tmp absolute target
before plain local deletion. Ruff only if already available/configured offline.

Before tests run:
```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -c "import agent_kit; print(agent_kit.__file__)"
```

Resolve inside this clone or stop and correct source selection; never use the
live checkout by mistake. Full commands/results belong in tasks.md.

## Recorded review choices

The operator (2026-11-09): model-callable Resume; max-actions/max-seconds for the whole
process with no Resume reset; full-mode allowlisted secrets permitted with warning.
Claude's review: audit 10,000 rows/seven days/insertion ordering/session events;
duration starts at first audit-committed attempt and is enforced only at admission/
pre-send; narrow reporting and static full-mode error projection; constitution 1.1.0.
The second recheck fixes module-level text ownership/exact clauses, direct refusal
and success schemas, task ordering, unconditional stderr lines, AUTOINCREMENT/
missing-row finalization and named regression/interpreter evidence. No open
question or disagreement remains. This authoring revision stops at artifacts.

Phase-1 inventory note: T04 adds module `_validate_autonomy_options` in
agentic_server.py, shared by main and the direct constructor so both validate
before runtime collaborators. Startup inputs are stored as an immutable tuple.

Build B helper inventory (before T20 GREEN): `_autonomy_refusal` owns the exact
direct R projection and committed abort finalization; `_complete_autonomy_result`
owns same-call stop selection, nested observation refresh and final result assembly.
Both are compact-only helpers on AgenticMcpServer; no global envelope decoration.


## Final implemented scope and verification

Build B changes only existing AgenticMcpServer `__init__`, `_capture`, `_act`,
`_act_checked` and `_control`, and adds the four inventoried stop/refusal/completion
helpers. Module constants, instructions, schemas, call_tool/_result, detector and
shared dispatch branches stay unchanged from Build A. Full ordinary input now
uses the existing typed public result projection/static post-capture errors;
available risk flags are snapshotted before first duration-stop invalidation.
All original compact tests remain unchanged, and the existing audit lifecycle
has only additional terminal immutability assertions. Full-mode counter/time and
loop state remain independent, under the existing input reservation and locks.
T28 records exact final suites/Ruff/scope checks and the authorized synthetic
loopback result; T29 reconciles these artifacts. No new production/test module,
dependency, app/service/hardware operation, credential read, commit or data route.
