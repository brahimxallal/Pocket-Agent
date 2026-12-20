# Visual grounding marks

A returned point is a candidate bound to the image that produced it. Preserve its observation ID, crop, scale and epoch through dispatch, then obtain a fresh image to check the effect. [Current observation contract](../../docs/agentic-mcp.md) · [Grounding client](../../agent_kit/grounding_client.py)

Date: 2026-11-08. Status: implemented and verified with fake/synthetic tests, including the 2026-11-08 `holo2` amendment (see [tasks.md](tasks.md), T01–T18 and H01–H06 complete; live server/model/hardware acceptance pending). Historical authoring-stage notes below are preserved as recorded on 2026-11-08.
Feature directory: `specs/visual-grounding-marks`.

## Overview

An agent can ask compact MCP `observe` to find one described visual target while
receiving the usual fresh image, OCR marks and OCR risk flags. A configured local
grounding model may add one `visual_point` mark to that same observation. The point
is explicitly a model guess, not proof of interactivity or a safe action. The
existing mark-ID action and local approval flow remains the only dispatch path.

This specification records the lead's eight design decisions. The implementation
plan and tasks are review artifacts; authoring them does not authorize implementation,
model/server startup, real capture, HID, background services or network access.

## Basis and fixed scope

- [Constitution](../../.specify/memory/constitution.md),
  [Spec Kit workflow](../../docs/spec-kit.md), and
  [compact MCP contract](../../docs/agentic-mcp.md).
- [Upgrade map](../../docs/research/upgrade-map-2026-11-08.md), section 1 coordinate
  chain and section 2a visual grounding marks.
- Read-only, still-changing reference:
  `C:/Users/Example/herdr-work/localkvm/wt/grounding/staging/grounding/grounding_client.py`.
  Its code has not been copied. Reconcile the reviewed final revision before porting.
- Runtime placement is `agent_kit` in the agentic environment with Pillow.
  `qwen3-vl` is the default family. `holo1.5` is evaluation-only because of its
  research-only license, as directed by the lead; no model/license evaluation is
  claimed by this document.

Non-goals: visual bounding boxes, multiple candidates, automatic clicking,
automatic approval, model downloading, model evaluation against a real server,
remote fallback, retries, graphical approval UI, and changes to REST, browser-use,
granular MCP, wireless or firmware paths. OCR boxes remain supported as today.

## User scenarios

1. **P1: Find an icon.** With explicit valid local configuration, the agent calls
   `observe(find="the settings gear")`. One fresh synthetic image produces the usual
   OCR marks and at most one numbered visual point. The query, provenance and
   uncertainty labels accompany the point.
2. **P1: Review a guess.** The agent proposes a click using the visual mark ID. No
   input is sent. The local operator sees the kind, model, query and screenshot
   point in the approval CLI, then reviews the exact digest. Approved execution
   recaptures and checks the original source bytes before the existing dispatch.
3. **P1: Recover from unavailable grounding.** Disabled, invalid, unavailable or
   timed-out grounding produces a clear grounding error and zero visual marks;
   the normal OCR image, marks and risk flags are still returned. No retry occurs.
4. **P1: Expire a slow observation.** OCR, preprocessing and inference consume the
   original 30-second lifetime. Late output never renews that lifetime or permits
   input. The agent must obtain a new observation and approval after expiry.
5. **P2: Evaluate Holo on a crop.** A synthetic cropped screenshot is smart-resized
   with Pillow to multiples of 28. A fake Holo response maps through its actual
   sent-image dimensions back to the crop's screenshot pixels, then to full-screen
   normalized coordinates. No real model is needed for this contract test.

## Functional requirements

### FR-01: Compact interface and validation

Add only optional `find` to compact `observe`: a string of 1 through 200 Unicode
code points with at least one non-whitespace character. Keep the exact accepted
query as the untrusted label; do not silently truncate or rewrite it. Reject invalid
arguments before capture or transport. The tool catalogue remains exactly
`observe`, `act`, `retrieve`, `status`, `control`; `act`'s public schema is unchanged.
Omitting `find` preserves the OCR-only behavior and makes zero grounding calls.
`find` must not enter screenshot options or later recapture/post-action options.

### FR-02: One observation, zero or one visual result

Capture once and run the existing OCR workflow. Ground only a metadata-stripped PNG
derived from the unannotated pixels of that exact screenshot, never the numbered
overlay, a second capture or a separate full-screen image. Preserve observation ID,
opaque control epoch, source generation, original source-byte SHA-256, crop, scale
and dimensions. A crop is the whole supplied image to the grounding client; its
original dimensions mean screenshot dimensions, not full-capture dimensions.
No server-side resize, padding or hidden crop may alter the declared model space.

