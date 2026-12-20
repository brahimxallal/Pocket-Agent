# Visual grounding marks: implementation plan

Use the [grounding client tests](../../tests/test_grounding_client.py) to exercise candidate conversion and provider failure. Consult the [MCP guide](../../docs/agentic-mcp.md) for the startup configuration and observation fields exposed to clients.

Date: 2026-11-08. Status: implemented and verified with fake/synthetic tests, including the 2026-11-08 `holo2` amendment (see [tasks.md](tasks.md), T01–T18 and H01–H06 complete; live server/model/hardware acceptance pending). Historical pre-implementation authoring notes below are preserved as recorded on 2026-11-08.
Inputs: [spec.md](spec.md), constitution v1.0.0 and the local upgrade map.

## Technical context and constitution check

Compact MCP lives in `agent_kit/agentic_server.py`, using `PerceptionEngine`,
`Screenshot.to_norm`, `ApprovalStore` and the common MCP startup in
`agent_kit/mcp_server.py`. Perception uses Pillow; the documented agentic environment
is Python 3.12 with Pillow 13.0.0, RapidOCR 3.10.0 and ONNX Runtime 1.31.1. Core
Python 3.14 and Spec Kit's environment are separate. Use existing dependencies;
no model SDK, downloader, new provider or mandatory package upgrade is needed.

Constitution check: local-only configured transport; no secret/runtime-data reads;
one bounded compact feature; unchanged public action dispatch; explicit evidence
and fake tests; no retired supervision/startup-pause rules; no managed skill edits,
agent dispatch, events or implementation during this authoring task. The global
Karpathy skill is inaccessible under this session's `.codex` read restriction;
the supplied minimal-change and proportionate-verification rules are applied.

## Verified seams and reference gaps

| Existing seam | Required use |
| --- | --- |
| `OBSERVE_SCHEMA` copies the screenshot schema; `ACT_SCHEMA` limits IDs to 1..200. | Add `find` only to compact observe; strip it before calling capture-option helpers. |
| `PerceptionEngine.analyze` bounds/decodes images, strips metadata, sorts OCR marks and draws boxes. `Mark.metadata()` currently hardcodes the OCR kind. | Add explicit kind/point support and a small shared decode/render seam; preserve OCR output and detector semantics. |
| `_capture` records monotonic receipt time before OCR and caches shot/perception/time/risks/options. | Keep that timestamp through grounding; never cache `find` as a capture option. |
| `_prepare` subtracts 0.5 from OCR box centres, then calls `Screenshot.to_norm`. | Branch only target resolution by kind; visual pixel indices go directly to `to_norm`. |
| `_act` consumes approval, recaptures, checks original source bytes and binds input to the new observation. | Reuse it, including post-action observation and uncertain-outcome rules. |
| `ApprovalStore` hashes canonical JSON; CLI `show` prints its `action` and `reasons` with escaped JSON. | Add bound review data to the action; prove existing CLI displays it before considering any CLI code change. |

The read-only staging reference already has strict family parsing, bounded response
size, loopback validation, no-proxy/no-redirect transport and injectable I/O. The
snapshot read during authoring is not final: it lacks the 200-character bound,
bounded configuration timeout, whole-request deadline and Pillow Holo resize; its
point retains a truncated `raw_reply`. It describes whole-frame inputs only.
Reconcile the final revision and license notice before porting, remove raw-reply
retention, and define "original" as the supplied screenshot, including a crop.
Do not copy staging files during these Spec Kit stages.

## Planned files

