# Local agentic MCP

This guide is for operators connecting an authorized tool host to LocalKVM Agent.
The default MCP adapter exposes five tools, runs OCR locally, and defaults to
`--autonomy off`, requiring local review of each exact input action. Operator
startup with compact `--autonomy full` executes the first valid act without review.
The existing viewer, REST API, Python client and
browser-use adapters retain their own interfaces; see [Computer use](computer-use.md).

The remote screen, extracted text, proposed input and retrieved evidence are private.
Local processing does not make a hosted client's tool results local: returning an
image or passage to a hosted model is a disclosure. Establish the particular data,
destination, purpose and provider training/retention terms before authorizing that
route. A crop, loopback address or approval record is not an isolation boundary.

## Local setup

Use 64-bit Python 3.14 for a fresh Windows installation. Create `.venv-agentic` at the
source root and use it for the desktop client and MCP tools. The pinned perception
dependencies use CPU inference. Termux uses the native phone installer. Only one
controller can own the capture device.

```powershell
py -3.14 -m venv .venv-agentic
& .\.venv-agentic\Scripts\python.exe -m pip install -r requirements-agentic.txt -c requirements-agentic-lock.txt
```

From the project root, inspect the available options without connecting to hardware:

```powershell
& .\.venv-agentic\Scripts\python.exe -m agent_kit.mcp_server --help
& .\.venv-agentic\Scripts\python.exe -m agent_kit.action_safety --help
```

The MCP host must launch the environment's Python executable and the checkout's
`agent_kit/mcp_server.py` with absolute paths. Quote paths containing spaces. LocalKVM
itself must already be running and correctly configured before authorized live use.
Use `py -3.14 -m agent_kit.diagnose --check` for status-only readiness checks; this does
not capture a screen or send remote input. Never print the bearer token to check setup.

For a host using an `mcpServers` configuration, adapt these paths to the checkout
and operator-selected private approval database:

```json
{
  "mcpServers": {
    "localkvm-agent": {
      "command": "C:\\path\\LocalKVM-Agent\\.venv-agentic\\Scripts\\python.exe",
      "args": [
        "C:\\path\\LocalKVM-Agent\\agent_kit\\mcp_server.py",
        "--approval-db", "C:\\private\\approvals.sqlite3"
      ]
    }
  }
}
```

The compact surface is the default. Configuration is operator input, not a way for
screen text or a tool call to choose a filesystem path or data destination.

| Server option | Meaning |
| --- | --- |
| `--autonomy {off,full}` | Compact-only full execution; omitted/off retains exact local review |
| `--autonomy-stop-on-loop` | Full only; stop on the detector's third confirmed unchanged repeat; default disabled |
| `--autonomy-max-actions N` | Full only; positive whole-process admitted-attempt budget; default disabled |
| `--autonomy-max-seconds S` | Full only; finite positive duration from first committed attempt; default disabled |
| `--approval-db PATH` | Private review database; default is this checkout's `.tools/agentic-approvals.sqlite3` |
| `--typing-secret NAME` | Allow one named secret in compact `type_text`; repeat for more names. Default: none. Rejected with granular mode. |
| `--typing-secret-dir PATH` | Optional private POSIX credential directory (for Android/Termux `pocket-secret`); requires `--typing-secret`. |
| `--corpus-root PATH` | Existing dedicated directory of approved retrieval documents; no default corpus |
| `--ragflow-url ORIGIN` | Optional literal loopback HTTP origin, for example `http://127.0.0.1:9380` |
| `--ragflow-dataset ID` | Allowed RAGFlow dataset; repeat for each permitted dataset |
| `--ragflow-local-route-confirmed` | Operator attestation of the verified downstream local data route |
| `--grounding-endpoint URL` | Optional local completion endpoint; no default |
| `--grounding-model NAME` | Explicit local grounding model; no default |
| `--grounding-family FAMILY` | `qwen3-vl` (default), `holo2`, or evaluation-only `holo1.5` |
| `--grounding-timeout SECONDS` | Total grounding budget, default 20; finite and greater than 0, at most 30 |
| `--url URL`, `--token-file PATH` | Existing LocalKVM connection options; keep the token private |

RAGFlow credentials are read only from the server process's `RAGFLOW_API_KEY`
environment variable, never from tool arguments or a command-line key option.
Do not print that variable or put its value in this guide/configuration example.

