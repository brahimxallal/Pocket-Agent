# Pocket V3 capture board, Rust

The ESP32-S3 capture board with a Rust application around the C capture path. It takes HDMI in through the MS2109 dongle and gives an HTTPS JPEG stream, single frames and the HID relay to the Pro Micro, exactly like `../s3_capture`.

The C firmware in `../s3_capture` stays as the fallback. Both use the same NVS settings, the same endpoints and the same wire formats, so the host works with either.

Nothing here has run on a board yet. The checks at the end are the ones to do first.

## What is Rust and what stays C

Rust (`src/`):

| File | What it does |
|---|---|
| `main.rs` | start-up, in the same order as the C `app_main` |
| `settings.rs` | NVS namespace `pv2` (same keys and limits), `/v2/config` reads and writes |
| `net.rs` | Wi-Fi station, reconnects by itself, power save off |
| `http.rs` | the HTTPS endpoints, the stream thread and the input worker |
| `promicro.rs` | the UART link to the Pro Micro: steps, ACKs, stop, keep-alive, hold watchdog |
| `wire.rs` | PV2I and PV3I parsing, the frame-run guard, the Pro Micro packet, the multipart headers |
| `capture.rs` | safe wrappers over the C capture API |

C (`components/pocket_capture`), unchanged from `../s3_capture/src`:

- `pv2_capture.c`: USB host with the 700-byte FIFO split for 720p and 1080p, the UVC stream, the supervisor
- `pv3_d7.c`: the D7 RAM hook
- `pv2_frames.c`: the frame slots that readers borrow by reference
- the linker wrap of `uvc_desc_get_streaming_intf_and_ep` that raises the endpoint cap to 700 bytes

Espressif's `usb_host_uvc` 2.6.0 is vendored in `components/usb_host_uvc`. It is C only and there is no Rust UVC host, so the capture path stays in C. The USB Full Speed bus sets the frame rate, so Rust around it changes nothing there.

`pocket_capture.h` is the line between the two. Rust calls `pv2_frames_init`, `pv2_capture_start`, `pv2_capture_reconfigure`, `pv2_capture_status`, the frame counters, and `pv2_frames_acquire` / `pv2_frames_release`. A borrowed frame is a pointer into its slot, so the JPEG goes from the slot to the TLS send without a copy on the Rust side. `capture::Frame` gives the slot back when it is dropped. `pv2_settings.h` in the component is cut down to the fields the capture code reads. The full settings live in Rust.

The linker wrap still works. esp-idf-sys hands the component's `--wrap` flag to the final link, and the built ELF has `uvc_host_stream_open` calling `__wrap_uvc_desc_get_streaming_intf_and_ep`.

### Why the HTTPS server uses the C API

The server is ESP-IDF's `esp_https_server`, the same as the C firmware, driven from Rust through its C functions. esp-idf-svc's `EspHttpServer` finishes every response itself when the handler returns and fixes the send timeout at 5 s. The stream and the input batches need `httpd_req_async_handler_begin`, so they can leave the httpd task and a stop can be answered mid-batch. The firmware also uses a 2 s send timeout. Calling the C API keeps both, and every response stays byte for byte what the C firmware sends: same status lines, headers, JSON and multipart parts.

`wire.rs` was checked against `pv2_wire.c` on the PC: 300,000 random and damaged PV2I and PV3I batches give the same result codes, steps and headers, and the Pro Micro packets, guard decisions and multipart headers match too.

## Toolchain on Windows

1. Install Rust with rustup from rust-lang.org, and the Visual Studio C++ build tools it asks for.
2. Install Python 3 and Git. esp-idf-sys uses both to fetch and build ESP-IDF.
3. Install espup and the helpers, then the Xtensa toolchain:

```
cargo install espup ldproxy espflash
espup install --targets esp32s3 --std
```

`espup install` writes `%USERPROFILE%\export-esp.ps1`. Run it in each new PowerShell window before you build (`. $HOME\export-esp.ps1`). `rust-toolchain.toml` selects the `esp` toolchain that espup installed. This was built with Xtensa Rust 1.100.0.0.

