# Pocket V3 gate node

Firmware for the small screen with one button that sits next to Pocket. It shows what the agent is doing, and it is the only thing that can approve a risky action. The host asks, the screen shows a 4-character code and what the action will do, and nothing goes ahead until someone holds the physical button.

Board: ESP32-C3 SuperMini, 1.3" SH1106 128x64 OLED on I2C (address 0x3C), one push button. ESP-IDF v5.5.

## What changed from V3

The link to the host is now `wss://` with the host's own certificate pinned.

- The host makes a self-signed P-256 certificate for its LAN IP with `tools/make_host_cert.py` and serves the node link with it. The node gets the certificate only (NVS key `host_cert`).
- That certificate is the node's only trust anchor. The public CA bundle is gone from the build, so no other certificate can pass, whoever signed it.
- `ws://` is refused unless the `allow_plain` setting is on (it is off by default). The token and every approval travel on this link.
- The screen says why the node stays offline (`ws:// refused`, `wss:// needs the host certificate`) and shows `host cert mismatch` when the host presents another certificate.
- The image shrank from 940,560 to 873,776 bytes, since the CA bundle is left out.

The wire format (the JSON frames below) is the same as V3.

## Wiring

| Part | SuperMini pin | Notes |
|---|---|---|
| OLED SDA | GPIO8 (prototype) or GPIO6 (newer boards) | set with `--board proto` or `--board new` |
| OLED SCL | GPIO9 (prototype) or GPIO7 (newer boards) | |
| OLED VCC / GND | 3V3 / GND | |
| Button | GPIO3 to GND | internal pull-up, pressed reads low |
| Status LED | none by default | the onboard LED is GPIO8 (active low), so it only works once the OLED moves to 6/7 |

GPIO2, 8 and 9 are strapping pins. Running I2C on 8/9 is fine because the bus pull-ups hold them high at reset. Don't put anything on 8 or 9 that pulls low at power-up, or the chip boots into download mode. GPIO18/19 are the USB port and GPIO11-17 the flash, so the firmware refuses them. If the pins stored in flash are unusable or clash, it falls back to the defaults in `main/Kconfig.projbuild`.

## Settings

Nothing secret lives in the source. Wi-Fi, the host URL, the WebSocket token, the approval key and every pin sit in NVS (namespace `pocket`). `tools/make_settings.py` writes them as a CSV for ESP-IDF's `nvs_partition_gen.py`. The password, token and key come from environment variables so they stay out of shell history:

```
export WIFI_PASS=...                 # empty for an open network
export POCKET_GATE_TOKEN=...         # optional: made up and printed once if unset
export POCKET_GATE_KEY=...           # optional: 64 hex chars, made up and printed once if unset
python tools/make_host_cert.py --ip 192.168.1.10      # once, on the PC; needs pip install cryptography
python tools/make_settings.py --ssid HOME --url wss://192.168.1.10:8790/ \
    --host-cert ~/.pocket/node-link/node-link.crt --board proto > settings.csv
python $IDF_PATH/components/nvs_flash/nvs_partition_generator/nvs_partition_gen.py generate settings.csv nvs.bin 0x6000
esptool.py --chip esp32c3 write_flash 0x9000 nvs.bin
```

Give the host the same token and key, then delete `settings.csv` and `nvs.bin`, because both hold the secrets.

| Key | Type | Meaning |
|---|---|---|
| ssid, pass | string | Wi-Fi network |
| url | string | host WebSocket, `wss://host:port/`; `ws://` only with allow_plain |
| host_cert | string | the host's certificate (PEM, one certificate, under 4000 bytes), pinned for wss |
| allow_plain | u8 | 1 lets a `ws://` URL through; 0 (default) refuses it |
| token | string | sent as `Authorization: Bearer <token>`, 32 to 96 printable characters (the host refuses shorter) |
| hostname | string | DHCP name, default `pocket-gate` |
| appr_key | blob, 32 bytes | signs every answer |
| sda, scl, button, led | u8 | pins; led 255 means no LED |
| oled_addr | u8 | 0x3C or 0x3D |
| flip | u8 | 1 turns the picture upside down |

Wi-Fi is locked to channels 1-13 (country TN), so channel 14 is never used. Without Wi-Fi, URL and token, with a `ws://` URL and no allow_plain, or with a `wss://` URL and no host_cert, the screen says SETUP with the reason and the node stays offline.

## The pinned certificate

`tools/make_host_cert.py --ip <PC's LAN IP>` writes `node-link.crt` and `node-link.key` into `~/.pocket/node-link` (`--out` changes it). The key gets owner-only permissions and never leaves the PC. The script prints the certificate's PEM on stdout, then the paths, the SHA-256 and the lines for the host's config on stderr. `make_settings.py --host-cert` checks the file holds exactly one certificate and no key, and prints the same SHA-256 so you can compare.

The certificate is self-issued, `CA:FALSE`, key usage digital signature, extended key usage server auth, with the IP in its subject alternative names. mbedtls trusts a self-issued end certificate when it is byte for byte the one in the trust list (`x509_crt_check_ee_locally_trusted`), and nothing else gets through. The node skips the name check (`skip_cert_common_name_check`) because the pin is exact. The IP is then only an address: if DHCP moves the PC, change the node's `url` and keep the same certificate. The node has no clock, so it never checks the validity dates (`CONFIG_MBEDTLS_HAVE_TIME_DATE` stays off).

This was checked on the PC with the mbedtls 3.6.5 that ESP-IDF v5.5.3 ships: a TLS 1.2 handshake to a server holding the generated pair succeeds with that certificate as the only CA, and fails with "certificate verification failed" when another generated certificate is pinned.

