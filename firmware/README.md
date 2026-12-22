# Pocket V3 firmware

- `s3_capture/`: capture profiles `vga`, `720p` and `1080p`. The HD profiles bring back V1's D7 hook and its 700-byte USB endpoint, so the S3 sends 720p or 1080p again where V3 sent VGA only. 720p is the default. See `s3_capture/README.md`.
- `node_gate/`: the link to the host is `wss://` with the host's own certificate pinned, and plain `ws://` is refused unless `allow_plain` is set. `tools/make_host_cert.py` makes the host's certificate and key. See `node_gate/README.md`.

The Pro Micro firmware and every wire format (PV2I, PV3I, the stream parts, the node's JSON frames) are the same as V3.

## Builds

ESP-IDF v5.5.3, zero compiler warnings on both.

| Firmware | Target | First version | Now | App slot |
|---|---|---|---|---|
| s3_capture | esp32s3 | 953,232 bytes | 963,120 bytes | 3 MB |
| node_gate | esp32c3 | 940,560 bytes | 873,776 bytes | 1.9 MB |

Nothing here has run on a board yet. Each README ends with the checks to do on the hardware.

## Rust firmware

`node_gate_rs/` and `s3_capture_rs/` are the Rust builds of the two boards. The C folders above stay as the fallback, and both versions share the settings, endpoints and wire formats.

- `node_gate_rs/`: a full Rust port of the gate node (ESP32-C3), 1,115,616 bytes.
- `s3_capture_rs/`: a Rust application on the S3 with the capture path kept in C (usb_host_uvc, the D7 hook, the frame slots), 1,290,080 bytes.

Each README covers the toolchain on Windows, the build, flashing with espflash and the checks on the board. Neither has run on a board yet.
