# Use LocalKVM from another device

LocalKVM's MCP server runs on a controller. The existing desktop arrangement
uses the Windows PC; the standalone arrangement below runs the wireless server
on an Android phone. A remote client needs a connection to that controller;
editing local Codex configuration alone does not create one.

## Choose a connection

| Client | Connection | What still needs verification |
| --- | --- | --- |
| ChatGPT phone, continuing work on this controller | Pair with the ChatGPT desktop host | Account availability, pairing and actual remote MCP discovery |
| ChatGPT web / private plugin | OpenAI Secure MCP Tunnel, using the launcher below | Tunnel entitlement, runtime key, workspace association and remote tool call |
| ChatGPT mobile using that plugin | Install the private plugin on the same account/workspace | Plugin availability on that phone; not every rollout is guaranteed |
| Claude or another MCP host | Existing stdio server on a reachable host | OpenAI's tunnel is not a universal endpoint for other providers |

The controller, LocalKVM viewer, capture card and ESP32 must stay available. This
change does not add task scheduling, wake-on-LAN or multi-user control arbitration.
Use one controlling conversation at a time.

## Any MCP client over a private network

`agent_kit/http_transport.py` serves the same MCP server on one authenticated
endpoint, `POST /mcp`, for clients that cannot launch a local stdio process.
It binds `127.0.0.1` unless told otherwise, needs a bearer token file of at
least 32 characters, checks Host and Origin, and has no TLS of its own.

To reach it from elsewhere, put the controller on a private mesh VPN (Tailscale
or WireGuard) and bind to that interface's address. Do not forward a public
port. Screens and typed text then travel to whichever client and model you
connect, so the data-route rules in [AGENTS.md](../AGENTS.md) apply. Options,
client snippets and what was tested are in [LLM providers](llm-providers.md);
the phone-as-controller assessment is in the
[speed findings](research/pocket-agent-speed-20261112.md). Nothing in this
section has been exercised against a real remote client.

## Standalone phone controller (no Windows PC)

Status on 2026-11-12: Termux, Python dependencies and synthetic local OCR now
run on the phone. Synthetic loopback MCP checks passed: six tools, 23 workflows,
HTTP 401 without a bearer, paused startup and autonomy off. Subsequent live
setup provisioned credentials under explicit operator authorization, passed
neutral board acceptance, and enabled a supervised loopback service. A real
service restart and temporary PC-to-phone ADB-forward MCP probe passed; the
forward was removed. **Private-network access and control with Windows off remain
unverified.** The
feature record is [specs/pocket-standalone](../specs/pocket-standalone/spec.md);
installing and starting the controller is in the
[phone controller guide](phone-controller.md).

```text
remote agent or LLM -> private network -> Android phone (Termux) -> ESP32-S3 -> Pro Micro -> target PC
```

The phone runs the same compact server behind the same authenticated endpoint
(`python -m wireless_kvm.remote`). It starts without a device session and
without input authority, so a crash, a restart or a reboot resumes nothing.
The phone and the S3 share one Wi-Fi network; the phone needs its own Internet
connection for the private network.

### Choosing the private network

The endpoint has no TLS, so the private network supplies the encryption and
decides which devices can reach the port. Three arrangements fit; which one to
use is the operator's choice.

| Arrangement | On the phone | Endpoint options | Client logging | Evidence |
| --- | --- | --- | --- | --- |
| A. Tailscale Android app | A VPN service for the whole phone | `--bind-route 100.100.100.100` binds the phone's own tailnet address | Tailscale documents an opt-out for Windows, macOS and Linux and none for Android | Community guides reach a Termux service this way; not tried here |
| B. `tailscaled` inside Termux | A userspace daemon, no root and no Android VPN slot | Default loopback bind plus `--allow-host <phone tailnet address or name>`, because the daemon hands inbound connections to loopback | `TS_NO_LOGS_NO_SUPPORT=true`, as documented for Linux | A third-party README reports that stock `tailscaled` 1.104.0 or later runs in Termux unpatched; the loopback hand-off is to be confirmed on the phone |
| C. WireGuard app | A tunnel to an endpoint the operator runs (home router or small server) | `--bind-route <address of the tunnel peer>` | None by design | Not tried; needs a reachable endpoint |

`--bind-route PEER` binds the local address that routes to `PEER` and refuses
anything that is not loopback or a private range, so the endpoint never listens
on a wildcard or public address. `--allow-host` only widens the Host check of a
loopback listener; it does not change where the endpoint listens. Do not use
Tailscale Funnel or a forwarded port: both make the endpoint public.

