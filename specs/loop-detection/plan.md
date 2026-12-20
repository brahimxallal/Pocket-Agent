# Compact MCP loop detection: implementation plan

Review the [compact server](../../agent_kit/agentic_server.py) for the join between loop detection, dispatch and control. Verify the evidence window and reset behavior through the [server tests](../../tests/test_agentic_server.py) before changing warning thresholds.

Date: 2026-11-08. Status: implemented and verified with fake/synthetic tests (see [tasks.md](tasks.md), T01–T16 complete; live accuracy/hardware acceptance pending). Historical pre-implementation authoring notes below are preserved as recorded on 2026-11-08.
Inputs: [spec.md](spec.md), constitution v1.0.0, upgrade map section 2b.

## Technical context and constitution check

The compact adapter is `AgenticMcpServer` in `agent_kit/agentic_server.py`.
The existing agentic environment supplies Python 3.12, Pillow and pytest;
HMAC, secure random bytes, SHA-256 and a bounded deque use the standard library.
No dependencies, configuration switches or schema migrations are needed.

The design is local, bounded and advisory. It preserves exact observation binding,
single-use local approval, byte-exact revalidation, dispatch and uncertain-outcome
handling. Only synthetic inputs/fakes are allowed for verification. No app, server,
background service, real capture/input, network, runtime-data or credential read is
authorized. No agents, model calls or provider routes are added. Managed Spec Kit
skills remain unchanged. The `.codex` skill directory is policy-inaccessible;
the supplied Karpathy minimal-change rules are applied without claiming that skill
was read. The three project Spec Kit skills are accessible and were read.

## Verified implementation seams

| Existing function/data | Consequence for this feature |
| --- | --- |
| `_prepare(args, shot, perception)` returns canonical approval command and full-precision normalized points. OCR-only commands do not carry `target_review`. | Build an independent semantic key from validated args, points and selected marks; do not change `_prepare` or copy its command into history. |
| `_act` advances `_generation` and clears `_marked` on every execution. | Do not use routine generation increments as loop resets; use `_invalidate` and backend context transitions. |
| `_act` consumes approval, uses `capture_observation` to recapture, compares exact source SHA-256 and geometry, then dispatches exactly once. | Add detector bookkeeping around this sequence; never use perceptual equality in the approval guard. |
| `_act` defines confirmed delivery and invokes `_capture(options, fresh)` only on confirmed input. | Reuse these before/after frames and preserve the predicate and existing observation-error handling. |
| `_capture` has the unannotated `Screenshot`, then OCR/optional grounding, overlay and cache publication. | Compute a private fingerprint from the screenshot, never from `PerceptionResult.data`. Preserve source digest and observation lifetime. |
| `_observe` formats an explicit tool observation; nested post-capture does not call it. | Drain the one-shot pending warning here, separate from `_capture`. |
| `_invalidate` is already called by controls, cancellation and some invalidation errors. | Clear loop state under the existing lock here; late work must not restore it. |
| `_inspect` forwards existing client status/ticket/request responses. Some status fakes omit source generation. | Observe identity changes only when available; do not poll or reinterpret ticket outcomes as new confirmed acts. |
| `perception._decode_source` bounds PNG/JPEG bytes, dimensions, area, crop and format, strips metadata and returns RGB pixels. | Import and reuse this existing internal helper unchanged; avoid another decoder/limit implementation. |
| `ApprovalStore.request(command, reasons)` and CLI `main` already store/show reasons. | Append one static reason at the compact caller; no store or CLI production edit. |

## Complete planned change surface

Only these three implementation files change. Authoring changes only
`specs/loop-detection/{spec,plan,tasks}.md` and `.specify/feature.json`.

