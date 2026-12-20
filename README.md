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

Hardware that lets an AI agent use another computer through its screen, keyboard and mouse.<br>
Nothing gets installed on the computer it controls.

[The nodes](#the-two-nodes) &nbsp;&middot;&nbsp;
[How it works](#how-it-works) &nbsp;&middot;&nbsp;
[Install](#install) &nbsp;&middot;&nbsp;
[Use it](#use-it)

</div>

<img src="docs/media/pocket-demo.gif" align="right" width="280" alt="A clip from the Pocket Agent reel: the node clips onto a laptop, types in a terminal, draws in four apps with one USB pointer and drives a CAD model.">

Pocket Agent reads another computer's HDMI output like a monitor would and types and clicks through a small board that the computer sees as an ordinary USB keyboard and mouse. The target can run Windows, Linux or macOS. It needs no agent, driver or login of its own.

I've been building robots since 2018. For Pocket Agent I designed the hardware, wrote the firmware and built the Windows app and the agent tools around it.

<sub>The clip is from the Pocket Agent reel, a rendered video.</sub>

<br clear="right">

## The two nodes

<img src="docs/media/pocket-hardware.jpg" align="right" width="300" alt="The yellow and black Pocket with its two nodes, each showing the glasses-shaped eyes on its screen.">

Pocket Agent comes with two small yellow nodes. Each one is an ESP32-C3 SuperMini with a 1.3-inch OLED screen, a button and its own battery.

- **The eyes node** sits on the PC that Pocket Agent controls. While the agent works, it shows a pair of animated eyes. Anyone walking past sees the eyes, sees the cursor moving on its own and knows something is using the computer. It's a funny, humble way of saying that someone is at the controls.
- **The companion node** works as a Bluetooth keyboard, so Pocket Agent can type on a phone as well as on a PC.

The nodes' firmware isn't in this repo yet. It lives in a separate repo for now.

<br clear="right">

## How it works

```mermaid
flowchart LR
    Agent["AI agent<br/>(MCP client)"] --> App["LocalKVM<br/>on your Windows PC"]
    Target[Target computer] -- HDMI --> Cap[Capture card]
    Cap --> App
    App -- USB serial or Wi-Fi --> ESP["ESP32-S3<br/>USB keyboard and mouse"]
    ESP --> Target
```

A capture card brings the target's screen into LocalKVM, a desktop app on your PC. An ESP32-S3 plugged into the target acts as its keyboard and mouse and takes commands from the app over USB serial or Wi-Fi. You can drive the target yourself in the app, or let an AI agent drive it through the MCP tools.

Every action is tied to the screen it was planned on. If the picture changed since the agent looked, or an earlier input didn't confirm, the agent has to look again before it acts.

## What you need

- A Windows PC to run LocalKVM
- An HDMI-to-USB capture card
- An ESP32-S3 board with native USB

The two nodes are extras. The agent works without them.

## Install

```powershell
git clone https://github.com/brahimxallal/pocket-agent.git
cd pocket-agent
.\setup.bat
```

Setup finds 64-bit Python 3.14 and offers to install it, creates `.venv-agentic`, then runs a demo against a fake ESP32 so you can see it work before any board is plugged in. Running it again only fixes what's missing. Add `--dry-run` to see the plan without changing anything.

## Flash the board

Plug the ESP32-S3 in and run:

```powershell
.\.venv-agentic\Scripts\python.exe -B pocket_setup.py firmware --board esp32s3_hid --flash
```

It finds the port, picks the right build and asks before it uploads.

## Use it

Start the app:

```powershell
.\.venv-agentic\Scripts\pythonw.exe .\LocalKVM.pyw
```

LocalKVM picks the capture card and sets up the link to the board by itself. With one board on USB it uses that port, and otherwise it looks for the board on Wi-Fi at `pocket-hid.local`. If clicks land in the wrong place, **Settings > Find the edges automatically** lines them up. [docs/windows-desktop.md](docs/windows-desktop.md) covers the rest of the app.

An AI agent connects through MCP and gets five tools:

| Tool | What it does |
| --- | --- |
| `observe` | Takes a fresh frame, reads its text and numbers the things it can point at |
| `act` | Runs one keyboard or mouse action on that frame |
| `retrieve` | Looks up passages in a local folder of notes |
| `status` | Says whether everything is ready and flags any action with an unknown result |
| `control` | Pauses, resumes, releases all keys or cancels |

The workflow engine adds a sixth tool, `run`, for saved step-by-step scripts that check the screen after each step. The repo has 26 of them for Windows, Linux and macOS, such as opening a terminal or checking disk space.

## Tests

The test suite uses fake boards and generated screens, so it runs with nothing plugged in. CI runs about 5,800 tests on Windows and Linux on every push.

```powershell
.\.venv-agentic\Scripts\python.exe -B -m pytest -q tests bench
```

## License

No open-source license yet, so all rights are reserved. Ask before you reuse the code. Third-party parts keep their own notices.

## Contact

Brahim Allal · [@brahimxallal](https://github.com/brahimxallal) · [brahimxallal@gmail.com](mailto:brahimxallal@gmail.com)

[ci-shield]: https://github.com/brahimxallal/pocket-agent/actions/workflows/ci.yml/badge.svg?branch=main
[ci-url]: https://github.com/brahimxallal/pocket-agent/actions/workflows/ci.yml
[python-shield]: https://img.shields.io/badge/Python-3.14-FDBC00?style=flat&logo=python&logoColor=FDBC00&labelColor=141414
[python-url]: https://www.python.org/
[esp32-shield]: https://img.shields.io/badge/ESP32--S3-ESP--IDF-FDBC00?style=flat&logo=espressif&logoColor=white&labelColor=141414
[esp32-url]: https://github.com/espressif/esp-idf
[mcp-shield]: https://img.shields.io/badge/MCP-server-FDBC00?style=flat&labelColor=141414
[mcp-url]: https://modelcontextprotocol.io