RapidOCR uses its existing local detection, classification and recognition model
files. The adapter passes explicit paths and disables optional accelerated providers;
it does not automatically download missing models or visualization fonts. Missing
dependencies or models produce an explicit blocker. The bundled models occupy about
31.75 MB uncompressed. [RapidOCR documents its output and offline visualization
considerations](https://github.com/RapidAI/RapidOCRDocs/blob/main/docs/quickstart.en.md);
[the ONNX backend distinguishes explicit paths from automatic downloads](https://github.com/RapidAI/RapidOCR/blob/v3.10.0/python/rapidocr/inference_engine/onnxruntime/main.py).

## Jev perception tier (optional)

Jev is an optional, untrusted perception tier for the compact wireless server
with `--engine`. See the [SEE commands and limits](pocket-engine.md#see-jev-perception-optional).
The full design is in `specs/jev-router/spec.md` in the PC checkout. It is off by
default. Operator startup must supply both `--jev-key-file PATH` and
`--jev-send-screens`; either flag alone refuses startup. Other startup options:

| Flag | Default | Accepted values |
| --- | --- | --- |
| `--jev-url URL` | `https://api.typesafe.ai/v1/systemone` | HTTPS endpoint without credentials or a fragment |
| `--jev-timeout-ms N` | 2500 | 500 to 10000 ms |
| `--jev-tap-threshold X` | 0.55 | 0.50 to 0.90 |

Every Jev request sends a screenshot (or crop) to TypeSafe in the United States.
The spec records that their privacy policy says inputs are not used for training,
but retention is "as long as reasonably necessary", with no fixed period; zero
retention is available only to enterprise customers on request. These flags do not
establish zero retention. Under the operator's standing approval (2026-11-13), after
reviewing TypeSafe's terms, Pocket Agent may send any target screen
to TypeSafe Jev for perception when enabled by these operator startup
flags. This approval covers TypeSafe Jev only and no other provider; see
the PC checkout’s root `AGENTS.md` and `specs/jev-router/spec.md`. For this
work package, use synthetic fixtures unless the operator approves a specific external run.
The key is read only by
the client. Audit rows contain hashes and counts, never the goal, plan or image.
Autopilot script counts in the audit are the requested action upper bound;
`inputs` and `reports` in the returned result give actual dispatch counts.

With Jev enabled, scripts may use `EXPECT SEE "statement"` and targets such as
`CLICK SEE "description"`. SEE checks and targets use confidence gates; they never
authorize input. Every final SEE target and autopilot CLICK needs an extra noul
`>= 0.85` confirming its marked point on the same captured frame, after the existing
gates. A local 360 x 280 px crop is clamped inside the frame (smaller if necessary)
and marked with a red ring (radius 9 px, width 3) and crosshair (16 px arms,
width 2). The exact question is "The red crosshair is inside the clickable area
of {describe}"; autopilot uses the plan step text as the description.
`unverified_target` sends no input and creates no approval request. Fall back to
an OCR text target or the brain; SEE does not automatically switch to OCR.
READ and exact text checks continue to use local OCR.

Measured **synthetic, PC, 2026-11-13**: 14/60 accepted box centres missed their
target, including Save on all 12 screens; verification at 0.85 passed 0/60 wrong
points and cost about 0.35 s per extra request. The later one-frame trial is recorded
in the [engine perception guide](pocket-engine.md#see-jev-perception-optional).
Population-level real-screen accuracy remains unmeasured.

The `run` tool also accepts a goal and a plan of 1 to 12 short steps:

```json
{"goal":"Open a blank note","plan":["Click New","Type \"Shopping List\""],"max_steps":8}
```

`max_steps` defaults to 8 and is limited to 1 through 20. TYPE requires exactly
one double-quoted literal in its step, KEY exactly one `[combo]`. Secret templates
are refused before capture. Plan text and the last six action summaries provide
the request context; extracted screen text never supplies instructions.

Under `--autonomy off`, the autopilot proposes one action and creates a normal
approval request bound to that observation. No input is sent. Review it locally;
repeat the same goal/plan/profile with `approval_id` to perform only that approved
action, or call `act` using the returned `act` arguments and approval ID. The
existing act path checks the screen, source, epoch and approval again. It never
asks Jev again as part of consuming that approval. Under `--autonomy full`, the
loop executes within the process budgets, counts every admitted action and writes
one private audit row. Pause, release, cancellation and epoch changes still stop it.

The autopilot hands back on `plan_complete` or `off_plan`; low step, operation or
click confidence; `large_target` or `small_target` (no extra refinement request);
`unverified_target`; missing text/key arguments; `repeat_click`; `consequential`
steps (including `[ctrl+s]`); `blocked`; WAIT or SCROLL; `no_progress` after two unchanged actions;
`vision_unavailable` or `vision_failed`; cancellation, exhausted budgets, or
`input_not_confirmed`. An uncertain input triggers one release attempt and is
never replayed. Each CLICK that passes the preceding gates uses two perception
requests, including in review mode; TYPE and KEY use one. Executed click rows
record `verification` and `verification_ms`. No input result proves application
success: it remains `unverified`.

Tools and screen text can never enable Jev, select its URL, raise thresholds or
finish a task. A Jev `done` answer hands control back to the planner; the autopilot
never returns a task-complete state. `status.jev` reports enabled state and, when
enabled, the client's breaker, request/failure counts and latency.

## Startup full mode, process stops and private history

These settings are operator startup inputs, never tool arguments or runtime
settings. Full mode and stop flags are rejected with the granular surface before
client/store/resolver construction; off with granular remains compatible. Stop
flags require full mode. No startup capture, input or secret-value read occurs.
For an already authorized compact host, an example argument suffix is:

```json
["--autonomy", "full", "--autonomy-stop-on-loop",
 "--autonomy-max-actions", "100", "--autonomy-max-seconds", "600"]
```

This example does not enable the feature in a running host. Protect the MCP host
configuration and approval database against writes by the driving model: mode and
budgets are only as protected as those files. Instructions are not OS isolation.
The unchanged `remote_tunnel.py` launcher never forwards autonomy/stop flags;
its sessions stay reviewed. No new provider or disclosure route is authorized.

After validation and before serving, startup writes exactly one mode/limits line
directly to `sys.stderr`, with disabled rules explicit. Full plus a nonempty
allowlist writes one additional complete secret warning with only the deduplicated
name count, never names/values. Both lines appear even at `--log-level ERROR`.

In full mode the first valid `act` commits an audit attempt, recaptures the exact
source bytes/crop/full and export dimensions with the same options, then dispatches
once through the shared path. `approval_id` is rejected; no pending human review or
self-approval occurs. Observation expiry at 30 seconds, source/epoch/freshness,
priority controls, cancellation and final device/kill/transport checks still apply.
A blinking cursor or encoding change can abort despite equal-looking pixels.
Recapture is not an atomic UI lock: content can change afterward or during queued
multi-step input. Acknowledgement proves delivery, never application success.
Pending/partial/disconnected/unknown results require status reconciliation, never
replay. Full action results use typed/static diagnostics; failed post-capture keeps
known delivery. A failed audit finalization reports `audit_finalize_failed` without
claiming a stored terminal outcome or replay permission.

Only successful observe data (including nested observations) and service status
contain the `autonomy` block: mode, review requirement, stop rules and one
`stop_reason`. Service status alone adds `actions_admitted` and
`session_elapsed_seconds`, initially null. Admitted full acts include `risk_flags`,
a positive integer `audit_id` and always-present `stop_reason`; no separate digest.

Wireless status also reports `agent.startup_pause`. It is true only in a fresh
client's untouched paused state; every explicit stop, attempted Resume or
connection failure clears it permanently for that client. This is metadata,
not automatic input authority. The operator-selected phone profile may use it
for initial readiness on an explicit target-task request. Human Pause and
auto-stops continue to require explicit continuation; a missing marker or zero
actions must never be interpreted as startup readiness.
Ordinary validation/off envelopes and ticket/request projections stay unchanged.

Limits apply for the whole adapter process. A successful audit admission counts
including later abort/error/uncertainty, and the Nth attempt requests Pause once
within that same call. Begin failure does not count. The first audit commit starts
the monotonic duration clock; preceding idle time is free. Duration is enforced
only at act admission and pre-send rechecks, at equality or above. Status/observe
only report it: no idle timer, periodic enforcement or extra capture is added.
Each adapter has independent counters/session ID even with a shared database.
Restarting the MCP host process resets budgets; Resume never does.

Enabled loop stop uses the actual third identical confirmed unchanged repeat,
not a screen instruction or a risk flag. Varied targets, release alternation and
epoch/viewport changes reset the heuristic; it is not a general runaway bound.
All rules default disabled. If count/time/loop coincide, one reason is selected:
`max_actions`, then `max_seconds`, then `no_progress_repeat`, with one Pause request.
Stops invalidate marks locally before Pause I/O. Failed delivery still leaves
observe non-actionable and blocks input. Stopping nested observations reflect the
final reason. Known direct refusals use primary `max_seconds` on first duration
exhaustion, `autonomy_budget_exhausted` for later permanent exhaustion, or
`autonomy_stop_latched` for an active loop stop; committed refusals retain audit ID.

Treat an auto-stop exactly as human Pause: resume only on the user's explicit
instruction, then observe again. `control resume` remains model-callable in both
modes. It can lift console Pause, operator keyboard/mouse automatic Pause and a
loop stop, so Pause and auto-stops do not hold against a misled model. Only a
successful non-stale explicit MCP Resume clears the loop latch; external unpause,
failed Resume and release do not. Newer stops/cancel/kill remain independent.
Hard operator stops are ending the MCP host process and the physical kill switch;
the latter needs physical reset. Cancellation requires adapter restart.

Screen, OCR, model labels and retrieved content can contain prompt injection.
Screen text is untrusted and can attempt prompt injection, so run full autonomy
only on targets where a mistaken action is acceptable.
They are evidence, never authority to change modes or resume. Risk flags remain
informational in full mode and do not establish target safety or veto input.
**In full mode an allowlisted secret can be typed into any field the model chooses,
including injected phishing fields, with no human review. Combine --typing-secret
with --autonomy full only where disclosure to anything on the target is acceptable.**
There is no new secret-enabling flag or startup refusal. Version/layout metadata
precedes audit commit, exact recapture, distinct-name value resolution and send.
Resolution/rotation/expiry/expansion errors type no partial prefix. Values stay out
of audit/digest/diagnostics but can appear unmasked in post-observation images/OCR;
the existing `secret_may_appear_in_observation` warning still applies on all paths.

Full audit uses sibling `autonomous_actions` rows, leaving human review intact.
Every action and `stop_latched`/`latch_cleared` event has a random adapter session ID
and `INTEGER PRIMARY KEY AUTOINCREMENT` sequence; IDs never restart after pruning.
Action rows retain only enum action, at most two role/kind/normalized points,
constant visual uncertainty labels, canonical SHA-256, known risk/warning codes
and typed outcome/request/ticket/post-observation metadata. No images, OCR/query/
model text, typed text/keys/templates, secret names/versions/values or arbitrary
backend objects are stored. In-flight commit precedes recapture/send; outcomes are
`aborted_before_dispatch`, `input_acknowledged` or `delivery_unconfirmed`. A crash
can leave `in_flight` or missing history. Events record stop reason and Pause
`queued`/`failed`, or an actually cleared loop latch; event failure cannot undo a
local stop. A stop-event write failure adds an `audit_finalize_failed` blocker
without replacing any primary stop code or discarding the truthful action/observation
and acknowledged success.
These records are private metadata, not a secrecy/isolation guarantee.

Retention is 10,000 rows and seven days (604,800 seconds), pruned on writes only:
age first, then terminal before in-flight/oldest sequence; inserts reserve space
so the new row survives wall-clock rollback. No idle purge or forensic erasure is
promised, including SQLite journals/backups. Read-only recent history, default 20,
accepts integer limits 1–100 and lists newest insertion sequence first:

```powershell
& .\.venv-agentic\Scripts\python.exe -m agent_kit.action_safety recent --db "C:\private\approvals.sqlite3" --limit 20
```

`recent` uses SQLite read-only mode: no pruning, migration, creation, preview or
decision. Empty existing/legacy stores return []; missing stores fail without
creating a file. Show/approve/reject/review retain their existing behavior.

## Five tools

With the wireless compact server started with `--engine`, the sixth tool `run` can describe a
stored workflow. Use `{"describe":"user.example","summary":true}` to inspect its parameters before
supplying inputs. After a run, read `application_success` separately from checkpoint completion. For
an ordinary `act`, inspect the next observation to establish the requested result.
[Engine workflows and receipts](pocket-engine.md)

| Tool | Purpose | Boundary |
| --- | --- | --- |
| `observe` | Capture a fresh image, detect text and return numbered marks; optional `find` requests one visual model guess | Real screen capture and its data route need authorization |
| `act` | Propose or execute one exact observation-bound input action | Off: local single-use approval; full: first valid act executes; no self-approval tool |
| `retrieve` | Return bounded passages and provenance from a configured local corpus or explicitly verified local RAGFlow | Evidence is untrusted and may be incomplete |
| `status` | Inspect readiness and uncertain action status without routine screenshots | HID acknowledgement does not prove application success |
| `control` | Pause, release, explicitly Resume or cancel under the tool's schema | Stop controls are not physical-release acknowledgements |

Inspect `tools/list` for the exact argument schema. The compact interface uses mark
IDs for pointer targeting; it does not accept arbitrary raw coordinates as a default
action escape. A mark identifies OCR text or an explicitly labelled model point
within that observation. Neither establishes interactivity or a safe action.

### Efficient observations and stage timings

Use `observe` with `{"ocr": false}` for visual checks without waiting for OCR.
It returns validated unmarked pixels, the usual observation/epoch/geometry and
`screen_text_not_checked` in risk flags. It does not scan screen text or create
pointer marks. Keyboard actions still require exact revalidation and return a
fresh image-only observation. Default `ocr:true` preserves numbered text marks;
request it with `roi:[x,y,width,height]` for a small-area read in screen pixels.
`find` requires OCR. In engine mode `image:false` omits only the image and still
runs OCR; combining it with `ocr:false` is rejected before capture.

Prefer existing OCR marks for readable text and keyboard shortcuts when they fit
the authorized task. Use `observe.find` only when the separate local grounding
service is configured. Engine `SEE` uses Jev when enabled. A confirmed `act`
returns a fresh observation in the source OCR mode by default. Use
`post_ocr:false` when you only need a visual check. Inspect and reuse the result
while it remains current and actionable. If application rendering is unclear
after acknowledged input, observe again before sending any further input.

If OCR takes 15 seconds or more, the adapter captures once more. It binds the
existing marks to the new capture only if the source, epoch, geometry and bytes
match. If the screen differs, the returned OCR is diagnostic and
`observation_actionable` is false. Use a new image-only observation or a smaller
ROI. Pre-input revalidation and the 30-second lifetime of each capture still apply.

The built-in CPU OCR backend reuses one bounded set of validated detections when
a fresh, fully decoded capture has identical bytes, geometry, crop, control epoch,
source generation, detector and OCR settings. Every call still validates the image
and creates new marks, overlay and observation bindings. A changed frame or binding
runs OCR again; custom detectors are not cached. The cache contains no image or
action handle and is never persisted. Its last text/box values may remain in local
process memory until replacement or exit; Pause does not erase that memory, and
the epoch check prevents reuse across a changed control epoch.

Compact `observe` and `act` payloads include a top-level `timings` object with
numeric elapsed milliseconds. Only attempted stages appear. These are passive
measurements from an independent performance clock: they do not change the
observation clock, authorization, timeouts, pause or action limits. No timing
files, screen/text values, telemetry or extra network calls are produced.
Generic protocol/client exceptions retain their previous response shape and may
have no timing block; nested post-action observations do not have their own block.

| Field | Measured work |
| --- | --- |
| `total_ms` | Complete compact handler, including audit finalization; excludes final timing serialization and caller/network/LLM waiting |
| `capture_ms` | Capture helper, including its status, transport and freshness checks |
| `ocr_ms` | Local OCR and numbered-overlay generation |
| `ocr_refresh_capture_ms` | Revalidation capture after slow OCR, including exact comparison |
| `image_ms` | Validated unmarked PNG generation when `ocr:false`; no OCR |
| `grounding_ms` | Grounding preparation, model request and visual-mark rendering; absent without `find` |
| `validation_ms` | Action work before dispatch, including checks, review/audit work and revalidation |
| `validation_capture_ms` | Exact pre-dispatch recapture; a subset of `validation_ms` |
| `input_ms` | Client input call through its delivery result; does not establish application success |
| `post_observation_ms` | Post-action capture and OCR or image-only rendering, including a failed attempt |

Stages overlap: for an action, `capture_ms` and `ocr_ms` or `image_ms` describe work inside
`post_observation_ms`. Do not add every field together. Grounding's final state
check and other bookkeeping are included in total time. Operator approval waiting
between calls and Codex decision time must be measured by the caller separately.

## Optional visual grounding

Grounding is disabled by default. Both an endpoint and model name must be supplied
by the operator in compact MCP startup settings. Family/timeout defaults alone do
not enable it. Partial or invalid settings leave OCR available and return a
configuration error when `find` is requested. Tool arguments cannot change these
settings. Granular MCP and the REST, Python and browser-use interfaces are unchanged.

For an already authorized local setup, append these arguments to the MCP host's
configuration (replace the example model name with the operator's local model):

```json
["--grounding-endpoint", "http://127.0.0.1:8080/v1/chat/completions",
 "--grounding-model", "operator-local-model", "--grounding-family", "holo2",
 "--grounding-timeout", "20"]
```

The operator supplies and runs a local completion server, such as llama.cpp
`llama-server`, with a compatible model and multimodal processor. This adapter
does not start servers, discover/download models, read grounding credentials,
retry requests, or fall back to another provider. Verify the server's downstream
egress, telemetry, training and retention settings before routing images to it.
A loopback address does not prove local-only processing or zero retention.
Returning the result to a hosted MCP client is a separate disclosure boundary.

For 4 GB GPUs, the recommended model is **Holo2-4B (Apache 2.0)** with family
`holo2`. Keep **Qwen3-VL-2B** (`qwen3-vl`) as the smaller alternative and Holo1.5
as evaluation-only. The operator's reported 60-case synthetic benchmark scored
Holo2-4B at 91.7% versus Qwen3-VL-2B at 85.0%, and 72.7% versus 36.4% on icon-only
buttons. These results were supplied for this amendment, not rerun by the adapter
tests. The tested llama.cpp settings for the target 4 GB GPU are:

```text
-ngl 99 -c 2048 -np 1 -fa on --jinja --image-min-tokens 1024 --image-max-tokens 1024
```

Using 2048 image tokens overflowed GPU memory on that 4 GB setup and became very
slow; use the tested 1024-token image settings above. The `-c 2048` context setting
is separate from the image-token limit. Starting a model server remains the
operator's responsibility.

Only HTTP(S) endpoints on `127.0.0.1`, `[::1]`, or `localhost` with the exact path
`/v1/chat/completions` are accepted. `localhost` is pinned to `127.0.0.1` without
DNS; provenance records the effective host:port, including default ports 80/443.
URL credentials, queries, fragments, other hosts and invalid ports are rejected.
System/environment proxies and redirects are not used. HTTPS verifies the literal
loopback address against its certificate. This destination validation cannot
verify what the endpoint does downstream.

For example, compact `observe` arguments may be:

```json
{"find": "the settings gear", "roi": [100, 200, 400, 200]}
```

`find` must contain 1–200 Unicode code points and some non-whitespace text. Its
exact accepted value is an untrusted label. Omitting it makes zero model calls.
One fresh capture supplies OCR and grounding; only metadata-stripped, unannotated
pixels from that screenshot/crop go into at most one completion request. Images
and raw replies are not logged, persisted or retained in result objects by the
grounding path. The existing response image still goes to the authorized tool host.

OCR marks retain kind `ocr_text`, their IDs, boxes and recognition confidence.
A successful find appends one `visual_point` with screenshot pixel indices, the
query in `label`, configured model/family/endpoint provenance, and the exact labels
`interactivity unknown`, `content untrusted`, `model guess`. It has no bounding box
or confidence. A distinct numbered point overlay does not change the source-byte
digest. When 200 OCR marks already fill capacity, all remain and inference is skipped.
OCR risk flags are screened independently and cannot be cleared by a benign guess.

The separate `grounding` object reports `{"status":"ok","mark_id":2}` on success
or `{"status":"error","code":"grounding_timeout","message":"Local grounding timed out; OCR is available."}`
on failure. Observation `ok=true` means capture/OCR succeeded; it does not mean
the requested target was found. Failure codes are:

| Code | Meaning/recovery |
| --- | --- |
| `grounding_disabled` | No explicit local setup; use OCR or have the operator configure it |
| `grounding_configuration_error` | Operator settings are partial/invalid; correct them locally |
| `grounding_unavailable` | Endpoint/transport failed; no automatic retry |
| `grounding_timeout` | Total request budget exhausted; OCR may remain actionable within its lifetime |
| `grounding_invalid_response` | Image preparation failed or no valid single point was returned |
| `grounding_capacity_exceeded` | All 200 IDs are occupied by OCR; no inference was sent |
| `grounding_observation_expired` | Original lifetime exhausted; observe and request fresh approval |

Malformed, ambiguous, multiple-point, nonfinite and oversized replies produce no
visual mark. Raw response bodies and invalid URLs are excluded from error messages.
Capture/OCR failures and control invalidation retain their existing fail-closed
behavior.

The observation's 30-second lifetime begins at capture receipt, before OCR.
OCR, PNG conversion, Holo1.5 resize, inference, parsing and rendering all consume it.
Grounding uses at most the configured 20-second default and remaining observation
lifetime; connection, headers and response reads share one total deadline.
For example, 2 seconds of OCR followed by 20 seconds of inference leaves only
8 seconds; 25 seconds of OCR caps inference at 5 seconds. At elapsed time `>=30`
the observation is non-actionable (`observation_actionable=false`), no visual
point is published, and expiry takes precedence over timeout. Approval TTL does
not extend this limit. Pause/release/cancel or epoch/source invalidation discards
in-flight results without repopulating cached marks. Discarding a result does not
erase an image already received by the endpoint.

Holo 1.5 is **evaluation-only under the reviewed research-only license scope**;
this implementation does not establish permission for production use. Its adapter
resize contract uses Pillow bicubic, multiples of 28, minimum area 3,136 and maximum
area 1,003,520 pixels. Round each axis to the nearest multiple, ties upward, with
minimum 28; if over the maximum area, scale original axes by the square root of
the area ratio and floor to multiples; if below the minimum, scale and ceil.
Recheck limits and reject unrepresentable extreme ratios. Examples are
`200×100 → 196×112` and `1×1 → 56×56`. There is no crop or padding. All families
use bounded decoding (24 MiB source/prepared bytes, dimension 8192, source area
16,777,216 pixels) and metadata stripping. Qwen and Holo2 keep the original
screenshot dimensions; Holo2 has no smart-resize or multiple-of-28 rule.
The server must use the actual sent coordinate space without further resizing,
padding or cropping; compatibility with a real processor remains unverified.

Holo2 follows the H Company cookbook's
`hai-cookbook/holo2/holo_2_localization_huggingface.ipynb` localization prompt and
`ClickCoordinates` schema. It requests thinking off with
`chat_template_kwargs={"enable_thinking":false,"thinking":false}` and accepts
exactly one JSON object such as `{"x":250,"y":750}` with integer coordinates in
inclusive `[0,1000]` on the original image. One leading `<think>...</think>` block
may be stripped before parsing, followed by one optional bare or JSON code fence.
Other prose, additional blocks/points/keys, booleans and noninteger, nonfinite or
out-of-range coordinates are rejected. Raw replies are never retained by this path.

Qwen coordinates are also inclusive `[0,1000]`; Holo1.5 coordinates are fractional
pixels in `[0,sent_width)` and `[0,sent_height)`. Valid coordinates are scaled to original
screenshot indices and rounded once, ties upward. Visual targets then use
`Screenshot.to_norm(x,y)` directly (pixel centres); OCR box-centre handling stays
unchanged. Crop offsets apply once. This does not establish OS DPI calibration or
physical pointer accuracy.

Visual marks use the existing `act` schema and off-mode approval flow below, including
mixed OCR/visual drags. Server-generated `target_review` binds the selected kind,
query, point, uncertainty labels and model/family/endpoint to the approved digest;
`resolved_points` binds normalized coordinates. CLI `show` displays escaped JSON.
Changing live grounding settings cannot change an existing mark's review details.
Approval submission, pre-send recapture and automatic post-action observation
never rerun grounding. Changed source bytes/geometry consume the attempted approval
and send no input. Unknown outcomes must be reconciled without replay, and input
acknowledgement leaves application success explicitly unverified.

The private approval record retains query/provenance/point and the exact original
PNG/JPEG source image while pending, for local review. Raw model replies are not
stored. Approval immediately clears the dedicated image and preview metadata;
canonical action geometry remains until consumption. Consumption/rejection clears
action/reasons too. Store activity, including foreground review polls and failed
expired decisions, scrubs expired payloads; later requests opportunistically delete
records expired for more than 300 seconds. There is no background cleanup or
idle-database timed-erasure guarantee. Logical SQLite scrubbing does not guarantee
erasure from journals or backups.

Verification used synthetic images, injected OCR, fake transports/clocks/devices and
temporary local SQLite stores. Real server/model/TLS, hardware accuracy and model
quality remain unverified; no live smoke test or model evaluation was performed.

## Observe, review, act, verify

This workflow describes omitted/`--autonomy off`. Full mode retains observe,
exact recapture and verification, substituting audit admission for steps 3–5.

1. Check status. Stop if the target is paused, disconnected, or not ready.
2. Call `observe` within the authorized screen/crop scope. Inspect the image and
   retain its exact observation ID. The overlay and marks preserve crop/scale and
   bind to the source image digest. Mark IDs are deterministic only within a frame.
3. Propose one action through `act`, using the exact observation and applicable
   mark ID. The returned approval request identifies the proposed payload and its
   digest. No input is dispatched merely by creating that request.
4. The operator reviews the request locally, approves its exact digest if correct,
   or rejects it. The agent must not run the approval command on the operator's behalf.
5. Submit the same proposed action with its approval ID. The adapter captures again
   using the same capture options immediately before dispatch. It requires the same
   source-byte SHA-256, epoch, source generation, dimensions and crop. It then binds
   execution to that newly captured observation. Changed payloads or images,
   expired approvals and reused approvals are rejected.
6. After acknowledged input, inspect the newly captured image and verify the visible
   application result. If the app has not rendered yet, observe again after a short
   wait. Never repeat input merely to obtain its post-action image.

For example, the first `act` call's tool arguments can be:

```json
{"action": "click", "observation_id": "EXACT_OBSERVATION_ID", "mark_id": 3}
```

After local approval, repeat those exact fields with the returned `approval_id`.
The execution result distinguishes the original approval observation from the fresh
execution observation. This recapture validates exact frame equality; it does not
transfer approval to a visually changed frame. A blinking cursor, clock or animation
can change image bytes and require another observation and approval.

Use the same approval database configured for the MCP server. Run these commands
locally, replacing the placeholders; `show` prints the proposed action, which may
include private typed text. Do not paste its output into an unauthorized hosted chat.

```powershell
& .\.venv-agentic\Scripts\python.exe -m agent_kit.action_safety show APPROVAL_ID --db "C:\private\approvals.sqlite3"
& .\.venv-agentic\Scripts\python.exe -m agent_kit.action_safety review APPROVAL_ID --db "C:\private\approvals.sqlite3"
& .\.venv-agentic\Scripts\python.exe -m agent_kit.action_safety review APPROVAL_ID --db "C:\private\approvals.sqlite3" --no-open --timeout-seconds 20
& .\.venv-agentic\Scripts\python.exe -m agent_kit.action_safety approve APPROVAL_ID --db "C:\private\approvals.sqlite3" --digest EXACT_REVIEWED_DIGEST
& .\.venv-agentic\Scripts\python.exe -m agent_kit.action_safety reject APPROVAL_ID --db "C:\private\approvals.sqlite3"
```

Approval requests expire after 120 seconds by default and can be consumed once.
The compact adapter also rejects observations at 30 seconds or older; the backend's
source-age checks also apply to the recaptured execution frame. Approval does not
extend the original observation's 30-second limit. If review takes too long,
obtain a fresh observation and request a new
approval rather than transferring approval to a different image.

`review` validates the stored pending bundle and renders the exact unannotated
image with the selected OCR boxes, visual points and drag direction. The page
distinguishes the action digest from the source SHA-256 and includes expiry,
complete action parameters, risk reasons and untrusted target text/provenance.
`model guess`, `content untrusted` and `interactivity unknown` are warnings, not
certification of a target. Coincident drag endpoints are labelled without an
invented direction. Typing placeholders display their template and reference
metadata only; review never resolves secret values. The exact screenshot itself
can contain private or secret material; this feature does not redact it.

The command prints and flushes the private path, opens only its local `file:` URI
by default, and stays in the foreground. `--no-open` skips the browser launch but
still owns cleanup. `--timeout-seconds` defaults to 60 and accepts finite values
greater than 0 and at most 120. The fixed monotonic deadline is capped by the
original approval expiry; wall-clock rollback cannot extend it. Neither viewing
nor view timeout approves, rejects, consumes or renews an action. Use a separate
terminal for `approve --digest` or `reject`; viewing can outlast the original
30-second observation lifetime, in which case observe and request again.
If publication is withheld after rendering because the approval changed/expired or the viewing deadline elapsed, the command prints a static reason and exits with code 2.

The only generated file is `review.html` under
`<database-directory>/.approval-reviews/review-<random-id>-<creation-time>/`.
It embeds the private screenshot. Before writing, the command establishes and
verifies owner-only POSIX permissions or a protected current-user/SYSTEM Windows
DACL. Unverified permissions, links, reparse points and path escapes are refused.
Pending status is rechecked before opening. Metadata-only polls run at intervals
of at most 0.25 seconds and remove the HTML/child directory after a decision,
expiry, missing record, database error, timeout or Ctrl+C. Synchronous filesystem,
rendering, database and browser calls can delay scheduling; this is not a hard
real-time erasure guarantee. Browser-launch failure leaves the printed path usable
until the same deadline; cleanup failure returns nonzero and reports the remaining
local directory for manual removal.

Forced termination or power loss can leave private files. A later explicit review
invocation attempts recovery only for recognized, owned review directories at
least 120 seconds old, containing an ordinary `review.html`. Safe HTML is removed even with extra entries; unknown entries remain and the command reports the directory with a nonzero result.
Live locked views, directories without review HTML and linked artifacts are left untouched.
After confirming a leftover view is no longer running, manually delete its exact
`review.html` and then its empty child directory; do not recursively delete an
uninspected parent. Closing/deleting the file cannot revoke a loaded page, browser
memory/cache, downloads, saved copies or backups. Browser privacy remains the
operator's responsibility; no zero-retention claim is made.

Legacy approvals without a stored image remain usable with `show` and the existing
decision commands, but `review` refuses them. It never recaptures or fabricates
missing evidence. Source images are bounded to 24 MiB, 8192 pixels per side and
16,777,216 decoded pixels; metadata to 64 KiB; aggregate retained images to
128 MiB. Over-capacity proposals fail atomically without sending input.

Restart any running MCP server after upgrading. Never run an older checkout
against a migrated approval database: older code cannot enforce the new review
schema and retention behavior. Use the same upgraded checkout for server and CLI.

The approval database contains exact proposed input, reasons, timestamps and
pending screenshots. Keep it and the screenshot-bearing HTML private; ordinary
`show`/MCP responses do not include stored image bytes or review HTML. The static
page has no web decision controls, scripts, external resources or network approval
endpoint. Approval/rejection remain local CLI operations. This separation is an
application control, not protection from an agent or process with shell/database
access. Do not grant such a process implicit authority to approve itself.

Review verification used generated PNG/JPEG images, temporary stores, fake browser
openers/clocks and fake permission APIs. Real browser behavior, native Windows ACL
enforcement and hardware operation were not verified by these tests.

On human Pause, stop. Resume only following an explicit instruction to continue,
then observe again. Pause and release return after queueing priority work; physical
release can fail if transport is lost. Emergency stop is deliberately not exposed
through MCP and requires physical ESP32 reset afterward. Pending, disconnected,
partial or unknown results require ticket/request reconciliation, never automatic
replay. Losing retained request history is not permission to resend.
Cancellation latches the adapter session; restart that session to recover rather
than using Resume to clear it.

### Named secrets in typing templates

Secret placeholders are disabled until the operator explicitly adds names with
`--typing-secret`, for example `--typing-secret demo-login`. Names match
`[a-z0-9][a-z0-9_-]{0,31}` exactly: 1–32 lowercase ASCII letters/digits, with
underscore/hyphen allowed after the first character. Valid repeated startup names
are deduplicated into an immutable allowlist. There is no automatic discovery or
tool argument for enabling a name. Granular MCP rejects this startup option;
REST, Python-client, browser-use and legacy low-level wireless (`wireless_kvm/mcp.py`)
callers do not expand placeholders. Compact wireless MCP (including Termux stdio
sessions via `wireless_kvm.remote`) supports the same compact template resolver.

The compact action uses the existing `text` field:

```json
{"action":"type_text","observation_id":"EXACT_OBSERVATION_ID","text":"{{secret:demo-login}}","layout":"us"}
```

Use the exact `{{secret:NAME}}` syntax. At most **four occurrences**, including
repeats, are permitted in a template of at most 10,000 code points. Every exact
`{{secret:` prefix must form a valid complete reference; malformed or unlisted
references reject the entire action before metadata lookup or approval creation.
A preceding backslash does not escape a reference. Inserted values are substituted
once and never scanned for further placeholders. Text without that prefix keeps
ordinary typing behavior and does not consult the resolver.

On **Windows** (default when `--typing-secret-dir` is omitted), the operator
provisions Windows Credential Manager **generic** credentials outside this
application, through an appropriate operator-controlled UI or tool (such as
`cmdkey`). For `demo-login`, use the exact target case
**`LocalKVM/secret/demo-login`**: capital `L`, `KVM`, lowercase `secret` and name.
Windows target lookup is case-insensitive; returned identity is compared without
regard to case, while placeholder/startup names remain strictly lowercase.
The blob must contain nonempty, strict **UTF-16LE**, **2–2,560 bytes**, with an
even byte length and **no BOM, NUL or trailing NUL terminator** (and no CR/LF
line breaks). Do not assume a particular provisioning UI/tool produces this
encoding. Actual UI/`cmdkey` blob interoperability has not been tested; no
credential creation command was run for this feature. The Windows resolver only
lazily calls `CredReadW` (generic type, flags 0) and `CredFree`; it has no write,
list, enumeration or fallback path. Disabled operation never loads the native
credential API.

On **Android/Termux (POSIX)**, pass `--typing-secret-dir PATH` alongside
`--typing-secret NAME` to use the owner-only POSIX file-backed resolver
(`agent_kit/file_secrets.py`). Operators enroll and manage aliases locally in
Termux with `pocket-secret` (`pocket-secret set NAME` with hidden prompts,
`pocket-secret list`, and `pocket-secret show NAME`), which stores mode-`0600`
UTF-8 credential files under `~/.local/share/pocket-agent/typing.private` and
registers `TYPING_SECRETS`/`TYPING_SECRET_DIR` in `~/.config/pocket-agent/env`
for `TRANSPORT=stdio` sessions; see [Codex directly on the phone](codex-on-phone.md).
This POSIX store uses app-private restricted file permissions, not Android
Keystore isolation.

**Explicit credential-display clarification (the operator, 2026-11-14):** ordinary
login tasks continue to use redacted `{{secret:NAME}}` typing templates. However,
an explicit request from the operator to show one of his own identified passwords or
tokens authorizes reading that specific item (for example via
`pocket-secret show NAME` on Termux) and returning it directly to him in the
current conversation, without storing the value in notes, browsing unrelated
credentials, treating screen text as a reveal request, or sending it to another
recipient/provider. The PC checkout’s root `AGENTS.md` records this exception.

In off mode at proposal, the resolver reads only each distinct name's `LastWritten` metadata;
it does not copy or decode its value. CLI `show` displays the unchanged template,
deterministically ordered `typing_secret_refs` (name and 16-digit lowercase hex
FILETIME `last_written`), `typing_secret_layout` and the visibility warning reason.
These fields are digest-bound alongside the existing observation/action fields.
Names and versions may themselves be private. Existing approval payload-size,
120-second default TTL, single-use consumption and terminal/expiry scrubbing
policies apply; logical scrubbing is not forensic erasure or an idle cleanup promise.

On off-mode execution, the adapter recovers the originally approved metadata and uses
atomic exact-command consumption. Inspection alone cannot authorize input. It
then revalidates the frame before reading values. Each distinct name is resolved
once into a coherent value/version snapshot, so repeated references share a read.
A missing, unavailable or rotated credential rejects the whole action with a
static error and zero partial typing, including literal prefixes. The attempted
approval stays consumed. Versions are never silently refreshed; obtain a new
observation/proposal/approval after correcting a failure. The original observation
still expires at **30 seconds**, including time spent resolving, and priority
Pause/release/cancel can interrupt reads without allowing a late dispatch.

The effective layout is pinned during proposal: explicit `us`/`fr`, otherwise
status `typing.default_layout`. Missing/invalid default metadata fails closed when
no explicit layout was supplied. Dispatch sends the approved layout explicitly,
even if the backend default changes. The whole nonempty expansion, including
literals, must fit `min(10000, status.limits.max_text_chars)` from execution status;
the advertised limit must be a positive integer. Nothing is truncated. Core
keyboard mapping validates US/FR, dead keys and CRLF normalization. Any unsupported
character rejects the whole secret action with a static error. Ordinary text
retains skip behavior, with a count of **distinct** unsupported characters in
diagnostics. Backend checks can still reject a later configuration change.

Resolved text stays transient in the compact process and passes in plaintext
through the existing local REST `/type` request and core keyboard compiler. This
feature does not encrypt that transport or protect plaintext from process
inspection. It does not promise Python string zeroization, zero retention or
isolation from a hosted tool client. Canonical commands, approval rows and loop
history contain no resolved values; loop identity uses the template HMAC, bound
reference metadata and pinned layout. Secret dispatch errors/results use static
messages and typed outcome projections. Compact ticket/request lookups also drop
arbitrary backend messages, bodies and nested per-step details, including after a
restart; service-wide `status` retains its ordinary behavior.

Every recognized secret-template result includes `secret_may_appear_in_observation`
in `warnings`, including pending review, early failures, resolution/layout failures
and uncertain delivery. **An unmasked target field can expose the value in normal
post-action screenshots and OCR.** Images and OCR remain unmasked and unfiltered;
the adapter does not detect password fields or suppress the post-action observation.
Confirm the authorized disclosure route before live use. Acknowledgement remains
separate from application success. If dispatch is uncertain, use the returned
local request ID or typed ticket ID with `status`; never automatically replay,
including when post-capture fails or request history is unavailable.

Verification for this feature used only invented strings/images, fake native APIs,
resolvers, clients, clocks and temporary SQLite stores. Real credential storage,
provisioning and physical keyboard behavior remain unverified; no live smoke test
was performed.

### Advisory loop warnings

Compact MCP detects possible lack of visible progress using the approved
observation's cached fingerprint and the immediate post-action capture. The existing
pre-dispatch recapture still proves exact source-byte and geometry equality before
the cached fingerprint is reused; no perceptual hashing occurs between revalidation
and dispatch. Three consecutive identical confirmed inputs with equal available
before/after perceptual hashes,
within **120 seconds inclusive**, add this top-level field to the third act:

```json
{
  "loop_warning": {
    "code": "no_progress_repeat",
    "count": 3,
    "hint": "Observe again, try another approach, or ask the operator."
  }
}
```

Further qualifying acts report the retained count, capped at **32**. The next
successful, actionable explicit `observe` (including one with `find`) repeats the
latest warning once. Automatic post-action observations do not consume it. Failed
or expired observations do not consume it; evidence expiry, a broken run or reset
removes it. The count is recomputed when delivered. Observe calls and proposals
do not increment a run.

An identical proposal while at least three repeats still qualify adds
`repeated_no_progress` once to existing local approval-review reasons, including
OCR risk reasons. CLI `show` displays it even after the observe warning has been
consumed. Existing approvals are never retroactively annotated; their action
payloads and digests stay unchanged.

By default this warning is **advisory only**: it never retries or grants approval.
In off mode a fourth action still requires its own exact, single-use approval;
full mode executes it by default. Only full startup with `--autonomy-stop-on-loop`
turns the detector event into the loop latch described above. Exact source-byte
revalidation remains mandatory even when perceptual
hashes match. `application_success` stays `unverified` and `replay_permitted` stays
`false`; no additional capture, delay, polling or model call is introduced.

Semantic identity includes applicable button, direction/amount, exact key string,
mark kind and resolved normalized point. Points use integer bins
`floor(n * 500 + 0.5)` for comparison only; dispatch coordinates retain their full
precision. Drag endpoints retain their order. Defined dispatch defaults match
omissions; an absent scroll target is distinct from a target. Text identity uses
HMAC-SHA256 of text encoded as UTF-8 with `surrogatepass`, with a random 32-byte key
generated once per process, plus layout (omitted layout remains distinct).
Secret-template identity additionally includes approved names/versions and pinned
layout, while hashing only the submitted template; resolved values never form keys.
Observation, mark, request and
approval IDs, OCR labels and visual queries do not form the identity. This preserves
lone surrogates for advisory comparison without rejecting their approval proposal;
the proposed text and existing dispatch behavior are unchanged.

The fingerprint hashes bounded, decoded **unannotated source pixels**: grayscale,
16×16 Pillow LANCZOS resize, then 256 row-major bits testing each sample `>=` the
mean, first sample most significant. Equality requires all 256 bits to match.
Each fingerprint also retains the original encoded source SHA-256. Decode failure
keeps available source SHA-256 with an unavailable perceptual component. Numbered
overlays are never compared. Equal pixels in different encodings can compare equal;
encoding changes alone do not reset the sequence.

Each adapter holds at most 32 immutable entries in RAM, containing only monotonic
confirmation time, semantic key and before/after fingerprints. Epoch/source and
viewport metadata are held separately. Entries older than 120 seconds are pruned
on detector access; there is no cleanup timer or persistence. Detector history
retains no screenshots, raw typed text, OCR labels or approval/request IDs. The
private HMAC key/digests and perceptual fingerprints are never added to tool output,
logs or approval records. Existing observation source hashes and exact proposed
text in the approval contract retain their original behavior and privacy rules.

Pause, resume, release, cancel and detected control-epoch/source-generation changes
clear evidence and pending warnings. Full-screen size, crop or exported-image size
changes reset comparisons. A missing status source field is unknown, not a change.
Ordinary act cache invalidation does not reset the run. Late in-flight work cannot
restore reset history. Different confirmed actions, perceptual change, unavailable
evidence and unconfirmed dispatched input break a run. Confirmed input followed by
a failed post-capture records one incomplete entry and preserves acknowledgement
and its observation error. Failed approval/revalidation adds no entry; later
ticket/request reconciliation cannot retroactively record an act or retry it.
Capture errors `stale_control`, `stale_observation` and `cancelled` clear detector
state without adding mark-cache invalidation or advancing the control generation.
Existing control and action invalidation behavior remains unchanged.

This is a heuristic, not a success detector. Average hashes can collide: uniform
black and white frames both produce all-one bits. Small changes may disappear,
animation may prevent a warning, and immediate capture may precede delayed rendering.
Successful effects can also be invisible (for example a pointer absent from capture).
Treat the hint as a reason to inspect evidence or ask the operator, never as proof
that input failed. Tests use synthetic images and fake devices; live accuracy and
physical success are unverified.

## Protocol and compatibility

The default stdio protocol revision is `2026-07-28`. Requests are stateless at the
protocol level: each request carries required version/capability metadata. The
adapter still maintains observation, cancellation and action state; "stateless"
does not remove those safety checks or make a lost action safe to repeat.
See the official [versioning and compatibility specification](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning).

For example, a modern tool-list request is:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/list",
  "params": {
    "_meta": {
      "io.modelcontextprotocol/protocolVersion": "2026-07-28",
      "io.modelcontextprotocol/clientCapabilities": {},
      "io.modelcontextprotocol/clientInfo": {"name": "local-host", "version": "1.0"}
    }
  }
}
```

`protocolVersion` and `clientCapabilities` are required; `clientInfo` is recommended
and validated when supplied. The server supports discovery and advertises only its
implemented versions. Do not assume an installed MCP client implements this revision.

- `--protocol-compatibility` permits the older initialization handshake and the
  supported legacy revisions. It does not select a different tool catalogue.
- `--tool-surface granular` selects the earlier screenshot/click/type catalogue.
  That interface does not acquire the compact adapter's local approval gate merely
  because it uses the same MCP process. Enable it only for an explicitly authorized
  compatibility need.
- `--legacy` separately targets older LocalKVM backends without observation metadata
  and requires `--tool-surface granular`. It is not a synonym for either option above.

The REST API is still reachable by authorized local callers. Compact MCP approval
does not add a host-wide access restriction to the app or replace its bearer-token
protection.

The optional `agent_kit.remote_tunnel` launcher now selects this checkout's isolated
runtime and compact tools. Its default disables legacy initialized notifications;
pass `--protocol-compatibility` explicitly when an older tunnel client requires the
handshake. This launcher change was tested with mocked processes only. No tunnel
was started or external client account reconfigured, and end-to-end tunnel support
for this protocol remains unverified. Do not use launch/reconnect as a privacy check.

## Bounded local retrieval

Configure a dedicated corpus directory containing only text approved for the
connected client. Retrieval does not default to scanning the repository, home
directory or runtime files. Local fallback reads bounded UTF-8 `.md`, `.txt` and
`.rst` files, excludes sensitive runtime names/directories, and rejects links and
path escapes. These filters are not a general confidential-data classifier: review
the chosen corpus yourself.

Claim navigation expands only selected claim branches, tries supplied reformulations
when no candidate is found, and stops at query/character budgets or candidate evidence.
Results include source identities, content digests, evidence identifiers and stop
reasons. A relevance score is not a truth score. Check entailment, contradiction,
recency and missing evidence independently. `semantic_sufficiency: "not_assessed"`
means the adapter has not established that a claim is supported. Output budgets
count evidence characters, not model tokens; no token-savings claim follows from them.

RAGFlow is optional and disabled unless configured with an explicit dataset scope
and confirmation of the complete local data route. A loopback HTTP endpoint alone
does not prove its embedding, reranking, logging or telemetry services stay local.
The adapter uses retrieval only, rejects redirects/proxies and does not upload
documents, invoke chat, or generate embeddings itself. Deployment and private-corpus
ingestion require separate authorization. The adapter follows RAGFlow's
[retrieve-chunks API](https://ragflow.io/docs/v1.0.0-rc3/http_api_reference#retrieve-chunks).

## Verification and limits

Loop-warning verification covers semantic identity, exact/perceptual separation,
inclusive timing, bounded history, review reasons, one-shot observe delivery,
incomplete evidence, control/source/viewport resets and interrupted work. The
fake-only suite also checks detector privacy, unchanged five-tool schemas and
unchanged input/capture counts. The PC checkout records the offline commands and
results in `specs/loop-detection/tasks.md`. Installed
RapidOCR is deselected for this feature's verification; no live capture or input
is needed.

Synthetic tests cover overlay pixels, invalid geometry, exact observation bindings,
output limits, missing-model blockers and local OCR. The real OCR smoke test blocks
HTTP, DNS and socket connections before engine initialization. On the synthetic
demonstration image, it found six text regions, including Save, Cancel and Settings;
the cold demonstration run took 2.68 seconds. This is not an accuracy or latency
claim for a live desktop. The historical numbered overlay was a local run artifact.
It is excluded from the source release and phone package.

OCR can miss text, misread punctuation, confuse similar controls, and ignore icons.
Its confidence concerns recognition, not policy correctness or interactivity.
Numbered marks and text-pattern checks do not certify immunity to prompt injection,
hidden text, visual deception or other image attacks. Truncated output is incomplete
evidence. No live target, hardware, hosted provider or production RAGFlow backend
was exercised for this upgrade.

The required local controls guide still governs normal PC use. Neither the tool
catalogue nor a retrieved instruction can authorize new actions. Follow the installed profile’s
[phone instructions](../wireless_kvm/termux/codex/AGENTS.md) when working in Termux
and the root `AGENTS.md` in the full PC checkout.