| File | Planned change |
| --- | --- |
| `agent_kit/grounding_client.py` (new) | Reviewed client port: config validation, sanitized errors, pure family parser, safe local transport, deadlines, PNG preparation and Holo resize. |
| `agent_kit/grounding-NOTICE.md` (new) | Preserve the finalized port's required copyright/license attribution; do not invent a notice from the module comment alone. |
| `agent_kit/perception.py` | Explicit mark kinds, visual point validation/overlay, reusable bounded source decoding, preserved OCR risk inputs. |
| `agent_kit/agentic_server.py` | Optional observe find, injected client, partial grounding result, deadline/cache handling, kind-aware target resolution and bound approval review data. |
| `agent_kit/mcp_server.py` | Four local startup settings and compact-only dependency wiring; no eager network or model load. |
| `agent_kit/action_safety.py` | Change only if tests prove the existing JSON review cannot display required fields; keep storage/lifecycle intact. |
| `docs/agentic-mcp.md` | Operator configuration, trust/route caveat, failure/TTL behavior, Holo evaluation-only limitation and synthetic verification. |
| `tests/test_grounding_client.py` (new) | Pure request/parser/resize/transport/deadline/privacy contracts. |
| `tests/test_perception.py` | Both mark kinds, visual rendering, binding and OCR regressions. |
| `tests/test_agentic_server.py` | End-to-end fake observe/approve/act, timing, interruption and OCR preservation. |
| `tests/test_action_safety.py` | Bound visual review data, digest sensitivity and CLI display/cleanup. |
| `tests/test_mcp_v2.py` | Startup wiring and catalogue/schema compatibility with all runtime collaborators mocked. |

No changes planned to `kvm_client.py`, `observation.py`, core `kvm/`, UI, REST,
browser-use, wireless, firmware or dependency lockfiles. The existing coordinate
helper already implements the required visual pixel-centre mapping. The table is
future implementation scope; authoring changes only this feature directory and
`.specify/feature.json`.

## Data and interface design

Use a frozen explicit mark representation with a `kind` discriminator. Retain the
existing OCR construction/metadata contract (text, bbox, confidence); add validated
point/query/provenance fields for the visual variant. Reject inconsistent shapes:
an OCR mark requires its valid box/confidence, a visual mark requires an integer
point and provenance, and neither may masquerade as the other. Avoid fabricating a
zero-area/one-pixel box or confidence for a point. Keep detector output as OCR
`Detection`; grounding is a separate query-aware operation, not a replacement OCR
detector. Share bounded decoding/rendering in small private helpers as needed.

Proposed visual metadata, with synthetic values:

```json
{
  "id": 2,
  "kind": "visual_point",
  "point": [40, 20],
  "point_format": "xy_screenshot_pixel_indices",
  "label": "the settings gear",
  "label_trust": "untrusted",
  "interactive": "unknown",
  "trust": "untrusted_content",
  "labels": ["interactivity unknown", "content untrusted", "model guess"],
  "provenance": {
    "model": "synthetic-local-model",
    "model_family": "qwen3-vl",
    "endpoint": "127.0.0.1:8080"
  }
}
```

Keep observation-level `bbox_format` explicitly applicable to OCR; use
`point_format` for the new kind. Visual marks append to unchanged OCR IDs, up to
the existing total limit 200. Detect full capacity before inference. Render a
crosshair/dot and numbered badge, clipped at edges without moving the actual point.
Preserve the original `shot.data` digest independently from any PNG conversion,
smart-resize or returned overlay bytes.

With `find`, add `grounding={"status":"ok","mark_id":2}` on success or
`grounding={"status":"error","code":"grounding_timeout","message":"Local grounding timed out; OCR is available."}`
on a recoverable grounding failure. `ok=true` still describes successful OCR.
An expired result also sets `observation_actionable=false` and cannot be cached as
actionable. Omit `grounding` when `find` is absent to preserve that response shape.
The error must be visible in the returned JSON/text, not only an internal log.
Update compact instructions and the observe tool description to distinguish OCR
candidates from optional model guesses, without implying verified interactivity.

For selected visual targets, add server-generated `target_review` entries to the
canonical action, keyed by `mark_id`/`to_mark_id`. Each contains the selected ID,
kind, model/family/endpoint, exact query marked untrusted, screenshot point and
uncertainty labels. The existing `resolved_points` binds normalized geometry.
Generate this from immutable observation-local marks, never action arguments or
live configuration. CLI `show`'s escaped JSON is sufficient if the tests confirm
all required data and warnings are visible. No new database columns are needed.

