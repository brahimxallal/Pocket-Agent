# Pocket V3 gate node, Rust

A Rust port of `../node_gate` for the ESP32-C3 SuperMini with the 1.3" SH1106 OLED and one button. It does the same job: it shows what the agent is doing, and it is the only thing that can approve a risky action, by a physical hold.

The C firmware in `../node_gate` stays as the fallback. Both read the same settings from flash, speak the same JSON to the host and sign answers with the same MAC, so you can flash either one without touching the host or the settings.

Nothing here has run on a board yet. The checks at the end are the ones to do first.

## What is in it

| File | What it does |
|---|---|
| `src/main.rs` | start-up: settings, MAC self-test, screen, network |
| `src/settings.rs` | NVS namespace `pocket`, same keys and checks as the C `gate_settings.c` |
| `src/sh1106.rs` | small SH1106 driver over esp-idf-hal's I2C master, sends only the pages that changed |
| `src/gfx.rs`, `src/font.rs` | 128x64 framebuffer, the 5x7 font at scale 1, 2 and 3, word wrap |
| `src/button.rs` | debounce and the four gestures |
| `src/ui.rs` | the screens (ask, state, idle eyes, offline, setup) and the ask logic |
| `src/proto.rs` | host frames: size limit 1024 bytes, nesting limit 8, strings cut and cleaned to ASCII |
| `src/mac.rs` | the answer MAC (HMAC-SHA256) and the text digest |
| `src/net.rs` | Wi-Fi (country TN, channels 1-13, backoff) and the WebSocket link with the pinned certificate |
| `components/espressif__esp_websocket_client` | Espressif's WebSocket client 1.9.0, vendored |

The WebSocket client is `esp_idf_svc::ws::client::EspWebSocketClient`, which wraps Espressif's C `esp_websocket_client`. The component is vendored, so the build needs no access to the component registry. Its folder carries the registry name, because esp-idf-svc only switches its `ws::client` module on for that name. Two things go through the C API next to the wrapper: a second ERROR handler that reads the handshake status (401) and the certificate verification flags (for the "host cert mismatch" screen), and a restart of the client when the host closes the socket, since the wrapper doesn't expose `enable_close_reconnect`.

Behaviour that matches the C firmware, checked on the PC against the C code itself:

- the gestures: 2,000 random press sequences of 30 s each give the same gesture on the same tick as `gate_button.c`
- drawing and word wrap: 20,000 random strings give the same framebuffer bytes as `gfx.c`
- the host frames: 60,000 mutated frames run through both parsers (the C one with cJSON). Wherever both accept a frame, the messages, cleaned text and digests are identical. The Rust parser is stricter on malformed JSON (bad UTF-8, broken `\u` escapes, numbers like `7.` or `00`) and drops those frames. For an ask that means no answer goes back, which the host reads as no.
- the MAC: the four known-answer vectors from `../node_gate/host_check/answer_mac.py`, and the digests of their prompts

## Toolchain on Windows

1. Install Rust with rustup from rust-lang.org, and the Visual Studio C++ build tools it asks for.
2. Install Python 3 and Git. esp-idf-sys uses both to fetch and build ESP-IDF.
3. Install the helpers:

```
cargo install ldproxy espflash
```

