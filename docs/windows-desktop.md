# Windows desktop operation

## What you need

- Windows 10 or 11 with Microsoft Edge or Google Chrome (Edge is built in).
- Use 64-bit Python 3.14 for the [verified Windows setup](../README.md#install). The desktop core uses the standard library. Install `pyserial` in the selected environment for USB serial.
- `setup.bat` (or `powershell -ExecutionPolicy Bypass -File .\setup.ps1`) does that setup in one step: it finds Python 3.14, creates `.venv-agentic`, installs the pinned packages and runs the synthetic demo. Add `--serial` to install `pyserial`, or `--dry-run` to see what it would do. It never flashes a board.
- The capture card (any UVC "USB Video" device) and the ESP32 with its HID firmware.

## Start

1. From the checkout, run `& .\.venv-agentic\Scripts\pythonw.exe .\LocalKVM.pyw`. A window opens without an address bar. To get a desktop icon, right-click **Create-Desktop-Shortcut.ps1** and choose *Run with PowerShell*.
2. The first time, allow the camera when the window asks. That is how a browser reads a capture card, and LocalKVM remembers it.
3. **Screen**: pick the capture card and a format. The preview shows what it receives.
4. **Keyboard and mouse**: choose *Wi-Fi* and enter the ESP32's IP address and UDP port, or *USB serial*, its COM port and **921600 baud** for the bundled firmware. New installations use the [dedicated firmware folder](../firmware/esp32s3_hid/README.md). Existing saved settings are preserved; select that folder in Settings when migrating. LocalKVM reads public protocol/network constants only; it never opens the Wi-Fi credential header. Enter the address configured on your board.
   On the first start LocalKVM fills an empty link by itself and says what it chose. If exactly one USB serial port looks like an ESP32 link (CP210x, CH34x, FTDI or Espressif USB), it uses USB serial on that port at 921600 baud. Otherwise it sets Wi-Fi with UDP port 6000 and the bundled firmware's network name, `pocket-hid.local`. A board with another name or a static IP still needs its address typed in. A value you saved is never replaced, and with two or more possible ports nothing is chosen. A port plugged in later is taken the same way when USB serial is selected and no port is saved.
5. The link checks itself every second once it is set. The status reads *Connected, replies in … ms*; **Test link** sends one more check on demand.
6. Select **Connect**.

Closing the window stops the helper after 20 seconds. `LocalKVM-console.bat` does the same with a visible log, for troubleshooting. Logs are in `logs\localkvm.log`.

## Turn on keyboard and mouse (one time)

Keyboard and mouse stay **off** until the command map matches your firmware. A wrong command number could otherwise send wrong keys to the other PC. Ping and the emergency stop always work.

The frame format is fixed and checked against the firmware's own code: `AA 55 | SEQ (2 bytes) | CMD | LEN | PAYLOAD | CRC32` (big-endian). What has to be confirmed is in `protocol\pockethid_map.json`:

- `id`: a `CMD_*` name from `protocol_defs.h` (looked up on this PC) or a number such as `"0x10"`;
- `payload`: the byte layout, for example `["u16be:x", "u16be:y", "u8:buttons"]`. The file's `_readme` lists every field type.

Check each row against `protocol_defs.h` and `main.cpp`, then open **Settings > Command map** and tick *Keyboard and mouse use this map*. The table there shows the byte each action resolves to, and flags any name it could not find.

## In a session

- **The amber line** around the picture means your keyboard and mouse go to the other PC. Click the picture to start; click anywhere else (or switch windows) to stop. Held keys and buttons are released whenever the window loses focus.
- **Ctrl+Alt+Del** and **Keys** send shortcuts this PC would otherwise keep for itself (Windows key, Alt+Tab, Win+L, Task Manager…).
- **Full screen** also captures the Windows key and Alt+Tab. Hold **Esc** to leave it. Hover the small tab at the top to bring the toolbar back.
- **Type text** presses each key for you, with the other PC's layout: English (US) or French (AZERTY, including accents and dead keys). It works where pasting is blocked.
- **View**: fit, original size or stretch; *Follow my pointer* (absolute) or *Captured* mode for games and BIOS screens (Esc frees the mouse).
- **Screenshot** saves a PNG to Downloads and copies it. **Record** saves a WebM. **Sound** plays the capture card's audio.
- **Stop** (or **Ctrl+Shift+Pause**, never forwarded) sends the emergency stop: the ESP32 releases everything and ignores input until it is reset.
- **Settings > Screen edges** fixes clicks that land off target, for example when the other PC has two monitors. **Find the edges automatically** moves the other PC's pointer to seven places along a diagonal (no clicks), finds it in the picture and sets the four values. It needs the picture and a connected keyboard and mouse, and it refuses rather than guess when the pointer can't be found at two or more places on each axis, when the points don't line up, or when the picture has borders around the desktop. Run it on a still part of the desktop; hover effects can spoil one point, and one bad point is dropped.

## Wi-Fi or USB serial

The ESP32's native USB port is plugged into the **other** PC (that is the keyboard and mouse it sees). This PC therefore reaches the ESP32 over Wi-Fi, or over a second USB link: a board's UART port or a USB-to-serial adapter. On that link LocalKVM keeps DTR and RTS released, because on ESP32 boards they drive EN and GPIO0 (your kill switch).

## When something is wrong

| You see | Do this |
| --- | --- |
| Camera access is blocked | Allow the camera from the icon at the top of the window, then **Try again**. |
| The capture card is in use | Close OBS, the Camera app or another capture tool, then **Try again**. Only one app can read a capture card. |
| Nothing listens on UDP port … | The IP answers, but the port is wrong or the firmware is not running. Check `net_config.h`. |
| No reply from the ESP32 | Check that the ESP32 and this PC are on the same 2.4 GHz network, and the address. |
| Kill switch on | Reset the ESP32 (EN button or power) after an emergency stop. |
| Clicks land in the wrong place | Use **Settings > Screen edges**, or set the other PC to one display. |
| Port 8766 is used by another program | Start with `LocalKVM.bat --port 8768` (or another free port). |

## Try it without hardware

`python tests\fake_esp32.py --port 4210` starts a stand-in ESP32 on this PC (it uses `tests\test_map.json`). Point LocalKVM at `127.0.0.1:4210` and set the command map file to `tests/test_map.json` in `config.json`.

## Tests

```
py -m unittest discover -s tests
```

Use the [development commands](../README.md#tests) to install the pinned
dependencies and run the full offline suite. Tests cover framing, authentication, fake-device faults,
control reliability, observations and adapters. `tests\e2e_browser.py` drives the real window in
Chrome with a fake camera and stand-in ESP32 (needs Playwright). See the
[verification guide](computer-use.md#safe-verification-and-adoption-criteria) for UI checks.

## Files

- `LocalKVM.bat`, `LocalKVM.pyw`: start the app.
- `kvm\`: the helper (HTTP and WebSocket server, link, protocol drivers, transports).
- `ui\`: the window (HTML, CSS, JavaScript).
- `protocol\pockethid_map.json`: the ESP32 command map.
- `config.json`, `state.json`: created on first use (settings, last sequence number).

## Using LocalKVM Agent with AI agents

Start with **[Computer use](computer-use.md)** for setup, the observation protocol,
diagnostic, synthetic demo and privacy limitations. The core starts without a supervision setup
step or periodic Resume requirement. Adapters bind actions to their observed image;
legacy REST calls remain supported, with less protection when context fields are omitted.

Agent kit **3.0.0** defaults to MCP `2026-07-28` with `observe`, `act`, `retrieve`,
`status` and `control`. It adds local numbered OCR candidates, default exact-action
operator approvals and bounded retrieval. Compact operator startup `--autonomy full`
executes the first valid bound act without review; optional loop/action/time stops
retain all other safeguards. Resume remains model-callable and can lift Pause or
a loop stop, so those do not hold against a misled model. Process budgets survive
Resume. Hard stops are ending the MCP host process and the physical kill switch.
Screen prompt injection can mislead the model; full-mode risks do not veto input.
Screen text is untrusted and can attempt prompt injection, so run full autonomy
only on targets where a mistaken action is acceptable.
In full mode an allowlisted secret can be typed into any chosen field, including
injected phishing fields, without review. Combine `--typing-secret` with
`--autonomy full` only where disclosure to anything on the target is acceptable.
Protect host configuration/database writes; the remote tunnel stays reviewed.
Use the Python 3.14 `.venv-agentic` environment and follow
the **[MCP setup and compatibility guide](agentic-mcp.md)**. This changes the
default tool interface; older clients/tools require explicit compatibility options.

The core retains local screenshot encoding, optional `observe: {}` on granular
MCP/browser-use actions, and interruptible Windows input pacing. See the
[capture measurements](verification-latency-20261103.md) and
[input timing results and limits](verification-native-pacing-20261103.md).

This copy, **LocalKVM Agent**, is a separate app from the original LocalKVM. It runs on port **8766** and is made for AI agents to operate the other PC:

- **Console page** `http://127.0.0.1:8766/agent`, for browser agents (browser-use, Claude in Chrome): a live picture with percent rulers, labelled buttons and an action log.
- **Token-protected REST API** `/api/agent/v1`. Ordinary input waits for acknowledgement or reports failure/uncertainty; stop controls return after queuing release. Keep the `agent-token` file private.
- **Agent kit** in `agent_kit\`: a stdlib Python client, browser-use tools, and the compact MCP server. Configure the host with `.venv-agentic\Scripts\python.exe` and the absolute `agent_kit\mcp_server.py` path as described in the MCP guide. Examples are in `examples\`.
- **Human override**: Pause/Resume in both windows, auto-pause when you use the keyboard or mouse, and the emergency stop.

The remote screen and the text typed on it are private. An agent driven by a cloud LLM sends screenshots to that provider, so connect one only with the operator's explicit authorisation.

See **[AGENTS.md](../AGENTS.md)** for the concise operator/agent contract and links to detailed guides.
