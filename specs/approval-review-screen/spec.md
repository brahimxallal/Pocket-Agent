# Approval review screen

Review is local and bound to one exact proposed action. A displayed frame records the proposal context. To establish what happened after dispatch, inspect a fresh observation. [Review implementation](../../agent_kit/approval_review.py) · [Compact action lifecycle](../../docs/agentic-mcp.md)

Date: 2026-11-08. Status: implemented and verified with fake/synthetic tests (see [tasks.md](tasks.md), T01–T17 complete; real-browser/hardware acceptance pending). Historical authoring-stage scope notes below are preserved as recorded on 2026-11-08.
Feature directory: `specs/approval-review-screen`.

## Overview and authority

An operator can review the exact screenshot and selected target of a pending compact
MCP action using `python -m agent_kit.action_safety review APPROVAL_ID --db PATH`.
The command produces a private, temporary, self-contained HTML document. Approval
and rejection remain separate operator CLI commands. Viewing the document never
sends input, approves anything, or contacts LocalKVM.

This specification encodes the lead's six decisions in upgrade-map section 2e.
It is an authoring artifact, not authorization to implement, open a browser, start
an app/service, capture a screen, send input, download software or use the network.
Acceptance uses generated images, fake clients/clocks/browser openers and temporary
SQLite files only. The lead reviews spec, plan and tasks before implementation.

Sources: [constitution](../../.specify/memory/constitution.md),
[workflow](../../docs/spec-kit.md), [MCP guide](../../docs/agentic-mcp.md),
[upgrade map, section 2e](../../docs/research/upgrade-map-2026-11-08.md), and the
tracked approval, perception and compact-server source. The visual-grounding feature
is the depth/style example; its source-digest and model-guess contracts still apply.

## Fixed scope and non-goals

The first `act` call saves an immutable review bundle in the existing local approval
database: original unannotated image bytes, screenshot-pixel target geometry,
action summary, risk reasons and the approval expiry. Image SHA-256 must equal the
canonical action's `source_sha256`. An image-size cap and field bounds are required.
Terminal cleanup includes image and geometry alongside existing payload scrubbing.

`review` verifies the stored image and renders it with inline SVG targets, escaped
action/risk text, digest and expiry, under a strict CSP. It opens the default browser
or prints a local path, and owns bounded cleanup. The renderer is a pure
`(image_bytes, overlay_geometry, texts) -> HTML` function so a separately built
generic renderer or a small local implementation fits the same boundary.

Non-goals: live preview, coordinate editing, web approval, remote access, network
listeners, `/agent` or core server changes, automatic approval, new MCP tools,
changing observation/approval lifetimes, changing recapture or dispatch, and changing
REST, granular MCP, browser-use, wireless or firmware interfaces. No renderer
package is fetched and no separate renderer repository is read in this task.

## User scenarios

1. **P1: Review an OCR target.** A synthetic observation has a Save text box. The
   first click proposal saves that exact image and box without input. The operator
   sees the box over that image, the proposed action, risk reasons and exact digest.
2. **P1: Review a visual guess and drag.** An action selects a `visual_point`, or
   drags between OCR and visual targets. The document shows the point/boxes and a
   directed start-to-end arrow, with `model guess` and untrusted labels prominent.
3. **P1: Decide separately.** The operator uses another terminal for existing
   `approve --digest` or `reject`. The review command detects the changed state,
   deletes its HTML and exits; no page control can submit the decision.
4. **P1: Refuse misleading evidence.** Missing, altered, oversized, unsupported or
   expired review data produces a bounded error, no HTML and no browser launch.
   A legacy approval without a bundle remains inspectable using `show`; the command
   cannot invent a screenshot, recapture one, or backfill from the current screen.
5. **P2: Review without browser launch.** `review --no-open` prints and flushes the
   private file path and remains in the foreground to own cleanup. A fake clock
   reaches the configured viewing deadline and the file/directory disappear.

## Functional requirements

### FR-01: Capture once, at proposal time

For every new compact input proposal, construct the review bundle from the cached
`Screenshot` and its observation-local marks during the first `act`, immediately
before the existing approval-store request. Save exactly `shot.data`: no overlay,
PNG re-encoding, metadata stripping, resizing, recapture, inference or fresh OCR.
Verify SHA-256 against `command['source_sha256']` before insertion. Validate actual
decoded format and dimensions against the cached image metadata. Accept existing
PNG/JPEG source encodings only. Never substitute an image if validation fails.

Build the command, reasons and bundle together; insert all fields atomically or
none. Do not dispatch input or return an approval ID on failure. An interruption or
30-second observation expiry after insertion uses the existing rejection path,
which must also remove the review bundle. Database/decode work must not hold the
marks lock needed by priority stop controls.

