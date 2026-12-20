# Approval review screen: implementation plan

Trace the local review artifact and its integrity checks in the [review implementation](../../agent_kit/approval_review.py). The [review tests](../../tests/test_approval_review.py) use fixtures and can be run independently of a live approval database.

Date: 2026-11-08. Status: implemented and verified with fake/synthetic tests (see [tasks.md](tasks.md), T01–T17 complete; real-browser/hardware acceptance pending). Historical pre-implementation authoring notes below are preserved as recorded on 2026-11-08.
Inputs: [spec.md](spec.md), constitution v1.0.0, upgrade-map section 2e and tracked
source. The author's permitted changes are this feature directory and
`.specify/feature.json`; the implementation scope below is future work only.

## Technical context and constitution check

The compact adapter caches the original `Screenshot`, annotated `PerceptionResult`,
capture receipt time, risks and options. `AgenticMcpServer._prepare` already resolves
OCR/visual marks; `_act` owns proposal, consumption, recapture and dispatch.
`ApprovalStore` uses local SQLite transactions, canonical JSON SHA-256, a 120-second
default TTL, 1,000-row capacity and opportunistic cleanup. Its CLI currently offers
`show`, `approve` and `reject`. Pillow is already in the separate Python 3.12
agentic environment. Use only that dependency and Python standard-library modules;
no core runtime, dependency, launcher or server changes are needed.

Constitution check: bounded local-only feature; synthetic data/fakes; no live
capture/input, new provider/data route, secrets, runtime DB reads, service or agent
dispatch; unchanged observation/approval authority and no retired startup-pause
requirements. Use the existing authorized checkout. Global `.codex` skills are
blocked by this sandbox and were not read; the supplied minimal-change rules are
applied. Project Lean specify/plan/tasks skills are readable and used. No public
renderer/source is retrieved under this task's no-network restriction.

## Verified seams and implementation consequences

| Verified source behavior | Consequence |
| --- | --- |
| `_prepare` emits `target_review` only when some target is visual. OCR-only canonical actions currently omit boxes/text. | Emit selected mark metadata for OCR-only actions too, and add one bounded frame descriptor. Keep return shape `(command, points)` and existing normalized coordinates. |
| `_act` retains `shot.data` and calls `approvals.request(command, reasons)` once before returning the approval. | Add a keyword-only review-image argument at that call. No cache format, capture or dispatch changes. |
| `PerceptionResult.source_sha256` hashes original `shot.data`; its `data` contains an annotated PNG. | Persist `shot.data` only; never perception output or a prepared grounding PNG. |
| Store schema has seven columns and positional `INSERT INTO approvals VALUES`. | Use an idempotent two-column migration and explicit INSERT column names. |
| `_record` currently uses `SELECT *`; `inspect` returns action/reasons, not bytes. | Keep normal reads metadata-only; a dedicated pending-review read retrieves the bounded BLOB. |
| `approve` retains canonical action; `consume`/`reject` scrub it. Expiry scrub happens on `inspect`/`request`; failed expired decisions currently raise without scrubbing. | Add review-field cleanup and committed expiry cleanup without changing single-use checks. Early image removal at approve is the explicit review default, pending lead resolution. |
| Priority-stop tests ensure DB waits occur outside the marks lock. | Bundle construction and SQLite work remain outside that lock; rejection after interruption clears new fields. |
| MCP guide says raw images never enter approval records. | Future docs must replace this statement and describe the new local screenshot/HTML retention. |

## Complete planned change inventory

Function names below are the proposed implementation boundaries. New private
helpers are listed so the lead can sequence ownership; avoid unrelated refactors.

