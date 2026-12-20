# Pocket Agent on the Redmi controller

For the operator's selected phone-local Codex client, see
[Codex directly on the phone](codex-on-phone.md). That path uses stdio and does
not require Tailscale, a second client device, or the background HTTP service.
The HTTP/runit procedure below remains the optional remote-client setup.

## Development handoff for the packaged phone

The common development branch is `unified-development`. Runtime revision
`76b76b3` was exercised in native Termux Python from RAM on the Redmi.
Both installed application trees were preserved. For a retained archive, compare
its SHA-256 with the trusted release record on the PC. For an extracted tree,
check file sizes and SHA-256 hashes against the MANIFEST.json from that verified
archive. A manifest copied alongside unknown files cannot establish their origin.
The Windows checkout holds the complete development handoff in
`PROJECT_RECONCILIATION.md`; this guide also ships in the phone archive.

The native run matched Windows on 200 synthetic Save trials. The Redmi also
passed 20 generated-panel OCR checks. A script can return `ok: true` while a
Save stays unverified. Use an operation-specific receipt and destination for
a visible confirmation. Durable writes need independent application read-back.
See the [engine guide](pocket-engine.md) for syntax and outcome fields.

For a first offline check, use the bundle built with `--with-tests`. From its
unpacked root, with pytest available, run
`python -B -m pytest -q -p no:cacheprovider tests/test_script.py`. These parser
tests use local data and require neither a controller service nor a board.

Physical input, wired emergency release timing and 24-hour service availability
still need acceptance for this release. The [hardware record](hardware-acceptance.md)
dates earlier board runs. A phone bundle can be inspected and its manifest
checked on the PC before any operator-directed installation.

## Upgrading and rolling back

For a release candidate, download its source archive and SHA-256 file from
the same release. Check the archive digest before extracting it and validate
the extracted files against its manifest. Keep the previous verified archive
or working source directory and protect the existing settings and credentials.

1. Extract the candidate in a new directory. Run the hardware-free parser
   check from that directory and record the archive and firmware identities.
2. Stop the old foreground controller, or use `sv down pocket-agent` on a
   supervised install. Start the candidate in the foreground from its own
   directory using the existing local settings. Check the active transport and
   capture status before approving any input.
3. If acceptance fails, stop the candidate and launch the retained source
   with the previous settings. For a service install, restore its previous
   source path before bringing it up. Confirm status and keep uncertain
   in-flight actions out of the rollback.