### FR-02: Immutable, bound review geometry and text

Server-generated, digest-bound review metadata identifies image format/dimensions,
ROI/full-screen dimensions, selected mark IDs/kinds and their original geometry.
Store all selected OCR boxes and visual points, including both drag endpoints.
Capture exact OCR text/query labels and the visual provenance/uncertainty metadata
from the observation, not mutable current model settings or caller-supplied HTML.
Keep normalized `resolved_points` and existing coordinate conversion unchanged.

OCR boxes use half-open `(x0,y0,x1,y1)` screenshot coordinates. Visual points use
integer screenshot pixel indices `(x,y)`. Geometry is bounded to the stored image:
at most two targets; finite non-boolean coordinates; positive-area OCR boxes;
visual indices within `[0,width)` and `[0,height)`. Drag endpoint roles are explicit.
For SVG, a point is centred at `(x+0.5,y+0.5)`; a box endpoint is its geometric
centre. Draw directly in this image's coordinate system, never apply crop offsets
or normalized-screen transforms again. Untargeted scroll, typing and keys have an
empty overlay and the visible statement `No pointer target for this action`.

Bind complete selected-target and frame metadata into the canonical action digest;
do not put image bytes into the action JSON. The review bundle references that
digest and uses the same expiry/reasons as its approval row. Validate these links
when loading it. A proposal's immutable bundle cannot be updated or swapped after
creation. Changing geometry, source identity or action changes the action digest.

Action summary is a deterministic, complete text rendering of the accepted action
and its parameters, not a model-generated or silently truncated paraphrase. Preserve
secret-placeholder references if the preceding feature supplies them: review must
never invoke a secret resolver or retrieve a value. Screenshot redaction would
violate the exact-source contract; this feature makes no new screenshot-secret
protection claim.

### FR-03: Bounded database storage and migration

Add nullable review fields to the existing `approvals` table, with idempotent local
migration and explicit INSERT column names. Preserve existing IDs, digests, action
semantics and legacy CLI operations. Existing rows receive no fabricated bundle.
New compact proposals require a bundle; legacy non-compact store callers may omit
it and remain text-reviewable. No filesystem sidecar stores the source image.

Proposed defaults, for lead review: image bytes `1..24 MiB`; each dimension
`1..8192`; decoded area at most `16,777,216` pixels; canonical review metadata at
most `64 KiB`; complete action JSON keeps its existing `32 KiB` cap; reasons keep
their existing maximum of 16 strings of at most 100 characters. Retain the existing
1,000-row limit and add a transactional `128 MiB` aggregate retained-image budget.
Reject over-budget proposals explicitly without eviction, truncation or approval.
Tests exercise exact boundaries through small fixtures/injected limits.

Image bytes and review-only geometry are available only through a local pending
review lookup. Normal `show`, `inspect`, MCP results, reprs and diagnostics must not
serialize the image, its base64 encoding, or temporary HTML. Existing canonical
action/target text in `show` remains private operator output as documented today.

### FR-04: Lifecycle and retention

Consumed, rejected and effectively expired records clear image and review metadata
with the existing action/reason cleanup. Every relevant store entry point must
perform expiry cleanup, including failed approve/consume attempts; raising an
error must not roll back a required scrub. Keep digest, ID, status and expiry for
existing status/single-use semantics. No cleanup path changes input authorization.

**Explicit pending-only interpretation for lead review:** clear the dedicated
image and review-metadata fields as soon as `pending -> approved`, as well as on
consumption/rejection/expiry. Approval is not consumption: preserve the current
canonical action lifecycle and single-use execution checks until consumption.
Its already-existing `target_review`/`resolved_points` can still contain geometry
while approved; the new screenshot and overlay bundle cannot. This makes the new
screenshot retention pending-only without redefining the existing action payload.
The lead's phrase “approved and consumed” is recorded as an ambiguity below.

Expiry cleanup remains synchronous on store activity, plus the foreground review
command's polls while it runs. An idle database has no timed deletion guarantee;
no background service is introduced. Logical SQLite scrubbing and file deletion
do not promise erasure from journals, backups, browser memory/cache or saved copies.
Document those limits alongside the intended pending-only retention policy.

### FR-05: Local review command and integrity checks

Add `review APPROVAL_ID --db PATH`, optional `--no-open`, and
`--timeout-seconds N` (default 60; finite non-boolean `0 < N <= 120`). Retain
`show`, `approve --digest`, and `reject` with their current authority. There is no
MCP route for review or decisions and no HTML approve/reject controls.