That's all for the C3. `rust-toolchain.toml` pins `nightly-2026-10-19` with `rust-src`, and rustup downloads it on the first build. Newer nightlies can't build std for ESP-IDF yet (rust-lang/rust#164555). espup is only needed for the S3.

Keep the project in a short path such as `C:\pg\node_gate_rs`. ESP-IDF's build hits the Windows path length limit in deep folders.

## Build

```
cargo build --release
```

The first build downloads ESP-IDF v5.5.3 and its tools into `%USERPROFILE%\.espressif` and takes a while. Later builds take seconds. To use an ESP-IDF you already have, run its `export.bat` first and set `ESP_IDF_TOOLS_INSTALL_DIR=fromenv`.

Keep `target/` inside the project (don't set `CARGO_TARGET_DIR`). `sdkconfig.defaults` finds `partitions.csv` by climbing from esp-idf-sys's build folder back to the project.

`Cargo.lock` pins `libc` to 0.2.191. esp-idf-sys 0.39 checks its bindings against libc at compile time, and libc 0.2.192 fails that check. If `cargo update` moves it, run `cargo update -p libc --precise 0.2.191`.

To run the MAC known-answer check at every boot (the node then refuses to approve anything if it fails):

```
cargo build --release --features hmac-selftest
```

## Flash

```
espflash flash --monitor --bootloader target\riscv32imc-esp-espidf\release\bootloader.bin --partition-table partitions.csv target\riscv32imc-esp-espidf\release\pocket-gate
```

`cargo run --release` does the same with the plain runner in `.cargo/config.toml`. The settings partition at 0x9000 is left alone, so a node that ran the C firmware keeps its Wi-Fi, token, key and certificate.

Logs come out over the C3's own USB port.

## Settings

The same as the C firmware, written with the same tools from `../node_gate`:

```
set WIFI_PASS=...
set POCKET_GATE_TOKEN=...
set POCKET_GATE_KEY=...
python ..\node_gate\tools\make_host_cert.py --ip 192.168.1.10
python ..\node_gate\tools\make_settings.py --ssid HOME --url wss://192.168.1.10:8790/ --host-cert %USERPROFILE%\.pocket\node-link\node-link.crt --board proto > settings.csv
python %IDF_PATH%\components\nvs_flash\nvs_partition_generator\nvs_partition_gen.py generate settings.csv nvs.bin 0x6000
espflash write-bin 0x9000 nvs.bin
```

Delete `settings.csv` and `nvs.bin` afterwards, since both hold the secrets. The keys (`ssid`, `pass`, `url`, `host_cert`, `allow_plain`, `token`, `hostname`, `appr_key`, `sda`, `scl`, `button`, `led`, `oled_addr`, `flip`) and their meaning are listed in `../node_gate/README.md`.

One difference at start-up: if the settings partition is full or was written by a newer NVS layout, this firmware leaves it as it is and shows SETUP. It never erases it, because the approval key lives there.

## Sizes

| Build | Image |
|---|---|
| C `node_gate` | 873,776 bytes |
| Rust `node_gate_rs` | 1,115,616 bytes |
| Rust with `hmac-selftest` | 1,116,784 bytes |

The app partition holds 2,031,616 bytes, so there is room. The extra 242 KB is Rust's std and formatting. The release profile uses `opt-level = "z"`, LTO and one codegen unit. The node waits on a human, so size matters more than speed here.

## Checks on the board

1. Flash, then watch the log: settings line, `self-test passed` if the feature is on, `panel up at 0x3C`, the Wi-Fi address, then `connecting to host over TLS, pinned certificate` and `host link up`.
2. Send an ask from the host, hold the button, and check the host accepts the answer's MAC. The fill bar should reach the end at 0.7 s. A double press declines, a single press only shows "hold it to allow".
3. Start a press before the ask appears and keep holding. It must not approve; let go and press again.
4. Serve a second certificate from the host (`make_host_cert.py --out %TEMP%\other`). The node stays offline, the log says `host certificate is not the pinned one`, and the screen says `host cert mismatch`.
5. Stop the host's node link cleanly (a close frame), then start it again. The node reconnects within the backoff and the host resends the open ask.
6. Pull the PC's network for 20 s and plug it back: the node reconnects and the host repeats the open ask.
7. Unplug the OLED while running and plug it back. The button and the asks keep working; the screen comes back within 2 s.
8. Leave it running for an hour with a few Wi-Fi drops. Watch the log for `UI tick took` warnings and for stack overflows on the TLS task (8 KB, the same as the C firmware).
