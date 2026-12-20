# Unified wireless agent

The compact agent can now use the wireless S3/Pro Micro bridge directly. This
connects wireless video and input to the existing OCR marks, optional visual
grounding, approval review, full-autonomy limits, loop detection and retrieval.
It does not use the original browser capture service or require `LocalKVM.bat`.

Use one controller for the device. Stop the old `wireless_kvm/mcp.py` host before
switching to this entry point; do not enable both entries against the same S3.
The hardware, its provisioning and firmware are unchanged.

## Start from an MCP host

Use the Python 3.14 `.venv-agentic` environment with its local perception
dependencies. Keep the existing device URL, token path and trusted certificate;
do not regenerate provisioning. The agent reads the token locally and verifies
TLS. The address below is a documentation example, not this device's address.

```powershell
& .\.venv-agentic\Scripts\python.exe .\agent_kit\mcp_server.py `
  --backend wireless --url https://192.0.2.20 `
  --token-file .\wireless.private\device-token `
  --ca-file .\wireless.private\device-cert.pem `
  --keyboard-layout fr
```

For the MCP host configuration, use absolute paths for Python, the script and
the two private files. The Windows wrapper builds those paths automatically:

```powershell
& .\wireless_kvm\start-agent.ps1 -DeviceUrl https://192.0.2.20 -KeyboardLayout fr
```

Linux with the same project and installed perception dependencies:

```sh
sh /path/LocalKVM-Agent/wireless_kvm/start-agent.sh https://192.0.2.20 fr
```

These are stdio servers for an MCP host. Launching one in a terminal by itself
waits for protocol messages; it does not open a UI or start an autonomous task.
Startup imports the local NumPy runtime before reading protocol messages. This
avoids a Windows native-library import deadlock on the first observation and does
not capture a screen or send input. OCR models still load on demand. Missing OCR
dependencies leave status/control available and are reported during observation.
The original REST backend remains the default when `--backend` is omitted.
Wireless currently requires the compact interface; granular/legacy options are
rejected before opening private files.

## One workflow

Operator context (2026-11-11): the operator reports that target-PC connection loss in
this setup means the target PC is sleeping. Check its sleep/wake state before
treating target unavailability as a hardware fault. Missing MCP tools or a stopped
local MCP host are separate conditions; target sleep alone does not explain them.
Do not wake, resume or send input without an authorized target task.

1. `status` reports the backend, connection, pause state, target keyboard layout
   and negotiated absolute pointing. Startup does not connect or capture.
2. After the operator authorizes control, `control {"command":"resume"}` acquires
   the device session and confirms its neutral input state.
3. `observe {}` gets a fresh image with numbered OCR targets. `observe` with
   `find` uses the configured local grounding service for an icon/visual target.
4. `act` references that exact observation and a target mark. In the default
   reviewed mode it first creates an approval. Approve through the existing
   local review interface, then submit the approved action.
5. Successful input returns a new observation. Inspect it to establish the
   application's result; transport acknowledgement alone does not prove success.
6. `control pause`, `release` or `cancel` latches interruption before waiting
   for active transport work, then requests neutral input. Resume requires a new
   observation. Cancelled MCP sessions must restart.

For efficient operation, use OCR marks for readable controls and `find` for visual
targets that need Holo. Inspect the observation returned by a successful action
and use it for the next step while valid; an automatic extra `observe` repeats
capture and OCR. If rendering is incomplete or the screen changed, observe again.
Compact results now include numeric [stage timings](agentic-mcp.md#efficient-observations-and-stage-timings)
for capture, OCR, optional grounding and action execution. They contain no screen
or text values and create no log files. Timing fields describe overlapping stages,
not an overall task-speed benchmark.

The built-in CPU OCR backend also reuses one bounded detection result for exactly
matching image bytes, geometry and control/source bindings, while validating and
rebinding every fresh observation. On a generated panel, repeated-frame OCR plus
overlay fell from 1563.10 to 22.23 ms; changed frames still run inference. See
[the performance report](research/performance-upgrade-20261111.md) for methodology,
memory retention, model accuracy tradeoffs and the current session limitations.

For explicitly authorized full execution, append these existing agent flags:

```text
--autonomy full --autonomy-stop-on-loop --autonomy-max-actions 100 --autonomy-max-seconds 600
```

Full mode does not bypass explicit initial connection, observation binding,
delivery checks or physical stops. Process action/time budgets survive Resume.
The separate default review database is `.tools/wireless-agent-approvals.sqlite3`.
See [agent setup](agentic-mcp.md) for the review interface and autonomy risks.

## Engine mode and protocol v3

Started with `--engine`, the same server adds a `run` tool that executes a
script or stored workflow as timed sequences with checkpoints, three execution
profiles, and text-only observations. See [engine mode](pocket-engine.md).
Inspect the negotiated capabilities at connection time. Legacy per-report transport
sends individual reports. Protocol v3 can execute a sequence on the device.
A transport resend reuses the same session, sequence and bytes. If delivery
remains uncertain, inspect status and a fresh observation before deciding how to
continue. Never submit a new input to replay an uncertain one. Firmware updates
require a separate operator decision. [Protocol and delivery barriers](wireless-protocol-v3.md)

## Optional services

`--grounding-endpoint`, `--grounding-model` and `--grounding-family` configure an
existing local visual model. `--corpus-root` selects a dedicated local reference
directory. These are the same options as the original agent; no model service,
download, indexing service or corpus is automatically created. OCR works without
grounding, and hardware control does not require retrieval. Never point retrieval
at the project or private credential directories.

### Local Holo GPU service

The selected profile reuses the earlier Herdr installation: **Holo2-4B IQ4_XS**,
the Q8_0 visual projector, and llama.cpp **b12202** (CUDA 12.4). Its model directory
is `%USERPROFILE%/herdr-work/localkvm/models/holo2-4b`; the runtime is the adjacent
`llama.cpp-b12202/bin`. No model download is part of startup.

Start the complete stdio stack with PowerShell 7.4 or newer, substituting the
already-provisioned device address for this documentation example:

```powershell
pwsh -NoProfile -File .\wireless_kvm\start-system.ps1 `
  -DeviceUrl https://192.0.2.20 -KeyboardLayout fr
```

