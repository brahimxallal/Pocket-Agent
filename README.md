# Pocket V3

Pocket is a small box that lets an AI use another computer. It sees the screen through HDMI and types and clicks through USB, so nothing gets installed on that computer. Before anything risky, it asks on a separate little node with a screen and a button, and waits for your press.

The host is one Rust program, `pocket`. The boards are an ESP32-S3 with a cheap HDMI-to-USB dongle, a Pro Micro that acts as the keyboard and mouse, and one or more ESP32-C3 nodes with an OLED and a button.

**Nothing here has run on real boards yet.** Everything below was checked on a simulated PC. What only the boards can show is listed near the end.

[How it compares with Skydive, NOCA, Violoop and the rest](COMPARISON.md) · [Credits](CREDITS.md)

## Try it with no hardware

You need Git, Rust and a C compiler. No board, no key.

### Windows

In PowerShell, install what's missing:

```powershell
winget install -e --id Git.Git
winget install -e --id Rustlang.Rustup
winget install -e --id Microsoft.VisualStudio.2022.BuildTools --override "--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
```

Close PowerShell, open it again, then:

```powershell
git clone -b v3 https://github.com/brahimxallal/Pocket-Agent.git
cd Pocket-Agent
cargo run --release -p pocket -- demo
```

### Linux

```bash
sudo apt install -y git build-essential
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
git clone -b v3 https://github.com/brahimxallal/Pocket-Agent.git
cd Pocket-Agent
cargo run --release -p pocket -- demo
```

The first build takes a few minutes. The demo runs a task on a simulated PC with a scripted model and should end with `the simulated screen says "sent: hello"`.

## Then with the real AI

Still no board. Put your Gemini key in `GEMINI_API_KEY`, in the same window:

```powershell
$env:GEMINI_API_KEY = "your key"
.\target\release\pocket.exe ai examples\sim.toml
```

On Linux it's `export GEMINI_API_KEY="your key"` and `./target/release/pocket ai examples/sim.toml`.

`pocket ai` sends Gemini a small picture with a random number on it, twice, and says whether it read the number and how long it took. It never prints the key. If something is wrong, it says what: no key, a refused key, no network.

When that works, give it a task on the simulated PC. The picture of that PC goes to Gemini, and what Gemini decides comes back as clicks and typing:

```powershell
.\target\release\pocket.exe run examples\sim.toml --text "send hello to the chat"
```

At the Send button it stops and asks in the same window. Type `y` and Enter, and the simulated chat sends the message. On a real PC that question goes to a node, and the window can't answer it.

A few short phrases such as `type hello` or `copy` run without the AI, so use a full sentence to test the link.

## What it does

- **`run`** does a task in your words. One model call per round plans, points and acts, and Pocket starts on the first safe step while the rest of the answer is still coming in.
- **`save`** turns the last task that worked into a file you can run again with `run --task name`. A saved task finds its buttons by reading the screen, so it needs no model call until something looks different. What you typed isn't saved; it becomes an input you fill in.
- **`mcp`** gives Pocket's eyes and hands to Claude Code, Codex, Gemini CLI or any other MCP client: `look`, `read` (only the words, far fewer tokens), `wait`, `act`, `run_task`, `saved_tasks`, `run_saved`, `stop`.
- **`listen`** takes spoken requests that start with "Pocket". Build with `--features whisper` and point it at a whisper.cpp model.
- **`calibrate`** checks that the mouse lands where it's sent, and prints the correction if it doesn't.
- **`journal`** and **`export`** show what was done, as a list or a video.

## How it stays safe

By default every batch of actions waits for a press on a node. With `autonomous = true` in `[gate]`, Pocket works alone and asks only for what could hurt:

- **Clicks.** Before a click, Pocket reads the words on that button from the picture, on your own machine. Send, Pay, Delete and about 200 other words, in several languages, always ask. A button, link or icon it can't place gets a second look by a model that sees only a close-up of it, with the page around it painted over. If that isn't sure either, you're asked. What the main model calls the button can add a question but never remove one.
- **Keys.** Only shortcuts known to be harmless go through alone. Enter asks, except in a box that says it's for searching.
- **The pointer.** HDMI shows the real pointer. Pocket moves it, finds it on the target, reads the button once more and only then presses.
- **One thing at a time.** A batch ends at its first risky action, so you never approve something the node didn't show.
- **Afterwards.** A click counts as done only when something changed that it can have caused. A separate model call, which doesn't know what the first one thinks, decides whether the task is finished.

And in every mode:

- Each action is written to a journal before it goes out. If the journal can't be written, nothing is sent. After a crash mid-send, that action is marked "unknown" and never sent again.
- A yes is signed with the node's key over the exact text it showed. After it, Pocket looks at a fresh frame, and the approval is void if the target changed.
- Typed text never shows on a node, in the log or in the journal. They show `type <12 characters>`.
- A long press on a node stops everything and lets go of every key. An agent on MCP can't clear that stop. A press on Talk or Yes does.

### What it doesn't protect against