| File | Existing functions to change / new functions | Scope |
| --- | --- | --- |
| `agent_kit/agentic_server.py` | `AgenticMcpServer._prepare`, `AgenticMcpServer._act` | Only canonical target/frame metadata and first-proposal review-image handoff. |
| `agent_kit/action_safety.py` | `ApprovalStore.__init__`, `_record`, `request`, `inspect`, `approve`, `reject`, `consume`, `main`; new `_migrate_review_schema`, `_scrub_expired`, `review`, `review_status` methods | Schema, bounded atomic bundle persistence, metadata-only reads, lifecycle cleanup and CLI routing. Leave `_encode_action`, `_connect`, `_now`, `_id`, `screen_risk_flags` semantics intact. |
| `agent_kit/approval_review.py` (new) | `ReviewError`; `build_review_bundle`, `validate_review_bundle`, `_validate_review_image`, `_validate_overlay`, `render_review_html`, `_overlay_svg`, `_escape_text`, `review_approval`, `_private_review_directory`, `_restrict_review_permissions`, `_cleanup_review_directory`, `_prune_stale_reviews` | Pure bundle validation/rendering plus a clearly separated foreground file-lifecycle driver. No import of a client/capture/secret resolver. |
| `tests/test_action_safety.py` | Extend existing store/lifecycle tests; add `test_review_schema_migration`, `test_review_bundle_bounds`, `test_review_aggregate_capacity_is_transactional`, `test_review_tampering_refused`, `test_review_lifecycle_scrubs`, `test_expired_operation_commits_scrub`, `test_review_cli_routing`, `test_show_omits_review_bytes` | Temporary synthetic DBs, migration, budgets, lifecycle, CLI compatibility and privacy. |
| `tests/test_agentic_server.py` | Reuse `FakeClient`, `setup`, `configure_grounding`; add `test_proposal_retains_exact_review_source`, `test_review_targets_are_digest_bound`, `test_review_frame_is_digest_bound`, `test_review_bundle_failure_has_no_input`, `test_review_request_interruption_scrubs`; extend existing approval/recapture regression parameters only as needed | Exact source identity, all action kinds, crop/visual metadata, no new captures and preserved control contract. |
| `tests/test_approval_review.py` (new) | Synthetic fixture/guard helpers; `test_renderer_contract`, `test_renderer_geometry`, `test_renderer_text_and_csp`, `test_renderer_is_pure`, `test_review_validation`, `test_review_permissions_before_write`, `test_review_opener_and_no_open`, `test_review_deadlines_and_states`, `test_review_cleanup_failures`, `test_review_stale_cleanup` | Shared renderer contract, parsed inert HTML, fake browser/clock/status, permission/path failure and cleanup tests. Parameterize these behavioral groups rather than mirror helper internals. |
| `docs/agentic-mcp.md` | No functions; update approval workflow and privacy/retention sections | Review command, separate decision terminal, bounded foreground lifetime, exact-image policy, legacy rows and cleanup limits. |

These seven files are the complete expected implementation surface. No changes
are planned to `mcp_server.py`, `perception.py`, `kvm_client.py`, `observation.py`,
core `kvm/`, `ui/`, wireless/firmware, dependencies or existing other feature specs.
Use public mark metadata and existing constants; do not export/refactor perception
internals solely for this feature. If the final renderer needs an attribution file,
the lead must explicitly add that file to this inventory before porting.

## Sequencing with loop detection and secret placeholders

The lead sequences loop detection, secret placeholders, then approval review on
the reconciled branch. Do not simultaneously edit `agentic_server.py` for these
features. Re-read the final `_prepare` and first-proposal branch of `_act` immediately
before this feature's integration task; replay their tests after merging.

Preserve any preceding pre-proposal loop guard and its ordering: a blocked action
must not create an image-bearing approval. Preserve canonical placeholder/version
references supplied by the secret feature. Build review text exclusively from the
canonical command before secret resolution; do not expand placeholders, call a
resolver, or touch the eventual typing/dispatch branch. No dependency on the public
renderer blocks store work; use the contract below and a local implementation if
the reviewed generic module is unavailable. No agents run concurrently for this plan.

## Canonical command and immutable bundle

Keep the existing `source_sha256`, `control_epoch`, `observation_id` and
`resolved_points`. Extend `_prepare` with server-generated data:

```text
review_frame = {
  mime: image/png or image/jpeg,
  image_size: [image_w, image_h],
  screen_size: [screen_w, screen_h],
  roi: [crop_x, crop_y, crop_w, crop_h]
}
target_review = {
  mark_id: selected_mark.metadata(),
  to_mark_id: selected_end_mark.metadata()  # drag only
}
```

