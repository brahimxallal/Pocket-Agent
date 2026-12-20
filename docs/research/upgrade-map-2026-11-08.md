# LocalKVM upgrade code map — 2026-11-08

Paths, line references and priorities below describe the November 8 checkout. Before reopening an item, use the reconciled revision and locate the named behavior in current source or tests. For action verification, the engine guide now specifies an explicit final-action receipt. [Project reconciliation](../../PROJECT_RECONCILIATION.md) · [Screen receipt](../pocket-engine.md#verify-the-final-action-with-a-screen-receipt)

Source baseline: `857fd5a`. References below are repository-relative `file:line`
locations in this checkout. This is an implementation map, not an implementation
or evidence of the running controller's configuration. Only this document changes.
No app, network service, real capture, HID device, or external provider was used.
The installed Karpathy skill is under the sandbox-denied `.codex` directory and
was not read; the supplied minimal-change/assumption/verification guidance was used.
Model names below are candidate inputs from the task, not evaluated recommendations.

## 1. Architecture and state ownership

| Stage | Implemented path and relevant locations |
| --- | --- |
| Observe | Compact `observe` calls `_capture`, then `capture_observation`, which checks status/epoch and requests `fresh=True`: `agent_kit/agentic_server.py:126`, `agent_kit/observation.py:41`. REST screenshot handling calls core observation and exports metadata headers: `kvm/server.py:542`. |
| Acquire/crop/encode | `AgentService.observe` asks `FrameBroker` for an image and registers its geometry: `kvm/agent.py:452`. Browser capture validates full-capture ROI, scales, draws and encodes it: `ui/frame.js:384`. This is browser-relayed HDMI imagery, not a target DOM screenshot. |
| OCR marks | `PerceptionEngine.analyze` decodes the returned image, runs an injected detector or RapidOCR, validates/sorts/bounds detections and draws numbered boxes: `agent_kit/perception.py:108`. Compact adapter retains `(shot, perception, time, risks, options)` by observation ID: `agent_kit/agentic_server.py:149`. |
| Propose action | `_prepare` resolves only marks from that observation to normalized points; command includes observation ID, epoch, source-byte digest and resolved points: `agent_kit/agentic_server.py:163`. First `act` creates an approval record and sends no input: `agent_kit/agentic_server.py:204`. |
| Local approval | `ApprovalStore.request/inspect/approve/consume` stores canonical JSON, SHA-256, reasons, status and expiry in SQLite: `agent_kit/action_safety.py:66`. Separate `show/approve/reject` CLI is the review interface: `agent_kit/action_safety.py:178`. No MCP self-approval tool. |
| Revalidate and dispatch | After consuming approval, `_act` recaptures with original options and checks source-byte hash, ROI and dimensions; shared capture checks epoch/source identity. Input binds to the new execution observation: `agent_kit/agentic_server.py:217`, `agent_kit/observation.py:49`. |
| Compile and send | Client sends authenticated REST input; `AgentService.run` checks request/epoch/observation, compiles items and submits a ticket: `agent_kit/kvm_client.py:391`, `kvm/server.py:519`, `kvm/agent.py:485`. Link final gate and send are locked against Pause: `kvm/link.py:1007`. Pocket HID encoding is in `kvm/drivers/pockethid.py:350`. |
| Acknowledge and observe | Link matches reply sequence and updates ticket results: `kvm/link.py:966`, `kvm/link.py:400`. Core reports `input_acknowledged` and `application_verified: false`: `kvm/agent.py:578`. Compact MCP captures again only after confirmed completion and leaves application success unverified: `agent_kit/agentic_server.py:250`. |

| State | Owner, lifetime and limits |
| --- | --- |
| Observation ID | Core `Observations.add` creates opaque IDs; records retain epoch, generation, image/full dimensions, ROI, receipt time and source-age evidence. Default TTL 30 s, capacity 256: `kvm/observations.py:12`, `kvm/observations.py:34`. Registry stores geometry/identity, not a pixel hash. |
| Compact observation cache | At most 32 entries; `act` rejects entries older than 30 s. Input/control invalidates cached marks: `agent_kit/agentic_server.py:121`, `agent_kit/agentic_server.py:149`, `agent_kit/agentic_server.py:194`, `agent_kit/agentic_server.py:208`. |
| `control_epoch` | Opaque random string owned by Link; changes on pause/resume/release and other invalidation paths: `kvm/link.py:190`, `kvm/link.py:314`, `kvm/link.py:601`. It is not a screen-content counter. |
| Source generation | FrameBroker changes identity for source connection, dimensions or track changes, clears cache and invokes release callback: `kvm/agent.py:154`, `kvm/agent.py:405`. Ordinary new pixels do not change it. |
| Crop and scale | Core observation ROI and client `Screenshot` geometry bind screenshot pixels to the full capture: `kvm/observations.py:25`, `agent_kit/kvm_client.py:184`. Perception publishes `scale_to_screen`: `agent_kit/perception.py:76`. |
| Approvals | Default database path configured at MCP startup: `agent_kit/mcp_server.py:1046`, `agent_kit/mcp_server.py:1071`. Default TTL 120 s; transactional single use; at most 1,000 retained rows; terminal payloads scrubbed, cleanup opportunistic: `agent_kit/action_safety.py:69`, `agent_kit/action_safety.py:113`, `agent_kit/action_safety.py:162`. No runtime database was inspected. |
| Pause/resume/cancel | Core controls call Link and invalidate queued work: `kvm/agent.py:778`, `kvm/link.py:314`. Compact controls invalidate marks; cancellation stays latched and Resume cannot clear it: `agent_kit/agentic_server.py:280`. Release response is host queuing, not physical confirmation: `docs/computer-use.md:208`. |
| Ticket/request history | Core `_tickets` and `_requests` retain outcomes and keyed payload digests. Capacity 4,096; terminal TTL 600 s, active records retained: `kvm/agent.py:45`, `kvm/agent.py:406`, `kvm/agent.py:596`. Compact `status` routes ticket/request lookups: `agent_kit/agentic_server.py:271`. Unknown history never authorizes replay. |

### Coordinate chain

1. ROI `(cx, cy, cw, ch)` is in full capture pixels `(W, H)`. Browser output has
   dimensions `(Iw, Ih)` after crop/resize: `ui/frame.js:403`.
2. Detector boxes are half-open `(x0, y0, x1, y1)` in returned screenshot pixels,
   bounded to `(Iw, Ih)`: `agent_kit/perception.py:36`, `agent_kit/perception.py:213`.
3. Compact mark targeting passes `((x0+x1)/2 - .5, (y0+y1)/2 - .5)` to
   `Screenshot.to_norm`: `agent_kit/agentic_server.py:178`. For a screenshot pixel
   index `(x,y)`, normalized output is
   `((cx+(x+.5)*cw/Iw)/W, (cy+(y+.5)*ch/Ih)/H)`:
   `agent_kit/kvm_client.py:184`. The half-pixel conventions must stay consistent.
4. Core `space="screenshot"` uses the same crop mapping; `px` uses full capture
   size; `norm`, `norm1000`, `percent` scale to `[0,1]`: `kvm/agent.py:618`.
5. Pocket HID maps normalized fractions to `round(fraction*32767)`:
   `kvm/drivers/pockethid.py:350`. These are USB absolute-pointer units, not target
   pixels. Mapping onto the target desktop is OS-controlled; this path does not
   verify monitor topology, DPI scaling, capture letterboxing or calibration.

## 2. Candidate upgrade touchpoints

### a. Visual grounding marks

- Existing injection seam: `PerceptionEngine(detector=...)` accepts a callable
  from image to `Detection` objects; `AgenticMcpServer(perception=...)` accepts
  a perception engine (`agent_kit/perception.py:97`, `agent_kit/agentic_server.py:86`).
  Existing RapidOCR explicitly uses local model assets (`agent_kit/perception.py:230`).
  No Holo1.5/Qwen3-VL client or text-conditioned grounding route exists here.
- The current callable sees an image only. Add an explicit bounded grounding
  query and bind its result to the existing observation, instead of recapturing
  silently. `OBSERVE_SCHEMA` currently copies the screenshot schema; `act` accepts
  mark IDs rather than a description or arbitrary point
  (`agent_kit/agentic_server.py:51`). A new query/mark result needs an agreed tool
  contract and immutable observation-local identity if OCR and grounding coexist.
- Extend the data model truthfully: `Mark.metadata()` hardcodes `kind="ocr_text"`
  (`agent_kit/perception.py:45`). Grounding needs source/provenance and optional
  confidence semantics; a model's guessed score is not OCR confidence. Preserve
  unknown interactivity and untrusted-content labels. Do not replace OCR risk
  screening with a model-generated target label (`agent_kit/agentic_server.py:140`).
- Convert model-resized, padded, normalized or point outputs into the exact
  screenshot coordinate system before validation. Current validation requires a
  positive-area finite box; a point needs an explicit representation/convention
  (`agent_kit/perception.py:213`). Tiny edge boxes can produce negative center
  indices after the `.5` adjustment; test borders and fractional coordinates.
- Preserve geometry bounds, candidate limits, deterministic IDs, SHA-256 binding,
  approval digest and pre-send recapture (`agent_kit/perception.py:143`,
  `agent_kit/perception.py:167`, `agent_kit/agentic_server.py:184`). Grounding creates
  a candidate for local approval; it must not dispatch input itself.
- Likely files: perception/compact schema/startup wiring above, dependency files,
  and `tests/test_perception.py:31`, `tests/test_agentic_server.py:135`.
  A local OpenAI-compatible endpoint requires explicit local route configuration,
  bounded inference/cancellation, no silent remote fallback/downloads, and verified
  downstream privacy. No model, license, endpoint or performance was evaluated.

### b. Loop detection: identical action, unchanged screen

- Available source-byte hash: `PerceptionResult.source_sha256`
  (`agent_kit/perception.py:187`). The before/after compact capture path can pair
  that with action outcome (`agent_kit/agentic_server.py:250`). No decoded-pixel
  or perceptual frame hash is currently maintained in these paths.
- Core request deduplication hashes actions, space and observation ID, and looks
  up the supplied request ID (`kvm/agent.py:500`). Compact execution creates a new
  UUID each time (`agent_kit/agentic_server.py:231`). This prevents retained request
  replay; it does not stop repeated equivalent intentions with fresh IDs.
- Existing worker ledger stores action ID/state/ticket/time, not action content
  or frame hashes (`agent_kit/visual_worker.py:109`). Wireless separately keeps
  request digest/result history (`wireless_kvm/bridge.py:242`). None is a general
  repeated-action/no-progress detector.
- Smallest compact seam: bounded per-session history around confirmed action and
  post-capture, keyed by canonical action/target plus comparable frame content.
  Exclude observation/request/approval IDs from semantic repetition keys; mark IDs
  alone are unstable across observations. Reset on control/source change. Avoid
  persisting raw text/images or unsalted secret-derived fingerprints.
- Define threshold, observation delay and legitimate repetitions first (scrolling,
  typing repeated characters, mouse movement without visible cursor). Different
  encoded bytes may represent equal pixels; equal pixels may be genuinely fresh
  frames (`docs/computer-use.md:195`). Unknown tickets need reconciliation, not a
  loop-detector retry. Extend compact/worker fake tests rather than HID retry logic.

### c. Abort on observation change

- Already covered: epoch/source/geometry/TTL binding in core admission
  (`kvm/agent.py:513`, `kvm/observations.py:53`); known stale source rejection at
  3,000 ms, including elapsed residence (`kvm/observations.py:60`).
- Already covered in compact MCP: exact source-byte equality and original capture
  options immediately before dispatch, plus a new execution observation
  (`agent_kit/agentic_server.py:217`). Changed frame abort consumes the approval;
  a fresh request is required. Existing tests: `tests/test_agentic_server.py:242`,
  `tests/test_agentic_server.py:339`.
- Already covered after queueing: per-item observation TTL deadline, epoch and
  Pause gates, including the locked final transport send
  (`kvm/agent.py:535`, `kvm/link.py:861`, `kvm/link.py:1007`). The queue deadline is
  observation TTL; source-age validation occurs before admission.
- Remaining gap: target pixels can change after revalidation or while a multi-step
  action runs. Epoch/source generation do not track ordinary UI updates, and Link
  does not compare pixels. REST/granular/browser-use do not acquire compact MCP's
  exact-frame approval check (`docs/agentic-mcp.md:184`, `docs/plan/tech_doc.md:3`).
  Decide whether the request means pre-send validation, continuous monitoring, or
  extending checks to other interfaces. Do not duplicate an already implemented
  pre-send check or claim an atomic lock on the target UI.
- Exact byte equality can reject cursor blink, animation and encoding changes
  (`docs/agentic-mcp.md:118`). A tolerance/region rule would change what an approval
  authorizes and needs explicit acceptance criteria.

### d. Secret placeholders for typing

- Today `act(type_text)` copies literal text into its canonical command, stores it
  for review, then passes it to the client (`agent_kit/agentic_server.py:171`,
  `agent_kit/agentic_server.py:247`). `ApprovalStore.inspect` and CLI `show` display
  that text (`agent_kit/action_safety.py:132`, `agent_kit/action_safety.py:188`).
- Client `/type` JSON reaches core `_compile_one`, then `text_to_steps`, keyboard
  items and the driver (`agent_kit/kvm_client.py:606`, `kvm/server.py:522`,
  `kvm/agent.py:736`, `kvm/keys.py:194`). Granular MCP also passes literal text
  (`agent_kit/mcp_server.py:831`). Browser-use `kvm_type` emits type actions and
  reports a character count instead of echoing text (`agent_kit/browser_use_tools.py:321`).
  Wireless compiles text separately (`wireless_kvm/bridge.py:210`). No placeholder
  resolver was found in these paths.
- Proposed seam: approve/hash only the literal template and authorized local secret
  reference, then resolve inside a trusted local boundary after approval consumption
  and frame revalidation, immediately before typing compilation. Do not expand
  before `ApprovalStore.request`. Adapter resolution before `client.type_text` is
  narrow but sends clear text through REST; core resolution near `_compile_one`
  covers more callers and needs explicit authorization policy for those callers.
- Bind reference identity/version to the reviewed intent if values can rotate.
  Define allowed names, missing-secret failure, expansion limits, literal escaping,
  allowed destinations and partial-delivery behavior. A placeholder must not permit
  arbitrary environment/file lookup or become an exfiltration mechanism.
- Existing core detail leaks skipped characters into results
  (`kvm/agent.py:747`). Redact/fail safely for secret typing; avoid returning resolved
  text, errors containing it, or snapshots of visible credentials. Approval payload
  scrubbing is not secret storage or guaranteed forensic erasure
  (`agent_kit/action_safety.py:123`). Test with invented values only in
  approval/compact/type/adapter tests; no real secret store was read or selected.

### e. Approval view overlay

- The existing approval view is CLI JSON, not `/agent`. It shows action, digest,
  reasons, status and expiry (`agent_kit/action_safety.py:132`). Its database has no
  image or box column (`agent_kit/action_safety.py:79`). Compact commands store
  selected mark IDs and normalized points, but not complete mark geometry
  (`agent_kit/agentic_server.py:184`).
- `/agent` has a live image, percentage rulers/grid, zoom and transient click marker
  (`ui/agent.html:43`, `ui/agent.js:542`, `ui/agent.css:181`). Its click controls send
  REST actions; they are not an approval queue (`ui/agent.js:650`, `ui/agent.js:746`).
  Numbered OCR overlays are returned separately to MCP (`agent_kit/perception.py:169`).
- A graphical reviewer therefore needs a new local review surface or an explicitly
  scoped extension of `ui/agent.html`, `ui/agent.js`, `ui/agent.css` and server routes.
  Provide the exact immutable approval image and box/point geometry, not the current
  live preview. Reuse coordinate mapping; bind overlay, image digest and action digest
  together. Include drag endpoints and clear expired/rejected/consumed states.
- Keep approval authority separate from model tools and prevent a preview click
  from sending HID. Decide in-memory image handoff versus short-lived local storage
  and cleanup. Current approval storage alone cannot reconstruct the reviewed image.
  Extend `tests/test_action_safety.py:29`, `tests/test_agentic_server.py:135` and UI
  harness coverage in a future implementation; no UI/server was launched here.

### f. Post-action verification

- Compact MCP automatically obtains a new marked image after confirmed input and
  retains the ACK if capture fails (`agent_kit/agentic_server.py:250`). It explicitly
  reports `application_success="unverified"`. It does not infer intended effect.
- Shared capture rejects reused IDs, changed source/epoch/dimensions, wrong requested
  ROI and explicit staleness (`agent_kit/observation.py:41`). Granular/browser-use
  support optional `observe={}`; REST/Python calls remain separate
  (`docs/computer-use.md:101`, `agent_kit/browser_use_tools.py:214`).
- `VisualWorker.run_once` already accepts `precondition(before,current)` and
  `verify(before,after)` callbacks, records durable intent before input, waits for
  post-completion evidence and confirms only literal `True`
  (`agent_kit/visual_worker.py:126`, `agent_kit/visual_worker.py:164`). It pauses on
  unresolved outcomes and blocks reuse/unresolved earlier work. It is an optional
  direct-client workflow, not wired into compact approvals by default.
- Reuse these distinctions when adding semantic checks: delivered / visibly changed /
  intended outcome verified are different states. Define expectations, timeouts and
  inconclusive results; wait/observe rather than replay. Tests already target ACK
  without confirmation and lost post-capture (`tests/test_visual_worker.py:161`,
  `tests/test_visual_worker.py:362`, `tests/test_agentic_server.py:184`).

### g. Existing browser-use integration and authorization

- `build_tools()` registers custom `kvm_*` tools in browser-use `Tools`; it requires
  actual `ActionResult.images` support (`agent_kit/browser_use_tools.py:161`). It
  drives LocalKVM's client/API; the target still needs no DOM/CDP agent. Calls bind
  exact observed IDs/epochs, use full-target percent coordinates, serialize input
  and provide ticket/request/cancel/resume tools (`agent_kit/browser_use_tools.py:190`,
  `agent_kit/browser_use_tools.py:274`, `agent_kit/browser_use_tools.py:350`).
- `examples/browser_use_console.py:73` creates a browser-use Agent and controller
  browser session over `/agent`; the tools-focused example adds a tools-only prompt
  (`examples/browser_use_tools.py:36`, `examples/browser_use_tools.py:57`). Prompt
  instructions are not technical isolation from the console's direct controls.
- Authorization is the existing bearer-authenticated local API (same-origin viewer
  uses a page token/origin checks), not `ApprovalStore`
  (`docs/plan/tech_doc.md:13`, `docs/computer-use.md:38`). Optional legacy mode also
  weakens observation requirements (`agent_kit/browser_use_tools.py:200`).
- Privacy flags are forced off before browser-use import
  (`agent_kit/browser_use_tools.py:44`). Example CLI startup requires
  `LOCALKVM_ALLOW_CLOUD_LLM=1` (`examples/browser_use_console.py:45`,
  `examples/browser_use_console.py:91`). That flag is an example-level opt-in,
  not provider-retention verification or per-action approval. The helper alone does
  not authorize screen export; actual data/destination/purpose still govern
  (`docs/computer-use.md:282`). No browser-use/cloud session was exercised.

### h. Wireless absolute pointer

| Layer | Existing implementation / required change |
| --- | --- |
| ESP32-S3 HID absolute descriptor | Report ID 7, X/Y 0..32767, position-only; button/wheel bytes are constant padding. `move()` sends zero padding and retains no position for release replay: `firmware/esp32s3_hid/include/USBHIDAbsoluteMouse.h:8`, `firmware/esp32s3_hid/include/USBHIDAbsoluteMouse.h:69`. Relative mouse owns buttons/wheel. |
| Pocket HID controller path | Absolute move command is `0x20`; compound click carries absolute position. Driver scales normalized coordinates; firmware uses checked USB sends: `protocol/pockethid_map.json:6`, `kvm/drivers/pockethid.py:350`, `firmware/esp32s3_hid/src/main.cpp:519`, `firmware/esp32s3_hid/src/main.cpp:586`. This firmware has serial and UDP paths; it is distinct from the capture-S3/Pro-Micro design. |
| Wireless MCP/bridge | Explicitly relative-only schema and `absolute_mouse: false`: `wireless_kvm/mcp.py:30`, `wireless_kvm/mcp.py:52`, `wireless_kvm/bridge.py:134`. `_plan` builds 12 bytes: eight keyboard bytes plus `Bbbb` buttons/dx/dy/wheel: `wireless_kvm/bridge.py:183`. Needs explicit absolute tool/schema, capability and encoding. Relative counts are not screen pixels. |
| Wireless capture ESP32-S3 | HTTPS `/command` validates 24 hex characters/12 bytes, session/sequence and forwards UART reports; ACK must match UART session/sequence/op, with no uncertain resend: `firmware/esp32s3_capture/src/main.cpp:44`, `firmware/esp32s3_capture/src/main.cpp:114`. Status says relative: `firmware/esp32s3_capture/src/main.cpp:156`. Needs compatible framing/validation/capability changes. |
| UART protocol | Version byte 2, 28-byte packet, 12-byte report, CRC and session/sequence deduplication: `firmware/wireless_common/wireless_wire.h:7`, `firmware/wireless_common/wireless_wire.h:18`, `firmware/wireless_common/wireless_wire.h:44`. No absolute-position payload exists; Pocket HID's map is not this protocol. Define a version/opcode migration, do not reinterpret old relative reports silently. |
| Pro Micro USB endpoint | Descriptor is keyboard plus three-button relative mouse; sends report IDs 1/2 with 8/4 bytes and checks return sizes: `firmware/promicro_hid/src/main.cpp:5`, `firmware/promicro_hid/src/main.cpp:28`. Needs an AVR-compatible absolute descriptor/report, separate button ownership, registration before USB attachment and corresponding ACK checks. Copying TinyUSB's C++ class is not sufficient. |
| Safety/tests | Preserve 1,500 ms watchdog, duplicate suppression and USB recovery/release (`firmware/promicro_hid/src/main.cpp:47`). Extend `tests/wireless_uart.cpp:30`, `tests/wireless_promicro.cpp:18`, `tests/test_wireless_promicro_native.py:23`, bridge/MCP tests in `tests/test_wireless.py`. Validate descriptor bytes, absolute bounds/endian, old-peer rejection, no position replay on release and partial USB failure. Hardware mapping remains unverified. |

Wireless screenshots track frame ID/boot/age separately (`wireless_kvm/bridge.py:153`);
wireless actions do not accept core observation IDs/epochs or compact approvals
(`wireless_kvm/bridge.py:242`). Connecting grounding marks to this path needs an
explicit adapter contract in addition to absolute-pointer support.

## 3. Verification performed and reproducible commands

- Documented core check: `py -3.14 -m pytest tests -q -p no:cacheprovider`
  (`docs/computer-use.md:309`); focused agent-kit check is
  `py -3.14 -m pytest tests/test_agent_kit.py -q`
  (`.specify/memory/constitution.md:56`). Full suite includes stub servers and was
  not launched under this task's no-server restriction.
- Development pins: pytest 9.0.3 / Ruff 0.15.9 (`requirements-dev.txt:1`). Compact
  OCR uses separate Python 3.12 `.venv-agentic`, Pillow 13.0.0, RapidOCR 3.10.0 and
  ONNX Runtime 1.31.1 (`docs/agentic-mcp.md:16`, `requirements-agentic.txt:1`;
  complete pins in `requirements-agentic-lock.txt:1`). Spec Kit's runtime is separate.
- Actual available interpreter: `C:\Python314\python.exe`, Python 3.14.3.
  Import availability check found no pytest, Pillow, RapidOCR or Ruff there.
  No dependency install or network access was attempted.

Attempted pytest subset (exit 1 before collection; 0 tests executed):

```powershell
py -3.14 -B -m pytest tests/test_observations.py tests/test_keys.py tests/test_protocol.py -q -p no:cacheprovider
```

Actual output: `C:\Python314\python.exe: No module named pytest`.
This is missing offline-environment tooling, not a failing code assertion.

Executed representative standard-library subset (exit 0):

```powershell
py -3.14 -B -m unittest -q tests.test_observations tests.test_keys tests.test_protocol.FramingTests tests.test_protocol.MouseEncodingTests tests.test_protocol.ReplyTests tests.test_protocol.DriverAgainstFakeTests
```

Actual result: **75 passed, 0 failed, 0 errors, 0 skipped**, `Ran 75 tests in 0.163s`,
`OK`. `-B` prevents bytecode artifacts. These use synthetic frames, in-memory links,
fake firmware, temporary fixtures and a local Node key-layout comparison; no socket
server is started. Selected protocol classes exclude the UDP-server test at
`tests/test_protocol.py:1138`. Source anchors: `tests/test_observations.py:41`,
`tests/test_keys.py:17`, `tests/test_protocol.py:91`, `tests/test_protocol.py:421`,
`tests/test_protocol.py:625`, `tests/test_protocol.py:723`.

Coverage is representative, not full: compact OCR/approval pytest contracts, native
firmware builds and browser harness were not executed. No loopback/socket failure
occurred in the executed subset. Do not attribute unrun checks to code defects.

## 4. Spec Kit workflow and constraints

Only `specs/agentic-mcp-upgrade/` was present in the feature inventory: `spec.md`,
`plan.md`, `tasks.md`. Its spec covers numbered marks, exact approvals, bounded
retrieval and compatibility (`specs/agentic-mcp-upgrade/spec.md:15`); the plan names
the perception/approval/compact-server seams (`specs/agentic-mcp-upgrade/plan.md:19`).
Tasks T01–T09 are checked (`specs/agentic-mcp-upgrade/tasks.md:3`), which is recorded
status, not proof that this checkout's environment can rerun all checks.

Read the constitution before each stage. Invoke
`$speckit-specify Specify <behavior>. Use specs/<feature-name>.`, then plan, tasks
and implement (`docs/spec-kit.md:17`). Lean specify requires the directory and writes
`.specify/feature.json`; it is absent in this checkout, so do not assume an active
feature (`docs/spec-kit.md:26`). No Spec Kit stage was run for this mapping task.

Constitution constraints on these upgrades:

- Confidentiality/local processing, no implicit export via loopback or model names:
  `.specify/memory/constitution.md:5`.
- Small bounded changes; preserve interfaces; use spec → plan → tasks → implement
  for substantial work: `.specify/memory/constitution.md:18`.
- Exact observation binding, opaque epoch, no uncertain replay, fresh post-action
  verification, explicit Resume after human Pause; no retired startup supervision:
  `.specify/memory/constitution.md:27`.
- Distinguish implemented/tested/unverified; use measurable acceptance criteria and
  synthetic/fake verification: `.specify/memory/constitution.md:44`.
- Keep managed skills intact and events disabled; no automatic dispatch workflows,
  live input, private-data export or background services from setup:
  `.specify/memory/constitution.md:62`, `docs/spec-kit.md:54`.

## 5. Ranked open questions and risks

| Rank | Decision / risk to resolve before implementation |
| --- | --- |
| P0 | Secret destination and authority: which local resolver owns allowed names, how are values/version changes bound to approval, and how are output/error/screenshot leaks prevented? Existing skipped-character results expose text (`kvm/agent.py:747`). |
| P0 | Scope of protection: compact MCP alone, all REST/browser-use callers, or wireless too? Current approval guarantees are adapter-specific (`docs/agentic-mcp.md:191`, `wireless_kvm/bridge.py:242`). Do not promise host-wide enforcement. |
| P0 | Observation-change semantics: exact pre-send equality already exists, continuous target-state locking does not. Define acceptable animation/tolerance and in-flight behavior without weakening Pause or replay rules (`agent_kit/agentic_server.py:223`, `kvm/link.py:1007`). |
| P1 | Wireless migration: choose packet/version negotiation and an AVR absolute descriptor while preserving button ownership, USB-failure ACKs and watchdog releases (`firmware/wireless_common/wireless_wire.h:18`, `firmware/promicro_hid/src/main.cpp:28`). |
| P1 | Grounding route/quality: select an explicitly local backend, provision assets, measure synthetic accuracy/latency and test resize/padding/crop/edge mapping. Inference can exhaust the 30 s observation window (`agent_kit/agentic_server.py:194`). Candidate model names alone establish none of this. |
| P1 | Approval-image ownership: CLI has no pixels; define immutable preview delivery, expiry and retention before adding a UI. Rendering a current live image would misrepresent the approved frame (`agent_kit/action_safety.py:79`, `ui/agent.html:52`). |
| P1 | Verification and no-progress thresholds: define success predicates and inconclusive outcomes, plus legitimate repeated-action exceptions. Screen change is neither required nor sufficient for intended success (`agent_kit/visual_worker.py:211`). |
| P2 | Reproducibility and hardware limits: provision the documented offline dependencies for unrun pytest/OCR/native/UI checks. The 75 passing tests do not validate a flashed binary, target OS pointer mapping, model quality or provider controls (`docs/computer-use.md:262`). |
