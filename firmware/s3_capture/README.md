# Pocket V3 capture board (ESP32-S3)

The S3 takes MJPEG from the HDMI dongle on its USB-OTG port, pushes the frames to the host over HTTPS, and relays HID batches to the Pro Micro.

ESP-IDF 5.5 (built with v5.5.3), `espressif/usb_host_uvc` 2.6.0.

## What changed from V3

- Capture profiles: `vga`, `720p` and `1080p`. The default is now `720p`.
- `720p` and `1080p` use V1's "D7" RAM hook, ported to C in `src/pv3_d7.c`. The hook bytes, the RAM addresses, the EEPROM hash check, the read-back after every write and the recovery of a hook left by an earlier boot are all V1's. The packet trace and the `/d7-mode` endpoint were left out.
- The same two profiles use V1's custom USB FIFO split (180 RX lines, 20 non-periodic TX, 0 periodic TX) and allow the dongle's 700-byte isochronous endpoint. V1 measured 679 KB/s of payload with it.
- Frame sizes come from the JPEG header now. Under the hook the UVC driver still thinks the stream is 640x480.
- While the hook is live, a JPEG without its end marker is dropped as torn.
- `/v2/features` reports the profile, the measured frame rate, the measured bytes per second, the endpoint size and the D7 state.
- `/v2/config` takes `capture_profile`, `d7_usb_fps` and `d7_raster`.

