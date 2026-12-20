# Compact MCP loop detection

Repeated observations and actions can trigger an advisory or a loop stop according to startup mode. A model-callable Resume can lift a loop latch or human Pause. Whole-process exhaustion and the physical kill switch have different reset paths. [Current stop semantics](../../AGENTS.md)

Date: 2026-11-08. Status: implemented and verified with fake/synthetic tests (see [tasks.md](tasks.md), T01–T16 complete; live accuracy/hardware acceptance pending). Historical authoring-stage notes below are preserved as recorded on 2026-11-08.
Feature directory: `specs/loop-detection`.

## Overview and authority

Warn an agent and its human reviewer when the same compact MCP action repeatedly
delivers input without a perceptible frame change. The warning supplies evidence
of possible lack of progress; it cannot establish application success or failure.
Existing single-use approvals and dispatch remain authoritative.

Basis: [constitution](../../.specify/memory/constitution.md),
[workflow](../../docs/spec-kit.md), [compact MCP guide](../../docs/agentic-mcp.md)
and [upgrade map section 2b](../../docs/research/upgrade-map-2026-11-08.md#b-loop-detection-identical-action-unchanged-screen).
This authoring assignment authorizes specify, plan and tasks only. Claude reviews
the artifacts before code is written. All verification uses synthetic data/fakes.

## Fixed decisions from the lead

1. Compact MCP only: `agent_kit/agentic_server.py`, its tests and
   `docs/agentic-mcp.md`. No REST, browser-use or wireless changes.
2. Every act reporting confirmed input delivery records one bounded history entry
   with a semantic action key and before/after frame fingerprints. The key covers
   action type, button, key name, target mark kind and resolved normalized point
   rounded to 1/500 on each axis, including both drag endpoints. For `type_text`,
   use HMAC-SHA256 of the text under a random per-process key. Never store text,
   images or approval IDs in detector history.
3. Fingerprint the decoded unannotated screenshot perceptually and also keep its
   exact source SHA-256. Equal before/after perceptual hashes mean no visible change
   for this detector, independently of encoded-byte differences.
4. Three consecutive identical no-change actions within 120 seconds produce
   `loop_warning` with code `no_progress_repeat`, count and a static recovery hint
   on that act and the next observe. Further identical approval requests gain the
   reason `repeated_no_progress` so the local reviewer sees it.
5. Never retry, independently block input or change dispatch.
6. Reset history on pause, resume, release, cancel, control epoch or capture
   source-generation changes. At most 32 entries, in memory only, no persistence.
7. Legitimate repeats with a visible frame change do not warn. Define thresholds
   as named constants with tests.

Non-goals: automatic recovery, model-based success checking, UI changes, new MCP
tools/arguments, configurable policy, extra capture/delay/polling, approval-store
schema changes, automatic approval, background services and telemetry.

## User scenarios

1. **P1, recognize a stalled action.** Three independently approved clicks resolve
   to the same kind/point on a static synthetic frame. The first two have no warning;
   the third returns count 3. The next explicit observe repeats that warning once.
2. **P1, informed human review.** After that warning, proposing another identical
   action adds `repeated_no_progress` to existing approval reasons. Approval still
   requires the exact reviewed payload and sends no input at proposal time. An
   approved fourth action uses the same dispatch path and may warn with count 4.
3. **P1, preserve legitimate repeats.** Repeated scrolling or keys advance a
   synthetic screen pattern, changing its perceptual hash. None warns. Alternating
   actions and a repeat outside the time window also cannot make a three-in-a-row run.
4. **P1, interruptions and uncertain input.** Pause/source change discards detector
   state. Unknown input or a missing post-frame is never classified as no progress,
   never replayed and never filled in later by a status query.
5. **P2, private typing comparison.** Identical synthetic Unicode strings match
   within a process using HMAC; different strings differ. History and warnings
   retain neither the strings nor their images/approval identifiers.

## Functional requirements

### FR-01: Additive compact-only advisory

Keep all five tools and their argument schemas unchanged. Preserve the existing
confirmation predicate in `_act`: `ok is True`, `status == "done"`, and neither
`outcome_known` nor `input_acknowledged` is explicitly false. Missing optional
acknowledgement fields continue to follow existing behavior; this feature does
not tighten or weaken it. Keep `application_success: "unverified"` and
`replay_permitted: false`. A loop warning changes neither `ok` nor `isError` and
is never a blocker. Do not add input, captures, retries, sleeps or polling.

### FR-02: Semantic action identity

Build the key from validated action fields and the already-resolved points, not
from the full approval command/digest. Exclude observation/request/approval IDs,
mark IDs, source-byte hashes, OCR text, visual query/provenance and raw text.
Resolve target kind from the selected perception mark, including OCR-only actions
whose existing command omits `target_review`.

Include every applicable dispatch parameter to avoid false equivalence:

| Action | Semantic values in addition to action type |
| --- | --- |
| click, double_click | button (default left), target kind and quantized point |
| move | target kind and quantized point |
| drag | button (default left), ordered start and end kinds/quantized points |
| scroll | direction (default down), amount (default 3), optional target kind/point or explicit absent-target sentinel |
| key | exact validated `keys` value; do not invent key-name/alias normalization |
| type_text | HMAC-SHA256 of exact UTF-8 text, layout (`us`, `fr` or explicit omitted-layout sentinel) |

For each normalized coordinate `n`, store integer bin `floor(n * 500 + 0.5)`;
the represented point is that bin divided by 500. Ties round upward. This is only
identity rounding: dispatch uses the original full-precision resolved point.
Use both endpoints in their original order for drags. Explicit defaults match
omitted defaults where dispatch defines them; omitted text layout remains distinct
because the adapter forwards `None` instead of selecting a layout.

Generate a random 32-byte HMAC key once per process using the standard library's
secure randomness. Never read a credential/file/environment variable for it, expose
it or persist it. The text digest is detector-internal and never added to approval
payloads, diagnostics or public results. History remains per adapter instance;
separate instances do not share runs even though the process key can be shared.

### FR-03: Frame evidence

Use the existing exact pre-dispatch revalidation screenshot as the before image,
and the existing immediate post-action capture as the after image. Never hash the
numbered perception overlay. Keep the SHA-256 of each original encoded source.
The approval revalidation still compares exact source bytes; perceptual equality
must never authorize input on a byte-changed frame.

Define a deterministic 256-bit average hash: bounded decode of the source image,
convert to grayscale, resize the entire supplied screenshot to 16 by 16 using
Pillow LANCZOS, compute the arithmetic mean, and pack row-major bits where a sample
is greater than or equal to that mean, first sample as the most significant bit.
Represent the result as exactly 64 hexadecimal characters. Compare exact hash
equality, with no Hamming distance tolerance. Reuse the existing image limits and
decoder without changing
perception's source/rendering behavior or adding dependencies.

Comparisons require the same capture source, epoch, full-screen dimensions, crop
and exported image dimensions. A changed viewport starts a new comparison sequence
to avoid comparing unrelated crops. Encoding/quality changes alone do not do so.
Only transient decoding buffers may contain pixels; release them after hashing.

### FR-04: Bounded history and incomplete evidence

Record at most one entry per confirmed act, after its existing post-capture attempt.
An entry contains only monotonic confirmation time, immutable semantic key and two
fingerprints (exact SHA-256 plus perceptual hash). Capture context is bounded
metadata held separately. At most 32 entries exist; evict the oldest on append.
Prune entries older than 120 seconds on detector reads/writes; no cleanup timer.

If an expected capture/decode failure prevents a fingerprint, record an explicit
unavailable value for that side or perceptual component; retain exact SHA-256 if
source bytes are available. Never invent a hash or treat absence as equality.
Preserve the confirmed input result and existing observation-error response. That
entry breaks the no-progress run. A control/source reset during the act discards
the in-flight entry instead of resurrecting invalid history.

Proposals, failed validation, rejected/expired approvals and failed pre-send
recapture add no entries. Pending/failed/unknown delivery adds no entry and breaks
the current run; its existing reconciliation instructions remain. A later status
result cannot retroactively add an entry or retry input. History need not be cleared
for a run break: a bounded run-length marker prevents counting across the gap.

### FR-05: Consecutive/time-window semantics

A qualifying run is the trailing uninterrupted sequence of confirmed acts with
the same semantic key, comparable context and equal available before/after
perceptual hashes. A different confirmed action, changed perceptual hash,
unavailable frame or unconfirmed dispatched input breaks it. Observe calls and
approval proposals are not actions and do not increment or break a run.

Evaluate using monotonic confirmation times, not wall-clock/approval timestamps.
At evaluation time `now`, include times `t` satisfying `0 <= now - t <= 120`.
Exactly 120 seconds is inclusive; older entries cannot contribute. A count of 1
or 2 does not warn; a count of 3 through 32 does. Count the retained qualifying
suffix, not lifetime repeats. A stalled action can remain advisory even when
success is legitimately invisible (for example pointer movement without a captured
cursor); the hint must not assert that the action failed.

### FR-06: Warning and review contract

The public warning is exactly this shape (count varies):

```json
{
  "loop_warning": {
    "code": "no_progress_repeat",
    "count": 3,
    "hint": "Observe again, try another approach, or ask the operator."
  }
}
```

Attach it at the top level of each qualifying act result. Queue one copy for the
next successful, actionable explicit `observe` result, including observe with
`find`; the
nested automatic post-action observation does not consume it. Repeated qualifying
acts before observe replace the pending warning with the latest count, rather than
building a queue. Consume it once after successful publication. A failed observe
does not consume it. Clear pending warnings on reset, broken run or expiry; if
fewer than three still qualify at delivery, omit the warning. Recompute count at
delivery so it describes evidence still in the window.

When proposing an identical action while at least three still qualify, append
`repeated_no_progress` once to the existing `operator_confirmation_required` and
OCR risk reasons. Preserve all existing reasons. This applies even after the
one-shot observe warning has been consumed. Different actions or expired/reset
runs do not inherit it. Do not mutate an already issued approval, change its digest,
consume it early or put detector state into the approved action. Existing local
CLI JSON review already displays reasons; no approval-store or UI change is needed.

### FR-07: Reset and concurrency

Pause, resume, release, cancel and detected control-epoch/source-generation changes
clear history, current run, context and pending warning. Hook existing invalidation
and already available capture/status evidence; do not poll for transitions. If a
status response omits source generation, absence is not evidence of a change.
No promise of detecting unseen transitions between identical snapshots is made.

Routine `_generation` advancement/mark-cache clearing on every act must not clear
history: that internal counter is distinct from opaque backend `control_epoch`.
Check generation/context before publishing a history entry or warning. In-flight
capture/hash work completing after reset cannot reinsert old state. Keep bounded
state operations under the existing short lock; never hold it across image work,
approval SQLite access or client operations. Existing priority-stop behavior and
cancellation latching remain intact. A new adapter starts empty.

### FR-08: Privacy and documented limits

Detector state is RAM-only and bounded. No screenshots, text, OCR labels, queries,
approval/request IDs, HMAC key/digests or frame fingerprints enter new logs,
telemetry, public results, retrieval or files. New detector output is limited to
the static warning and reason; existing source-digest output is unchanged.
The existing approval payload still contains proposed
text under its existing private retention policy; this feature does not remove
or duplicate that record. Tests inspect only synthetic temporary stores/output.

Document the heuristic's limits: a perceptual-hash collision or small/brightness-only
change may look unchanged; animation can hide a stuck action; immediate post-capture
may precede rendering. Equal hashes do not prove pixel identity or application
failure. No delay/retry/model inference is added to compensate.

## Measurable acceptance criteria

All new behavioral tests belong to `tests/test_agentic_server.py`, use synthetic
Pillow images, injected OCR/grounding, fake clients/clocks and temporary approval
stores, and inherit its fail-on-network guard. No live screen, server, hardware,
model, credential or external service is used.

| ID | Pass condition |
| --- | --- |
| AC-01 | Same-key unchanged-frame confirmed actions at 0/30/60 s warn only on third, count 3; a fourth warns count 4 and still dispatches exactly once after approval. |
| AC-02 | Runs at 0/60/120 s qualify; 0/60/120.001 do not. Different actions, changed hash, unconfirmed outcome and missing fingerprint break the run. Observe/proposal calls do not increment it. |
| AC-03 | Fresh observation, approval, request and mark IDs with equal kind/resolved bins match; different type, button, key string, kind, bin, either ordered drag endpoint, scroll direction/amount/target, text or layout differ. Explicit defaults match omissions as specified. |
| AC-04 | Bins at 0 and 1 are 0 and 500; 0.2509/0.251/0.2511 map to 125/126/126; targeting an OCR mark and a visual mark verifies rounding never alters dispatched points, including mixed drags. |
| AC-05 | Two differently encoded synthetic PNGs of identical pixels have different exact SHA-256 and equal perceptual hashes. Numbered overlay changes do not affect the source hash. Fixed patterned-image examples have specified 256-bit hashes; deliberately moved patterns change the hash. |
| AC-06 | Repeated scroll/key actions with a changed pattern on every before/after pair produce zero warnings; three no-change repeats after a changed pair start a new run. Different crops/dimensions/source context never combine. |
| AC-07 | Next successful explicit observe carries the queued warning exactly once; failed observe retains it, automatic post-capture does not consume it, latest pending count replaces prior count, and expiry/reset/run-break removes it. |
| AC-08 | Further identical proposals contain `repeated_no_progress` exactly once plus original risks, including after observe warning consumption; different/expired/reset proposals do not. Existing CLI show exposes the reason. No detector hashes enter approved action/digest. |
| AC-09 | Parameterized pause/resume/release/cancel/epoch/source changes clear all detector state; fake event-controlled in-flight completion cannot restore it. Routine act generation changes do preserve the qualifying run. |
| AC-10 | Existing confirmation semantics (including omitted optional flags) are preserved. Pending/failed/unknown/explicit negative flags produce no entry; status reconciliation adds none. Confirmed post-capture failure produces exactly one incomplete entry, keeps acknowledgement, breaks the run and never replays. |
| AC-11 | Forty confirmed static-frame actions retain exactly the newest 32 entries and report count at most 32; times older than 120 s prune on access. Separate server instances start independently and controls clear queued warnings. |
| AC-12 | Identical synthetic text has equal HMAC under a fixed test key, different text or a second test key differs; exact UTF-8 input is used. History contains no raw text/images/IDs or object references to command/shot/mark; captured logs/results/temp-store additions expose no detector key/digest/fingerprint. |
| AC-13 | Five-tool catalogue/schemas, original approval binding and byte-exact recapture remain unchanged; same-perceptual/different-source pre-send recapture still refuses input. Capture/input call counts match baseline; warning never creates a blocker or changes success fields. |
| AC-14 | Expected hashing/after-capture errors preserve the existing action outcome; expired observations and interrupts cannot publish stale warnings. Hashing obeys existing byte/dimension/area limits and releases image buffers. |
| AC-15 | `docs/agentic-mcp.md` states thresholds, warning/reason shape, one-shot observe delivery, bounded/private retention, resets, no autonomous blocking/retry and heuristic limits, without claiming live verification. |

## Defaults for lead review and open points

No disagreement with the seven fixed decisions. The following fill unspecified
edges without changing dispatch: ties-up bins; exact key spelling and omitted-layout
sentinel; inclusive 120 s; incomplete entries; unconfirmed outcomes break a run;
next explicit successful observe consumes one warning; viewport changes start a
new sequence; count is bounded by retained evidence. The chosen 16x16 average hash
is one of the lead's allowed algorithms, with collisions explicitly acknowledged.

Claude should confirm these defaults before implementation. In particular, confirm
that a confirmed act without an available after-frame records an unavailable
fingerprint and cannot count, and that “next observe” means an explicit tool call.
No additional user access, provider decision or live experiment is needed to review
these artifacts. Neither authoring nor passing existing baseline tests proves the
feature implemented.