Omit absent targets, including untargeted scroll/type/key. Existing `Mark.metadata`
already supplies OCR text/bbox/confidence/trust and visual point/query/provenance/
uncertainty labels. Do not use synthetic bounding boxes for a visual point. All
this JSON remains inside the existing 32 KiB canonical-action limit; fail closed
if a complete accepted command cannot fit, never silently truncate review text.
Use exactly the same construction for initial proposal and approved submission.

Proposed store boundary:

```python
ApprovalStore.request(action, reasons, *, review_image: bytes | None = None)
ApprovalStore.review(approval_id)       # validated pending bundle; local caller only
ApprovalStore.review_status(approval_id) # status/expiry only; never loads image
```

The compact adapter always passes `shot.data`. Optional absence preserves legacy
store callers; `review` explicitly reports missing image evidence for those rows.
Do not add caller-supplied review image/geometry arguments to the MCP schema.
The action supplies the authoritative frame/targets. The store computes canonical
action JSON/digest, ID, reasons and expiry once, then calls:

```python
build_review_bundle(
    image_bytes, command, reasons,
    approval_id=approval_id, action_digest=digest,
    canonical_action=encoded_action, expires_at=expires_at,
) -> dict
```

The JSON metadata contains version 1, approval ID, action/source digests, MIME,
dimensions, numeric overlay targets/roles, complete canonical action as summary,
selected untrusted target text/provenance, reasons and expiry. Derive everything
from those inputs; do not take free-form model summaries or a second clock reading.
Persist serialization immediately so later Python dictionary/list mutation cannot
alter a bundle. Overlay data is a maximum-two-target projection of the digest-bound
canonical metadata; on load verify equality, not just shape. `validate_review_bundle`
also verifies the canonical action hash, source-byte hash, duplicate reasons/expiry,
image format/size and target constraints. This detects inconsistent records; it is
not authentication against a process able to rewrite every field in the database.

Proposed additive columns:

| Column | Type | Bound / use |
| --- | --- | --- |
| `review_image` | nullable BLOB | Original PNG/JPEG bytes, at most 24 MiB; NULL outside new pending review lifetime. |
| `review_metadata` | nullable TEXT | Canonical finite JSON, at most 65,536 UTF-8 bytes; version and all review links; NULL when bundle scrubbed. |

Use schema inspection and a short transaction to add absent columns exactly once,
including two instances opening an old fixture. Keep SQLite `secure_delete=ON`.
Check byte/dimension/area/text bounds before large decoding/encoding and insertion;
reject Pillow decompression-bomb/unsupported/mismatched images with static errors.
Decoding may inspect original pixels but must not produce replacement source bytes.
Use the existing 24 MiB / 8192 / 16,777,216 perception limits without altering them.
Metadata uses the same finite, deterministic JSON discipline as action encoding.

Inside `BEGIN IMMEDIATE`, scrub expired payloads, calculate retained BLOB bytes,
check the proposed 128 MiB aggregate and 1,000-row bounds, then insert the complete
record. No eviction of a valid pending approval. An over-budget proposal returns
no ID, leaves no partial row and cannot interfere with existing pending reviews.
Ordinary `_record`/inspect/status queries explicitly omit image/metadata columns
so decision/status polling does not repeatedly materialize large images.

## State, scrubbing and transactional errors

| Effective state/event | New image/overlay bundle | Existing canonical action/reasons | CLI review artifact |
| --- | --- | --- | --- |
| Pending and unexpired | Retained, immutable | Retained | May exist for bounded foreground lifetime |
| Approved, not consumed | NULL under pending-only proposed interpretation | Retained as today | Removed at next status poll |
| Consumed | NULL | Scrubbed as today | Removed at next poll, including a fast approve/consume race |
| Rejected | NULL | Scrubbed as today | Removed at next poll |
| Expired on store activity | NULL | Scrubbed | Removed/refused |
| View timeout or Ctrl+C while still pending | Unchanged | Unchanged | Removed; no decision is made |

Resolve the approved-state interpretation with the lead before GREEN lifecycle work.
Do not treat `approved` as permission to bypass consumption or extend observation
age. Existing canonical geometry and the new preview-only geometry have explicitly
different lifetimes in this proposed design.