This starts or reuses the expected healthy local model, then serves the existing
five compact MCP tools with OCR and grounding configured. Setup messages go to
stderr; stdout remains MCP-only. Starting the server does not connect to the KVM,
capture a screen or send input. An MCP client drives it through stdio.

Default autonomy is **off/review**. Full mode is an explicit operator startup
choice: append `-Autonomy full -MaxActions 30 -MaxSeconds 600`. It also enables
the existing loop stop. The saved Codex `wireless-kvm` entry now uses this wrapper
with `-Autonomy off`, and startup/tool timeouts of 90 seconds. This corrects the
earlier agent-made saved full-mode change. Reload/restart the Codex MCP connection
to pick up the new entry; saved configuration does not replace an active catalogue.

For the model alone, run `pwsh -NoProfile -File .\wireless_kvm\start-holo.ps1`.
It reports PID, readiness and whether an existing process was reused. Reuse checks
the listener, executable, weight/projector paths, alias and health. Unexpected
services are left untouched. The detached model survives MCP shutdown; its stdin,
stdout and stderr are discarded rather than inheriting the MCP pipe handles.

The GTX 1650 SUPER profile uses GPU offload, 2,048 context tokens, one slot and
1,024 image tokens. OCR remains on CPU. Model inference binds to `127.0.0.1:8080`
and advertises `holo2-4b-local`. Offline mode is enabled; logging, web UI, built-in
agent tools, slot monitoring and RAM prompt cache are disabled. Inherited
`LLAMA_*`, model-hub credential and proxy variables are removed from the model
child environment. These application settings are not an OS isolation boundary.