Read a consistent pending record from the selected existing private database;
validate format, dimensions, image SHA-256, canonical action digest, metadata
binding, reasons, expiry and geometry before writing anything. Missing/legacy,
non-pending, expired, corrupt, invalid-ID and unavailable-store cases fail with
static bounded messages, no payload-bearing exceptions and zero browser calls.
Do not recapture, repair, mutate decisions, extend expiry or infer application
success. A status recheck immediately before publication prevents already changed
records from being opened; later transitions are caught by the polling loop.

### FR-06: Pure, self-contained, inert renderer

The renderer accepts only bounded image bytes, validated overlay geometry and text
values, and returns an HTML string. It performs no file, database, network, clock,
browser, capture, input or secret-resolver operation. It accepts no raw HTML/CSS/SVG
from callers. Its tests are shared by either the generic renderer adapter or the
small local implementation; no renderer choice changes the contract.

Include one inline PNG/JPEG image, inline SVG box/point/drag overlays using the same
aspect ratio/viewBox, readable action/targets/reasons, approval ID, action digest,
source digest and UTC expiry. Distinguish the two digests. Include fixed prominent
`content untrusted` and `interactivity unknown` labels; every visual target also
has `model guess`. Put these labels outside untrusted text so hostile labels cannot
hide or replace them. Show OCR text and query/provenance as escaped, visually
delimited untrusted text, with bidirectional/control characters visibly escaped.

Use static inline CSS and SVG only: no scripts, handlers, forms, links to remote
resources, refresh, external fonts/styles/images, SVG foreignObject, external
use references or navigations. Put a strict CSP meta tag before content, allowing
only data images and inline styles and explicitly denying scripts, connections,
objects, base URLs and form submission. Escape every untrusted textual value,
including quotes, angle brackets and ampersands, before HTML insertion; construct
numeric SVG attributes from validated numbers, never labels.

The document visibly states that it contains a private screenshot, represents the
pending state at generation time, is not a live status view, and that decisions
must be made through the local CLI. Never imply that closing/deleting the file
revokes browser copies or an already loaded page.

### FR-07: Private temporary artifact and bounded foreground cleanup

Create an unpredictable per-review directory under a dedicated private temporary
subdirectory beside the operator-selected database, not a public export directory.
Restrict access before writing (POSIX owner-only; Windows current-user/SYSTEM DACL
or equivalently verified private inheritance). Refuse unverified privacy, symlink,
junction/reparse-point or path-escape conditions; do not broaden DB permissions.
The only artifact is `review.html`, containing the inline screenshot. Do not write
a separate image, use approval IDs as arbitrary paths, or recurse over user files.

Default operation opens only that `file:` URI through an injected default-browser
opener and also prints the path. `--no-open` makes no browser call. In both modes,
the CLI stays in the foreground, releases DB connections between polls and owns
cleanup; use a separate terminal for approve/reject. Browser-launch failure leaves
the printed path usable under the same bounded lifetime, with a concise warning.

Poll at most every 0.25 seconds and delete the HTML/directory on the first observed
non-pending state, missing record, DB error, approval expiry, view timeout, normal
exception or Ctrl+C. Bound the deadline by the earlier of the original expiry and
the requested view timeout, with a monotonic viewing deadline so wall-clock rollback
cannot extend viewing. Never renew it after rendering/opening. A timeout removes
the view only; it does not reject or consume an otherwise valid approval.

Cleanup failures produce a nonzero exit and the remaining local path, never a
false deletion claim. Forced termination/power loss can leave files: the next
explicit review invocation removes only safely identified, owned, expired review
artifacts (at least 120 seconds old), and documentation explains manual deletion.
There is no service and no claim of guaranteed crash-time or browser-copy erasure.

### FR-08: Existing safety contracts and documentation

Keep five compact tools, public action schema, exact source-byte recapture, opaque
epoch/source checks, original 30-second observation lifetime, default 120-second
approval lifetime, single use, stop responsiveness and unknown-outcome no-replay
behavior. A 60-second view does not make a 30-second observation actionable longer.
Tell the operator to observe/request again if review outlasts that original limit.

Update the future MCP guide's current statement that raw images never enter
approval records. Describe the exact local location, pending-only screenshot
policy, activity-driven expiry scrubbing, private HTML contents, foreground mode,
separate decision terminal, temporary-file cleanup limits, legacy-row behavior,
browser privacy responsibility and limits of application-level isolation. This
authoring task edits no operator documentation outside its feature directory.

## Measurable acceptance criteria

All checks use synthetic PNG/JPEG images, fake OCR/grounding/clients/clocks/openers,
temporary stores and fail-on-use network guards. No test starts a real browser,
app, listener, model, capture device or HID transport.

