# Computer use

LocalKVM Agent shows the target PC through an HDMI capture card and sends keyboard/mouse
input through an ESP32-S3. The original local viewer and `/agent` console remain the operator
interface. The capture/HID protocol needs no target-side installation, DOM access, CDP,
browser extension, cloud service or perception model. The default MCP adapter adds local
OCR and default action approvals, with startup-only compact full autonomy; see
[Agentic MCP](agentic-mcp.md). Those adapter requirements do not change the core REST API or the existing Python/browser-use interfaces documented here.

## Quick start

1. Use the root `LocalKVM-Agent` application (the historical `workstation-upgrade` copy is archived).
   Close other capture-card/ESP32 applications. The PC checkout’s root `README.md`
   covers Windows hardware setup. For the Redmi, use the [controller guide](phone-controller.md).
2. Start `LocalKVM.bat`, select the capture card and connect the ESP32. The agent starts
   unpaused. No supervision setting or local Resume step is required. The retired
   `agent.supervised_mode` setting is ignored if present in an older configuration.
   Optional `agent.observation_ttl_s` defaults to 30 seconds and accepts 5–120 seconds.
3. Run `py -3.14 -m agent_kit.diagnose --check`. This reads status only: no screenshot and no
   keyboard/mouse input. Exit 1 means one or more checks are not ready, including an intentional
   pause; exit 2 means status could not be read. It never prints the bearer token.
   Compare `server_version` (running service) with `client_version` (installed kit). Matching
   release numbers help identify updates but do not prove that an existing viewer or MCP process
   has reloaded its code. Reload the viewer and reconnect the MCP client after an update.
4. Connect an authorized host using [the compact MCP setup](agentic-mcp.md), or use the
   Python/browser-use interfaces below. Compact MCP input defaults to local action approval;
   operator startup `--autonomy full` executes the first valid bound act without review.
   If intentionally paused, use **Resume** in either viewer or the agent's explicit Resume
   control to continue. Agents stop on Pause; a new instruction to continue can use Resume.
5. Inspect the visible result after every meaningful action. Pause remains available whenever
   you want to interrupt work.

The operator must pause before using a keyboard or mouse connected directly to the target PC:
HDMI cannot report those input events. Auto-pause sees controller-side input routed through
LocalKVM when `agent.auto_pause_on_human` is enabled. This optional setting can be disabled
independently; it is not a supervision mode. Pause can cancel queued work and
release held input; it cannot undo input already accepted by the target.