The host side must serve the node link over TLS with this pair (for example `tls_cert` and `tls_key` under the `nodes-ws` indicator in `pocket.toml`). A host that still speaks plain `ws://` needs `--allow-plain` on the nodes until it does. Without a key it still shows asks but can approve nothing, and the host hears no answer, which it reads as no.

## Button gestures

| Gesture | How | Outside an ask | During an ask |
|---|---|---|---|
| single | click shorter than 0.7 s, no second click within 350 ms | sent as `{"press":"single"}` | nothing, the screen reminds you to hold |
| double | second click starting within 350 ms of the first release | sent | decline |
| hold | pressed 0.7 s or more, released before 2.5 s | sent on release | approve, the moment it reaches 0.7 s |
| long | pressed 2.5 s or more | sent at the 2.5 s mark | still sent at the 2.5 s mark (the host maps it to stop by default), even after the hold approved |

Each press gives one gesture at most, except that a press still down at 2.5 s always sends long, so a stop gets through during an ask too. A press that started before an ask appeared never counts towards approving it, so you have to let go and press again. While you hold during an ask, a bar fills up to the approval point.

## Protocol

JSON text frames over one WebSocket that the node opens to the host. Frames over 1024 bytes are dropped, and every string is cut to its limit and stripped to plain ASCII before it reaches the screen.

Host to node:

```
{"state": "idle|listening|thinking|acting|asking|paused|done|error", "detail": "..."}
{"say": "..."}
{"ask": {"id": "<16 hex>", "code": "7F3A", "line": "press ctrl+w", "why": "closes a window", "timeout_s": 30}}
{"ask_end": {"id": "<same>", "result": "approved|declined|void|timeout"}}
```

Node to host:

```
{"press": "single|double|hold|long"}
{"answer": {"id": "<id>", "ok": true, "mac": "<64 hex>"}}
```

`mac` is HMAC-SHA256 with the 32-byte approval key over `pocket-v3/answer|<id>|yes|<digest>` (or `|no|`), in lowercase hex. `<digest>` is the first 16 hex characters of SHA-256 of `code`, `line` and `why` joined by newlines, exactly as the node received them. If someone on the network rewrote the prompt on its way to the node, the host's digest differs and the answer doesn't count. The host should check it with a constant-time compare before it acts. `timeout_s` is clamped to 5-120 s, 30 if missing. A new ask replaces an open one. Frames nested deeper than 8 levels are dropped before parsing. After a short Wi-Fi drop where the TCP link survived, the node reconnects anyway, so the host sends the open ask again. When the time runs out the screen says TIMED OUT and the node sends nothing. On `ask_end` the prompt clears and the result word shows for 1.5 s.

If Wi-Fi or the WebSocket drops, any open ask is dropped with it and the screen shows OFFLINE. Each connection gets a new number, and an answer queued on an older one is thrown away, so an approval can never arrive late on a fresh connection. Wi-Fi retries back off from 0.5 s to 30 s, the WebSocket from 1 s to 30 s, and a host that stops answering pings is noticed within about 12 s.

`host_check/answer_mac.py` computes the same MAC. Run it with no arguments to print the known-answer vectors. Turn on `CONFIG_GATE_HMAC_SELFTEST` (menuconfig, "Pocket V3 gate node") and the firmware checks the same vectors at boot. If they fail, it refuses to approve anything.

## How it runs

A 10 ms timer wakes the UI task, which polls the button, applies host messages and draws a frame every 40 ms into a framebuffer. A separate display task sends only the changed OLED pages over I2C, so a slow or unplugged panel never holds up the button or the ask timing. The panel is retried every 2 s if it goes missing. Both tasks are on the task watchdog (5 s). The SH1106 driver, the 5x7 font and the text scaling are in `main/`, with no display library.

## Build and flash

```
idf.py set-target esp32c3
idf.py build
idf.py -p COMx flash monitor
```

Logs come out over the C3's own USB port (USB Serial/JTAG). The app is 873,776 bytes in a 1.9 MB partition (874,576 with the MAC self-test on). Both builds have zero compiler warnings, and the changed files are also clean with `-Wextra -Wshadow`. The settings go in once, with `write_flash 0x9000 nvs.bin` as above, and a normal `idf.py flash` leaves them alone.

The WebSocket client is `espressif/esp_websocket_client` (declared in `main/idf_component.yml`). Where the component registry is blocked, as it was on the build machine, copy `components/esp_websocket_client` from github.com/espressif/esp-protocols into a `components/` folder next to `main/`, delete `main/idf_component.yml` in that copy and build with `IDF_COMPONENT_MANAGER=0`. That is how this firmware was built (client 1.9.0, ESP-IDF v5.5.3).

## Checks on the board

This build hasn't run on hardware.

1. Make the pair on the PC, start the host's node link with it, flash the node's settings with the `wss://` URL and `--host-cert`. The log says `host cert pinned`, then `connecting to host over TLS, pinned certificate`, and the screen leaves OFFLINE.
2. Send an ask from the host, hold the button, and check the host accepts the answer's MAC. The TLS handshake runs on the WebSocket task (8 KB stack): watch for a stack overflow on the first connect.
3. Make a second pair with `make_host_cert.py --out /tmp/other` and serve that one instead. The node must stay offline, the log says `host certificate is not the pinned one`, and the screen says `host cert mismatch`.
4. Flash settings with a `ws://` URL and no `--allow-plain` (edit the CSV by hand, since the tool refuses). The screen shows SETUP with `ws:// refused`.
5. Pull the PC's network for 20 s and plug it back: the node reconnects and the host repeats the open ask.
6. Leave it running for an hour with a few Wi-Fi drops and check it still reconnects each time, since every TLS connect allocates its buffers again.

For a release, turn on flash encryption and NVS encryption so the approval key can't be read off a lifted flash chip. Both burn eFuses for good, so do it last, once the board works.