Centralize expiry field scrubbing in `_scrub_expired(db, now)`, used by all reads,
requests and decisions, including `review_status`. Preserve current effective
expired-status reporting and row aging (expired more than 300 seconds on requests).
For expired approve/consume paths, commit the cleanup before raising the sanitized
expiry error: raising inside the transaction context would roll it back. Separate
the committed cleanup from the failure or defer the error until after commit.
Do not weaken pending-state/digest checks or consumption atomicity while doing so.

Approve removes the new bundle atomically with its state update; consume/reject
clear all required fields in their state transaction. Requests rejected by `_act`
after timeout/control interruption follow the same cleanup. Test physical absence
of synthetic sentinels in the main fixture DB after connections close as a useful
regression, while retaining the documented no-secure-erasure caveat for journals,
backups and browser copies. No runtime database is read during development.

## Renderer integration contract

The planned public callable is:

```python
render_review_html(image_bytes: bytes, overlay_geometry: dict, texts: dict) -> str
```

`overlay_geometry` contains validated width/height, MIME and up to two numerical
targets (`kind`, `role`, `id`, `bbox` or `point`); it includes whether to draw a drag
arrow. `texts` contains approval ID, both digests, UTC expiry, complete action text,
risk reasons and selected untrusted labels/provenance. The adapter derives these
from a validated bundle; it cannot accept raw SVG/HTML/CSS or renderer instructions.
Keep the interface independent of SQLite, LocalKVM types, filesystem paths, model
clients and clocks. `ReviewError` is a bounded local error type; the store wraps it
as `SafetyError` without printing its inputs. Avoid circular imports: review module
does not import `action_safety`; its driver accepts the store as a collaborator.

A generic renderer can implement this callable directly or through this module's
small pure adapter. Run the same contract tests against the chosen implementation.
Until a reviewed source/revision is available, implement the local callable only;
do not invent a package name or fetch dependencies. No plugin registry, framework
or dynamic renderer loading is warranted.

The image URI base64-encodes the original bytes after validation. SVG viewBox is
`0 0 width height`, overlaid on an image with matching aspect ratio. CSS may scale
the containing figure, never either layer independently. Box edges remain half-open
source coordinates; point symbols are centred on pixel centres. Drag arrow begins
at the selected start target centre and ends at the selected destination centre;
start/end text and fixed markers distinguish direction, including coincident points.
Numeric SVG generation uses a fixed element/attribute whitelist with no link or
foreignObject. Small/edge images clip glyphs without changing the target centre.

`_escape_text` uses `html.escape(..., quote=True)` after making control/bidi
characters visible (preserve normal multiline action display). Place all untrusted
values in text nodes; do not interpolate them into CSS, IDs, paths or SVG markup.
Fixed trust warnings remain outside those nodes. User-provided URLs are displayed
as inert text, never auto-linked. The HTML explicitly distinguishes a source-image
digest from the digest needed by the approve command.

Proposed CSP, placed in the head before rendered content:

```text
default-src 'none'; script-src 'none'; connect-src 'none';
img-src data:; style-src 'unsafe-inline'; font-src 'none';
object-src 'none'; base-uri 'none'; form-action 'none'
```

No JavaScript is necessary. Do not depend on `frame-ancestors` in a meta tag or
describe CSP as an OS/browser isolation boundary. Test the parsed document with
`html.parser` plus XML parsing of SVG, hostile text fixtures and forbidden I/O
guards. Static tests establish the generated markup contract, not an unperformed
real-browser security evaluation. No UI framework, browser install or listener.

## Foreground CLI and private files

`main` adds only review-specific flags/routing; `--digest` remains required for
approve and is never consumed by review. Preserve current generic error hygiene.
Reject review-only flags on other commands to avoid silently misleading options.
`review_approval` accepts injected renderer, opener, clocks and sleep/status seams
for deterministic tests; production defaults use the standard library and only a
local `file:` URI. No subprocess shell strings or arbitrary browser URL inputs.

Driver order:

1. Validate ID/options; fetch a validated pending bundle. Fix the monotonic deadline
   at `start + min(timeout, expires_at - wall_now)` before rendering. Never renew it.