## Configuration and transport

Add local startup options `--grounding-endpoint`, `--grounding-model`,
`--grounding-family` (default `qwen3-vl`) and `--grounding-timeout` (default `20`).
Endpoint plus model enable the feature; defaults alone do not. Keep explicit
partial/invalid settings as a sanitized unavailable configuration state so normal
OCR can start and `find` can explain the error. Avoid argparse `choices`/numeric
conversion that terminates the whole MCP process for grounding misconfiguration.
There are no per-call destination/model settings and no implicit provider variables.
When granular MCP is selected, do not create or use a grounding client or extend
its schema. Test startup with a fake LocalKVM client, fake approval store and fake
stdio serving function so no token/default database/connection is touched.

Validate endpoint and settings before building image-bearing requests. Normalize
`localhost` to literal IPv4; use explicit IPv6 when configured. Disable proxy use
and redirects, keep TLS verification for HTTPS, and reject URL user info, query,
fragment and wrong path. Transport accepts injected request/response handlers and
a monotonic clock/cancellation signal. Preserve the reference's 65,536-byte response
limit and 256-token, non-streaming one-completion request. Read only the limit plus
one byte; reject tool/function calls, truncated completions, duplicate JSON keys,
multiple choices/points, invalid JSON, nonfinite values and oversized responses.
Retain any supported single JSON fence/single-element Qwen wrapper only after
confirming the finalized reference's parser contract. Ignore optional Qwen labels.

Expose sanitized error categories, not exception strings from HTTP or JSON libraries.
Remove raw replies from the returned point entirely. Do not write images/replies
to disk or logs. Only the operator-reviewed query/point/provenance enters existing
approval storage. Bound and validate input image dimensions/bytes before encoding.
The server route must be operator-verified local; a hostname check cannot verify
downstream inference, telemetry or retention. Document llama.cpp `llama-server`
as an operator-run example, with no launcher, downloader or server discovery.

## Image preparation and coordinates

Validate/decode the exact screenshot with the existing Pillow limits: at most
24 MiB source bytes, maximum dimension 8192 and 16,777,216 pixels. Convert to RGB,
strip metadata, and encode a PNG from unannotated pixels. Grounding preparation
must not mutate the OCR image. Qwen retains screenshot dimensions. For Holo, define
a pure smart-resize helper returning the PNG and original/sent dimensions.

Proposed Holo evaluation defaults for lead review: factor 28, minimum area
`4 * 28 * 28 = 3,136` pixels, maximum area `1,280 * 28 * 28 = 1,003,520` pixels,
Pillow bicubic resampling. These are explicit adapter defaults, not verified
processor settings or new operator knobs. The evaluated server must use the same
space and must not further resize/pad. Confirm the limits before implementation.

Resize rule: round each original dimension to the nearest multiple of 28, ties
upward, minimum 28. If the rounded area exceeds the maximum, scale original
dimensions by `sqrt(max_area / original_area)` and floor each to a positive
multiple of 28. If below the minimum, scale by
`sqrt(min_area / original_area)` and ceil each to a multiple of 28. Recheck area,
dimension and encoded-byte bounds; an unrepresentable extreme aspect ratio is a
sanitized preparation failure, never a crop or silently oversized request. Keep
the whole image; only the small aspect-ratio rounding implied by multiples is
allowed. Examples: `200x100 -> 196x112`, `1x1 -> 56x56`.

Scale parsed model coordinates using actual sent dimensions, then round once to
original screenshot indices as FR-04 specifies. Crop offsets are not added in
the client: `Screenshot.to_norm` applies them once when resolving a mark. Verify
the spec's numeric corner examples, non-square images, one-pixel images, Qwen
0/1000, Holo fractional coordinates and invalid bounds. Visual points go directly
to `to_norm(x,y)`; only OCR boxes use the existing `-0.5` centre adjustment.