Compact `control resume` remains callable by the model in both modes. It can lift
console/operator keyboard-mouse Pause and a loop stop, so Pause and auto-stops do
not hold against a misled model. Treat auto-stops exactly as human Pause and resume
only on explicit user instruction, then observe again. Whole-process action/time
budgets survive Resume; only a non-stale successful MCP Resume clears a loop latch.
Hard stops are ending the MCP host process and the physical ESP32 kill switch.
Screen/OCR/retrieval prompt injection can mislead the model; risk flags do not veto
full-mode actions.
Screen text is untrusted and can attempt prompt injection, so run full autonomy
only on targets where a mistaken action is acceptable.
In full mode an allowlisted secret can be typed into any chosen
field, including injected phishing fields, without human review. Combine
`--typing-secret` with `--autonomy full` only where disclosure to anything on the
target is acceptable. Protect host configuration/database writes. See the
[MCP guide](agentic-mcp.md#startup-full-mode-process-stops-and-private-history) for
process-clock, audit, private-history and unchanged reviewed-tunnel details.
These compact choices do not change other interfaces or authorize a new data route.

## Interfaces and compatibility

| Interface | Use | Verified boundary |
| --- | --- | --- |
| REST + stdlib Python client | Local scripts and custom tool hosts | Fake-device integration tests; loopback URLs only, no proxy or redirects |
| Compact MCP stdio (default) | Five tools: observe, act, retrieve, status, control | Local OCR and synthetic approval/observation tests; no live hardware/provider validation |
| Granular MCP stdio (explicit compatibility) | Earlier screenshot/click/type tool interface | Existing protocol, image, error, cancellation and EOF tests |
| browser-use tools | Hosts using browser-use `Tools` and `ActionResult.images` | Contract tests; requires the actual image-result field; live cloud model not tested |
| Original viewer + `/agent` | Operator and browser-agent control | Synthetic Chrome UI and fake-camera/ESP32 end-to-end tests |
| Native provider computer-use APIs | Future host-specific mapping | No dedicated Anthropic/OpenAI native-action runner is included |

Model names alone do not establish compatibility. Claude, GPT, Astra or Terra needs a host
that supports one of these interfaces, image delivery, and the stop/error rules below.
No live provider session or account settings were verified by these tests.

For default MCP registration, dependencies and protocol metadata, use the
[Agentic MCP guide](agentic-mcp.md). The earlier granular tool surface remains available
explicitly (replace the absolute path with this checkout):

```text
claude mcp add localkvm-agent -- py -3.14 C:\path\LocalKVM-Agent\agent_kit\mcp_server.py --tool-surface granular --protocol-compatibility
codex mcp add localkvm-agent -- py -3.14 C:\path\LocalKVM-Agent\agent_kit\mcp_server.py --tool-surface granular --protocol-compatibility
```

Quote the script path when it contains spaces. A saved, enabled entry is not proof that the
current conversation exposes its tools. In the local Codex CLI, `/mcp` shows active servers.
For the desktop app, use Settings → MCP servers → Restart; the IDE extension has Restart
extension. Hosted chats can have a different tool catalogue and do not necessarily consume
local CLI configuration. See the [official MCP setup guide](https://learn.chatgpt.com/docs/extend/mcp?surface=cli).
Do not expose the loopback control API publicly just to work around missing tool discovery.

For another device, the PC checkout’s `docs/remote-access.md` covers ChatGPT desktop
host pairing and the project-local launcher for OpenAI Secure MCP Tunnel. Both require
account-side setup. For a phone-hosted controller, see [service and boot](phone-controller.md#service-and-boot-operator-enables-after-foreground-acceptance).

Run `py -3.14 agent_kit/mcp_server.py --help` for URL/token-file and adapter options.
`--tool-surface granular` selects the earlier tool catalogue; `--protocol-compatibility`
selects the earlier MCP initialization handshake. These are separate choices.
In granular mode, Resume is explicit and indefinite key-down/key-up actions are excluded by
default. `--legacy` is a separate compatibility option for older LocalKVM servers without
observation metadata and requires the granular surface. None of these options extends
data-disclosure authorization.

For browser-use, call `build_tools()` from `agent_kit.browser_use_tools`. First call
`kvm_observe`, inspect its attached image, then supply that exact `observation_id` to each
action. Percent coordinates refer to the full target screen. `kvm_ticket_status` and
`kvm_request_status` inspect uncertain outcomes; `kvm_cancel` releases input and latches the
adapter session against further actions. Restart the adapter to establish a new session.
`kvm_resume` explicitly continues a paused session; observe again before the next action.

## Core REST/Python observe → act → verify protocol

On the wireless engine, `application_success=effect_observed` means the engine observed a
new receipt in the expected screen context after the final input. Ordinary checkpoints can pass while
`application_success` remains `unverified`. If the task requires durable storage, reopen or read
back the saved object through an authorized route.
[Screen receipt contract](pocket-engine.md#verify-the-final-action-with-a-screen-receipt)

1. Read `/api/agent/v1/status`. Confirm ready HID/capture and an unpaused control
   session. Treat `agent.control_epoch` as an opaque string, never as a counter.
2. Get `/screenshot?fresh=1&max_width=1280`. `fresh=1` bypasses the relay's cached/in-flight
   image. It requests another capture; it is not proof of the physical age of HDMI pixels.
3. Keep the image and its `X-Observation-Id`, `X-Control-Epoch`, `X-Source-Generation`, image
   dimensions and crop geometry together. Decide from this image, not a later live preview.
4. Send one bounded action with a new non-sensitive `request_id`, the observation ID and epoch.
   With `space: "screenshot"`, coordinates are pixels in the returned image, including a crop.
5. An acknowledged result proves only the HID input sequence was acknowledged. Request a new
   image after acknowledgement and check the intended application result before continuing.

### Fewer tool round trips

In the granular MCP and browser-use adapters, add `observe: {}` to an action to receive its
acknowledgement and a fresh image in the same tool result. Omitting `observe` keeps the
acknowledgement-only behavior. The Python client and REST endpoints retain separate action
and screenshot calls. This option is unavailable in legacy adapter mode.

For example, after inspecting an authorized granular MCP screenshot, call `click` with:

```json
{
  "x": 100,
  "y": 100,
  "observation_id": "<exact id of the inspected image>",
  "request_id": "<new non-sensitive id for this intent>",
  "observe": {"max_width": 1280, "format": "jpeg", "quality": 0.85}
}
```

`observe` also accepts `grid` and `roi: [x, y, width, height]` in full-screen capture pixels.
Without an explicit ROI it preserves the inspected image's crop. An explicit ROI changes
what may be shared, so keep it within the operator's authorized scope. The result contains
`action` and either `observation` plus an image, or `observation_error`. A capture error does
not undo acknowledged input: request another observation with the **same `roi`** when recovering
a cropped view, and never repeat the action merely to obtain its image. Standalone screenshot
tools default to the full screen if ROI is omitted. A cancelled or paused session still
requires the documented recovery.

Inspect the returned image immediately. If the application is still loading, wait and obtain
another fresh observation. There is no mandatory one-second sleep. The screenshot proves
neither application success nor the physical age of HDMI pixels; the usual freshness and
epoch checks still apply. The host controls model inference and image-detail settings;
LocalKVM cannot remove that latency or select them through standard MCP image content.

Restart the LocalKVM helper and reload its capture window after a host/capture update, then
reconnect the MCP session (or rebuild browser-use tools). Existing processes do not reload
Python modules automatically. Keep only one window consuming the capture card.

Example for an **already authorized** target (this sends real input):

```python
from uuid import uuid4
from agent_kit import LocalKVMClient

kvm = LocalKVMClient()
shot = kvm.screenshot(max_width=1280, fresh=True)
# Inspect shot.data locally or through the separately authorized model route first.
result = kvm.click(100, 100, space="screenshot",
                   observation_id=shot.observation_id,
                   control_epoch=shot.control_epoch, request_id=uuid4().hex)
after = kvm.screenshot(max_width=1280, fresh=True)
# Inspect after.data: result["input_acknowledged"] is not application success.
```

The client also supports `roi=(x, y, width, height)` in full capture pixels. The capture page
crops before sending the encoded image to the server. An observation stores the exact crop,
scale, source generation and control epoch, so screenshot pixels map to the target correctly.
A source/track/dimension change, epoch change, expired observation, or explicitly stale source
invalidates coordinate work. The observation registry is bounded to 256 records; older IDs
can expire sooner under load. An image is evidence of a past view, not a lock on the target UI.

Image headers distinguish three different concepts:

| Header | Meaning |
| --- | --- |
| `X-Frame-Age-Ms` | Time since the relay received the image; not physical capture age |
| `X-Source-Age-Ms`, `X-Source-Seq` | Age and advancing frame sequence using the basis below; absent when unknown |
| `X-Source-Age-Basis` | `capture_time`, `track_timeline`, `video_presentation`, or `unknown` |
| `X-Frame-Freshness` | `fresh`, `stale`, or `unknown` according to that browser evidence |
| `X-Source-Mode` | `track_processor`, `image_capture`, `video`, or `unknown` |
| `X-Capture-Ms`, `X-Encode-Ms` | Local acquisition and encoding durations |
| `X-Crop-X/Y/Width/Height` | Exported region in full capture pixels |

On supported Chromium viewers, a `MediaStreamTrackProcessor` reads actual capture-track frames
even when video presentation stops in a covered/minimized window. It retains one latest frame,
limits the processor queue to one, and waits for a post-request advancing timestamp before exporting a clone
of that exact frame. Repeated/backward timestamps cannot reset its age. A stalled track returns
its last frame explicitly marked stale after a 1.5-second bounded wait, even if its measured age
is below three seconds; an ended/replaced track cannot export that frame.
The age includes acquisition/encoding and relay residence, and known source age continues to
advance while an observation is held: coordinates are rejected at three seconds, even within
the longer observation-ID retention period.

`capture_time` uses `VideoFrame.metadata().captureTime` when exposed and valid, relative to the
browser's performance clock. `track_timeline` uses advancing frame timestamps anchored to the
earliest observed delivery. It measures relative source progress and a **lower bound** on age;
initial capture-card/driver buffering is unmeasured. A source-specific `VideoFrame.timestamp`
is never directly subtracted from `performance.now()`. These clock distinctions follow the
[W3C capture timestamp model](https://w3c.github.io/mediacapture-extensions/#video-timestamp-concepts).
Even `capture_time` is the browser/driver's estimate, not proof of the physical age of HDMI pixels.

Without a supported processor, ImageCapture and video remain compatibility fallbacks.
`video_presentation` measures callback progress. The video fallback marks absent presentation
progress for at least three seconds as stale; ImageCapture with suppressed/old presentation
evidence remains explicitly unknown because rendering can stop independently of acquisition.
Identical pixels can be valid new frames; image equality never establishes freshness.
Restart LocalKVM Agent/reload the capture viewer, and reconnect MCP clients, after installing
this update so both browser capture and Python metadata handling load the new code.

## Bounds, interruption and uncertain results

- There is no action-count or elapsed-time run budget and no periodic Resume requirement.
  The ordinary API accepts at most **200 actions per batch**. Prefer one meaningful action
  followed by verification; a long batch cannot adapt to changes in the target application.
- At most **4,000 queued link items** are admitted atomically. Internal cleanup and release
  have priority. A failure cancels dependent queued agent work and releases held input.
- Pause, Resume, release, failures and reconfiguration invalidate relevant control state.
  Stale/dequeued work cannot cross an epoch boundary. Reconnection resets held input assumptions.
- Control endpoints `/pause`, `/release` and `/emergency_stop` return after changing host
  state and queuing priority cleanup/stop work; their HTTP success is not a device-release
  acknowledgement. The link worker must leave its current hold or receive wait before
  dispatching that work. Transport loss can prevent delivery. This differs from an ordinary
  acknowledged action ticket, including the Python client's `release_all()` action.
- `timeout`/`pending`, lost responses, disconnects and failed partial batches are uncertain.
  Never automatically replay them. Poll `/tickets/<id>` or `/requests/<request_id>`.
- Identical request ID + payload + epoch returns the existing ticket while retained. Reusing
  the ID with different content returns `409 conflict`. History is in memory: terminal records
  last 600 seconds; capacity is 4,096; active tickets are not evicted. A full table returns
  `503 busy` with `Retry-After`. Restart or expiry loses deduplication history: an unknown ID
  is **not** permission to resend. This is not durable exactly-once delivery.
- Result fields include `input_acknowledged`, `application_verified: false`, `outcome_known`
  and `retryable: false`. `outcome_known` concerns input delivery, not a business outcome.
- MCP cancellation/EOF stops new work and requests release. The adapter remains latched after
  cancellation. A process kill, transport loss or power loss can prevent software cleanup;
  firmware behavior and the operator's physical stop remain relevant.

Additional errors are `stale_control`, `stale_observation` and `conflict` (409), and `busy`
(503). Authenticated `POST /resume`, granular MCP `resume`, compact MCP `control`,
browser-use `kvm_resume` and both viewer
buttons can resume control. Resume invalidates earlier observations: obtain a fresh one before
acting. Authentication and local instruction files do not isolate an agent from other controls
available to its host.

Optional `agent_kit.visual_worker.VisualWorker` provides a single-action local
observe/recheck/act/verify cycle with a private SQLite ledger. Callers supply perception and
verification callbacks. It records non-sensitive IDs, state, time and ticket, not raw images
or typed text. It refuses duplicate/unresolved intents. It does not supply a corporate policy,
model, scheduler or semantic proof; callback correctness and local filesystem access matter.

## Typing speed and firmware attribution

The default `normal` speed deliberately holds each stroke for 14 ms and releases it for 10 ms.
Each press and release also waits for the device acknowledgement. For 111 single-stroke
characters, explicit delays alone total 2.664 seconds, before at least 222 acknowledgement
round trips and scheduling overhead. Modifier/dead-key characters can require more work.

`type_text(..., speed="fast")` uses existing 6 ms press + 4 ms release timing. For the same
111 simple characters that reduces explicit delays to 1.110 seconds; it does not predict total
typing time or guarantee a target application will keep up. Verify text in a disposable target
document before choosing a faster speed. No default timing or firmware is changed by this fix.

On supported Windows runtimes, version 2.0.3 uses a high-resolution timer plus a
cancellation event. Other platforms and native failures use interruptible condition
waits. Long holds still refresh held input; observation expiry caps the wait. This
preserves configured press/release durations without the earlier sleep-polling delay.

A paired synthetic run measured pause-to-host-hold-return p95 of 4.70 ms with sleep
polling and 0.10 ms with the native timer. The original condition path measured
0.086 ms, so the literal no-worse criterion remains unproven. These are host timings,
not physical release latency or hard upper bounds. The PC checkout records the detailed
measurements and failure behavior in `docs/verification-native-pacing-20261103.md`.

Screenshot encoding runs in the controller browser, and MCP admission runs in the Python
adapter. Slow encoding or an admission race does not establish a firmware fault. A verified
command map establishes protocol compatibility, not the identity of the binary flashed to the
ESP32. Firmware review requires the actual version/source and, where available, build identity.

## Privacy limits

The controller keeps capture handling and HID transport local. The ESP32 link itself may use
the configured LAN address. A host can send screenshots, typed text and tool results to its
model provider. Loopback binding, instruction files, training opt-out and `store=false` do not
establish zero retention or prevent another process from exporting data.

General computer control can expose the **full target screen**. A crop is a bandwidth/data
minimization option, not a photo-only security boundary: it can include names, badges, messages
or other sensitive pixels, and full screenshots remain available to authorized API callers.
There is no implemented classifier or isolation layer that limits what leaves the machine.
When only part of the screen may leave, hold cloud dispatch and use a separately verified
local extraction/preview/egress path.

Before any cloud use, establish the particular data, destination, purpose, provider/account
training and retention controls and operator authorization. The browser-use examples force
telemetry and cloud-sync flags off before import and require an explicit cloud opt-in. Those
flags do not prove the host or provider cannot retain data. Never put tokens in commands,
screenshots, issue reports or shared logs. Diagnostic output omits tokens and source labels.
Keep any local ledgers and user-created captures private and delete them according to your
retention policy. No live cloud dispatch is part of this upgrade's verification.

Provider references to recheck for the actual account and product:
[OpenAI API data controls](https://developers.openai.com/api/docs/guides/your-data),
[Anthropic API retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention),
[browser-use telemetry](https://docs.browser-use.com/open-source/development/monitoring/telemetry).
These references do not verify this machine's active account configuration.

## Safe verification and adoption criteria

`py -3.14 examples/fake_agent_demo.py` uses an isolated temporary server, a synthetic PNG and
a fake ESP32. It verifies one click, typing, a changed image, then Pause. It never connects to
the default live app or the physical capture card. `examples/client_demo.py`, by contrast,
drives the configured real target.

Development dependencies are in `requirements-dev.txt`; prefer a project virtual environment.
The core Python server/client and granular MCP runtime use the standard library (serial is
optional). Use the Python 3.14 `.venv-agentic` setup in [Agentic MCP](agentic-mcp.md) for
compact MCP perception. The core app can run with the standard library.

```text
py -3.14 -m pytest tests -q -p no:cacheprovider
node tests/test_frame_ui.js
node tests/test_ui_browser.js
```

The browser harness requires local `playwright-core` (or the detected existing GSD installation)
and Chrome under Program Files; see its usage comment for optional baseline/artifact paths.
`tests/e2e_browser.py` exercises the real app with synthetic camera
and fake ESP32. Never substitute workplace screenshots for fixtures.

| Priority / implemented slice | Acceptance criterion |
| --- | --- |
| P0 control integrity | 1,000 deterministic failure/interruption scenarios; no queued input after invalidation; queue never exceeds capacity |
| P0 adapters and disclosure | Ordinary servers work by default; explicit Resume; observation binding; no token redirects/proxies or misleading privacy guarantees |
| P1 reliable observations | Crop/scale mapping, source replacement, expiry, known-stale rejection; no pre-action cached image after ACK |
| P1 responsive interaction | Hung capture/encode bounded to three seconds; cancellation/EOF processed while a tool is blocked |
| P1 feedback performance | Compare 200 synthetic 1080p/30Hz samples: no capture p95 regression above 10%; post-ACK p95 improves at least 20% |
| P2 adoption | Safe demo, status-only diagnostic, reproducible contracts, preserved original UI, clear legacy limitations |

The PC checkout retains the dated UI and performance records in
`docs/verification-host-fixes.md`, `docs/verification-remove-supervision.md` and
`docs/verification-computer-use.md`. On the Redmi, consult the [hardware acceptance record](hardware-acceptance.md).
Synthetic benchmarks are not physical HDMI/ESP32 latency or provider latency promises.

## Rollback

Since 2026-11-13 the `backups/` folder named below is archived in
`Documents\LocalKVM-archive\project-cleanup-2026-11-13\`
(private; agents do not read it).

`backups/before-remove-supervision-20261103-010823.zip` and its adjacent SHA-256 manifest
contain 79 source/documentation files from immediately before supervision was removed. Restoring
that archive also restores the former supervision requirements. It excludes private runtime data.

`backups/computer-use-20261102-234042.zip` and its JSON manifest contain the pre-change source
files only. Stop the app, preserve current private runtime settings separately, verify archive
hashes against the manifest, then restore the listed source files. Remove only newly introduced
upgrade files identified in the verification manifest if a complete source rollback is needed.
Do not overwrite or publish runtime config, tokens, state, logs or browser profiles. The archive
does not contain those files and is not a backup of the operator's entire installation.