| File | Functions/data to edit or add |
| --- | --- |
| `agent_kit/agentic_server.py` | Edit `AgenticMcpServer.__init__`, `_invalidate`, `_capture`, `_observe`, `_act`, `_inspect`; update `INSTRUCTIONS`. Add constants/private process HMAC key, small immutable `_LoopFrame`/`_LoopEntry` records, module helpers `_quantize_loop_point`, `_semantic_action_key`, `_frame_fingerprint`, `_loop_warning`; add methods `_reset_loop_tracking`, `_sync_loop_context`, `_loop_repeat_count`, `_record_loop_entry`, `_break_loop_run`. |
| `tests/test_agentic_server.py` | Extend `FakeClient.__init__`, `status`, `screenshot`, `click`, `_input`, `key`, `type_text` only as needed to script synthetic frames/source/status. Add `loop_clock`, `patterned_shot`, `approved_loop_action` test helpers and the named `test_loop_*` groups in tasks.md. Reuse existing `setup`, `call`, `approve_click`, `configure_grounding`, `forbid_network`; preserve their existing default behavior. |
| `docs/agentic-mcp.md` | Add an advisory-loop subsection beside “Observe, review, act, verify”; update verification/limits prose. No executable functions. |

`_control`, `cancel`, `handle`, `_prepare`, `_result`, `_ground`, catalogue/schema
builders and dispatch branches need regression coverage but no planned edits.
Do not edit `agent_kit/perception.py`, `action_safety.py`, `mcp_server.py`,
`observation.py`, client/core/worker/browser-use/wireless/UI/firmware files or
dependency manifests. Reuse helpers read-only. Existing `tests/test_action_safety.py`
and `tests/test_perception.py` are baseline/regression inputs, not edit targets.
If a new production seam becomes necessary, return the proposed change to the lead
instead of expanding the surface silently.

## Constants and bounded state

Define and test these names in `agent_kit/agentic_server.py`:

| Name | Value/meaning |
| --- | --- |
| `LOOP_REPEAT_THRESHOLD` | 3 confirmed consecutive no-change actions |
| `LOOP_WINDOW_SECONDS` | 120.0, inclusive at the oldest admissible timestamp |
| `LOOP_HISTORY_LIMIT` | 32 entries |
| `LOOP_HASH_SIZE` | 16 (256 perceptual bits) |
| `LOOP_TARGET_STEPS` | 500 bins per normalized unit, ties up |
| `LOOP_WARNING_HINT` | `Observe again, try another approach, or ask the operator.` |

Create `_LOOP_HMAC_KEY = secrets.token_bytes(32)` once per process; do not expose
a tool/CLI option to choose it. Tests may replace the private value with synthetic
fixed bytes to verify known HMAC results and key separation. Do not print the real
random value or use any runtime credential as a substitute.

Per server: `_loop_history = deque(maxlen=LOOP_HISTORY_LIMIT)`, a bounded
`_loop_run_length` (0..32), `_loop_context`, a reset revision and at most one
pending-warning marker. No separate unbounded key/count dictionary. A `_LoopEntry`
holds `confirmed_at`, `action_key`, `before`, `after`; fingerprints hold only the
exact source digest and perceptual hash. A missing capture is `None`; available
bytes with failed bounded decoding retain exact SHA-256 and unavailable perceptual
hash. These cannot qualify. Never retain a command, Screenshot, image object,
perception result, mark, raw text or ID through a history entry.

The capture context is one tuple: epoch, source generation, screen dimensions,
ROI and exported image dimensions. Its fixed-size scalar data are separate from
the semantic key and never emitted in a warning. The transient capture return
also carries the context/reset revision needed to reject late publication.

## Small helper responsibilities

- `_quantize_loop_point(point)` returns two integer bins using
  `floor(coordinate * LOOP_TARGET_STEPS + 0.5)`; it never alters dispatch points.
- `_semantic_action_key(args, points, perception)` returns an immutable tuple
  containing only the action-specific values in spec FR-02. It looks up mark kind
  without copying label/query/provenance and uses HMAC-SHA256 over exact UTF-8 text.
- `_frame_fingerprint(shot)` calls the existing bounded decoder, converts to `L`,
  resizes to 16x16 with LANCZOS, then packs samples `>= mean` row-major, first
  sample as the most significant bit. Use a fixed 64-hex-character representation
  and the SHA-256 of original `shot.data`. Close source/derived Pillow buffers.
  Expected `PerceptionError` yields an unavailable perceptual component; no raw
  exception/body is logged and no extra capture or model request occurs.
