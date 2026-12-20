# PocketAgent on a dedicated Redmi: research and deployment direction

Separate the dated device inspection, the installation described below and the November 23 native Termux validation. Running a candidate on the phone from temporary storage verifies that candidate in that environment. An installed controller’s revision requires its own check. [Phone controller](../phone-controller.md) · [Project reconciliation](../../PROJECT_RECONCILIATION.md)

Research date: 2026-11-12 (Africa/Tunis). Historical pre-deployment research snapshot updated after USB inspection and the operator's request for a replacement OS. At the time these notes were written, no working phone controller, remote route, root, OS replacement or KVM input had been deployed and only limited phone Settings navigation had been performed locally. **Same-day deployment update (2026-11-12):** native Termux 0.118.3, Termux:Boot 0.8.1, Python, RapidOCR, runit supervision and Tailscale were subsequently installed and verified on this Redmi (with later phone-local Codex stdio migration on 2026-11-13/14); see [the phone controller guide](../phone-controller.md) and [Codex directly on the phone](../codex-on-phone.md) for the recorded setup and launcher behavior.

**Current direction**

The operator's latest choice on 2026-11-12 is native Termux on stock Android, after reviewing Xiaomi's possible unlock wait. This supersedes the earlier replacement-OS direction and releases the Termux installation hold. Rooting and OS replacement are deferred. The comparisons below retain the earlier research context; device measurements must establish actual runtime performance.

The runtime research remains useful: native Termux could host the existing Python wireless controller/engine and local RapidOCR/ONNX Runtime on an appropriate Android installation. Debian through PRoot remains a compatibility fallback, not a replacement OS; a native APK is another packaging option. The phone's sustained workload still needs device measurements.

The phone is the portable controller, not a rented VPS. It must stay near the ESP32-S3, have power and an Internet connection, and be able to reach the S3 over Wi-Fi. Holo 4B is optional and excluded from the initial phone workload.

**Operator-provided device facts**

Later USB inspection supersedes the reported MIUI version: actual build is `V13.0.16.0.SKUMIXM` (MIUI 13), Android 12 / SDK 31, device `selene`, ARM64 ABI. At inspection, MemTotal was 3,798,100 kB and MemAvailable 1,465,092 kB, `/data` had about 24 GB available, and battery temperature was 32 C with Android reporting good health. These are point-in-time measurements, not endurance results.

Later read-only boot properties: `ro.boot.flash.locked=1`, `ro.boot.verifiedbootstate=green`, `sys.oem_unlock_allowed=1`, active slot `_a`, kernel `4.14.186-perf-gb38b1cb46be2`. Earlier inspection also established Treble/A-B/dynamic partitions and VNDK 31. OEM unlock permission is now enabled; the bootloader remains locked. Xiaomi account eligibility and an unlock countdown have not been established.