Perform at most one completion request and accept at most one finite, in-bounds
point. Empty, malformed, ambiguous, multiple-point and oversized responses yield
no visual mark. Never pick the first of several candidates. Discard a Qwen model's
optional label; only the submitted `find` text labels the mark. A Holo reply's
`click_absolute` token is parser data, never an action instruction.

### FR-03: Explicit mark kinds and bounded identity

Every mark has explicit kind `ocr_text` or `visual_point`. Keep existing OCR text,
half-open box, recognition confidence, ordering and screening semantics. A visual
mark has an integer screenshot pixel point `(x, y)`, no bounding box and no OCR-like
confidence. Its label is the query, explicitly untrusted. Include configured model
name, model family and canonical loopback endpoint host:port, and the exact labels
`interactivity unknown`, `content untrusted`, `model guess` in metadata/review text.

Visual IDs are deterministic within an observation: append the next ID after the
existing OCR IDs. Preserve the existing limit of 200 marks/IDs and all OCR results.
If 200 OCR marks already occupy the space, return `grounding_capacity_exceeded`
with no visual mark and no inference call; do not evict or relabel OCR marks.
Draw a numbered point marker distinct from OCR rectangles, clipped to the image
edges; rendering never changes the underlying point or original source-byte hash.

### FR-04: Explicit point coordinate conversion

The client validates model coordinates before any rounding. For Qwen, accept
finite numbers in the inclusive range `[0, 1000]` on each axis. For Holo, accept
finite numbers in `[0, sent_width)` and `[0, sent_height)` respectively; fractional
model coordinates are permitted. Reject booleans, strings, nonfinite values and
out-of-range coordinates. Map one axis to a screenshot pixel index by
`min(original_size - 1, floor(model_value * original_size / model_space_size + 0.5))`.
The final bound handles valid endpoint/rounding overflow only; it never repairs an
invalid model coordinate. `model_space_size` is 1000 for Qwen or the actual sent
image dimension for Holo. Result indices satisfy `0 <= x < Iw`, `0 <= y < Ih`.

For screenshot dimensions `(Iw, Ih)`, full capture `(W, H)` and crop
`(cx, cy, cw, ch)`, visual targeting uses `Screenshot.to_norm(x, y)` directly:

```text
nx = (cx + (x + 0.5) * cw / Iw) / W
ny = (cy + (y + 0.5) * ch / Ih) / H
```

The `+0.5` is the existing pixel-index-to-centre convention. Never apply OCR's
box-centre `-0.5` adjustment to a visual point. Leave OCR box-centre behavior
unchanged. A full-frame `200 x 100` image maps `(0,0)` to `(0.0025,0.005)` and
`(199,99)` to `(0.9975,0.995)`. For that image over crop `(100,200,400,200)` on
`1000 x 800`, the same points map to `(0.101,0.25125)` and `(0.499,0.49875)`.
A full-frame `1 x 1` image maps `(0,0)` to `(0.5,0.5)`. Qwen `(1000,1000)` on
`200 x 100` resolves to `(199,99)`, then follows this same pixel-centre formula.
No claim about target OS DPI, monitor calibration or physical HID accuracy follows.

### FR-05: Explicit local settings, disabled by default

The operator supplies endpoint URL and nonempty model name in local MCP startup
settings. Family defaults to `qwen3-vl`; original v1 accepted `qwen3-vl` and
evaluation-only `holo1.5`, and the 2026-11-08 amendment (H01–H06 in
[tasks.md](tasks.md)) added Apache-2.0 `holo2` (normalized integer `[0, 1000]`
coordinates on original image dimensions, no smart-resize, recommended for 4 GB
GPUs; see [docs/agentic-mcp.md](../../docs/agentic-mcp.md)). Timeout defaults to 20 seconds and must be finite,
non-boolean and `0 < timeout <= 30` seconds. No endpoint/model defaults, discovery,
environment-based remote provider selection or automatic model download exists.
With no explicit grounding settings, the feature is disabled; explicitly supplied
partial/invalid settings mean a grounding configuration error, without disabling
ordinary OCR observations. Default family/timeout values alone do not enable it.

Endpoint validation accepts only HTTP(S) `127.0.0.1`, `[::1]`, or `localhost`
(pinned to `127.0.0.1` without DNS), with exact path `/v1/chat/completions`.
Reject credentials, query, fragment, invalid ports and all other hosts. Canonical
provenance includes the effective port (80/443 if omitted). Disable system and
environment proxies and redirects. Do not add authentication or secret-reading
behavior to this feature. Tool arguments cannot change settings or destination.