- `_loop_warning(count)` produces only the static public shape from FR-06.
- `_reset_loop_tracking()` clears all detector state and advances its reset
  revision while the caller holds `_marks_lock`; no recursive lock acquisition.
- `_sync_loop_context(...)` compares known epoch/source and, for captures, viewport
  metadata under the lock. Missing status fields do not overwrite known values.
  A transition resets before installing the new context. It changes detector
  state only, not observation/dispatch authorization.
- `_break_loop_run()` sets run length to zero and clears pending warning under
  the lock, retaining bounded historical entries. Use for unconfirmed dispatched
  input, including a client exception after a send may have occurred.
- `_loop_repeat_count(key, now)` prunes expired entries and counts only the trailing
  qualifying suffix up to `_loop_run_length`. Cap run length after pruning/eviction.
  Return zero for a different last key, incomplete evidence or a broken run.
- `_record_loop_entry(...)` rechecks generation/context/reset revision, appends
  exactly once for confirmed input, updates the bounded run length, and returns
  an optional warning. A nonqualifying confirmed entry sets run length to zero;
  a new qualifying key starts at one. Invalidation rejects late entries entirely.

This is a private compact implementation, not a reusable detector framework.
No inheritance hierarchy, configurable strategy, event bus or persistence layer.

## Integration sequence

### Capture and explicit observe

Keep `_marked` tuple layout and existing retention/expiry intact. Extend the private
`_capture` return from `(data, image)` to `(data, image, loop_frame)` and update its
two production callers `_observe` and `_act`. The private third value contains only
fingerprint/context metadata, never pixels. It is not part of structured MCP output
or approval data. This avoids storing hashes on public perception objects or
recovering an after-frame from a cache that may already have expired.

Synchronize loop context from an already captured shot, compute its fingerprint
outside locks, and preserve receipt-time lifetime accounting. An expired observation
cannot be used to publish a warning. Ordinary observe discards the private frame
value after checking context. Post-act capture returns it to `_act` for pairing.
If perception/capture fails, preserve current error handling; an unavailable
post-frame will be recorded by the confirmed action path. Already-detected
`stale_control`/`stale_observation` errors conservatively clear detector state
without changing their original error behavior.

Only `_observe` drains the pending-warning marker after a successful, actionable
capture and generation/context recheck. Calculate a current count before attaching
it. Do not clear it for an ordinary capture failure. A control/cancellation/source
failure does reset it. An invalidated/expired observation must not expose a stale
warning; use the same short publication-lock discipline as the existing cache.

### Proposal, execution and outcome

1. `_act` uses `_prepare` unchanged. Build the private semantic key from its
   validated inputs/points and selected marks. Synchronize from existing status
   evidence without adding status calls. Snapshot a current qualifying count.
2. On a proposal, pass original reasons plus `repeated_no_progress` when applicable
   into the existing `ApprovalStore.request`. Keep the approved command/digest
   identical to baseline. Release the state lock before SQLite work, retaining the
   existing interruption/expiry checks. An issued request reflects evidence at
   creation; never rewrite it later.
3. On approved execution, keep existing busy state, approval consumption, exact
   recapture and dispatch checks. Synchronize the known fresh context and fingerprint
   the already acquired before-frame outside locks. Any spent hashing time counts
   against the existing pre-dispatch lifetime; retain the final `check_lifetime()`.
   No new observer or sleep is introduced.
4. Leave client-call branches, arguments, UUIDs and confirmation predicate intact.
   Record monotonic confirmation time immediately after the result qualifies,
   before post-capture. Unknown/failed/pending results or uncertain client exceptions
   break the run and follow existing reconciliation/error behavior, adding no entry.
5. On confirmed input, attempt the existing post-observation once; pair its private
   frame with the before fingerprint. If ordinary post-capture fails, append one
   incomplete entry, preserving input acknowledgement and observation error. If
   control/source/generation changed, discard stale state instead.
6. Record under the lock after rechecking generation/context, evaluate at the current
   monotonic time (so slow post-capture also ages the window), attach a qualifying
   top-level warning and replace the pending marker. Preserve all existing result
   fields and the `finally` release of `_input_busy`.

