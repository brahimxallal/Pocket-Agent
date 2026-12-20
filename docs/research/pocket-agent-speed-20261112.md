# Pocket Agent speed work: findings and decisions, 2026-11-12

The November 23 discovery change applies this research to an existing verified-workflow tool. Its measured benefit is a shorter MCP description response. Use the decision record for the token counts and the simulator for a separately measured execution path. [Workflow-discovery decision](../adr/metadata-only-workflow-discovery.md) · [Synthetic engine baseline](../../bench/README.md)

Status: initial research and implementation (early 2026-11-12) verified host
software, firmware source and documentation with fake devices, synthetic images,
native firmware harnesses and compile-only firmware builds, with nothing flashed
at that stage. **Later on 2026-11-12**, operator-authorized deployments flashed
the S3 v3 image and `promicro16_fast` and verified 250000-baud neutral transport,
French typing profiles, pointer delivery and GNOME scratch-editor/terminal
checkpoints from the Redmi (see [What is still unverified](#what-is-still-unverified)
below and [the hardware record](../hardware-acceptance.md)). Hardware figures in
the original analysis sections below are 2026-11-11 measurements or estimates
unless labelled with later 2026-11-12 deployment results.

The specification is [specs/pocket-speed](../../specs/pocket-speed/spec.md).

## Where the time went

| Cost | Evidence | Cause |
| --- | --- | --- |
| Typing about 5 characters/s | 25 characters in 5.26 s live on 2026-11-11; 18 characters in 3.83 s on 2026-11-05: about 100 ms per HID report both times | Each key press and each release was one HTTPS request to the S3, which then did one UART exchange |
| About 1 s of input per click | Code: status request, absolute move, press, 25 ms, release, each a request | Four requests for one click |
| A TLS handshake before most actions | Code: the host closed the control connection after 1 s idle | Model thinking always exceeds 1 s |
| About 1.1 s per observation before OCR | Live stage timing 1074 to 1132 ms on 2026-11-11 | Status request plus two full JPEG downloads to prove freshness |
| OCR 1.5 s on a light screen, 4.3 s on a dense one | Synthetic 1080p panel, 105 lines, 4 logical CPUs, 2026-11-12: detection 0.67 s, recognition 3.3 s at 1280 px | Recognition time grows with line count |
| A 600x120 region read took 2.4 s | Same probe | The OCR library upscales images whose short side is below its limit |
| One model call per step | Design | No stored workflows; every action was planned by the model |

One suspected cost is not yet confirmed: the S3 disabled Nagle only on the
video socket, and its small command replies leave in several TLS records. That
pattern can stall each reply behind the client's delayed ACK. The roughly
constant 100 ms per report is consistent with it. The firmware now disables
Nagle on every request and the host asks for immediate ACKs; live timing fields
(`round_trips_ms`) will show whether the stall existed.

## What changed

| Area | Change | Effect on counts (synthetic) |
| --- | --- | --- |
| Device protocol v3 | `POST /sequence`: up to 1024 timed reports in one request, played by a dedicated task, one Pro Micro acknowledgement per report, cancel and release between reports | 100 characters: 3 requests instead of 200; a click: 1 request instead of 4 |
| Typing | Robotic profile uses rollover: one report per character unless the same key repeats | 101 reports instead of 200 for 100 characters |
| Exactly-once resend | The S3 and Pro Micro already answered a repeated identical packet from history. The host and the S3 now use that: one identical resend after a lost connection or a missing UART acknowledgement, never a new sequence number | The control connection stays open while idle; no handshake per action |
| UART | 28-byte receive threshold instead of an idle timeout; optional 250000 baud Pro Micro build, probed at connect | Estimated 16 to 19 ms per report at 38400 baud and about 4 ms at 250000; not measured |
| Frames | CRC and stability count per frame, `GET /frames` metadata without an image, server-side "frame newer than the last input" barrier | One JPEG download per observation instead of two; change checks without any download |
| Perception | `TextReader`: no upscaling of crops, classifier off, only changed tiles are read again | Six-line region about 300 ms warm (was 2.4 s); unchanged region about 1 ms |
| Engine | `run` tool: a script or stored workflow runs many inputs with checkpoints and no model call per step | Ten statements with two checkpoints: zero model calls, at most two reads |
| Observations | `observe` with `image:false` returns compact text lines | No image tokens for text-only steps |
| Profiles | `robotic`, `normal`, `human` are data consumed by one timeline compiler | Same code path for all three |

Expected typing rates, **estimates until measured on the hardware**: about 50 to
60 characters/s on the S3 update alone (38400 baud), above 200 characters/s with
the fast Pro Micro build, against about 5 today. Without any firmware change the
host-side rollover and persistent connection alone should roughly double today's
rate.

## Rust assessment

Decision: do not rewrite the backend or the firmware in Rust now.

- The measured time is in request round trips, UART byte time, USB frame
  transfer, OCR inference and model calls. A host-language change removes none
  of them. The protocol change removes most request round trips.
- Host processing per step is small next to those: JPEG decode 12 ms, resize
  38 ms, PNG encode 42 ms at 1280 px (measured 2026-11-12); timeline
  compilation and request encoding are well under a millisecond per report.
- OCR and visual grounding already run in native code (ONNX Runtime,
  llama.cpp). Their cost is model work.
- The host has 3,500+ tests that encode the input-safety contract. A rewrite
  would discard that evidence for no measured gain.
- Firmware timing is bounded by 38400 baud and USB polling, not by C++.

Where Rust could pay later: a single static controller binary for a phone or
small Linux box, where Python packaging is the hard part. Revisit that after the
protocol work is measured on hardware and only if Python proves to be the
obstacle there. [`ocrs`](https://github.com/robertknight/ocrs) and the official
Rust MCP SDK would be the starting points; neither was evaluated here.

## Existing projects checked

GitHub search through `gh`, sorted by stars, retrieved 2026-11-12. Queries were
generic and contained no project content. Stars show popularity, not fitness.

| Query | Top results (stars) | Decision |
| --- | --- | --- |
| `artemis in:name` | `google/artemis` (17,261, Apache-2.0, Python) | The Android automation project meant in the request. See below |
| `pikvm mcp`, `kvm mcp server` | `KultivatorConsulting/pikvm_mcp_server` (5, GPL-3.0), `buenapp/pikvm-mcp` (0, BSD-2), `gmlee-ncurity/kvm-mcp-server` (0) | Built for PiKVM hardware and far behind this project's safety model. Nothing to adopt |
| `kvm over ip` | `USBridge-Technologies/USBridge-Remote` (673), `blikvm/blikvm` (566), `jetkvm/mini` (15) | Different hardware classes; no agent layer |
| `duckyscript` | `hak5/usbrubberducky-payloads` (6,177) | The de facto keystroke script syntax. The script language accepts its common verbs (`STRING`, `DELAY`, `GUI r`) because models already write it compactly; no payload code is used |
| `human mouse movement` | `patrikoss/pyclick` (193, MIT) | Small; a dependency was not worth it. The human profile is an original minimum-jerk Bezier implementation |
| `esp32 wireguard`, `tailscale esp32` | `andr13/ESP32-Web-WireGuard` (27), `0xdilo/tailscale-esp32` (7) | Too immature to put the S3 itself on a mesh VPN. Use a gateway host |

### Android targets and `google/artemis`

ARTEMIS drives Android through ADB and scrcpy (USB debugging required), with a
structured UI tree, an MCP server and "flash" and "pro" execution profiles; its
README states 3 to 5 s per step. It needs nothing from this project's hardware.

Recommendation:

1. When the Android device allows USB or wireless debugging, use ARTEMIS next
   to Pocket Agent rather than rebuilding it. It reads the UI tree, which is
   faster and more reliable than OCR on captured video.
2. When debugging is unavailable, the hardware path can work: the Pro Micro is
   a normal USB keyboard and mouse through an OTG adapter, and video needs a
   phone with DisplayPort alternate mode plus a hub that offers HDMI and USB at
   once. A touch digitizer HID descriptor on the Pro Micro would give real taps
   and swipes. That is a firmware feature for a later change; it is not built.
3. Borrowed ideas already applied here: a high-level `run` tool so the outer
   model spends few tokens, execution profiles, and optional on-demand loading
   instead of a large permanent tool catalogue.

## Reaching Pocket Agent from anywhere, and the old phone

What exists now: the MCP server can be served over one authenticated HTTP
endpoint (`agent_kit/http_transport.py`), bound to loopback by default, and the
S3 gains a Wi-Fi setup access point with stored networks. The host can pin the
device certificate so a changed address needs no new provisioning.

Recommended arrangement, not yet exercised on any device:

- Put the controller host on a private mesh VPN (Tailscale or WireGuard) and
  bind the HTTP endpoint to that interface. Do not forward a public port. The
  endpoint has no TLS of its own; the VPN provides encryption and access control.
- The S3 stays on the local network of the controller host. Running a VPN on the
  S3 itself is possible in principle but immature (see the search above).

Old Android phone as the controller, from public sources checked on 2026-11-12
(research by a helper; the key claims below carry their source):

- Keeping Android with Termux is the low-risk start. Termux:Boot starts scripts
  after boot; `termux-wake-lock` reduces sleep but does not stop Android 12+
  from killing background processes, and the workaround varies by version
  ([Termux:Boot](https://github.com/termux/termux-boot)).
- Termux has `python-onnxruntime` and `python-pillow` packages; whether their
  current builds match the needed Python version must be checked on the phone
  ([package discussion, 2025-08](https://github.com/termux/termux-packages/issues/25771)).
  A proot Debian with the aarch64 wheels from
  [PyPI](https://pypi.org/project/onnxruntime/) is the alternative.
- The Tailscale Android app has an "allow incoming connections" setting;
  reaching a Termux-served port through it is plausible and unverified
  ([issue, 2023-04](https://github.com/tailscale/tailscale/issues/7945)).
- Replacing the OS with postmarketOS gives a real Linux with services and
  WireGuard, but hotspot, modem and charging support depend entirely on the
  exact model; its "main", "community" and "testing" categories do not
  guarantee access-point mode
  ([device categories](https://docs.postmarketos.org/pmaports/main/packaging/device-categorization.html)).
- A phone that is always plugged in can swell its battery. Use a charge limit
  where the phone offers one, keep it ventilated and inspect it.

Assessment: replacing the phone's OS is worth it only if the exact model is
well supported for Wi-Fi client plus access point. Start with Android and
Termux, measure OCR time and multi-day stability, and decide then. A small
Linux computer is the more dependable always-on controller. The initial phone
assessment is now supplemented by the
[dedicated Redmi research](pocketagent-redmi-controller-20261112.md): the operator
identified a 21061119AG with Helio G88, 4 GB physical RAM and Android 12.
Native Termux is now deployed; [phone evidence](../phone-controller.md) records
synthetic OCR timings, real board acceptance and a supervised service restart.
Internet access, reboot recovery and long-term unattended behavior remain unverified.

## What is still unverified

Deployment update (2026-11-12): the S3 v3 image and `promicro16_fast` are now
flashed. Explicit connect verified 250000 baud and absolute pointing. A neutral
101-report sequence completed in 359 ms with two requests and all reports
acknowledged. Read-only engine discovery exposed all six tools. The operator
kept the Pro Micro on Windows, so actual typing/checkpoint acceptance is pending.
The earlier zero-frame observation was superseded by the phone check below. See
[the deployment record](../wireless-protocol-v3.md).

Later native-Termux acceptance on the Redmi passed 5120 neutral reports in five
1024-report batches at 250000 baud, with zero UART failures. Batch mean was
3.661 ms/report (range 3.618-3.700), near the earlier approximate 4 ms estimate
and the short 101-report result of 3.554 ms/report. The full neutral stage,
including setup/status/release, took 19.253 s. These runs differ in batch length
and controller, so the small timing difference does not isolate controller cost.
Cancellation, lease expiry and neutral release passed. Frame metadata showed
13 progressing IDs in 3.001 s, last interval 243 ms, at 1920x1080. This is
metadata throughput, not full-frame download/OCR or application latency.

Later operator-authorized testing on the GNOME Linux target verified French
typing in a scratch editor: robotic delivered 100 characters plus Enter in
416.177 ms (103 reports, two requests), normal in 2747.306 ms (202 reports,
four requests), and human in 23442.869 ms (222 reports, 32 requests). All three
passed the acceptance tool's three-fragment local OCR check and acknowledged
release. Robotic met T1's limits of 110 reports and three requests and was 6.60x
faster than normal here. Timings exclude OCR/setup/release; the OCR check is not
a byte-exact comparison. Mean acknowledged pointer move times were
42.86/75.99/693.39 ms respectively; cursor coordinates were not independently
measured. See [the hardware record](../hardware-acceptance.md).

The scratch-editor engine sequence passed, but screen reading dominated its
10.744 s total (8.191 s OCR, 1.683 s input). The unmodified terminal workflow's
first checkpoint timed out after 5284 ms OCR against its 3000 ms budget.
This identifies phone perception/checkpoint timing as the next optimization
target; fast HID alone does not make a visual workflow equally fast.
A later prompt-guarded `free -h` sequence passed both checkpoints in 13.237 s:
136.646 ms input versus 11.098 s OCR. A ready-prompt check was necessary after
opening the terminal; a fixed 600 ms launch delay had not verified readiness.

- Typing compatibility outside this French editor test and US-layout acceptance.
- Full-screen OCR throughput across representative target screens.
- The delayed-ACK hypothesis.
- Long-duration 250000 baud reliability beyond the five successful 1024-report batches.
- The Wi-Fi setup access point on hardware, and recovery if an update fails.
- Internet/private-VPN HTTP transport and the driver against providers. Real
  phone loopback and temporary PC-to-phone ADB-forward MCP probes passed.
- Shipped workflows beyond the documented terminal attempt; MCP approval execution.

Live acceptance is the operator's decision and is described in
[docs/wireless-protocol-v3.md](../wireless-protocol-v3.md).