Both PowerShell launchers accept an operator-selected `-ImageTokens` value of
256, 512, 768 or 1024. The measured accuracy gate retained the 1024 default.
The 768 profile is experimental: it is faster but loses some previously correct
targets. Reuse requires the complete expected
launch command, including the image budget and offline/privacy settings. A
mismatched listener is refused and left untouched; do not run a second model to
work around that refusal. Benchmark smaller budgets on synthetic targets before
using them for real work.

Ordinary `observe` uses OCR. `observe` with `find` invokes Holo with a 20-second
deadline and adds an untrusted model-guess point. Codex remains the task planner;
Holo supplies visual target coordinates. A model guess is not permission or proof
of application success.

### Model selection and verification, 2026-11-11

The earlier Herdr handoff (local archive)
and 2026-11-08 reports already established a working IQ4_XS deployment. The later
Q4_K_M download duplicated that work. A fresh comparison used the same 60
synthetic cases through the production grounding client:

| Profile | Hits | Timeouts | Median changed image | Median same image |
| --- | --- | --- | --- | --- |
| Q4_K_M / b12110 | 52/60 | 0 | 9.86 s | 0.45 s |
| IQ4_XS / b12110 | 52/60 | 1, first request | 8.90 s | 0.45 s |
| **IQ4_XS / b12202** | **53/60** | **0** | **8.87 s** | **0.44 s** |

The selected profile is the best evidenced fit among these tested deployments,
not a claim of a universally perfect model. See the
[comparison record](research/holo-model-comparison-20261111.md) and its synthetic
JSON results for methodology, limits, hashes and current primary-source context.
Consult that record before installing another model or interpreting the earlier
55/60 benchmark as a result on this different dataset.

The corrected profile located Notepad's new-tab icon, clicked it and typed
`SYSTEM VERIFIED` followed by `Holo2 IQ4_XS + OCR + wireless KVM: OK`. Both inputs
were acknowledged; the returned image and OCR confirmed the result. This test
used a temporary full-mode process with a four-action budget, ending paused with
physical neutral release confirmed. No firmware was changed. A real cold startup
through the final wrapper discovered all five tools in 4.58 seconds and its MCP
client exited normally while the local model remained running.

## Reliability boundaries

- Grounded pointer actions require absolute support negotiated by both boards.
  They fail before input when only relative pointing is available.
- Images are decoded, cropped and scaled locally. Observations bind their crop,
  scale, full dimensions, device boot and local control epoch. The current frame
  is discarded before waiting for a newer frame so a buffered pre-action frame
  cannot satisfy a fresh observation.
- Stop, reconnect, detected source/geometry changes and unknown delivery
  invalidate existing observations. A late connection cannot clear a newer Pause.
- Exact request IDs retrieve retained results; changed payloads are rejected.
  Neither the adapter nor transport retries uncertain input. Status lookups do
  not issue input. Request history is bounded and refuses overflow.
- Status shares the control connection, keeping the transport within the S3's
  two TLS slots. An idle connection is replaced before writing a command; input
  requests are never retried. A drag uses one bridge plan with no status handshake
  while holding its button, and reports uncertainty if hold continuity is lost.
- Text is prevalidated before input and uses the selected US/French target layout
  with the fast profile: 6 ms hold and 4 ms gap. Each press and release still waits
  for its own acknowledgement. Input is limited to 256 characters and one
  30-second compound budget; a long or slow request can partially complete.
  Interrupted input triggers one best-effort neutral release outside that budget.
  Even a confirmed release leaves the interrupted action unknown and forbids
  replay. Longer text is rejected before input; split it into separate observed
  tasks. These pacing delays do not establish maximum USB or typing throughput.
- Pause and release are local to this host. Another program can replace the
  device session; do not run a second controller. Physical kill/reset behavior
  and the hardware watchdog remain unchanged. A transport timeout can delay
  neutral release; a queued release is not proof of physical release.

Development verification uses only synthetic images, fake endpoints and temporary
stores. A successful test run does not mean the running MCP host was switched or
that a live target workflow was performed. Real screenshots and input require the
operator's authorized target/data route, as described in [AGENTS.md](../AGENTS.md).