### FR-06: OCR survives grounding failures

On successful capture/OCR, return its normal image, marks, binding and risk flags
even if requested grounding fails. Use a separate structured `grounding` status:
`ok` with the visual `mark_id`, or `error` with a bounded code and static recovery
message. Keep observation `ok=true` when OCR succeeded; this is partial success,
not a successful target find. Do not discard images with an MCP-wide error.

Codes distinguish `grounding_disabled`, `grounding_configuration_error`,
`grounding_unavailable`, `grounding_timeout`, `grounding_invalid_response`,
`grounding_capacity_exceeded` and `grounding_observation_expired`. Responses and
exceptions must not echo raw model replies, image bytes, request bodies or URLs
containing invalid private material. Existing capture/OCR failures and control
invalidation still fail under their current rules; grounding does not mask them.

### FR-07: Lifetime and interruptions

Record the existing monotonic capture-receipt time before OCR. The observation
deadline is that time plus 30 seconds. OCR, PNG conversion, Holo resize, request,
parsing and overlay time all count; never reset time after inference. At request
start, use at most `min(configured_timeout, remaining_observation_seconds)` as a
total inference deadline, covering connection and all response reads. Socket idle
timeouts alone are insufficient. No retries or fallback are permitted.

If the inference deadline expires first, discard any late result and return OCR
plus `grounding_timeout`; if the observation deadline is exhausted, return OCR
plus `grounding_observation_expired`. An expired observation has no visual mark,
is explicitly non-actionable and cannot create or execute an approval. Define the
boundary as elapsed time `>= 30` seconds. Ordinary timeout before expiry may leave
OCR marks actionable for the remaining lifetime, under the existing approval flow.
Approval TTL remains separate and never extends observation TTL. Recheck the
original deadline after approval consumption/recapture and before dispatch; time
spent reviewing or revalidating cannot extend it.

Pause, release, cancel and epoch/source invalidation remain effective during
inference. Do not hold the mark/control lock across model work or block priority
control handling. Discard results invalidated while in flight; never repopulate
the cache with them or reuse their approval. No input is sent by grounding itself.

### FR-08: Existing approval and dispatch path

Resolve visual mark IDs inside the existing action preparation path. Bind kind,
model name, family, endpoint host:port, query, screenshot point, uncertainty labels
and resolved normalized point into the canonical action's review data and digest.
For drags, bind both selected targets, including mixed OCR/visual endpoints.
Review text and the approval CLI must show the visual kind, model, query, point
and `model guess` warning; escape untrusted text for display.

Continue local single-use approval, expiry, exact payload match, pre-send fresh
recapture with original capture options, exact original source-byte equality,
epoch/source/crop/size checks and rebinding to the execution observation. Changed
frames consume the attempted approval and dispatch zero input. No re-grounding
occurs on approval submission, recapture or automatic post-action observation.
Keep acknowledgement distinct from application success, and never replay uncertain
input. No new raw-coordinate action argument or dispatch branch is introduced.

### FR-09: OCR risk and privacy boundaries

Run risk screening on all retained OCR marks independently of the model result.
A benign model/query label must never replace, remove or clear an OCR risk flag.
All existing truncation/source-generation warnings remain. Visual guesses add
uncertainty; absence of a risk flag never certifies content as safe.

The image goes only to the configured loopback endpoint, in memory, with no
telemetry, image/reply logging or persisted model responses. Do not expose or
retain the reference client's `raw_reply` in marks, reprs, approval payloads or
diagnostics. The required query/provenance/point may remain in the existing private
approval record under its current cleanup policy; this is not permission to log
images or responses. A loopback port does not prove the server or its downstream
services are local-only. Operator documentation must require an operator-run local
server such as llama.cpp `llama-server`, with downstream egress, telemetry and
retention verified by the operator. The feature does not start that server.

### FR-10: Pillow and Holo preparation

Port the finalized client into `agent_kit` with required attribution. Use the
agentic environment's existing Pillow dependency. Before sending a Holo image,
apply bounded Pillow smart-resize to positive multiples of 28 on each axis;
record actual source/sent sizes and scale the answer back exactly once. Do not
introduce padding or cropping. Qwen does not acquire this Holo-specific resize.
Use the existing perception image limits and metadata stripping for both families.
The plan defines deterministic resize defaults for lead review; they are an
evaluation contract, not a claim about any running model processor.

## Measurable acceptance criteria

All fixtures are synthetic images, injected OCR, fake clocks and in-memory fake
transports/clients. No acceptance check uses a real model, listening server, capture
device, HID or network. Tests must assert zero unintended transport/input calls.

