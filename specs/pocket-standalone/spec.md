# Pocket Agent standalone

The reconciliation joins phone and Windows source. The Redmi validation ran a transient copy of the unified tree in RAM. The installed controller has a separate deployment history. [Reconciliation evidence](../../PROJECT_RECONCILIATION.md) · [Phone controller guide](../../docs/phone-controller.md)

Date: 2026-11-12. Operator request (the operator): Pocket Agent must work without his
Windows PC running. An old Android phone becomes the always-on controller:

```text
remote agent or LLM -> private network -> Android phone (Termux) -> ESP32-S3 -> Pro Micro USB HID -> target PC
```

Order of work: hardware acceptance of the flashed firmware, then the phone
controller, then access from anywhere, then speed and token use. Native Termux
is the first deployment option; alternatives only when a measured blocker
justifies them. Lead: Claude. Implementers: Codex helpers.

This feature changes no constraint of the control contract. Explicit connect,
opaque control epoch, Pause/release/cancel, one acknowledgement per report, no
replay of uncertain input, untrusted screen text and operator-only startup
authority all stay as they are in `specs/pocket-speed/spec.md`.

## State this starts from

Verified on 2026-11-12:

- The live project's code equals shadow branch `pocket-speed`; docs were synced
  in `f23c871`.
- Recorded earlier the same day (`docs/wireless-protocol-v3.md`): S3 v3 image by
  HTTPS OTA, `promicro16_fast` by USB, explicit connect at 250000 baud with
  absolute pointing, 101 neutral reports acknowledged in 359 ms over two
  requests. No key, text, pointer move or click was sent. Post-flash video
  showed zero frames.
- Probe at 16:50 from the Windows controller: the S3 did not answer (same
  subnet, gateway reachable, no ping reply, no ARP entry). No Pro Micro USB
  device was present on the Windows controller. Nothing was re-verified.
- Phone attached over USB: Redmi `selene`, Android 12 (SDK 31), MIUI
  V13.0.16.0.SKUMIXM, arm64-v8a, bootloader locked, 3.8 GB RAM (1.66 GB
  available), 23 GB free, on AC at 92%, 29.3 C. Termux is not installed; the
  verified APKs are staged on the phone and in `.tmp/redmi-setup/`.

The firmware reports its API level, features and UART baud, but no build
identity (version or image hash). "Which firmware is running" can therefore be
verified only as API 3 with the three features and the negotiated baud. See F1.

## Acceptance targets

- S1 Hardware. On the deployed boards: `/status` shows API 3 and the three
  features; explicit connect negotiates 250000 baud and absolute readiness;
  5 x 1024 neutral reports are all acknowledged with no new UART failure; 100
  typed characters arrive correctly on the target in each profile, robotic
  using at most 3 requests and 110 reports; a release during a sequence ends it
  as `cancelled` with `released:true`; an abandoned sequence ends with reason
  `lease`; frame metadata shows live video. Record characters per second per
  profile, milliseconds per report, click and observation times, and compare
  them with the synthetic counts and the estimates in
  `docs/research/pocket-agent-speed-20261112.md`.
- S2 Phone. The bundle runs in Termux: required imports succeed, the HTTP MCP
  endpoint lists six tools and the 23 workflows with the S3 absent, OCR times
  are measured on the phone, the server survives 30 minutes with the display
  off, a restart comes back paused, and reboot behavior is recorded.
- S3 Remote. From a second device on the private network, with the Windows PC
  off: a request without the bearer token is refused, an authenticated
  `tools/list` succeeds, and no listener exists on a public or wildcard address.
- S4 End to end. Remote client to phone to S3 to target: one observation, one
  input and one checkpoint, with the Windows PC off.

## Decisions

- D1 The controller is the existing Python code in native Termux on the stock
  MIUI system. The bootloader is locked and no ROM is cleared for flashing;
  replacing the OS is reconsidered only if Android process killing or a
  dependency proves to be a blocker on this phone.
- D2 Remote access is the existing authenticated HTTP MCP endpoint, bound to
  the phone's private-network address, which is chosen by route
  (`--bind-route`), never a wildcard and never a public address. Any VPN that
  gives the phone a private address works; Tailscale is tried first.
- D3 A model can drive it two ways, both already implemented: an MCP client on
  the private network, or `agent_kit.driver` running on the phone and calling
  an OpenAI-compatible provider outbound. The second needs no inbound route but
  sends screen text to that provider, so it needs the operator's
  `--allow-data-route` for that host.
- D4 Authority is unchanged: startup flags only, paused start, review mode by
  default. On the phone, approvals are given in a Termux shell, locally or over
  SSH on the private network. Full autonomy stays the operator's startup choice.
- D5 Perception on the phone is CPU OCR. The Holo grounding model does not run
  there; `find` needs a grounding endpoint the operator provides and authorizes.
- D6 The phone and the S3 share one Wi-Fi network first. A portable kit on the
  phone's hotspot comes later and needs device discovery (P2).

## Part A: hardware acceptance tool (`wireless_kvm/accept.py`)

An operator command that measures the deployed hardware in stages and writes
one local JSON record per stage. It is not an MCP tool and a model cannot call
it. It reads the device address and private file paths the way
`wireless_kvm/ota_upload.py` does and prints none of them.