- The journal keeps screenshots, and they show whatever was on the screen. Set `keep_frames = false` in `[journal]` if you don't want that.
- An agent that has a shell on the host can read the environment, and with it the node key and the board token. MCP limits what it can do through Pocket, not what it can do on your machine. Run agents you don't trust under another user.
- The text reader knows Latin letters, Chinese and Japanese. Arabic buttons go to the second look or to you.
- The mouse pointer can hide part of a word. In testing, 10 of 214 buttons swapped at the last moment got past the final check, mostly text boxes and tiny labels.
- Someone on your network who can block traffic can delay a node's stop. Unplugging the Pro Micro always works.

## Numbers

Measured on a cloud PC with four slow cores, on a simulated screen at 5 frames a second.

| What | Before the screen checks | Now |
|---|---|---|
| "Send hello" task, model answers at once | 2.10 s | 2.67 s |
| The same, 1 second per model call | 4.30 s | 4.67 s |
| Model calls for it | 3, one of them judging its own work | 3, the last one a separate check |
| The same as a saved task | not possible | 0 model calls |
| Risky buttons caught when the model misnames them | none | 99 of 108 on 12 screens it had never seen; the misses are fixed since |
| Harmless buttons let through | all | 75 of 78 on those screens, 27 of them after a second look |
| Mouse pointer found after a move | not checked | 134 of 144 with an arrow, hand or text cursor |
| Pointer in the wrong place noticed | not checked | 45 of 46 |
| Short spoken command to text, whisper tiny / base | 0.67 / 1.76 s | 0.17 / 0.37 s |

The checks cost about 0.4 seconds on that task. The second look costs one more small model call the first time a button with unknown words comes up.

Estimated, because only the boards can show them: 720p capture at about 8 frames a second, 1080p at 4 to 7. The S3's USB port is Full Speed and carried 679 KB/s at most in tests, so 30 frames a second is out of reach. A real Gemini call took 1.1 to 2.4 seconds in an earlier study.

## Set up the boards

### 1. Keys and tokens

Make these once and keep them on your PC as user environment variables (Settings, System, About, Advanced system settings, Environment Variables).

- `GEMINI_API_KEY`: your Gemini key.
- `POCKET_BOARD_TOKEN`: 32 characters or more. The S3's `make_settings.py` makes one if you don't.
- `POCKET_NODE_TOKEN`: 32 characters or more, the same on the host and every node.
- `POCKET_NODE_KEY`: 64 hex characters, the approval key, the same on the host and every node.

The node's settings tool reads the last two under other names. Before you run it:

```powershell
$env:POCKET_GATE_TOKEN = $env:POCKET_NODE_TOKEN
$env:POCKET_GATE_KEY = $env:POCKET_NODE_KEY
```

### 2. Certificates

One for the S3, one for the link to the nodes. Both are pinned.

```powershell
pip install cryptography
python firmware\node_gate\tools\make_host_cert.py --ip <your PC's LAN IP>
python firmware\node_gate\tools\make_host_cert.py --ip <the S3's IP> --out $HOME\.pocket\board
```

Each run prints a SHA-256. The second one goes into `cert_sha256` in `examples\pocket-v3.toml`, under `[frames]` and `[input]`.

### 3. Flash

- **S3:** `firmware\s3_capture_rs\README.md`, or the C version in `firmware\s3_capture`. Use `--cert` and `--key` from the board pair and `--profile 720p`.
- **Nodes:** `firmware\node_gate_rs\README.md`, or the C version in `firmware\node_gate`. Use `--url wss://<your PC's LAN IP>:8790/` and `--host-cert` with the node-link `.crt`.
- **Pro Micro:** nothing to change.

### 4. First run

```powershell
.\target\release\pocket.exe check examples\pocket-v3.toml
.\target\release\pocket.exe calibrate examples\pocket-v3.toml
.\target\release\pocket.exe run examples\pocket-v3.toml --text "open notepad and type hi"
```

`check` builds every part and says what's missing. `calibrate` moves the mouse to five places and presses nothing. For a first task, set `mode = "dry-run"` at the top of the config: Pocket then plans and asks but sends nothing.

## What only the boards can show

1. The real frame rate at 720p and 1080p (`GET /v2/features` on the S3, or its `streaming ...` log line).
2. Whether the pointer lands right on a real desktop. `calibrate` says so in one line.
3. Whether a hold on the node stops a task at once.
4. How long a real task takes with your key.

The Rust firmware builds but hasn't been flashed. The C versions are there in case it doesn't start. PC capture (`--features pc-capture`) hasn't been tried on Windows.

## Folders

- `crates/pocket`: the program.
- `crates/pocket-gate`: what asks, what doesn't, and the part that sends and checks.
- `crates/pocket-read`: reads buttons and finds the pointer in the picture, with two small text models built in.
- `crates/pocket-brain`: the loops, saved tasks, Gemini, voice, and a client for freefall.
- `crates/pocket-eyes`: notices changes between frames.
- `crates/pocket-adapters`: the S3, the nodes, the simulator, PC capture.
- `crates/pocket-journal`, `crates/pocket-wire`, `crates/pocket-types`: the journal, the config and HID packing, shared types.
- `firmware/`: the S3 and the nodes, in Rust and in C.

## Licence

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
