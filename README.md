<div align="center">

<picture>
  <source media="(max-width: 700px)" srcset="docs/media/pocket-header-mobile.png">
  <img src="docs/media/pocket-header.png" alt="PocketAgent, a hardware-native AI agent: the node with its glasses-shaped eyes beside a terminal prompt." width="100%">
</picture>

<br>
<br>

[![Offline verification][ci-shield]][ci-url]
[![Python][python-shield]][python-url]
[![ESP32-S3][esp32-shield]][esp32-url]
[![MCP][mcp-shield]][mcp-url]
[![Android Termux][termux-shield]][termux-url]

Hardware that lets an AI agent use another computer through its screen, keyboard and mouse.<br>
Nothing gets installed on the computer it controls.

🔍 [How it works](#how-it-works) &nbsp;&middot;&nbsp;
⚡ [Install](#install) &nbsp;&middot;&nbsp;
🔌 [Wiring guide](docs/wireless-kvm.md)

</div>

<img src="docs/media/pocket-demo.gif" align="right" width="280" alt="A clip from the Pocket Agent reel: the node clips onto a laptop, types in a terminal, draws in four apps with one USB pointer and drives a CAD model.">

Most computer-use agents run as software on the machine they control. Pocket Agent works from the outside instead. It reads the target's HDMI output like a monitor would, and it types and clicks through a small board that the target sees as an ordinary USB keyboard and mouse. The target can be Windows, Linux or macOS, and it needs no agent, driver or login of its own.

I've been building robots since 2018. For Pocket Agent I designed the hardware, wrote the firmware for both boards and built the Python controller and agent tools around them. The controller runs on a Windows PC or on an Android phone in Termux.

<sub>The clip on the right is from the Pocket Agent reel, a rendered video.</sub>

<br clear="right">

<!-- TODO(Brahim): add a screen recording of the real agent typing and clicking on a target PC,
     for example docs/media/demo.gif. -->

## What it can do

- Watch the target's screen, read the text on it with local OCR, and act on what it sees.
- Type with three timing profiles, from instant to human-paced.
- Give any MCP client (Claude, Codex and others) a small set of tools to observe and operate the target.
- Run saved step-by-step workflows (Pocket Script) that check the screen after each step and stop when something doesn't match.
- Take tasks from the Gemini app or Gemini on the web.
  <!-- TODO(Brahim): this part is in your newest code on the PC. Push it so the repo backs this line up. -->
- Pause at any moment. An action is bound to the screen it was planned on, so it never runs against a stale view.

## How it works

```mermaid
flowchart LR
    Agent["AI agent<br/>(MCP client)"] --> Ctrl["Controller<br/>Windows PC or Android phone"]
    Ctrl -- Wi-Fi --> S3["ESP32-S3<br/>capture bridge"]
    HDMI["HDMI capture<br/>up to 1080p"] --> S3
    S3 -- UART --> PM["Arduino Pro Micro<br/>USB HID"]
    PM -- keyboard and mouse --> Target[Target computer]
    Target -- HDMI out --> HDMI
```

The wireless build has two boards. The ESP32-S3 takes frames from an HDMI-to-USB capture device and sends compressed JPEGs to the controller over Wi-Fi. Input goes the other way: the controller sends authenticated HID reports to the S3, which passes them over UART to an Arduino Pro Micro (ATmega32U4). The Pro Micro is what the target sees as its keyboard and mouse.

There is also a wired build. An HDMI capture card plugs into the controller PC, and a single ESP32-S3 acts as the USB keyboard and mouse.

Every input is tied to a fresh observation. If the screen has changed since the agent looked, or the result of an earlier input is uncertain, the agent has to look again before it acts.

## Hardware

| Part | Role |
| --- | --- |
| ESP32-S3 | Capture bridge (wireless build) or USB HID device (wired build) |
| Arduino Pro Micro (5 V / 16 MHz or 3.3 V / 8 MHz) | USB keyboard and mouse for the target (wireless build) |
| HDMI-to-USB capture device | Reads the target's screen |
| Windows PC or Android phone | Runs the controller |

<div align="center">
  <img src="docs/media/pocket-hardware.jpg" alt="The yellow and black Pocket with its two nodes, each showing the glasses-shaped eyes on its screen." width="60%">
  <br>
  <sub>The Pocket and its two nodes, rendered for the reel.</sub>
</div>

<!-- TODO(Brahim): add a real photo of the boards and a wiring diagram, for example docs/media/hardware-photo.jpg -->

Check the board variant, voltage and UART wiring in the [wiring and build guide](docs/wireless-kvm.md) before you connect anything.

## Install

One command sets up the controller and checks that it works, with no boards attached. It finds 64-bit Python 3.14 and offers to install it if it's missing, creates `.venv-agentic` with the pinned packages, runs the synthetic demo and reads a test image with the local OCR. Running it again only fixes what's missing.

On Windows, double-click `setup.bat`, or run this in PowerShell:

```powershell
git clone https://github.com/brahimxallal/pocket-agent.git
cd pocket-agent
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

On Linux or macOS:

```bash
git clone https://github.com/brahimxallal/pocket-agent.git
cd pocket-agent
./setup.sh
```

| Option | What it does |
| --- | --- |
| `--dry-run` | Checks the machine and shows the plan, changing nothing |
| `--yes` | Answers yes to every question |
| `--no-perception` | Skips the local OCR packages (about 100 MB); the demo still runs |
| `--serial` | Also installs pyserial for the wired build's USB serial link |

The demo makes its own screen images and talks to a fake ESP32 over loopback, so nothing physical moves. A good run prints `synthetic_only: true`, one acknowledged click, a changed image and a paused end state. To run it by hand on Windows:

```powershell
py -3.14 -m venv .venv-agentic
.\.venv-agentic\Scripts\python.exe -m pip install -r requirements-dev.txt -r requirements-agentic.txt -c requirements-agentic-lock.txt
.\.venv-agentic\Scripts\python.exe -B examples/fake_agent_demo.py
```

OCR runs on the CPU on every machine, so a GPU is not needed. Setup tells you when the machine has a GPU that could run the optional grounding model in [docs/llm-providers.md](docs/llm-providers.md); it never downloads a model by itself.

## Set up the hardware

1. Plug the boards in and let setup plan the firmware. It lists the ports, picks each board's PlatformIO environment and upload port, and prints the exact commands. A genuine SparkFun Pro Micro reports its clock, so 8 MHz or 16 MHz is picked for you; a clone with Leonardo IDs needs `--env promicro8` or `--env promicro16`.
   ```powershell
   .\.venv-agentic\Scripts\python.exe -B pocket_setup.py firmware                      # plan only, changes nothing
   .\.venv-agentic\Scripts\python.exe -B pocket_setup.py firmware --board promicro --flash
   .\.venv-agentic\Scripts\python.exe -B pocket_setup.py firmware --board esp32s3_hid --flash
   ```
   It asks before each upload unless you add `--yes`. The capture bridge is built with its own script after provisioning, so this never uploads it. On Windows the ESP-IDF build needs a checkout path with no spaces. Set `PLATFORMIO_CORE_DIR` to a space-free folder if needed.
2. Wire the boards as the [build guide](docs/wireless-kvm.md) shows.
3. Start the controller:
   - Windows: `.\.venv-agentic\Scripts\pythonw.exe .\LocalKVM.pyw`. It picks the capture card and its best format by itself. If the link is still empty, it fills it: with exactly one ESP32-style serial port plugged in it uses USB serial at 921600 baud, and otherwise it tries Wi-Fi at the bundled firmware's name, `pocket-hid.local`. It never replaces a value you saved, and with several possible ports it leaves the choice to you. A board with a static IP still needs that address typed in. If clicks land off target, **Settings > Find the edges automatically** moves the pointer to seven spots without clicking, finds it in the picture and sets the screen edges. See [Windows desktop operation](docs/windows-desktop.md).
   - Android: build the phone bundle on the PC and follow the [Termux guide](docs/phone-controller.md).
     ```powershell
     .\.venv-agentic\Scripts\python.exe -B -m wireless_kvm.phone_bundle --with-tests --output ..\pocket-agent-phone.tar.gz
     ```

Device addresses and credentials stay in local files that Git ignores.

## Usage

An MCP client gets five tools by default:

| Tool | What it does |
| --- | --- |
| `observe` | Captures a fresh frame, reads its text and returns numbered marks the agent can point at |
| `act` | Runs one keyboard or mouse action tied to that observation |
| `retrieve` | Looks up passages from a local document collection |
| `status` | Reports readiness and any action whose result is uncertain |
| `control` | Pauses, resumes, releases all keys or cancels |

Starting the server with the workflow engine adds a sixth tool, `run`, which runs saved Pocket Script workflows. The repo ships 26 of them for Windows, Linux and macOS, such as opening a terminal, checking disk space or listing failed services.

Model options for perception are listed in [docs/llm-providers.md](docs/llm-providers.md). The local workflows need no cloud API key.

## Measured results

Typing 100 characters plus Enter on a Linux target, driven from the phone, with every profile checked by OCR on the target's screen (November 2026):

| Profile | Time |
| --- | --- |
| Robotic | 0.42 s |
| Normal | 2.75 s |
| Human | 23.4 s |

The capture path delivered 1920×1080 frames to the controller during the same hardware tests. Method and raw results are in [docs/hardware-acceptance.md](docs/hardware-acceptance.md).

<!-- TODO(Brahim): add newer figures from your PC build if they changed. -->

## Tests

The offline suite uses synthetic frames, fake devices and loopback links, so it runs without any board attached. The last full Windows run passed more than 5,700 tests. CI runs it on Windows and adds POSIX tests on Ubuntu.

```powershell
$env:PYTHONUTF8 = '1'
.\.venv-agentic\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests bench
.\.venv-agentic\Scripts\ruff.exe check agent_kit kvm wireless_kvm bench tests examples
```

See [CONTRIBUTING.md](CONTRIBUTING.md) before sending changes.

## Roadmap

- [x] Wired build: HDMI capture card plus ESP32-S3 USB HID
- [x] Wireless build: ESP32-S3 capture bridge plus Pro Micro HID over UART
- [x] MCP server with observation-bound actions and pause control
- [x] Pocket Script workflows with on-screen checks
- [x] Controller running on Android in Termux
- [x] Tasks from the Gemini app and web
- [ ] Real-time video understanding on the device
- [ ] Longer hardware runs: release timing on the wired build and 24-hour uptime

## License

This repository has no open-source license. All rights are reserved by the owner; ask before using or sharing the code. Bundled third-party parts keep their own notices, including the [grounding](agent_kit/grounding-NOTICE.md), [overlay](agent_kit/overlay-review-NOTICE.md), [PhoneUse](wireless_kvm/termux/codex/skills/phone-use/LICENSE) and [MicroLink](firmware/esp32s3_capture/tailnet/microlink/NOTICE.md) components.

To report a security problem privately, see [SECURITY.md](SECURITY.md).

Built on the [Model Context Protocol](https://modelcontextprotocol.io), [Termux](https://termux.dev), [PlatformIO](https://platformio.org) and [ESP-IDF](https://github.com/espressif/esp-idf).

## Contact

Brahim Allal · [@brahimxallal](https://github.com/brahimxallal) · [brahimxallal@gmail.com](mailto:brahimxallal@gmail.com)

<!-- TODO(Brahim): add your LinkedIn here. -->

[ci-shield]: https://github.com/brahimxallal/pocket-agent/actions/workflows/ci.yml/badge.svg?branch=main
[ci-url]: https://github.com/brahimxallal/pocket-agent/actions/workflows/ci.yml
[python-shield]: https://img.shields.io/badge/Python-3.14-FDBC00?style=flat&logo=python&logoColor=FDBC00&labelColor=141414
[python-url]: https://www.python.org/
[esp32-shield]: https://img.shields.io/badge/ESP32--S3-ESP--IDF-FDBC00?style=flat&logo=espressif&logoColor=white&labelColor=141414
[esp32-url]: https://github.com/espressif/esp-idf
[mcp-shield]: https://img.shields.io/badge/MCP-server-FDBC00?style=flat&labelColor=141414
[mcp-url]: https://modelcontextprotocol.io
[termux-shield]: https://img.shields.io/badge/Android-Termux-FDBC00?style=flat&logo=android&logoColor=white&labelColor=141414
[termux-url]: https://termux.dev