4. Treat firmware changes as a separate operation. Preserving an older
   controller archive does not roll back the boards. Use the
   [firmware update order and rollback guide](wireless-protocol-v3.md#update-order-and-rollback).

## Earlier controller setup

On 2026-11-14 the direct profile was installed with normal operating skills,
read-only guide access and Terra/medium defaults. Native tests and a synthetic
model action passed. The board endpoint returned no route to host during that
check. The [Codex guide](codex-on-phone.md) describes setup, acceptance and Pause.

This guide is written for Redmi `selene`, Android 12, stock MIUI, arm64 and
3.8 GB RAM. **Termux, Python and local OCR are installed and verified on
synthetic images. Earlier neutral board acceptance and supervised loopback
service recovery after reboot/unlock passed. At that checkpoint the selected client used
Codex-owned stdio and the old background HTTP service was disabled.** Direct
Redmi-to-GNOME French typing (all three profiles), pointer delivery and a
scratch-editor checkpoint passed on 2026-11-12 (see
[hardware acceptance](hardware-acceptance.md)); 30-minute screen-off endurance,
US-layout/broader application typing and end-to-end MCP/Codex live target
acceptance remain open. Internet access
for phone-local Codex is verified. Package recipes
alone do not prove working imports or performance on the phone. The current
spec chooses native Termux; dated replacement-OS proposals in the research
are not instructions to unlock or flash this phone.

Historical HTTP-service checkpoint: after the first reboot, Android had completed boot but runit
and MCP were absent. Manual execution of the original hook restored the service.
Both MIUI autostart switches were already checked. Termux's separate battery
policy changed from "Battery saver (recommended)" to "No restrictions". After
the second reboot and unlock, the controller had started automatically: phone
uptime 323.64 s, service uptime 257 s, boot hook exit 0. MCP returned six tools,
23 workflows and HTTP 401 without a bearer; paused state, autonomy off and zero
admitted actions were preserved. Startup before first unlock was not verified.

The temporary boot-entry/exit probe was removed, the original bundled boot hook
restored byte for byte with mode 700, and the marker, backup and UI XML scratch
files removed. The PC diagnostic record is
`artifacts/pocket-standalone/phone-reboot-check-20261112.json`.

In the HTTP profile the phone hosts the wireless controller, CPU OCR and an
authenticated MCP server. The S3 handles HDMI capture and the Pro Micro provides
target USB HID. The documented setup places the phone and S3 on one Wi-Fi network.
Second-device reachability has a separate acceptance gate in the Windows checkout
guide `docs/remote-access.md`. The HTTP endpoint itself has no TLS: use a trusted
private network/VPN, never a public port forward.

## Install order

Commands below describe the operator setup procedure. the operator explicitly authorized
the lead to complete local provisioning and service setup on 2026-11-12. The
verified scope is recorded below; no real screen image was downloaded and no
typing, click or pointer movement was sent.

1. Install native Termux and Termux:Boot from the same official GitHub signing
   source, using the APKs already staged by the lead. Open each app once.
   No root, bootloader unlock, ROM change or Linux distribution is required by
   this plan. The standalone Python controller needs no PRoot; only the optional
   phone-local Codex binary uses Termux's small `proot` package to map DNS and
   temporary paths (see [Codex directly on the phone](codex-on-phone.md)).
2. On the source checkout, build the archive:

   ```text
   python -m wireless_kvm.phone_bundle --output pocket-agent.tar.gz --with-tests
   ```

   `--root DIR` selects another checkout; omit `--with-tests` for deployment
   without the optional engine/wireless tests. Output is one JSON summary with
   member count, uncompressed bytes and archive SHA-256. The archive contains
   only allowlisted sources, workflows, scripts and guides, under `pocket-agent/`.
   It excludes credentials, runtime state, model assets and Windows helpers.
   Symlinks, Windows reparse points and hardlinked source files are refused.
   `MANIFEST.json` lists each payload's path relative to that prefix, size and
   SHA-256; the manifest does not hash itself.
   Termux text files are normalized to LF in the archive even when the source
   was checked out with Windows CRLF; the manifest hashes the archived bytes.
3. Transfer the archive yourself. Compare its `sha256sum` to the builder's
   SHA-256, then extract to Termux's private home, giving `$HOME/pocket-agent`.
   Do not run Python or services out of shared Android storage.

   ```sh
   cd "$HOME"
   sha256sum pocket-agent.tar.gz
   tar -xzf pocket-agent.tar.gz
   cd "$HOME/pocket-agent"
   python - <<'PY'
   import hashlib, json
   from pathlib import Path
   manifest = json.loads(Path('MANIFEST.json').read_text())
   for item in manifest['files']:
       data = Path(item['path']).read_bytes()
       assert len(data) == item['size']
       assert hashlib.sha256(data).hexdigest() == item['sha256']
   print('Manifest verified:', len(manifest['files']), 'files')
   PY
   ```

   A minimal initial Termux session may need `pkg install python` before that
   manifest check. This is an operator installation step.
4. From the extracted root, run:

   ```sh
   sh wireless_kvm/termux/install.sh
   ```

   The installer stops at its first failure with a named step, preserves an
   existing settings file, and does not enable the controller service. It uses
   `pkg` for Python, pip, NumPy, Pillow, ONNX Python bindings, OpenCV Python,
   LibYAML, compiler/build tools, GEOS, dbus and termux-services. It enables x11-repo
   for OpenCV. The device repository uses `libyaml` and `libgeos`; it has no
   `python-pyyaml` or `geos` packages. The current Qt/OpenCV build also needs
   the explicit `dbus` package to supply `libdbus-1.so`. Package names remain variables at the
   script's top. If unavailable, record the failure and verify the
   mirror/package names before editing those variables. Do not replace native
   packages with desktop Linux wheels or run `requirements-agentic.txt` blindly.

   pip installs RapidOCR **3.10.0**, pyclipper, Shapely, PyYAML and support packages.
   Native extensions build against the installed Termux Python stack without
   isolated dependencies. Builds require a compiler, GEOS, LibYAML, Cython,
   setuptools-scm and meson-python. The installer exposes NumPy's bundled
   pkg-config directory because this Termux package omits `numpy-config`.
   RapidOCR is installed with `--no-deps` so its desktop OpenCV dependency does
   not replace Termux's native `cv2`. The installer never upgrades pip itself.
   Re-running repeats package resolution without replacing settings or secrets.
5. Run offline synthetic preflight:

   ```sh
   python -m wireless_kvm.preflight
   python -m wireless_kvm.preflight --ocr
   ```

   Each prints one JSON object; exit 0 means all required imports succeeded
   and, with `--ocr`, at least one generated-panel line was read. The OCR report
   contains a line count, `first_ms` including model load, five `warm_roi_ms`
   samples and five `unchanged_ms` samples. Distinct bindings force warm ROI
   inference; each immediately repeated read checks the unchanged-image cache.
   These are synthetic timings, not target-screen performance measurements.

   `TextReader` uses the project's explicit existing local ONNX models. No
   preflight code downloads models. If local det/cls/rec models are absent,
   the operator must provision approved local models using the existing
   `agent_kit/perception.py` model discovery/setup before repeating `--ocr`.
   Missing models produce a type-only OCR error and exit 1, not a download.

## Provision locally, then first start

By default the operator copies the **device token and pinned certificate himself** to
`$HOME/pocket-agent/wireless.private/device-token` and
`$HOME/pocket-agent/wireless.private/device-cert.pem`. The agent never reads,
prints or transfers these files without specific operator authorization. On
2026-11-12 the operator explicitly authorized local transfer from his PC to this phone;
the lead transferred and verified them without exposing their contents. This
does not authorize credential export to another provider. Copy no Windows `mcp-client.json`:
its absolute paths belong to that PC. With that file absent, the launcher
requires the S3's `--url` and defaults to these phone-local credential paths.
If a phone-local `mcp-client.json` is supplied, its existing configuration path
remains supported.

Create the directory and a separate HTTP bearer token locally:

```sh
cd "$HOME/pocket-agent"
umask 077
mkdir -p wireless.private
python -m wireless_kvm.remote --new-token
```

`--new-token` creates `wireless.private/http-mcp-token`, refuses to overwrite it
and never prints its value. The operator copies that HTTP token to the remote
client himself. Device and HTTP tokens serve different purposes. Restrict the
private directory to mode 700 and its credential files to 600; never put values
in shell arguments, the env file, screenshots, transcripts or a bundle.

Edit `~/.config/pocket-agent/env` locally. `env.example` contains synthetic
addresses; set the S3 HTTPS origin in `URL`, the target keyboard layout in
`LAYOUT`, and (for `TRANSPORT=http`) the actual private-network **client IP** in
`BIND_ROUTE`. Supported keys:

| Key | Accepted value |
| --- | --- |
| `TRANSPORT` | `http` or `stdio`; default `http` (for phone-local Codex, stop/disable the HTTP runit service and set `TRANSPORT=stdio`) |
| `BIND_ROUTE` | Literal IPv4/IPv6 peer address; HTTP-only (required for `TRANSPORT=http`; unused by `TRANSPORT=stdio`) |
| `ALLOW_HOST` | Optional exact DNS name or unbracketed IP literal; HTTP-only, forwarded to the HTTP Host/Origin allowlist, never changes the bind address |
| `PORT` | Integer 1..65535; default 8767 (HTTP-only) |
| `PROTOCOL_COMPATIBILITY` | `0` or `1`; default `0` (`1` allows older MCP `initialize` handshakes, used by Codex) |
| `LAYOUT` | `us` or `fr`; required |
| `ENGINE` | `1` or `0`; default 1 |
| `ENGINE_RAW_POINTS` | `1` enables normalized coordinate script targets; default 0, requires `ENGINE=1` |
| `TARGET_OS` | `windows`, `linux`, `macos`, `android`, `ios`, `unknown`; default `unknown` |
| `PROFILE` | `robotic`, `normal`, `human`; default `normal` |
| `URL` | HTTPS origin, optionally a port (`1..65535`), no credentials/path/query; required |
| `TAILSCALE_PROXY` | Optional loopback HTTP proxy (`http://127.0.0.1:PORT` or `http://[::1]:PORT`, port `1..65535`) for userspace Tailscale; empty/absent keeps direct LAN |
| `PIN_CERTIFICATE` | `0` or `1`; default `0` (`1` forwards `--pin-certificate` to trust the pinned device certificate across an address change) |
| `WORKFLOW_SAVE_DIR` | Optional absolute phone-local directory path (ASCII letters, digits, spaces, `/`, `.`, `_`, `-`; no `..`); requires `ENGINE=1` |
| `CORPUS_ROOT` | Optional absolute phone-local directory path (same path character rules); forwarded as `--corpus-root` for `retrieve` |
| `TYPING_SECRETS` | Optional comma-separated unique secret aliases (`[a-z0-9][a-z0-9_-]{0,31}`); requires `TRANSPORT=stdio` and `TYPING_SECRET_DIR` |
| `TYPING_SECRET_DIR` | Optional absolute phone-local POSIX credential directory path (same path character rules); required when `TYPING_SECRETS` is set (managed via `pocket-secret`) |
| `AUTONOMY` | Optional `off` or `full`; absent means existing review default |
| `AUTONOMY_MAX_ACTIONS` | Optional positive integer up to 9 digits; full only |
| `AUTONOMY_MAX_SECONDS` | Optional positive integer seconds up to 9 digits; full only |
| `AUTONOMY_STOP_ON_LOOP` | Optional `1` or `0`; enabling requires full |
| `JEV_KEY_FILE` | Optional absolute phone-local key-file path; ASCII letters, digits, spaces, `/`, `.`, `_`, `-` only (no `..`); a nonempty path requires `JEV_SEND_SCREENS=1` |
| `JEV_SEND_SCREENS` | `0` or `1`; default 0; `1` requires a nonempty `JEV_KEY_FILE` |

Use exactly `KEY=value`, LF line endings, no quotes or surrounding spaces.
Literal spaces inside `JEV_KEY_FILE` and capability directory paths are
supported without quotes. Use an absolute path rather than `~` or shell
variables.
Blank lines and lines starting with `#` are ignored. Unknown keys, duplicate
keys and invalid values are refused without printing values (a retired
`JEV_ICON_CANDIDATES=0` setting is accepted as a no-op; `1` is refused). The
file is parsed as data; it is never sourced or evaluated, and each argument is
quoted separately. Autonomy and limits are passed only when explicitly set.
`BIND_ROUTE`, `ALLOW_HOST` and `PORT` apply only to `TRANSPORT=http`.
`TARGET_OS`, `PROFILE`, `ENGINE_RAW_POINTS` and `WORKFLOW_SAVE_DIR` are engine
options and are passed when `ENGINE=1`.

Jev is off by default. To enable it, set both keys together in that local file:

```text
JEV_KEY_FILE=/data/data/com.termux/files/home/jev credentials
JEV_SEND_SCREENS=1
```

The example is a path, never a key value. Provision the key file separately on
the phone with private permissions; keep its contents out of settings and bundles.
The launcher validates the pair before Python starts, never reads the key file,
and forwards `--jev-key-file PATH --jev-send-screens` as separate quoted
arguments. A path alone, `1` alone, duplicate keys, invalid flags and shell
metacharacters are refused without printing setting values. Leave both absent
to disable Jev, or use an empty/absent path with `JEV_SEND_SCREENS=0`. To disable
an enabled pair, remove the path as well as clearing/removing the flag.

Enabling acknowledges that frames/crops go to TypeSafe in the US for perception.
The operator's existing authorization and the provider's training/retention terms are
recorded in the Windows checkout at `specs/jev-router/spec.md` under Privacy. Jev remains
untrusted perception; these settings do not change Pause, autonomy or Host checks.
The existing runit `service/run` already invokes this launcher and reads these
settings on the next operator restart; no service edit is needed.

On Windows, `start-agent.ps1` already forwards its `-AgentArguments` array.
Include both existing flags there, for example
`-AgentArguments @('--jev-key-file', 'C:\operator-local\jev credentials', '--jev-send-screens')`.
Keep the path as one array element; never pass the key contents. No Windows
launcher change is required.

```sh
cd "$HOME/pocket-agent"
chmod 700 wireless_kvm/termux/pocket-agent.sh
sh wireless_kvm/termux/pocket-agent.sh
```

The foreground launcher takes a wake lock, validates settings, then replaces
itself with `wireless_kvm.remote`. `--bind-route PEER` uses a UDP connect that
sends no datagram to determine the local source address toward PEER; hostname
resolution may use DNS when invoked directly with a hostname. The env launcher
accepts literal peers only. The chosen listen address is printed on stderr.
Both route-selected and explicit `--bind` addresses must be loopback, 10/8,
172.16/12, 192.168/16, 100.64/10 or IPv6 fc00::/7. Public, wildcard, link-local
and multicast addresses are refused before server startup. It binds one selected
address once; a changed interface needs an explicit restart, without replay.

Startup constructs the server without connecting or resuming the S3. It starts
paused in review mode by default. A service restart/reboot follows the same path;
there is no saved workflow replay. Foreground startup, runit restart, and supervised
HTTP service recovery after reboot and first unlock were verified paused with
autonomy off and zero admitted actions on this phone (startup before first
unlock and reboot recovery after Tailscale enrollment remain unverified).
Never let two controllers own the device. The Windows controller must relinquish
ownership before the operator explicitly connects the phone.

Review approvals in a second Termux shell (or operator SSH shell on the private
network), using the same database as the server. The default is
`$HOME/pocket-agent/.tools/wireless-agent-approvals.sqlite3`:

```sh
python -m agent_kit.action_safety show APPROVAL_ID --db "$HOME/pocket-agent/.tools/wireless-agent-approvals.sqlite3"
python -m agent_kit.action_safety approve APPROVAL_ID --digest DIGEST_FROM_SHOW --db "$HOME/pocket-agent/.tools/wireless-agent-approvals.sqlite3"
```

The operator reviews locally; neither the model nor a service auto-approves.
Engine `show` displays the exact script; image review refuses script approvals.
Observe before input, retain the opaque epoch, inspect acknowledgement, and verify
application success with a fresh post-action observation. Human Pause and
auto-stop require explicit authorized Resume and another observation. Ending the
host process and the physical kill switch remain the hard stops. Restart never
replays an uncertain outcome; a neutral release request is not physical proof.

## Service and boot (operator enables after foreground acceptance)

The files target `termux-services`/runit. The background HTTP service was
installed and verified running on this phone on 2026-11-12, and was later
**stopped and disabled** when the operator switched to Codex-owned stdio (see
[Codex directly on the phone](codex-on-phone.md)); do not run it alongside
phone-local Codex. The included
`down` file initially disables automatic controller start. After installing
termux-services, start a new Termux session so its services supervisor is available.
Stop the foreground instance before enabling the service:

```sh
mkdir -p "$PREFIX/var/service"
cp -R "$HOME/pocket-agent/wireless_kvm/termux/service" "$PREFIX/var/service/pocket-agent"
chmod 700 "$PREFIX/var/service/pocket-agent/run" "$PREFIX/var/service/pocket-agent/log/run"
sv-enable pocket-agent
sv up pocket-agent
sv status pocket-agent
```

Do the service copy once; later update individual files deliberately. To stop
and disable restarts, use `sv down pocket-agent` then `sv-disable pocket-agent`.
The log service uses private local storage at
`~/.local/state/pocket-agent/service-log`. Runtime logs and approval records stay
local; do not send them to the agent or a cloud collector. A wake lock alone
does not prove Android will keep the process alive.

Open Termux:Boot once, then install the boot hook:

```sh
mkdir -p "$HOME/.termux/boot"
cp "$HOME/pocket-agent/wireless_kvm/termux/boot/00-pocket-agent" "$HOME/.termux/boot/00-pocket-agent"
chmod 700 "$HOME/.termux/boot/00-pocket-agent"
```

The hook takes a wake lock and starts the Termux services supervisor only. It
does not enable a disabled service, connect, Resume, invoke a model or replay.
An enabled controller service constructs a fresh paused server after restart.

## MIUI and acceptance limits

Enable autostart for Termux and Termux:Boot, select no battery restriction for
Termux, and lock Termux in recents. The names/locations of these MIUI settings
were checked on V13.0.16.0.SKUMIXM for autostart and Termux battery policy; locking
Termux in recents remains unverified. Keep the phone ventilated and measure
temperature during sustained use. No root-only charge/battery workaround is
part of this setup.

Expect **first unlock after reboot** to be required: Termux:Boot is not Direct
Boot aware and its private credential-encrypted storage may be unavailable
before unlock. Recovery after reboot and unlock passed on this phone. Thirty
minutes with the display off and recovery before first unlock remain unverified;
dependable unattended recovery is not established by that one reboot check.

The phone runs CPU OCR, **not Holo grounding**. `find` needs a separately provided
and authorized grounding endpoint. Running `agent_kit.driver` against a provider
would export screen text and requires the operator's authorized data route and
`--allow-data-route`; it is not enabled by these scripts. A VPN app, account,
telemetry controls and any hosted tunnel also need separate verification.

With the S3 absent, the lead first checks six MCP tools with engine enabled,
23 workflows, bearer refusal and authenticated discovery on synthetic data.
Then record phone OCR times, display-off endurance, service restart and reboot
including first unlock. Private-network acceptance from a second client and a
real observation/input/checkpoint with Windows off remain operator/lead tasks.
Flashing, installing apps and live control are never authorized by this guide
alone. See `specs/pocket-standalone/tasks.md` in the Windows checkout.

## Written / verified on the phone

USB and wireless ADB evidence on 2026-11-12: Termux 0.118.3 and Termux:Boot 0.8.1 are
installed and initialized. Python 3.14.10, NumPy 2.5.4, Pillow 13.0.0 and ONNX
Runtime 1.31.1 import successfully, along with OpenCV 5.1.0, pyclipper 1.4.0,
Shapely 2.2.0, PyYAML 6.0.3 and RapidOCR 3.10.0. The corrected installer exited
0. ONNX Runtime reports CPU, XNNPACK and NNAPI providers; only the existing
CPU OCR path was exercised. Its platform validation emits an Android warning,
but the native package imported and inference completed.

`python -B -m wireless_kvm.preflight --ocr` read all six generated lines:
first/model-load pass 3516.684 ms; warm cropped passes 911.026, 863.133,
892.684, 861.348 and 870.864 ms; unchanged-image cache passes 3.740, 3.771,
4.394, 3.680 and 3.748 ms. Medians are 870.864 ms and 3.748 ms. This was an
ADB-launched process with the phone charging, not an endurance test or a live
target-screen measurement. The same panel on the PC measured 286.013 ms median
warm OCR; the phone's benefit here is independence from Windows, not faster OCR.

The refreshed source archive was extracted in Termux private home and all 105
manifest payloads verified on the phone. All three installed OCR model hashes match
the existing PC assets. No replacement model download was requested; RapidOCR's
wheel itself also contains models.

The full bundled phone suite (`python -B -m pytest tests -q -p no:cacheprovider
--tb=short --maxfail=1`) passed 630 tests, skipped two physical hard-link fixtures
because Android Python lacks `os.link`, and emitted the ONNX platform warning
above, in 20.54 s. Simulated hard-link metadata still exercises refusal on the
phone. The loopback MCP probe used temporary synthetic authentication and fake
devices: six tools, 23 workflows, HTTP 401 without a bearer, startup paused with
autonomy off and zero device calls. The temporary listener was stopped afterward.
No real credentials, board connection or always-on service were involved.

Subsequent live setup, under the operator's explicit authorization: device credentials
and a phone-local client configuration were provisioned with directory mode 700
and credential mode 600, and a separate HTTP bearer was generated locally.
In the November 12 run the service used French layout, normal profile, target OS `unknown`,
engine enabled, autonomy off and loopback port 8767. The runit service and
Termux:Boot hook were installed. A deliberate service restart changed both PID
and control epoch while retaining paused state and zero admitted actions.
The real service returned six tools, 23 workflows and HTTP 401 without a bearer,
both locally and through a temporary PC-to-phone ADB forward. That forward was
removed after verification. The phone's Wi-Fi address did not accept port 8767.

Phone-to-board `accept safe` passed all six stages: API 3 features, 250000-baud
negotiation and absolute readiness, 5120/5120 neutral reports, zero UART-failure
delta, cancellation/release, lease expiry/release, and advancing frame metadata.
Five 1024-report batches averaged 3.661 ms/report excluding stage setup/cleanup.
Video metadata reported 1920x1080, 13 distinct frames in 3.001 s and a last
interval of 243 ms. No JPEGs were fetched. The sanitized local record is
`artifacts/pocket-standalone/phone-acceptance-20261112.json` on the PC.

Termux and Termux:Boot were added to Android's device-idle exemption list. The
background app-op already defaults to allow. MIUI rejected a shell change to
the screen timeout with WRITE_SETTINGS; the setting was not changed. A short,
video/audio/clipboard-disabled scrcpy check temporarily turned the display off,
but Android reported it awake afterward. This is not a 30-minute screen-off
test. Both MIUI autostart switches and Termux's "No restrictions" battery mode
were subsequently verified; automatic recovery after reboot/unlock passed.
Screen-off endurance and long-term battery behavior remain unverified.
Tailscale 1.104.6 ARM64 was checksum-verified. the operator subsequently approved its
device/network metadata route with client logging disabled. The userspace daemon
now runs under runit as `pocket-tailscale`; its active flag and environment both
disable client logging. State is private (mode 700). The account sign-in page was
opened on the Redmi and enrollment now succeeds: backend `Running` and online.
An initial post-login crash came from the Linux binary's automatic-update probe
calling Android-blocked `faccessat2`. Setting `--auto-update=false --update-check=false`
before approving enrollment avoided that path; updates are now manual. See
the Windows checkout guide `docs/remote-access.md` for the evidence and exact procedure.
The daemon recovered after a deliberate restart with the same private addresses
and no new sign-in. A full phone reboot with the VPN enrolled was not re-tested.
The controller now accepts its exact tailnet IPv4 Host while retaining loopback
binding. After restart, its local probes returned authenticated 200, missing-bearer
401 and invalid Host/Origin 403; six tools, 23 workflows, paused state, autonomy
off and zero admitted actions. A second-device network test remains open.
The launcher supports optional `ALLOW_HOST`; 142 launcher/HTTP tests passed on
the phone, with only synthetic launcher input.

USB setup notes: Windows ADB binary stdin truncated the compressed archive at
byte 0x1a; base64 transport followed by SHA-256 verification worked. Under
`adb run-as`, preloaded termux-exec chose the Android linker as Perl's executable,
breaking the xdg-utils post-install helper. Setting
`TERMUX_EXEC__SYSTEM_LINKER_EXEC__MODE=disable` **for the setup command only**
restored direct execution and allowed `dpkg --configure -a` to finish. This
does not change Android security settings or the ordinary Termux environment.
See [upstream execution-mode documentation](https://github.com/termux/termux-exec-package/blob/master/site/pages/en/projects/docs/usage/index.md#termux_exec__system_linker_exec__mode).

Windows synthetic tests do not substitute for Android checks.

| Component/check | Written / verified on the phone |
| --- | --- |
| Source bundle, manifest and local verification procedure | 105 payload hashes verified on phone; bundled tests 630 passed, 2 skipped |
| Termux/Termux:Boot install order | installed and initialized |
| Native package names and pip builds | installer exited 0; ARM64 extension wheels built on phone |
| Required imports and ONNX providers | all required imports verified |
| Local model setup and synthetic OCR timings | model hashes and six-line OCR verified; timings above |
| Operator credential provisioning | completed under explicit local-transfer authorization; no secret output |
| Strict env parser and foreground launcher | real foreground startup passed |
| Private route selection and HTTP listener | Tailscale online; exact Host accepted on loopback; second-device route pending |
| Six tools, 23 workflows, authentication with S3 absent | verified using synthetic token and fake devices over phone loopback |
| Shell approval flow and default review mode | default review mode verified with fakes; operator approval flow remains untested |
| Paused startup and restart without connect/Resume/replay | verified on the real service; zero admitted actions |
| runit service and local log service | installed and deliberate restart passed on 2026-11-12; HTTP service later disabled for Codex-owned stdio |
| Termux:Boot hook and first-unlock behavior | automatic recovery verified after reboot/unlock; before-unlock startup unverified |
| MIUI settings, 30-minute display-off endurance and temperature | autostart and Termux No restrictions verified; endurance and temperature pending |
| Private client access with Windows off | written |
| End-to-end observation/input/checkpoint | written |

Package and lifecycle evidence: the local
`docs/research/pocketagent-redmi-controller-20261112.md` in the Windows checkout,
[Termux packages](https://github.com/termux/termux-packages),
[ONNX Python subpackage](https://github.com/termux/termux-packages/blob/master/packages/onnxruntime/python-onnxruntime.subpackage.sh),
[OpenCV recipe](https://github.com/termux/termux-packages/blob/master/x11-packages/opencv/build.sh),
[termux-services](https://github.com/termux/termux-services), and
[Termux:Boot](https://github.com/termux/termux-boot). These links were recorded
by the lead's research; this implementation used that local evidence without
network access. Board acceptance is a separate track; its guide is included
in the bundle when present.