| ID | Pass condition | Test files |
| --- | --- | --- |
| AC-01 | First proposal stores bytes equal to the cached source, with equal SHA-256, distinct from the returned annotated image; no extra capture/inference/input. PNG and JPEG pass; changed hash fails with no approval row. | `tests/test_agentic_server.py`, `tests/test_action_safety.py` |
| AC-02 | OCR-only, visual-only and mixed/two-kind drags store both exact targets; target/frame mutations change or invalidate digest; typing/keys/untargeted scroll have no target. | `tests/test_agentic_server.py`, `tests/test_action_safety.py` |
| AC-03 | Render a 100x50 image over a crop: OCR `(10,10,30,20)` remains that box, its arrow centre is `(20,15)`, visual `(40,20)` centres at `(40.5,20.5)`; `(0,0)` on 1x1 centres at `(0.5,0.5)`; CSS scaling does not change viewBox geometry. | `tests/test_approval_review.py` |
| AC-04 | Old schema migrates twice without lost rows/digests; legacy `show`/approve/reject/consume remain valid; legacy review refuses without recapture. | `tests/test_action_safety.py` |
| AC-05 | Per-image/metadata/dimension/area/reason/row/aggregate bounds accept exact limits and reject limit+1; concurrent store instances cannot exceed aggregate cap; a failed insertion leaves no partial bundle. | `tests/test_action_safety.py`, `tests/test_approval_review.py` |
| AC-06 | Image/preview metadata are NULL after approve, consume, reject and expiry; action/reasons retain existing approved-stage behavior and scrub on consumed/rejected/expired; failed expired operations commit cleanup. | `tests/test_action_safety.py` |
| AC-07 | Tampering independently with image, metadata, action, digest, dimensions, reasons or expiry refuses rendering/opening; non-pending/missing/expired/corrupt records produce no artifact or sensitive output. | `tests/test_action_safety.py`, `tests/test_approval_review.py` |
| AC-08 | Parsed HTML contains one exact-byte data image, inline bounded SVG, both digests/expiry/action/reasons and fixed trust/guess labels; script/handler/remote-URL/bidi payloads remain inert displayed text. | `tests/test_approval_review.py` |
| AC-09 | CSP precedes content and allows only data images/inline styles; parsed HTML has no scripts, forms, remote resource attributes, active SVG, refresh or decision controls; the renderer invokes no I/O. | `tests/test_approval_review.py` |
| AC-10 | Fake browser receives only the created local file URI; no-open receives zero calls; private permissions are applied before writing; unsafe paths/ACL failures produce zero image files. | `tests/test_approval_review.py`, `tests/test_action_safety.py` |
| AC-11 | With fake time, transition/timeout/expiry deletes by the next poll (<=0.25 s simulated delay); rollback cannot extend deadline; publication races, Ctrl+C, DB loss and launch failure have defined cleanup; view timeout never changes approval state. | `tests/test_approval_review.py` |
| AC-12 | Cleanup failure reports a nonzero result/path; stale cleanup removes only owned expired artifacts and leaves unrelated/live/link targets untouched. Simulated abrupt exit is documented, not claimed to guarantee erasure. | `tests/test_approval_review.py` |
| AC-13 | Neither generic `inspect`/show nor MCP responses/logs/exceptions contain image/base64/HTML sentinels; the renderer never resolves synthetic placeholder values; saved original image is not redacted/re-encoded. | `tests/test_action_safety.py`, `tests/test_agentic_server.py`, `tests/test_approval_review.py` |
| AC-14 | Existing fake tests still enforce exact recapture, single use, expiry at 30 seconds, stop during DB waits, no replay and application success unverified; requesting/reviewing a bundle grants no input authority. | `tests/test_agentic_server.py`, `tests/test_action_safety.py` |
| AC-15 | Operator guide covers every FR-08 retention/workflow statement and removes the obsolete no-images-in-approvals claim. | Lead review of future `docs/agentic-mcp.md` change, supported by AC-01 through AC-14 |

## Defaults and open questions for the lead

No disagreement with the six design decisions. Resolve these before implementing:

1. Confirm FR-04's early removal of the new image/overlay bundle at approval, to
   satisfy “pending approvals only.” “Approved and consumed” could instead mean
   retaining it until consumption; that would require changing the stated
   pending-only policy. Existing canonical action geometry is called out explicitly.
2. Confirm the proposed 24 MiB image / 64 KiB metadata / 128 MiB aggregate budgets
   and foreground 60-second default / 120-second maximum / 0.25-second poll interval.
3. Identify the reviewed generic renderer interface/revision and any attribution
   needed before integration. A local renderer using this pure contract is the
   default if it is unavailable; neither choice needs network/dependency work.
4. Confirm that foreground/activity-driven cleanup and the documented idle/crash/
   browser-copy limits match the intended retention promise. Strict wall-clock
   erasure while no process runs cannot be promised within the no-service design.