If espup stops with "rate limit exceeded" from the GitHub API, give it the version yourself: `espup install --targets esp32s3 --std --skip-version-parse --toolchain-version 1.100.0.0`.

Keep the project in a short path such as `C:\pg\s3_capture_rs`. ESP-IDF's build hits the Windows path length limit in deep folders.

## Build

```
cargo build --release
```

The first build downloads ESP-IDF v5.5.3 and its tools into `%USERPROFILE%\.espressif` and takes a while. To use an ESP-IDF you already have, run its `export.bat` first and set `ESP_IDF_TOOLS_INSTALL_DIR=fromenv`. Keep `target/` inside the project, since `sdkconfig.defaults` finds `partitions.csv` from esp-idf-sys's build folder.

`Cargo.lock` pins `libc` to 0.2.191. esp-idf-sys 0.39 checks its bindings against libc at compile time, and 0.2.192 fails that check. If `cargo update` moves it, run `cargo update -p libc --precise 0.2.191`.

The first-boot defaults (profile, VGA mode, UART pins and baud, hold timeout, stream clients) are in `components/pocket_capture/Kconfig`, under the same names as in the C firmware.

## Flash

```
espflash flash --monitor --bootloader target\xtensa-esp32s3-espidf\release\bootloader.bin --partition-table partitions.csv --erase-data-parts otadata target\xtensa-esp32s3-espidf\release\pocket-capture
```

`--erase-data-parts otadata` makes the board boot the new image from the first app slot. The settings partition at 0x9000 is left alone, so a board that ran the C firmware keeps its Wi-Fi, token, certificate and profile.

## Settings

The same as the C firmware, written with its tool:

```
set WIFI_PASS=...
python ..\s3_capture\tools\make_settings.py --ssid HOME --pass-env WIFI_PASS --cert board.crt --key board.key --profile 720p > settings.csv
python %IDF_PATH%\components\nvs_flash\nvs_partition_generator\nvs_partition_gen.py generate settings.csv nvs.bin 0x6000
espflash write-bin 0x9000 nvs.bin
```

Delete `settings.csv` and `nvs.bin` afterwards. Without Wi-Fi, a token of at least 32 characters, the certificate and the key, the board captures and talks to the Pro Micro but keeps the network off, as before.

## Sizes

| Build | Image |
|---|---|
| C `s3_capture` | 963,120 bytes |
| Rust `s3_capture_rs` | 1,290,080 bytes |

Each app slot holds 3 MB. The release profile is `opt-level = 3` with LTO, and the C parts build with `CONFIG_COMPILER_OPTIMIZATION_PERF` as before. Most of the extra 327 KB is Rust's std, formatting and serde_json.

## Checks on the board

1. Flash and watch the log: `profile 720p, 700-byte USB FIFO split`, `Pro Micro ready`, the Wi-Fi address, `HTTPS up`, then `streaming 640x480@5 MJPEG from the D7, endpoint 700 bytes`.
2. `GET /v2/features` with the token. Compare it with the C firmware's answer on the same dongle: same keys, `usb_mps` 700, `d7.phase` reaching `hd_frames`, `frame_width` 1280.
3. Open `/v2/stream` from the host and check the delivered frame rate against the C firmware at 720p. The two should match, since the capture path is the same C code.
4. Send a PV3I batch planned on an old frame: 409 `stale_frame`. Send one while the screen changes with the unchanged flag: 409 `screen_changed`.
5. Start a long batch (3 s of key presses) and send `/v2/input/stop` during it: the reply comes back at once and every key is released.
6. Hold a key through the host, then kill the host process. The board releases it within the hold timeout (400 ms by default).
7. `POST /v2/config` with `{"capture_profile":"vga"}`: the answer is `{"restart":true}` and the board restarts on the stock FIFO split.
8. Run two streams and `/v2/frame` together for an hour. Watch the log for stack overflows on `pv2-stream` (6 KB) and on the httpd task (10 KB, where the TLS handshake runs).