Unchanged: the frame slots (one copy out of the driver's buffer, then readers borrow the slot by reference), the "same" parts for unchanged frames, the PV3I frame runs and seq numbers, the Pro Micro relay and the HTTPS server.

## Why 720p is the default

The research notes (`research/firmware-fps-speed.md`) put the Full Speed ceiling at about 8 FPS for 720p, 4 to 7 FPS for 1080p and 15 to 24 FPS for 640x480. Gemini's Live API takes at most 1 frame per second and its screen share works up to 1280 px on the long edge, so 1080p bytes are wasted on the model while VGA text is hard for it to read. 720p gives the model readable text at about twice the 1080p frame rate.

## Profiles

| Profile | Dongle | Size | USB interval | Raster | Expected |
|---|---|---|---|---|---|
| `vga` | any UVC device | `width` x `height` | `fps` | none | as V3 today |
| `720p` | D7 only | 1280x720 | 10 | 10 | about 8 FPS (USB 5.0 FPS was measured with the 512-byte endpoint at USB interval 5) |
| `1080p` | D7 only | 1920x1080 | 10 | 2 | 3.7 FPS measured on a detailed screen, 4.5 on a light one |

The D7 is `345f:2109`, chip revision D7.10.9A, with the stock EEPROM (SHA-256 `22e7e445...36417`). In the HD profiles the board looks for that dongle by its IDs for about 6 s after boot. Any other UVC device then gets the plain path with the `vga` settings, still on the 700-byte FIFO split. If the D7 fails its fingerprint, it keeps streaming its stock 640x480.

The 720p raster of 10 was never run on the board. V1 ran 720p with raster 2 and 5 only. If 720p frames don't come, set `d7_raster` to 5.

## How the hook runs

1. The board opens the D7 at its stock 640x480 and waits for 3 frames (or 4 s).
2. It checks the chip ID, the entry jump, the stock timing record and the EEPROM hash (about 800 control transfers, once per plug-in).
3. It writes the program, the marker and five fields, reads each byte back, then redirects the entry and asks for the new USB interval so the dongle's event fires.
4. 500 ms later it reads the dongle's output size and whether the hook ran.

If no frame at the hook's size arrives within 12 s and the dongle didn't confirm the size, the board puts every byte back and stays on 640x480 (`hook_no_frames`). Once HD frames have come, a sleeping or unplugged target only shows as `hd_stalled`, and the board keeps the hook so it picks up again when the screen wakes.

Changing the profile or the D7 rates over `/v2/config` takes the hook out, reopens the stream and puts the new hook in. Going between `vga` and an HD profile changes the FIFO split, which is set when the USB host starts, so the board saves the new profile, releases all keys, answers `{"restart":true}` and restarts 0.5 s later. If the dongle stayed powered through a restart, the board finds its own hook and removes it before doing anything else.

Only RAM in the dongle is written. Unplugging the dongle, or cutting its power, always brings back the factory state.

## The 700-byte endpoint without editing ESP-IDF

- The FIFO split is public API in ESP-IDF 5.5: `usb_host_config_t.fifo_settings_custom`. No patch.
- `usb_host_uvc` hard-codes a 596-byte endpoint cap (`MAX_MPS_IN`). `src/CMakeLists.txt` adds `-Wl,--wrap=uvc_desc_get_streaming_intf_and_ep`, and `pv2_capture.c` passes 700 in the HD profiles and the driver's own cap in `vga`. This is the same wrap V1 ran. The build was checked: `uvc_host.c` calls `__wrap_uvc_desc_get_streaming_intf_and_ep`, which calls the real function.

Neither ESP-IDF nor the component is edited, so there is no patch file.

## Settings

`tools/make_settings.py` gains three options. They go into NVS namespace `pv2`.

| Option | NVS key | Values | Default |
|---|---|---|---|
| `--profile` | `profile` (u8) | `vga` (0), `720p` (1), `1080p` (2) | `720p` |
| `--d7-usb-fps` | `d7_fps` (u8) | 0, 5, 10, 15, 20 | 0, the profile's own (10) |
| `--d7-raster` | `d7_raster` (u8) | 0, 2, 5, 10, 15, 20 | 0, the profile's own (10 at 720p, 2 at 1080p) |

```
export WIFI_PASS=...
python tools/make_settings.py --ssid HOME --cert board.crt --key board.key --profile 720p > settings.csv
python $IDF_PATH/components/nvs_flash/nvs_partition_generator/nvs_partition_gen.py generate settings.csv nvs.bin 0x6000
esptool.py write_flash 0x9000 nvs.bin
```

Over the network: `POST /v2/config` with `{"capture_profile":"1080p"}`, `{"d7_usb_fps":10}` or `{"d7_raster":5}`. Bad values refuse the whole update.

## What `/v2/features` adds

Under `capture`:

- `profile`, `restart_required`
- `width`, `height`, `fps`: what the profile aims at
- `frame_width`, `frame_height`: the newest frame's real size
- `measured_fps`, `measured_bytes_per_s`: over the frames of the last 2 s, 0 when none came
- `usb_mps`: the isochronous bytes per 1 ms frame the driver picked (700 expected in HD on the D7)
- `d7`: `found`, `phase`, `hook`, `hook_ran`, `output_w`, `output_h`, `hd_frames`, `usb_fps`, `raster`

`stream.skip_unchanged` shows whether unchanged frames go out as "same" parts. `d7.phase` reads `hd_frames` while HD comes in. Other values: `waiting_for_frames`, `checking_d7`, `hd_waiting`, `hd_stalled`, `hook_no_frames`, `vga_restored`, `not_d7`, `restart_required`, `power_cycle_required`, and the fingerprint errors from V1 (`identity_unverified`, `eeprom_hash_mismatch` and the rest).

## TLS

Nothing changes here for TLS. The board already serves HTTPS with its own certificate and key from NVS, and the host pins that certificate by its SHA-256 (`cert_sha256` in `pocket.toml`).

## Build

```
idf.py set-target esp32s3
idf.py build
```

As in V3, add `set(EXTRA_COMPONENT_DIRS src)` before `project(...)` in a build copy. Built here with ESP-IDF v5.5.3 and `usb_host_uvc` 2.6.0 from a local copy: zero compiler warnings (also clean with `-Wextra -Wshadow` on the changed files). The image is 963,120 bytes against 953,232 for the V3 build, in a 3 MB app slot.

## Checks on the board

This build hasn't run on hardware. In order:

1. Flash with `--profile 720p`, D7 plugged in, HDMI live. The log should say `profile 720p, 700-byte USB FIFO split`, then `streaming 640x480@5 MJPEG from the D7, endpoint 700 bytes`.
2. Within about 10 s the log says `hook in: 1280x720 usb 10 raster 10, dongle says 1280x720, hook ran`.
3. `/v2/features`: `d7.phase` is `hd_frames`, `frame_width`/`frame_height` are 1280/720, `usb_mps` is 700, `measured_fps` is near 8 and `measured_bytes_per_s` is under 679,000.
4. Open `/v2/stream` and decode a few JPEGs at 1280x720. Watch `dropped` stay low (torn frames count there).
5. Set `{"d7_raster":5}` and check the hook comes back. If raster 10 gave nothing in step 2, this is the fallback.
6. `{"capture_profile":"1080p"}`: no restart, frames at 1920x1080, about 3.7 FPS on a busy screen.
7. Reboot the S3 with the dongle still powered. The log should show `took out a hook left by an earlier boot`, then the hook goes in again.
8. Turn the target's screen off for 20 s. `d7.phase` goes to `hd_stalled`, not `hook_no_frames`, and frames come back when it wakes.
9. Unplug and replug the dongle: it comes back to HD on its own.
10. `{"capture_profile":"vga"}`: the board answers `{"restart":true}`, restarts, removes the hook and streams the `vga` settings. Then try a non-D7 dongle on `720p`: `d7.phase` is `not_d7` and the `vga` settings stream.
11. Send a PV3I batch planned on a seq from the HD stream and one planned on an old seq: the first runs, the second gets 409 `stale_frame`.

If a check ends in `power_cycle_required`, unplug the dongle and plug it back in.