- Dedicated Redmi, model 21061119AG; Helio G88; 4.0 + 1 GB displayed memory.
- Android 12, build SP1A.210812.016; MIUI Global 12.0.16 Stable as reported. Preserve these as reported values until targeted device properties confirm them.
- Plan around 4 GB physical memory. Xiaomi describes memory extension as using storage; it is not another physical RAM chip.
- The G88 and RAM match the global Redmi 10 specification. Xiaomi lists two Cortex-A75 cores at 2 GHz, six A55 cores at 1.8 GHz, Mali-G52, 4 GB variants, 4G and 2.4/5 GHz Wi-Fi. These specifications do not establish installed Android ABI, available RAM, battery health or actual OCR speed.
- Sources: [Xiaomi Redmi 10 specifications](https://www.mi.com/global/product/redmi-10/specs/), [Xiaomi memory-extension explanation](https://www.mi.com/global/support/faq/details/KA-541717/). The latter explains the feature generally, not a measured property of this individual phone.

**Repository search scope and ranking**

Searched public GitHub repository names/descriptions for Termux, Android server, Android offline OCR and Android WireGuard VPN, then examined established upstream projects for inference, service supervision, tunnelling, Android packaging, rooting and charging control. Initial search scope was ten results per query with a 100-star minimum; targeted official dependencies were included regardless of stars. This is a scoped shortlist, not an exhaustive global ranking.

The 22 repositories below are sorted by GitHub API stargazer counts retrieved on 2026-11-12. Last push is repository activity, not proof of stable releases or security maintenance. Popularity does not establish fitness, performance or Android compatibility. Licenses describe the repository; model weights, dependencies, hosted services and SDK terms may differ.

| Repository | Stars | License | Last push | Decision / role |
| --- | ---: | --- | --- | --- |
| [Genymobile/scrcpy](https://github.com/Genymobile/scrcpy) | 154,643 | Apache-2.0 | 2026-11-10 | Setup and maintenance from Windows; not part of unattended operation. |
| [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) | 134,248 | MIT | 2026-11-12 | Keep for later small-model experiments; Holo 4B is not a phone baseline. |
| [fatedier/frp](https://github.com/fatedier/frp) | 110,556 | Apache-2.0 | 2026-11-10 | Alternative reverse tunnel; needs an Internet-reachable server and application authentication. |
| [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | 92,622 | Apache-2.0 | 2026-09-16 | OCR model ecosystem; reuse existing ONNX models through RapidOCR first. |
| [tesseract-ocr/tesseract](https://github.com/tesseract-ocr/tesseract) | 77,480 | Apache-2.0 | 2026-11-11 | Local OCR fallback; requires an adapter and accuracy comparison. |
| [termux/termux-app](https://github.com/termux/termux-app) | 64,686 | GPL-3.0-only; component exceptions | 2026-11-05 | Runtime candidate; stock installation held for OS decision. |
| [topjohnwu/Magisk](https://github.com/topjohnwu/Magisk) | 63,956 | GPL-3.0 | 2026-11-10 | Deferred root option; not needed for the first migration. |
| [juanfont/headscale](https://github.com/juanfont/headscale) | 45,625 | BSD-3-Clause | 2026-11-12 | Self-hosted VPN coordination alternative; requires another always-reachable service. |
| [tailscale/tailscale](https://github.com/tailscale/tailscale) | 38,988 | BSD-3-Clause | 2026-11-12 | Private access candidate; Android logging opt-out remains a selection condition. |
| [netbirdio/netbird](https://github.com/netbirdio/netbird) | 30,915 | BSD-3-Clause + AGPLv3 server directories | 2026-11-12 | Alternative private network; more components and separate privacy review. |
| [Tencent/ncnn](https://github.com/Tencent/ncnn) | 24,044 | BSD-3-Clause; third-party notices | 2026-11-11 | Later mobile inference candidate if measured OCR latency warrants conversion. |
| [microsoft/onnxruntime](https://github.com/microsoft/onnxruntime) | 22,292 | MIT | 2026-11-12 | Selected inference runtime; matches existing OCR assets. |
| [cloudflare/cloudflared](https://github.com/cloudflare/cloudflared) | 16,551 | Apache-2.0 | 2026-11-12 | Termux package exists; adds another data route/provider, not selected. |
| [RapidAI/RapidOCR](https://github.com/RapidAI/RapidOCR) | 8,515 | Apache-2.0 | 2026-11-12 | Selected OCR integration to preserve behavior and existing assets. |
| [googlesamples/mlkit](https://github.com/googlesamples/mlkit) | 4,310 | Apache-2.0 | 2026-10-26 | Android examples only; SDK has separate terms and utilization metrics. |
| [termux/proot-distro](https://github.com/termux/proot-distro) | 3,628 | GPL-3.0 | 2026-11-09 | Compatibility fallback for Linux binaries/packages, not the default. |
| [tailscale/tailscale-android](https://github.com/tailscale/tailscale-android) | 2,845 | BSD-3-Clause | 2026-11-12 | Android private-network client candidate, subject to logging requirements. |
| [VR-25/acc](https://github.com/VR-25/acc) | 2,453 | GPL-3.0 | 2025-06-06 | Deferred charging control; requires root and compatible kernel charging switches. |
| [termux/termux-boot](https://github.com/termux/termux-boot) | 1,857 | GPLv3 (README) | 2026-01-20 | Startup helper; first-unlock behavior must be verified. |
| [chaquo/chaquopy](https://github.com/chaquo/chaquopy) | 1,271 | MIT | 2026-11-10 | Possible later APK packaging without rewriting all Python. |
| [openai/tunnel-client](https://github.com/openai/tunnel-client) | 631 | Apache-2.0 | 2026-11-11 | Preferred candidate for ChatGPT integration; Android runtime remains unverified. |
| [termux/termux-services](https://github.com/termux/termux-services) | 466 | GPL-3.0 | 2024-04-27 | Selected runit service supervision inside Termux. |

Core runtime, OCR package recipes, startup manifests, tunnel troubleshooting and selected licensing were read in detail. Other rows were evaluated as alternatives from upstream metadata and documentation; this was not a source audit of every repository.

**Native Termux feasibility (runtime selection held)**

The live project pins ONNX Runtime 1.31.1, Pillow 13.0.0 and RapidOCR 3.10.0. Current Termux source recipes contain the same ONNX Runtime and Pillow versions. Python ONNX bindings are a subpackage inside the onnxruntime recipe; the guessed standalone python-onnxruntime/build.sh path is incorrect.

- [ONNX Runtime recipe](https://github.com/termux/termux-packages/blob/master/packages/onnxruntime/build.sh) and [Python subpackage](https://github.com/termux/termux-packages/blob/master/packages/onnxruntime/python-onnxruntime.subpackage.sh).
- [Pillow recipe](https://github.com/termux/termux-packages/blob/master/packages/python-pillow/build.sh).
- [OpenCV recipe](https://github.com/termux/termux-packages/blob/master/x11-packages/opencv/build.sh).

Recipes are evidence of packaging support, not proof that the phone's configured mirror currently serves compatible binaries. RapidOCR additionally needs OpenCV, NumPy, pyclipper, Shapely, PyYAML and other Python dependencies. The current Termux tree does not expose obvious dedicated pyclipper/Shapely recipes. Their installation/build compatibility remains a real migration task. Do not blindly run the Windows requirements file and assume ordinary Linux wheels work on Android's libc.

Reuse the local OCR model files and existing explicit model-path behavior in agent_kit/perception.py; automatic model downloading remains disabled. Begin with CPU inference, bounded crops and cache reuse. ONNX Runtime documents CPU/XNNPACK as consistent initial choices and warns that other acceleration is device/model specific. The Termux recipe enables NNAPI and XNNPACK, but compiled support does not prove either is selected or faster for our models. [ONNX Runtime mobile guidance](https://onnxruntime.ai/docs/tutorials/mobile/).

The phone's Mali GPU is not a CUDA/TensorRT replacement. No phone OCR latency, throughput, thermal endurance or Holo performance has been measured. Prefer native ncnn or an Android ONNX backend only if measurements justify the conversion/integration work.

**Three implementation paths**

| Path | Benefit | Limitation | Choice |
| --- | --- | --- | --- |
| Stock Android + native Termux | Most reuse; no OS replacement; native package execution | Android/MIUI lifecycle and Python dependencies | Earlier baseline; held after operator requested replacement OS |
| Termux + Debian via PRoot | Linux userland compatibility for wheels/tools | Extra storage and syscall translation; shares Android's kernel and lifecycle | Fallback only |
| Android APK with Python integration or native OCR | Better operator UI and Android lifecycle integration | New packaging/build work; still subject to Android restrictions | Later if needed |

PRoot is not a virtual machine, does not add an independent Linux kernel, and is not a security-isolation boundary. [Upstream documentation](https://github.com/termux/proot-distro).

Rooting/custom ROM research is now explicitly requested. The official LineageOS wiki source tree examined contained 775 entries beneath its device-data directory and no selene path. This establishes no verified official entry in that snapshot, not the absence of all unofficial ROMs. The linked postmarketOS/Nura device page was access-blocked, so its driver maturity could not be verified. A community device tree alone does not establish dependable modem, Wi-Fi, hotspot or charging behavior. See the updated OS assessment below.

**Portable wiring and networking**

Keep HDMI capture on the S3 and keep the Pro Micro's USB connected to the target. The Android phone talks to the S3 over Wi-Fi; it does not require an HDMI input or USB capture hub for this architecture. Preserve the current known-good firmware.

Two network arrangements:
1. At a fixed location, phone and S3 share a suitable Wi-Fi network; the phone has Internet through its router.
2. For a portable kit, phone mobile data supplies Internet and a 2.4 GHz hotspot gives the S3 local connectivity. Verify the phone can reach its hotspot client while the chosen VPN/tunnel is active. Do not assume Wi-Fi uplink plus hotspot concurrency.

The phone still needs mobile coverage/data or working Wi-Fi. An awake target and its video signal remain necessary. The phone battery can keep the controller running briefly; it does not power the target PC automatically.

The current S3 setup feature can store additional networks. A new subnet may change the S3 address; migrate configuration without disabling certificate verification. Use phone-local paths for device credential files and approval state; never copy Windows absolute paths unchanged.

**Remote access is a separate acceptance gate**

For ChatGPT, prioritize investigating OpenAI Secure MCP Tunnel before introducing another screen-data processor. The current public release, v0.0.20, includes Linux ARM64 archives. However, its own Android/Termux troubleshooting says DNS diagnostics do not establish Android support. A stock Linux Go binary may look for /etc/resolv.conf, which is absent on Android; setting GODEBUG alone does not add native DNS support.

This is an identified integration risk, not a claim that the tunnel already works on the Redmi. First verify an offline version/help call, then public DNS/TLS reachability and synthetic MCP exchanges. If necessary, evaluate a properly built Android client or the isolated compatibility use of Debian/PRoot. Do not expose private screen data just to debug a tunnel.
[Release assets](https://github.com/openai/tunnel-client/releases/tag/v0.0.20), [Android/Termux caveat](https://github.com/openai/tunnel-client/blob/master/docs/troubleshooting.md#dns-failures-and-android--termux), [OpenAI transport design](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).

Tailscale is a separate candidate for a remote client on the operator's own private network. Its Android app supports Android 8+, but putting the operator's phone on a VPN does not put ChatGPT's cloud inside it. Tailscale documents centralized operational logging; Android opt-out needs verification against the standing no-telemetry requirement before selecting that route. Do not assume desktop environment flags configure the Android app.
[Android support](https://tailscale.com/docs/install/android), [Logging and opt-out](https://tailscale.com/docs/features/logging).

Headscale/FRP add a reachable server to operate. Cloudflared has a Termux recipe but introduces a provider/data route and possible application-auth integration. These are alternatives, not automatic installations. Google ML Kit processes input on-device but sends performance/utilization metrics; it is not the first choice under the existing privacy requirements. [ML Kit terms](https://developers.google.com/ml-kit/terms).

Existing controller-only project facts: wireless_kvm/remote.py supports the wireless HTTP backend and engine flags, but consumes provisioning paths which must be migrated locally. agent_kit/remote_tunnel.py currently points at a Windows executable and an older REST startup path. That launcher must not be presented as phone-ready.

**Long-running operation**

- Use Termux and its plugins from one signing source. Use runit to supervise exactly one controller and start it paused. A process supervisor must not replay interrupted workflows or silently resume HID.
- Android 12 can terminate excessive/background child processes. MIUI autostart, battery restrictions and application pinning must be set for the actual installed version, then verified with the display off. A wake lock alone is insufficient evidence.
- Termux:Boot's manifest handles BOOT_COMPLETED and is not marked Direct Boot aware. Android credential-encrypted storage is unavailable before first unlock. Expect first-unlock dependence until the actual reboot check establishes otherwise; do not describe unattended cold recovery as solved.
- Keep the phone ventilated, observe temperature during sustained use and evaluate a supported charge limit. ACC requires root and compatible kernel controls; do not treat it as a universal battery-bypass feature.
- Restart the controller into a paused state. Network loss ends input ownership; recovery establishes a new observation/session and never replays uncertain input.

Sources: [Termux Android 12 notice](https://github.com/termux/termux-app), [Termux:Boot manifest](https://github.com/termux/termux-boot/blob/master/app/src/main/AndroidManifest.xml), [Android Direct Boot](https://developer.android.com/privacy-and-security/direct-boot), [Termux service supervision](https://github.com/termux/termux-services), [Xiaomi background settings guidance](https://www.mi.com/global/support/faq/details/KA-515628/), [ACC](https://github.com/VR-25/acc).

**Deployment sequence and evidence needed**

This runtime sequence now follows OS selection, a prepared recovery route and any required official unlock/installation. See [the updated implementation plan](../superpowers/plans/2026-11-12-redmi-controller.md).

1. Read only the phone model, Android/MIUI version, CPU ABI, available memory/storage and battery status. Do not inventory accounts, apps, notifications, media or credentials. Confirm the actual ABI rather than inferring it from the SoC.
2. Install a bounded native runtime; validate imports and existing OCR models on synthetic images. Measure changed-frame/cached-frame timings and process memory on this phone. Use PRoot only for a demonstrated compatibility blocker.
3. Migrate controller paths and credentials through operator-controlled local provisioning without displaying their contents. Verify the six MCP tools, engine workflow listing, review mode and paused startup. Windows must release ownership before the phone connects.
4. Establish the chosen remote transport with synthetic tool results first. Confirm its actual authentication, data route and logging settings. Do not silently enable full autonomy.
5. With explicit target-task authorization, verify one real observation/input/checkpoint sequence. The previous zero-video-frame condition still needs a valid target feed; firmware transport checks do not prove video acceptance.
6. Verify display-off operation, network interruption, service restart, and a reboot including first-unlock behavior. Plan a 24-72 hour observation period before calling it dependable unattended operation; this period has not been run.

Success means the Windows controller is off, a remote authorized client can reach the phone, the phone alone owns PocketAgent, results are verified, and disruptions leave input released/paused without replay. It does not mean every piece of AI runs on the phone.

No completed deployment is claimed. The temporary phone-control session is closed, neither Termux application is installed, and no new remote account/data route or autonomy mode was enabled.

## Replacement OS assessment after the operator's change of direction

The target is a dependable dedicated controller, with functioning Wi-Fi/hotspot, mobile data, charging, unattended startup and a maintainable update path. Less background software could improve memory availability and reduce interference, but no speed multiplier has been measured. A ROM change does not add RAM or turn the Mali GPU into the desktop CUDA GPU.

### Device support evidence

| Candidate | Primary-source finding | Current decision |
| --- | --- | --- |
| Official LineageOS | No `selene` entry in the inspected [official wiki source](https://github.com/LineageOS/lineage_wiki/tree/main/_data/devices). | No verified official install path. |
| Unofficial LineageOS 20, hasan6034 | Maintainer announcement identifies a vanilla Android 13 build for selene/eos, dated 2024-11-19. [Changelog](https://github.com/ShawkTeam/devices/blob/selene/lineage_changelogs.txt) includes a screen restart fix. [Install guide](https://github.com/ShawkTeam/devices/blob/selene/flashingroms.md) requires matching MIUI boot/recovery files and distinguishes display variants. | Real device-specific candidate, but the evidenced build is old and long-term maintenance/required hardware behavior remain unverified. Do not infer Android 15 readiness merely from a `lineage-22` branch. |
| Unofficial /e/OS 4.3, ronnz98 | [Builder's post](https://community.e.foundation/t/redmi-10-prime-selene/82511) links an Android 13-based build dated 2026-08-30 and explicitly lacks installation instructions. Referenced `selene-devs` repositories returned 404 during this review. | More recent candidate, but not a verified reproducible/installable appliance base. No cloud account or sync is enabled. |
| Ubuntu Touch | `selene`/Redmi 10 is absent from the inspected [official supported-device list](https://devices.ubuntu-touch.io/). Other Redmi models are not interchangeable. | No verified supported image. |
| Native postmarketOS/Linux | [Revive Selene](https://github.com/revive-selene/.github/blob/main/profile/README.md) labels its port planned and its custom kernel work in progress. [3ab3z2/pmos-selene](https://github.com/3ab3z2/pmos-selene) contains a downstream kernel recipe and patches, not a demonstrated full working controller image. Nura's device wiki was inaccessible behind its bot protection. | Experimental/unverified, not an established daily-use Linux installation. |
| Generic Android GSI | Phone properties confirm Treble and A/B, but no exact candidate with verified selene modem/hotspot/charging compatibility was established. | Compatibility research only; do not flash an arbitrary ARM64 image. |

Candidate artifact references, **not downloaded or approved for flashing**:

- [LineageOS 20 2024-11-19](https://sourceforge.net/projects/hasan6034-builds/files/selene/lineage-20.0-20241119-UNOFFICIAL-selene.zip/download): SourceForge-displayed SHA-256 `d4d9d2be75933a3efd9727b212cab335282e2989f237d3657ee6818948a00335`.
- [/e/OS 4.3 2026-08-30](https://sourceforge.net/projects/eosbuildsronnz98/files/XiaomiSmartphones/e-4.3-t-20260830-UNOFFICIAL-selene.zip/download): SourceForge-displayed SHA-256 `a26e7a23073842004b138ab74bda66526c0bb30ff46ab818c925cc1174ea7a91`.

A displayed digest can later verify download integrity; it is not proof of trustworthy maintenance, device compatibility or correct provenance by itself. Project-wide SourceForge activity dates do not establish a newer selene build.

### Additional repository scope

Targeted public searches covered `selene lineage`, `xiaomi-selene`, `selene postmarketOS`, device-specific maintainer links, and the operator-named `google/artemis`. API metadata below was retrieved 2026-11-12 and sorted by stars descending. These are support/automation leads, not a ranking of flashable OS images. No new model/provider dispatch occurred.

| Repository | Stars | Last push | License / limitation | Finding |
| --- | ---: | --- | --- | --- |
| [google/artemis](https://github.com/google/artemis) | 17,306 | 2026-10-01 | Apache-2.0 | Android automation stack; not an OS. README describes an accessibility helper, MCP, model-driven runs, screenshots and diagnostics. Full installation is unnecessary for the current local Settings inspection. |
| [hasan6034/android_device_xiaomi_selene](https://github.com/hasan6034/android_device_xiaomi_selene) | 5 | 2024-11-15 | API did not identify a repository-wide license; examined makefiles have Apache-2.0 notices | Device source exists; branch name does not prove a released, supported build. |
| [ShawkTeam/devices](https://github.com/ShawkTeam/devices/tree/selene) | 2 | 2025-02-20 | API did not identify a repository-wide license | Primary maintainer changelog and installation notes; not the firmware itself. |
| [3ab3z2/pmos-selene](https://github.com/3ab3z2/pmos-selene) | 1 | 2024-10-29 | Kernel recipe declares GPL-2.0-only | Downstream kernel packaging, no verified driver-completeness result. |
| [revive-selene/android_kernel_xiaomi_selene](https://github.com/revive-selene/android_kernel_xiaomi_selene) | 0 | 2026-07-15 | API returned NOASSERTION; kernel licensing must be checked in source | Work-in-progress kernel, not an OS distribution. |
| [revive-selene/.github](https://github.com/revive-selene/.github) | 0 | 2026-06-17 | API did not identify a repository-wide license | Project status says native Linux port is planned. |

### Unlock and recovery order

[Xiaomi's official FAQ](https://www.mi.com/global/support/faq/details/KA-07238/) distinguishes the original MIUI procedure from HyperOS eligibility. It requires account/device binding and a valid SIM, uses the matching account in Mi Unlock, and states successful unlocking clears data on newer devices. Its waiting-period text contains multiple cases; do not promise a particular delay before the official tool reports this account/device result.

The next steps are to establish one exact supported candidate and its matching recovery route, then complete Xiaomi's official unlock prerequisites. The operator handles authentication and any personal backup/account cleanup; the agent never reads credentials. Factory reset before unlock eligibility and recovery preparation would discard the usable starting state without installing a new OS. Do not use relocking scripts with a custom system image, or adopt a community guide's downgrade/partition commands without checking this exact build and device.

### Actual local setup state (historical pre-deployment snapshot, earlier on 2026-11-12)

> **Status reconciliation:** The bullets below record the initial pre-deployment USB/APK check earlier on 2026-11-12, before the operator selected stock Android + native Termux and authorized local installation. Later that same day, Termux 0.118.3, Termux:Boot 0.8.1, Python, local OCR, neutral board acceptance, GNOME French typing/pointer acceptance and supervised reboot-with-unlock recovery succeeded on this phone (followed by phone-local Codex stdio on 2026-11-13/14). See [the phone controller guide](../phone-controller.md) and [hardware acceptance](../hardware-acceptance.md) for the deployed state.

- Termux v0.118.3 ARM64 and Termux:Boot v0.8.1 APKs came from their official GitHub releases. Upstream SHA-256 checks matched: Termux `72fdb596045116bf5ba1b5bdf5b26fddb9acc0bd074ad9f2da9eb0ae85e83a4e`; Boot `97e6d336f05b59f7cb25e8efa7173e0a6e665f3022b75c6d55a69b6399ecacc8`.
- Only public APK files were copied to `Download/PocketAgent-Setup`. One install attempt was refused with `INSTALL_FAILED_VERIFICATION_FAILURE`; neither package is installed. The exact verifier cause is unconfirmed. No protective setting was disabled.
- Direct ADB input failed with `INJECT_EVENTS` permission errors. Existing scrcpy 3.3.4 with documented [UHID keyboard mode](https://github.com/Genymobile/scrcpy/blob/master/doc/keyboard.md), audio off and clipboard synchronization off successfully navigated Developer options. No personal apps or account screens were opened.
- The OEM switch was available and unchecked. Enter/Space did not change it; final checks still report bootloader locked, verified boot green and OEM unlock permission off. No unlock, fastboot reboot, format or flash occurred.
- Windows image capture timed out; its accessibility window selection and narrowly filtered Android UI XML provided the navigation evidence. The temporary scrcpy process was closed. KVM input was not used and controller ownership was not transferred to the phone.