Sources, read 2026-11-12:
[Tailscale logging and opt-out](https://tailscale.com/docs/features/logging),
[Tailscale userspace networking](https://tailscale.com/docs/concepts/userspace-networking),
[tailscale-termux-cli README](https://github.com/bropines/tailscale-termux-cli)
(third party; its statement about stock `tailscaled` is not verified here).

Later local check: the official 1.104.6 ARM64 archive passed its published
SHA-256 check, and `tailscale version`/`tailscaled --help` execute under Termux.
The help exposes `-no-logs-no-support` and `userspace-networking`. the operator then
explicitly approved activation with client logging disabled. The userspace daemon
is now running under runit as `pocket-tailscale`; its actual process arguments and
environment verify `--tun=userspace-networking --no-logs-no-support` and
`TS_NO_LOGS_NO_SUPPORT=true`. State/socket paths are under the phone's private
`~/.local/state/pocket-tailscale` (mode 700), with bounded local service logs.
MCP stays on loopback. Phone enrollment now passed: backend `Running`, online,
with client logging disabled. A deliberate Tailscale service restart retained the
same private addresses and recovered without another sign-in. No second peer is
enrolled yet, so remote client access remains unverified.
Client logging opt-out does not remove coordination metadata: Tailscale's
[privacy policy](https://tailscale.com/legal/privacy-policy) lists device/network
metadata and purpose-dependent retention without a fixed general duration.
Specific provider authorization and phone sign-in are now complete. Never print
its login URL, state keys or bearer token into a transcript.

**Android 12 compatibility workaround:** the official Linux ARM64 1.104.6 daemon
accepted the first sign-in but crashed immediately afterward with `SIGSYS` in
`syscall.faccessat2`, reached through automatic-update detection. The supervisor
restarted it in `NeedsLogin`; the user's sign-in had succeeded. After starting
the enrollment request and before approving its page, run the following with
the private socket option described below:

```text
tailscale set --auto-update=false --update-check=false
```

This avoids the failing auto-update probe. Updates for this manually installed
binary must be checked and installed manually. No root, seccomp change, replacement
binary or compiler install was needed. Enrollment and daemon restart then passed.
The upstream [callback](https://github.com/tailscale/tailscale/blob/v1.104.6/ipn/ipnlocal/local.go)
returns before probing update support when the update preference is explicitly
set. Do not repeatedly issue new login requests to diagnose this crash.

The existing Boot hook starts runit, which supervises both services. Manage this
daemon with `sv status pocket-tailscale` / `sv down pocket-tailscale` in Termux.
Its CLI is `~/.local/opt/tailscale-1.104.6/tailscale` with
`--socket=$HOME/.local/state/pocket-tailscale/tailscaled.sock`. The first enrollment
uses hostname `pocket-agent`, `--accept-dns=false`, `--accept-routes=false` and
`--ssh=false`; no exit node, subnet route or Funnel is configured. The controller
now has `BIND_ROUTE=127.0.0.1` and `ALLOW_HOST` set to the phone's exact tailnet IPv4
address. The launcher passes one quoted `--allow-host` argument; the HTTP server
validates it. After a controller restart, a loopback probe using that Host returned
HTTP 200; missing bearer returned 401, invalid Host/Origin returned 403. Six tools,
23 workflows, paused state, autonomy off and zero admitted actions were verified.
These Host checks do not substitute for a connection from another private peer.

### Who can be the remote agent

- An MCP client on a device inside the private network, such as Claude Code or
  Codex on a laptop: register `http://<phone private address>:8767/mcp` with
  the bearer token, as in [LLM providers](llm-providers.md).
- A model called from the phone itself: `python -m agent_kit.driver` with an
  OpenAI-compatible provider. It needs no inbound route, but screen text goes
  to that provider, so it needs `--allow-data-route` for that host and the
  operator's authorization of that route.
- Hosted chat products are not inside the private network. They need their own
  tunnel (the OpenAI tunnel below; its Android runtime is unverified).

Review mode stays the default. Approvals are given on the phone in a Termux
shell, or over SSH inside the private network. Full autonomy with action and
time limits remains the operator's startup choice.

### Validation, in order

1. On the phone over loopback, S3 off: a request without the bearer token is
   refused; `tools/list` returns six tools; `run` with `{"list": true}` returns
   the workflows.
2. From a second device on the private network: the same two requests against
   the phone's private address; a port scan of the phone's Wi-Fi address shows
   the endpoint is not listening there.
3. With the Windows PC switched off: step 2 again, then one observation, one
   input and one checkpoint on the target.

Each step is recorded in
[the feature tasks](../specs/pocket-standalone/tasks.md) when it has actually run.

## Controller location matters

On 2026-11-15, native Codex on the Redmi owned the wireless controller through
stdio, and the earlier phone HTTP service was disabled. Verify the current owner
before starting another controller. The November 23 cross-host tests used an
isolated Termux interpreter and did not deploy a new service. Internet access for
Codex or Jev does not make the ESP's private HTTPS address reachable from another
network. [Phone controller guide](phone-controller.md)

For remote operation with the Redmi left beside Pocket, the existing private
network/phone endpoint design above can be used after deliberately switching the
single controller mode and validating another enrolled peer. This is not yet an
accepted remote deployment.

If the Redmi travels with the operator, the default non-tailnet ESP firmware
stays LAN-only (it supplies neither a Tailscale client nor an outbound internet
relay) and would need a local gateway/subnet route; Tailscale documents that
pattern for devices without a client:
[devices without Tailscale](https://tailscale.com/docs/reference/devices-without-tailscale).
Keep access scoped to the intended device/service.

Because the installed Termux Tailscale daemon uses userspace networking, native
Python traffic does not automatically enter it without an explicit proxy-aware
transport; see [userspace networking](https://tailscale.com/docs/concepts/userspace-networking).
WAN latency also needs capture-freshness acceptance; moving traffic to the
internet is not a correction for an existing capture failure.

Later on 2026-11-15, the operator selected the direct embedded Tailscale endpoint
(no VPS or additional physical gateway; candidate analysis is in
[the direct-internet assessment](research/pocket-direct-internet-20261115.md)).
The optional HD Tailscale firmware (`esp32s3_capture_tailnet_hd`) and explicit
phone userspace-proxy transport (`--outbound-http-proxy-listen=127.0.0.1:1055`,
`--tailscale-proxy`, `--pin-certificate`) were subsequently implemented, flashed
and enrolled on 2026-11-16, with authenticated phone-to-ESP HTTPS working over
Tailscale. See [direct ESP tailnet connection](pocket-tailnet.md) for the
deployed transport, operator settings, Android loopback-proxy caveats and
remaining outside-LAN/mobile-data/soak acceptance steps. The earlier relay/VPS
suggestion is no longer the selected architecture.

## Phone: pair the existing desktop host

Use current ChatGPT apps on both devices, signed into the same account and workspace.
On the controller's desktop app, open **Settings → Connections → Control this Mac or PC**
and complete its setup/QR pairing on the phone. Select that host when starting remote
work. Keep the desktop app running and the controller awake. The supported pairing
flow starts in the desktop app, rather than the CLI or IDE.

Ask the phone session to call LocalKVM `status` first. If its tools are absent, verify
the host's MCP configuration and selected remote host. A connection to Work Cloud
is not proof that it is using this controller's local MCP servers.
[Official remote connection instructions](https://learn.chatgpt.com/docs/remote-connections)

## Web: start the private tunnel

This checkout includes a launcher for the official Windows amd64 tunnel-client
**v0.0.19**. The downloaded archive and extracted executable are checksum-verified;
the launcher pins the executable checksum. This is a project-local installation,
with no global package install or firewall change.

1. Start `LocalKVM.bat` and connect the capture/HID hardware. Check locally
   (the launcher verifies `.venv-agentic\Scripts\python.exe`,
   `agent_kit/mcp_server.py`, the pinned client binary and LocalKVM status):

   ```powershell
   & .\.venv-agentic\Scripts\python.exe -m agent_kit.remote_tunnel --check
   ```

   This reads status and verifies the client binary and compact runtime. It does
   not capture an image, send keyboard/mouse input, launch an MCP session or
   connect to OpenAI.

2. In [Platform tunnel settings](https://platform.openai.com/settings/organization/tunnels),
   create or select a tunnel associated with the intended ChatGPT workspace. Create a
   restricted runtime key for it. Account eligibility must be checked in that UI;
   a ChatGPT subscription alone is not evidence that Tunnels access is enabled.

3. Double-click **`Remote-MCP.bat`** (which invokes the stdlib launcher via
   `py -3.14`; the child MCP server always runs inside `.venv-agentic`). Enter
   the tunnel ID, then enter the runtime API key at the hidden local prompt. Do
   not paste credentials into a chat. For a terminal:

   ```powershell
   & .\.venv-agentic\Scripts\python.exe -m agent_kit.remote_tunnel --run --tunnel-id tunnel_YOUR_ID
   ```

   Add `--protocol-compatibility` when an older tunnel client requires the
   legacy MCP `initialize` handshake and initialized notification (disabled by
   default). The tunnel launcher stays in reviewed (`--autonomy off`) mode and
   never forwards autonomy or stop flags. `CONTROL_PLANE_API_KEY` is also
   accepted from the current process environment.
   The launcher does not save the key or put it in command arguments. It exists in
   process memory/environment while running; this is not protection against a
   compromised controller or privileged local processes. Run only one tunnel client
   for a given tunnel ID. Keep the launcher open; Ctrl+C stops it.

4. The local health URL is written to `.remote-mcp/health-url`. Open its `/ui` locally
   and verify readiness **and active polling**. Neither a local readiness check nor
   a running process proves that the key is authorized or the cloud is connected.

5. On ChatGPT web, open **Plugins → + → Add custom MCP server → Connection: Tunnel**.
   Select that tunnel and create/install the private plugin. The LocalKVM bearer
   token stays on this PC; never paste it into a plugin URL or upload it. This stdio
   server has no additional end-user OAuth layer. Workspace/tunnel access must be
   restricted to the intended operator.

6. In a new chat with the plugin available, call `status`. Expect agent kit
   version **3.0.0** with an enabled API, unpaused agent, connected HID and
   available capture. Discover the **5** compact tools (`observe`, `act`,
   `retrieve`, `status`, `control`) in reviewed (`--autonomy off`) mode; pass
   `--protocol-compatibility` to the launcher if the client requires legacy
   initialization. Then test the same plugin from the intended phone. Only
   successful calls from those clients establish remote availability.

See [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
for current account permissions and setup. Mobile plugin availability varies;
verify it on the intended device using the [plugin guide](https://learn.chatgpt.com/docs/plugins).

## Data route and controls

When enabled, the route is: remote ChatGPT → OpenAI tunnel → this PC's stdio MCP
server → loopback LocalKVM API → ESP32/HDMI target. Requested tool results travel
back through OpenAI. **Screenshots returned by MCP reach OpenAI even with training
disabled.** Turning training off controls training use; it does not establish
local-only processing, no storage or zero retention. Account-specific training and
retention controls have not been verified by this setup.
[ChatGPT data controls](https://help.openai.com/en/articles/7730893-data-controls-in-chatgpt)
and [API data policies](https://developers.openai.com/api/docs/guides/your-data)
describe different product boundaries; API ZDR should not be assumed to cover a
ChatGPT conversation.

The launcher fixes the tunnel destination to `https://api.openai.com`, isolates its
environment from unrelated tunnel configuration, keeps the admin listener on
loopback and disables raw HTTP logging, tracing and Cloudflare tunnel mode.
It leaves LocalKVM's port **8766 loopback-only**. It does not create public ingress.
This transport does not automatically redact screenshots or enforce item-only
disclosure. Close unrelated content and use the existing ROI/crop workflow when
appropriate. Only share the target content authorized for the task.

ChatGPT's host can still apply tool confirmations or organization policies. The
launcher does not override them, mislabel write tools as read-only, or reintroduce
LocalKVM supervision. Authentication/pairing is a separate account setup step.

## Recovery and acceptance test

- **Local preflight fails:** fix its named readiness check; it never automatically
  resumes a paused agent. Inspect the viewer's link and capture status.
- **Binary missing or changed:** reinstall the pinned verified release; never bypass
  a checksum mismatch. See the installation commands below.
- **Tunnel unavailable / key rejected:** inspect the local client UI, account tunnel
  association and runtime-key permissions. Do not publish local logs with secrets.
- **MCP child exits:** the launcher exits rather than replacing the adapter silently.
  Restart it, reinitialize the remote MCP connection, and obtain a new observation.
- **Target action times out:** inspect its ticket/request status before retrying.
  An acknowledgement alone does not prove application behavior.
- **Privacy-sensitive screen:** stop before calling screenshot. Training settings
  do not change what the screenshot contains.

After authorizing disclosure of a non-sensitive test screen: create a new unsaved
text document on the target, type `LocalKVM remote test`, and verify it in a fresh
image. Record the initiating device, discovery/status success, action latency and
visual result. Never call setup complete based only on local tests. The earlier
request to write a brief description of the target screen remains pending until
an authorized screen observation and verified target input are possible.

## Reinstall the tested client

Run from this repository in PowerShell. These commands download public software;
they do not connect the target. Keep the third-party LICENSE/NOTICE files locally.

```powershell
$ErrorActionPreference = 'Stop'
$tunnelInstall = Join-Path (Get-Location) '.tools\openai-tunnel\v0.0.19'
New-Item -ItemType Directory -Force -Path $tunnelInstall | Out-Null
$tunnelArchive = Join-Path $tunnelInstall 'client.zip'
Invoke-WebRequest -Uri 'https://github.com/openai/tunnel-client/releases/download/v0.0.19/tunnel-client-v0.0.19-windows-amd64.zip' -OutFile $tunnelArchive
if ((Get-FileHash -LiteralPath $tunnelArchive -Algorithm SHA256).Hash -ne '1d0ecc3a54f2a51e27a635ac155f40fbb95df58c52cdeddf6c75532cc0bbeb25') {
    throw 'Checksum mismatch; do not execute this download.'
}
Expand-Archive -LiteralPath $tunnelArchive -DestinationPath $tunnelInstall -Force
& .\.venv-agentic\Scripts\python.exe -m agent_kit.remote_tunnel --check
```

Review future updates against the [official latest release](https://github.com/openai/tunnel-client/releases/latest)
and update the pinned hash only after verifying that release and launcher behavior.