Failed validation/approval/pre-send capture sends no input and adds no entry.
Such failures do not fabricate a run break unless they expose a control/source
invalidation. Reusing an approval remains forbidden independently of loop detection.

### Control and external state changes

Extend `_invalidate` rather than rewriting `_control`, `cancel` or `handle`.
All existing calls then reset loop state. The internal routine `_generation += 1`
in `_act` must remain separate. `_inspect` synchronizes detector context only from
already-returned ordinary status evidence, also resetting if that status reports
paused/killed even without a changed epoch; ticket/request responses keep their
original semantics and cannot add confirmed history. `_act` and `_capture` also
compare their already-available status/capture identity. No extra polling means a
change becomes actionable only when existing paths expose it.

Race tests block fake decoding/capture with events, invoke existing control, then
unblock and assert that no entry/warning reappears. Also cover external epoch/source
changes discovered through capture and status. Keep image, client and database
work outside `_marks_lock`; preserve the existing stop-does-not-wait-for-database
regression. Use bounded joins, no service/worker added to production.

## Sequencing with the next two features

Land loop detection first, review its small server diff, then rebase secret
placeholders and the approval review screen onto it. The main overlap is `_act`
(semantic identity, reasons and confirmed outcome); `_capture`'s private return
shape and `_observe`'s warning attachment are the secondary overlap. `_prepare`
and the approval command/store remain unchanged by this feature.

The later secret-placeholder feature must decide its semantic key at its own
review: a placeholder identifier must not accidentally be treated as the resolved
typed text. This plan does not read secrets or implement a placeholder hook. The
later review screen can display the existing reason without changing loop policy.
Pass this function inventory to both implementers; do not combine their work here.

## Verification and acceptance

Every behavior slice is RED then GREEN in `tests/test_agentic_server.py`, with
named cases in [tasks.md](tasks.md). A missing dependency or collection error is
not meaningful RED. Existing baseline tests are regression evidence only.

Use small 16x16/32x32 patterned Pillow fixtures; flat black-to-white is deliberately
not a positive visible-change example because average hash is brightness-invariant.
Known 16x16 left-white/right-black halves produce row bytes `ff00`, repeated 16
times; their inverse produces `00ff`, repeated 16 times. Uniform frames produce
all-one bits by the `>= mean` rule; explicitly document that collision. Synthetic
PNG compression/metadata variants demonstrate identical pixels with different
source bytes. JPEG variants may be additional stable fixtures, but no assertion
that every encoding perturbation is invariant is valid for this hash.

Use fresh observation/approval cycles within 30 seconds of each fake observation;
advance the fake monotonic clock between actions to test the 120-second window.
Approval-store time is separately controlled so a test cannot pass by accidentally
expiring an approval. Mutate the frame only after fake dispatch for progress tests;
before-send byte changes must still exercise refusal, not warning logic.

Authoring baseline executed with the user-specified existing environment:

```powershell
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_agentic_server.py tests/test_action_safety.py tests/test_perception.py -q -p no:cacheprovider --basetemp=.pt-tmp -k 'not installed_rapidocr'
```

Actual result: exit 0, **206 passed, 1 deselected in 4.15s**. The deselected test
loads installed RapidOCR; only synthetic/injected perception is in scope. No
loop-detection tests exist yet. This is not implementation acceptance.

During authorized implementation, rerun that focused command after each relevant
slice and at completion; use the same offline interpreter for configured Ruff on
the two changed Python files. Run `git diff --check`, inspect the three-file scope
and review AC-01..AC-15 against real results. Keep runtime artifacts temporary;
resolve `.pt-tmp` inside this workspace and remove it with plain PowerShell.
No install, live smoke test or model evaluation is a fallback for missing tooling.

## Review questions and limitations

No disagreement with the supplied design. Claude should confirm the spec's
explicit-observe, incomplete-frame, inclusive-window and viewport defaults before
implementation. Average-hash collision/animation/delayed-render limits are inherent
to the approved heuristic and do not justify automatic retry, delay or blocking.
No claim is made about live hardware, accuracy on a real UI, memory zeroization,
provider retention or the two subsequent features.