2. Under the selected DB parent, validate/create a dedicated `.approval-reviews`
   directory and unpredictable per-view child. `_restrict_review_permissions`
   enforces owner-only directories/files on POSIX, and an equivalent protected
   current-user/SYSTEM Windows DACL via standard-library OS interfaces (or verifies
   equivalent inherited access). Reject inability to establish privacy. No ACL
   command needs to read user configuration/credentials or modify the DB itself.
3. Prune only owned expired per-view artifacts with the exact expected child/file
   layout. Reject links/reparse points, resolved paths outside this root, and
   unexpected entries. Never follow links, perform broad recursive deletion or
   touch unrecognized files. Valid existing active reviews remain untouched.
4. Render and create `review.html` exclusively under established permissions.
   Recheck pending status and both deadlines before publishing/opening it; if they
   changed during decode/render/write, clean up and return without opening.
5. Print/flush the path. Default mode invokes the opener on `Path.as_uri()`; no-open
   skips it. If opening fails, print a bounded warning and keep path-only mode.
6. Poll metadata-only status at intervals <=0.25 seconds, checking original wall
   expiry and monotonic deadline. Keep no DB transaction open across sleep/browser
   operations. On any exit condition enter `finally`, clear in-memory references,
   unlink only the owned HTML and remove its empty directory.
7. Return success only after cleanup. On deletion failure return nonzero with a
   local path for manual removal and no payload. Ctrl+C attempts the same cleanup.

Pure rendering does not do I/O, but synchronous rendering/opener calls can consume
time. Check the deadline around them, keep bounded inputs, and do not claim hard
real-time scheduling. Tests use instantly returning fakes and assert cleanup within
one simulated poll after a transition. There is no orphan worker/thread/watchdog.
Forced termination can leave a private HTML file; the next review's narrowly scoped
stale cleanup (age >=120 seconds) and documented manual removal address recovery.
OS/browser retention after opening is outside file cleanup; no false erasure claim.

## Test-first vertical slices

1. Temporary-store schema/bundle validation and budgets, then implementation.
2. Complete lifecycle and committed expiry scrubbing, then implementation.
3. Exact proposal image and digest-bound target/frame seam, then the two-method
   `agentic_server.py` patch after predecessor features have merged.
4. Pure renderer/escaping/CSP/geometry contract, then generic adapter or local render.
5. Foreground CLI, permissions/opening/deadlines/cleanup contracts, then implementation.
6. Cross-path regressions/privacy and operator docs, then final lead review.

Each slice first runs the named failing behavioral tests and records the real RED
result. Missing dependencies or broken fixtures are blockers, not RED evidence.
Only then implement the smallest slice and run GREEN tests. Detailed dependencies,
test files and acceptance mapping are in [tasks.md](tasks.md). No implementation
task is completed by merely authoring these documents.

## Verification and authoring evidence

Inspected the selected test seams: `tests/test_agentic_server.py` uses synthetic
Pillow images, fake LocalKVM/grounding, temporary SQLite and an autouse guard that
forbids socket/DNS connections. Its stdio protocol checks use in-memory streams and
test-scoped threads; they do not start listeners or background services.
`tests/test_action_safety.py` exercises only temporary stores and synthetic payloads.
No real OCR/model/device or runtime DB is needed for this baseline.

Executed from this checkout on 2026-11-08:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& 'C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe' -B -m pytest tests/test_action_safety.py tests/test_agentic_server.py -q -p no:cacheprovider --basetemp=.pt-tmp
```

Actual result: **140 passed in 3.29s**, exit code **0**. This is an unchanged-code
baseline, not evidence that the proposed feature exists or its acceptance tests pass.
Future relevant test set adds `tests/test_approval_review.py` using the same offline
interpreter and flags. No tests are added in this authoring task. Final artifact
checks and temporary-directory cleanup are recorded in tasks.md.

## Lead review questions

No disagreement with the six fixed decisions. Confirm the four questions in the
spec: early preview removal at approve versus consumption; proposed storage/view
bounds; generic renderer revision/attribution; and foreground/activity-driven
cleanup limits. Also sequence the two shared server methods after loop detection
and secret placeholders, preserving their guard and resolver ordering. All these
choices are visible before implementation; none authorizes live operation.
