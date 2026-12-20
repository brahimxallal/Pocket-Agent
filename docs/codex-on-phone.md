# Codex directly on the phone

The operator chose the phone-local client on 2026-11-13. The intended route is
Codex in Termux -> Pocket Agent over stdio -> the wireless KVM boards.
Hosted Codex calls require Internet access. Jev uses a separate optional online
perception route. Local script compilation and the synthetic engine replay run
without either provider’s API key. Tailscale is optional for remote maintenance.
A second Tailscale device is unnecessary for the phone-local route. ADB wireless
debugging is used for provisioning. [Engine guide](pocket-engine.md)

## Installed client

The November 23 replay loaded unified modules in a separate Termux interpreter. It did not
update the installed client or change controller ownership. The version below records the
earlier provisioning record.

The official Codex 0.169.0 ARM64 musl binary starts on this Redmi. Its archive
SHA-256 matches the digest published by the
[OpenAI release](https://github.com/openai/codex/releases/tag/rust-v0.169.0):
`97b97d87eea075c5cb7709c7f6156a451622a7667953ecda40e0276637196f3f`.
This is a digest check, not an independently verified Sigstore signature.

The binary is in `~/.local/opt/codex/0.169.0/`. The `codex` launcher supplies
Termux's CA bundle and uses the small Termux `proot` package to map its existing
DNS configuration and temporary directory to Linux paths. No Linux distribution,
Node installation, community Codex fork or root access is used. The unwrapped
binary starts but its device-login request fails; the wrapped request succeeds.
Interactive Codex uses `--no-daemon`.

## Use

The complete direct-control profile was installed and verified on 2026-11-14.
The phone now selects Terra 6.1 with medium reasoning, direct execution and
locally available operating guides. For repeatable installation after updating
the bundle, run in Termux:

```sh
cd "$HOME/pocket-agent"
python -B -m wireless_kvm.phone_codex --apply
```

The installer selects Terra 6.1/medium and direct execution without routine
approval prompts. It backs up every replaced file, preserves global Codex
configuration/authentication and existing device/Jev settings, and starts no
service or hardware action. It requires provisioned stdio settings; the old
HTTP controller must already be stopped/disabled. Without `--apply`, it only
reports the migration. Start a fresh Codex session after installation.

### Computer and Android skills

The portable `localkvm-controls` normal-control skill includes keyboard-first
browser procedures, verified engine batches and drawing guidance. Use this for
the HDMI target PC. The engine already supplies the actual PC tools; a desktop
Playwright/Chromium skill alone would not add that runtime to Termux.

The profile also installs the MIT [Phone Use skill](https://github.com/nidhoggfgg/phone-use-skills),
pinned to `275da270074c626fc34899a44968d6c5c884966b`, with its Python standard-library
client, references and license. `pocket_guides.read_guide(guide="android")` exposes
the instructions even before a new session discovers the skill. Native phone UI
control requires the separate [Android companion](https://github.com/nidhoggfgg/PhoneUse),
Android 11+, its local service and accessibility permission, and operator pairing.
The installer supplies the client only; no Android permission or pairing is implied.
It does not add an iPhone driver or a cloud service.

```sh
python "$HOME/.codex/skills/phone-use/scripts/phoneuse_client.py" list-devices
python "$HOME/.codex/skills/phone-use/scripts/phoneuse_client.py" pair --url https://PHONE_IP:8443
```

Compare the eight-digit code on the controller and phone before confirming the
pairing. Never automate that protected confirmation or bypass Android permission
denials. Same-phone use also needs its companion running while Codex continues
in Termux; this is separate from using the Redmi to control the PC. Check actual
capabilities after pairing, then observe/act/verify. Keep `~/.phoneuse.json` private
and let the client manage it. Updates preserve pairings and unrelated skills.

The PC checkout retains the selection record in `docs/research/phone-skills-20261114.md`.
For on-device setup and its acceptance limits see the [phone controller guide](phone-controller.md).

This phone is already signed in. On a new installation, sign in personally:

```sh
codex login --device-auth
```

Follow the displayed browser instructions. Never paste the code, authentication
cache or credentials into chat. See
[OpenAI's device-login guidance](https://learn.chatgpt.com/docs/auth#login-on-headless-devices).
Then launch:

```sh
pocket-codex
```

The phone launcher uses `--no-alt-screen`, Codex's supported inline scrollback
mode. On this Redmi, Codex 0.169.0's fullscreen tool-details view froze while
expanding an image result. Inline mode is the verified workaround; it does not
remove image input or change the controller's permissions. Start a fresh session
after a freeze; do not automatically replay an interrupted target action.

The working folder is `~/pocket-codex`, containing local operating instructions.
After migration, the launcher selects `~/.codex/pocket.config.toml` with
`gpt-6.1-terra`, medium reasoning, `approval_policy="never"` and explicit
`approval_mode="approve"` for the configured Pocket tools. The separate global
configuration is preserved. The previous profile was Sol/xhigh with review
enabled; that historical setup caused repetitive approval requests.

All six controller tools and the existing engine/Jev/OCR implementations remain
available. A second, read-only MCP server supplies `read_guide`: normal-control
and Karpathy skills, tool/engine documentation, phone setup, protocol, hardware
and observation guidance. The required skills are also installed under
`~/.codex/skills/`; Codex reads their bundled equivalents through the guide tool
instead of asking the user for unavailable files. No Windows path or shell
tool is required. Arbitrary file paths and symlinks are rejected.

The expanded profile enables Termux shell/file tools, image-file viewing, live
public web research and one Sol 6.1/xhigh helper. The main model remains Terra
6.1/medium. `sandbox_mode="danger-full-access"` permits native Termux commands;
commands run on the phone, while target-PC actions use Pocket tools. Helpers
must not control the hardware. Analytics, feedback uploads, shell snapshots,
additional apps, remote plugins and automatic history-derived memories remain
disabled. Codex and Pocket Agent share a Termux UID; this is not an Android OS
isolation boundary and instructions do not isolate private files.

The installer provisions `WORKFLOW_SAVE_DIR` and `CORPUS_ROOT` only when absent,
preserving custom settings. Their default locations are
`~/.local/share/pocket-agent/workflows` and `~/.local/share/pocket-agent/knowledge`.
Save procedures through `run.save_as`, and concise verified notes through phone
file tools. `retrieve` searches only the selected corpus. Neither location is
part of the application bundle, and upgrades preserve existing notes. Do not
store passwords, raw screens or private records in these folders.

For passwords, enroll an alias directly in the Termux terminal:

```sh
pocket-secret set work-login
```

Both password prompts hide input. Reopen `pocket-codex` after enrollment; use
`{{secret:work-login}}` in the existing typing interface. The password is loaded
locally at dispatch time, and routine typing output never includes its value.
`pocket-secret list` displays aliases only. To explicitly display one saved password,
use `pocket-secret show work-login`. the operator clarified that asking the agent to show
his own identified password/token authorizes that specific read and direct reply,
without a blanket refusal or another permission question. Normal login requests
still use hidden named-secret typing. Displayed values enter the terminal/tool
output and, when requested through Codex, the current conversation. They must not
be stored in notes or sent to other recipients/providers. Prefer hidden enrollment
over pasting passwords into chat or command arguments.
Enrollment registers `TYPING_SECRETS` and `TYPING_SECRET_DIR` in operator settings
with a private backup. The store uses owner-only POSIX files under
`~/.local/share/pocket-agent/typing.private`; it is not Android Keystore. No saved
password grants exist until the operator enrolls them. Full autonomy can type an
allowed alias into any field chosen by the model, so the intended login page and
field still need observation. Human Pause and uncertain-input protections remain.

## One controller and protocol compatibility

The local Codex MCP entry starts
`~/pocket-agent/wireless_kvm/termux/pocket-agent.sh` through Termux's shell.
The operator settings select `TRANSPORT=stdio` and
`PROTOCOL_COMPATIBILITY=1`. The installer selects `AUTONOMY=full` and `ENGINE=1`,
preserving layout, device/Jev paths and existing stop limits. Stdio requires no
HTTP bearer in the Codex environment.

The operator authorized coordinate scripts on 2026-11-14. The phone launcher supports
`ENGINE_RAW_POINTS=1` in its operator settings, with `ENGINE=1`, to forward
`--engine-raw-points`. Points in scripts are fractions from 0 to 1, not pixels.
The setting applies when the controller starts; reopen pocket-codex after a
change. Existing sessions retain their original options. The profile installer
preserves this operator selection. This enables coordinate targeting, not an
automatic replay of an earlier failed mouse demonstration.

Before selecting stdio, stop and disable the `pocket-agent` runit service.
Do not run the old HTTP service alongside Codex's controller. Codex owns the
stdio process lifetime; each new client starts a new, initially paused
controller. Status reports `agent.startup_pause=true` only while that untouched
initial state remains. the operator's 2026-11-14 direction authorizes initial readiness
when he requests a target task: Codex may call Resume and take a fresh observation
without another routine question. Status checks alone never Resume. Every
explicit stop, attempted Resume or connection failure clears the startup marker.
Human Pause and auto-stops still require his explicit instruction to continue.
A missing marker is never treated as initial readiness. Closing Codex does not
mean an uncertain physical action may be replayed.

The existing HTTP adapter has a shared legacy initialization/request-ID state.
Simply enabling its compatibility flag would not provide independent repeated
Codex sessions. The phone-local path uses the existing stdio server instead;
no new network proxy or changes to action authorization are required.

The profile launcher supports runtime commands such as interactive use and
`exec`. Current Codex rejects `--profile` on `app-server`; do not reuse the old
`pocket-codex app-server` probe for profile verification. Use plain `codex login`
for account sign-in.

For a deliberate return to remote HTTP operation: exit Codex, restore
`TRANSPORT=http`, then explicitly enable/start the background service. Remote
reachability and any input remain separate acceptance checks.

## Acceptance record

On 2026-11-14, the installed phone passed all 190 focused native tests. A real
Terra/medium session read the controls guide and completed exactly one synthetic
action with approval policy never, in 12.83 seconds. The hardware MCP was
replaced by a local fixture for this test, so no target input occurred. The
installer is idempotent; original source and operator files have separate
backups under ~/.local/state/pocket-agent/backup-before-direct-*.

All six real controller tools were discovered. Both a direct status request
and a real model status-only turn returned offline. A separate TCP check of
the configured board endpoint returned no route to host (errno 113). Thus the
model, guide access and approval migration are verified, but current hardware
reachability and actual target-task acceptance are not. Check board power and
Wi-Fi connectivity; do not replay an older interrupted action or treat this
as a reason to remove Pause or observation safeguards. No Resume, capture,
input or firmware change occurred during installation.

Provisioning and protocol checks are recorded in
the PC checkout at `specs/pocket-standalone/tasks.md`. Sign-in, a real model
turn and Windows-off/screen-off endurance must be distinguished from successful
binary startup and MCP tool discovery. Setup checks use status only; they do
not capture the target or send typing/clicks.

## Frozen interface recovery (2026-11-13)

Wireless debugging remained connected when the interactive interface froze at
`pocket.observe`. Codex's UI thread consumed approximately one CPU core while
its displayed timer stopped; the controller's worker threads were idle.
The hung Codex process was terminated, its controller exited, and terminal
input/mouse modes were restored. No target input or Resume was sent.

A synthetic MCP fixture returned a 1280x720 PNG of 2,012,368 bytes. In a
56-column terminal, the normal fullscreen view completed and idled. Focusing
the activity with F4 and expanding it with Enter reproduced the freeze:
201 CPU ticks over two seconds, with terminal output stalled. The same fixture
and keys under `--no-alt-screen` completed, then used zero CPU ticks over two
seconds. This identifies a reproducible UI path, not the internal Rust defect
or proof that every interface freeze has the same cause.

The installed `pocket-codex` launcher now supplies that flag. Shell syntax,
argument forwarding and real binary startup passed. Its previous version is at
`~/.local/state/pocket-agent/backup-before-tui-workaround-20261113/pocket-codex`.
The synthetic diagnostic is retained in the operator's
`herdr-work/localkvm/scratch-harness-20261113/codex-phone/synthetic_tui_check.py`;
it disables the real Pocket MCP server and uses generated noise only.
Reopening the visible Termux session is a manual step because Android denies
ADB key injection. A real target observation after this change remains unverified.