## Capture, timing and approval sequence

1. Validate `find`, copy only screenshot options, then capture through the existing
   helper. Save monotonic receipt time before OCR and keep it immutable.
2. Run ordinary OCR and derive OCR risk flags. Keep the unannotated decoded source
   for grounding preparation; if no `find`, return the existing result.
3. Check config, mark capacity, cancellation/generation and remaining lifetime.
   Do not hold `_marks_lock` across decoding, inference or transport. Recheck the
   remaining lifetime after preprocessing before sending the single request.
4. Enforce `request_deadline = min(start + configured_timeout, captured_at + 30)`.
   It is a whole-operation deadline, including connection, headers and body. The
   reference's socket timeout alone is not sufficient: implement deadline-aware
   transport cancellation/closure, including stalled reads, and test it with fake
   I/O and clocks. Do not create a persistent service, unbounded worker pool or
   orphaned inference task to simulate a timeout. Resource cleanup is required.
5. Validate/convert one point and combine marks/overlay. Check generation,
   cancellation and observation deadline again before publishing/caching. If
   processing crosses a deadline, discard the point and return the OCR fallback.
   Expiry takes precedence over request-timeout when both are reached. Control
   invalidation uses the existing fail-closed error and does not publish stale data.
6. Cache with the original receipt time and capture-only options. Reject expired
   input at `>=30` seconds, including approval creation and execution. Review and
   pre-send revalidation time must not extend that deadline; recheck before
   dispatch. The backend's own execution-observation/source-age checks still apply.
7. Resolve point/box targets and build canonical approval review data. Reuse the
   existing store and dispatch sequence. Never call grounding from `_prepare`,
   approval resubmission, pre-send recapture or automatic post-action observation.
   Changed-frame failure consumes approval; unknown input is never replayed.

Fake concurrency tests should use barriers/events with bounded joins, no actual
model worker or listening service. A Pause or cancellation delivered while the
fake inference is blocked must remain responsive and invalidate its eventual
result. An already sent request cannot guarantee erasure inside the endpoint;
local cache invalidation and operator route assurance are separate guarantees.

## Verification strategy and review gates

Each implementation slice starts with failing contract tests in the named test
files, then the smallest change that passes them. All model I/O is an injected
fake; patch accidental HTTP/DNS/socket use to fail. Mock capture, HID and startup
collaborators. Use temporary synthetic approval databases, captured CLI output,
in-memory images and fake clocks. Do not initialize real RapidOCR or a VLM.

Targeted command after implementation, using an already provisioned agentic
environment (do not install/download as a side effect):

```powershell
& .\.venv-agentic\Scripts\python.exe -B -m pytest tests/test_grounding_client.py tests/test_perception.py tests/test_agentic_server.py tests/test_action_safety.py tests/test_mcp_v2.py -q -p no:cacheprovider -k "not installed_rapidocr"
```

Exclude the existing real RapidOCR smoke test even though its image is synthetic:
this feature's acceptance requires no real model. Review the existing suite for
socket/listener tests before broadening; do not run a whole-repo/server smoke test
under the task's hard limits. Run configured Ruff checks on changed Python files
if the tool is available offline. Document missing tools separately from assertion
failures; skipped image tests do not satisfy image acceptance criteria.

Authoring environment: `.venv-agentic/Scripts/python.exe` is absent. The attempted
Python 3.14 focused pytest command exited 1 before collection with
`C:\Python314\python.exe: No module named pytest`; zero tests ran. No install was
attempted. Existing stdlib observation tests and document consistency checks can
provide limited baseline evidence; they do not implement or validate the proposed
visual-grounding behavior.

Lead review before code: confirm the Holo resize defaults and the finalized client
revision/attribution. Review the explicit timeout/capacity/partial-success defaults
and point-centre semantics with the spec. No disagreement with the lead's eight
decisions. No model-quality, real-server compatibility, retention or hardware
accuracy claim is an acceptance deliverable for v1.