```text
python -m wireless_kvm.accept STAGE [--output FILE] [--pin-certificate] [--take-over]
```

| Stage | Sends | Checks |
| --- | --- | --- |
| `status` | `GET /status` | API 3, features, baud, session, kill switch, video and network summary |
| `link` | explicit connect, neutral release | negotiated baud, absolute readiness, release acknowledged |
| `neutral` | `--reports N --rounds R` all-zero relative reports | every report acknowledged, no new UART failure; ms per report, requests |
| `cancel` | a neutral sequence with delays, released mid-way | device result `cancelled`, `released:true`, fewer reports completed than sent |
| `lease` | a neutral sequence with delays, then no polling for 3.2 s | device result `cancelled` with reason `lease` |
| `frames` | `GET /frames` for `--seconds S`; with `--fetch` also timed `/frame` downloads | frame rate, interval, stability; download bytes and ms only |
| `typing` | with `--actuate`: one fixed 100-character line plus Enter per profile | requests, reports, elapsed, characters per second; T1 counts for robotic |
| `pointer` | with `--actuate`: absolute moves to five points per profile; `--click` adds one centre click | per-move time and reports; T2 counts for the click |
| `safe` | `status`, `link`, `neutral`, `cancel`, `lease`, `frames` in order | stops at the first failed stage |

Rules:

- `status` opens no session. Every other stage refuses when the device reports
  an existing control session or a latched kill switch, unless `--take-over`.
- All-zero reports press nothing and move nothing. Only `typing` and `pointer`
  actuate, and only with `--actuate`; without it they print what would be sent
  and exit 2 having sent no input request.
- `--layout us|fr` is required for `typing`. The line is built in, lower-case
  letters, digits and spaces. With `--verify` the tool fetches one frame after
  the input barrier, reads it with `TextReader` and records only whether the
  line was found; the image and the screen text are never stored or printed.
  Without `--verify` the record says `verified: null` and the operator looks.
- Any failed, unconfirmed or interrupted input ends the stage with exactly one
  release attempt and the fields `physical_release_confirmed` and
  `replay_permitted:false`. Nothing is retried.
- Each stage ends with a neutral release and a status summary.
- The record holds measurements and check results. It never holds the address,
  token, certificate, a full boot identity, typed secrets or screen content.
- Exit 0 when every check passed, 1 when one failed, 2 when refused.

## Part B: phone controller (Termux)

- B1 `wireless_kvm/phone_bundle.py`: builds a deterministic `tar.gz` of exactly
  the files the controller needs (`agent_kit`, `wireless_kvm`, `kvm` Python
  sources, `workflows`, `requirements-agentic.txt`, the Termux scripts and
  guide, optionally the wireless and engine tests) with a `MANIFEST.json` of
  SHA-256 digests. An allowlist of roots and extensions selects files; a deny
  list refuses credentials and runtime data even inside an allowed root;
  symbolic links and reparse points are refused.
- B2 `wireless_kvm/preflight.py`: prints one JSON object with the Python and
  platform identity, memory, each required import with its version, the ONNX
  Runtime providers, and with `--ocr` the cold, warm and unchanged read times
  of a generated panel through `TextReader`. No network, no downloads.
- B3 `wireless_kvm/remote.py`: `--bind-route PEER` binds to the local address
  that routes to `PEER` (found with an unsent UDP socket) and refuses anything
  that is not loopback, RFC 1918, 100.64.0.0/10 or an IPv6 unique local
  address. When `wireless.private/mcp-client.json` is absent, `--url` is
  required and the token and certificate default to
  `wireless.private/device-token` and `wireless.private/device-cert.pem`.
- B4 `wireless_kvm/termux/`: `install.sh` (packages and Python dependencies,
  re-runnable, stops at the first failure), `pocket-agent.sh` (foreground
  launcher: wake lock, settings from `~/.config/pocket-agent/env`, then
  `wireless_kvm.remote`), a runit service directory for `termux-services`, and
  a Termux:Boot script that only starts that service. The launcher passes
  `--autonomy` only when the operator set it in the env file.
- B5 `docs/phone-controller.md`: install, provisioning by the operator, start,
  service, boot, MIUI background settings, limits, and a table of what was
  verified on the phone against what was only written.

The server starts without connecting to the S3 and without input authority, so
a crash, a service restart or a reboot never resumes or replays anything.

## Part C: remote access

`docs/remote-access.md` gains the phone arrangement: Tailscale on the phone and
on the client, the endpoint bound with `--bind-route`, the client configured
with the private URL and the bearer token, and the validation steps of S3 and
S4. The OpenAI tunnel for hosted ChatGPT stays a separate option whose Android
runtime is unverified.

## Proposed, not started

- F1 Firmware identity: add the application version and the first 16 hex
  digits of the image SHA-256 to `/status`, and a build number to the Pro
  Micro's OPEN reply. Needs a firmware build and the operator's OTA decision.
- P2 Device discovery on a hotspot: find the S3 by completing a TLS handshake
  against the pinned certificate across the local subnet.
- R1 A command that runs one workflow through the engine without any model, for
  scheduled or operator-triggered known work.

## Governance

Development uses fake devices and synthetic images. Running the acceptance
tool against the boards, installing on the phone, signing in to a VPN and
choosing an autonomy mode are the operator's decisions. A model never runs an
actuating stage on its own initiative.