| ID | Pass condition | Test files |
| --- | --- | --- |
| AC-01 | Catalogue remains five tools; only `observe.find` is added; absent `find` produces no model call; 1/200-character inputs accepted and empty/whitespace/201/non-string inputs rejected before capture. | `tests/test_agentic_server.py`, `tests/test_mcp_v2.py` |
| AC-02 | One capture supplies OCR and fake grounding; sent decoded pixels equal the unannotated screenshot (or its defined Holo resize), with matching binding/crop and original byte digest. | `tests/test_agentic_server.py`, `tests/test_grounding_client.py` |
| AC-03 | OCR metadata/order/risk flags stay intact; zero or one distinct numbered visual point includes query, provenance and all three uncertainty labels, no bbox/confidence; IDs fit 1..200, including a full-capacity failure. | `tests/test_perception.py`, `tests/test_agentic_server.py` |
| AC-04 | Exact FR-04 corner, crop and one-pixel examples pass; Qwen endpoints and Holo fractional/edge values round as specified; invalid values fail before rounding; OCR targeting is unchanged. | `tests/test_grounding_client.py`, `tests/test_agentic_server.py` |
| AC-05 | Missing/partial/invalid config returns the distinct grounding error and ordinary OCR; valid settings use default family/20 s and enforce finite timeout bounds; no eager request occurs at startup. | `tests/test_grounding_client.py`, `tests/test_agentic_server.py`, `tests/test_mcp_v2.py` |
| AC-06 | Fake transport records one loopback POST at most; remote hosts, credentials, redirects, proxies and bad paths cannot send an image; localhost canonicalizes without DNS. | `tests/test_grounding_client.py` |
| AC-07 | Timeout/unavailability/malformed/multiple/oversized replies return zero visual marks, sanitized distinct errors and preserved OCR; late results never appear in the cache; retry count is zero. | `tests/test_grounding_client.py`, `tests/test_agentic_server.py` |
| AC-08 | Fake-clock cases at 29.999/30/30.001 s demonstrate no timer reset and expiry at 30 s; a 20 s timeout after 2 s OCR leaves only 8 s; after 25 s OCR transport gets at most 5 s. | `tests/test_agentic_server.py`, `tests/test_grounding_client.py` |
| AC-09 | Pause/cancel/control change while fake inference is blocked prevents cache insertion/input and permits priority control handling; late completion cannot resurrect marks. | `tests/test_agentic_server.py` |
| AC-10 | Initial visual action sends zero input; review record and captured CLI output contain kind/model/query/point/guess labels; altering any bound visual provenance or geometry changes/rejects the approved digest. | `tests/test_action_safety.py`, `tests/test_agentic_server.py` |
| AC-11 | Approved fake input occurs once only after identical-byte recapture; changed bytes/crop/size/epoch/source and expired/reused approvals dispatch zero input; recapture/post-action paths never infer. | `tests/test_agentic_server.py`, `tests/test_action_safety.py` |
| AC-12 | Every existing pointer action supports a visual mark through existing dispatch, including mixed drag endpoints; pending/unknown acknowledgement never triggers replay and application success remains unverified. | `tests/test_agentic_server.py` |
| AC-13 | Synthetic malicious OCR retains its risk flags despite a benign grounding query/label; image/reply sentinels are absent from stdout/stderr/logs, exceptions, mark metadata and stored approvals. | `tests/test_perception.py`, `tests/test_agentic_server.py`, `tests/test_action_safety.py`, `tests/test_grounding_client.py` |
| AC-14 | Odd/asymmetric/tiny/large synthetic Holo inputs produce bounded dimensions divisible by 28, preserve the whole image, and reverse-map correctly; Qwen retains original image dimensions. | `tests/test_grounding_client.py`, `tests/test_perception.py` |
| AC-15 | Operator docs describe off-by-default setup, Holo evaluation-only licensing, local server responsibility, loopback limitation, timeout/OCR fallback and existing approval process without promising zero retention or calibrated pointer accuracy. | Review `docs/agentic-mcp.md` against FR-05 through FR-10; supporting fake tests above |

## Review defaults and questions for the lead

No disagreement with the eight supplied decisions. Explicit defaults added here
are: timeout range `(0,30]`, expiry at `>=30`, pixel-index-centre conversion,
capacity failure instead of dropping OCR, and partial-success `grounding` metadata.
The plan supplies proposed Holo resize pixel limits. Confirm those limits against
the eventual evaluation server, and identify the finalized reference revision and
its attribution notice before copying code. These are lead review points, not
permission to contact a model/server or fetch external material during authoring.
