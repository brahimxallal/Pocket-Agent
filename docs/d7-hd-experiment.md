# D7 Full Speed HD experiment

## Verified on this KVM

These readings describe the D7 assembly, capture modes and firmware used for the bench runs below.
When comparing another board or image, record the negotiated capture mode and frame freshness
alongside FPS. [Hardware acceptance](hardware-acceptance.md)

The combined ESP32 profile delivered 120 distinct, locally decoded 1280×720
JPEGs over authenticated Wi-Fi in 60.05 seconds (2.00 delivered FPS). The S3
received 4.98 frames/s during that run, with three drops and zero USB errors.
The median age reported at capture was 102 ms when fetched; this measures frame
age at the S3, not total HDMI-to-display latency. Three Wi-Fi samples passed
full JPEG entropy checks. A bounded USB trace independently contained 44
complete 720p scans of 7,200 coded blocks (16×8 MCU sampling), versus 2,400 for
VGA. The dongle's active raster rate register was configured for 2 fps; measured
capture and delivery rates above are the hardware results.

On power-up, attach the D7 to native USB, HDMI to the target, and power through
COM. The test profile starts from VGA and applies the D7 RAM changes once per
ESP32 boot. An advancing frame ID and decoded JPEG dimensions are the live
checks. The tested image, VGA recovery image, first HD sample and detailed
delivery log are local under `wireless.private`.

The optional test targets one factory image on `345F:2109`, revision `D7.10.9A`.
The stock EEPROM SHA-256 must be `22e7e445b14043fe0796a51791634769296111c6565d27847798ab8f55936417`.
The D7 processes an event after its ROM sets the Full Speed output to VGA. The
trial uses that event to select the chip's own 1280×720 timing record and request
2 fps. It writes temporary RAM only and verifies readback. Power-cycling the
dongle reloads its factory code. Keep backups, provisioned binaries and any
captured frames local.

## Earlier Windows bench results

At High Speed, four original MJPEG packets decoded as 1280×720. At Full Speed,
the same dongle reported 1920×1080 input, 1280×720 output and scaler dimensions,
and a 2.00 fps internal raster setting. Neither changing the mode table nor the
active-output hook yielded repeatable HD JPEG delivery on Windows. An additional
temporary change to the Full Speed descriptor produced one JPEG marked 640×480
in one run. A repeat timed out. VGA capture recovered after the experiments.

## Running the Windows bench

The Python environment needs `hidapi`, `opencv-python`, and an FFmpeg executable
with DirectShow support. Run from the project directory. The capture dongle's
HID interface must be connected to this PC. The script queries its real USB
speed and refuses a RAM trial unless it is on a 12 Mbit/s connection.

```powershell
python -m wireless_kvm.d7_hd_trial --backup
python -m wireless_kvm.d7_hd_trial --hook-trial --ffmpeg C:\path\to\ffmpeg.exe
```

`--descriptor-trial` also modifies the in-RAM Full Speed frame descriptor for
the duration of the bench test. Reports contain decoded dimensions and counts.
The trial checks the restored VGA stream; a failed RAM restore requires a USB
power cycle before another trial.

## ESP32 profile

Build with `firmware/esp32s3_capture/build.ps1 -Provisioned -D7Trial`.
The normal profile remains available with `-Provisioned` alone. Back up the
working application before installing the trial. The trial opens the known D7,
starts VGA, checks the device fingerprint and attempts the active-output hook
at startup and whenever the operator selects a different mode. `/status` reports the D7 marker, output geometry,
isochronous packets, payload bytes, endpoint errors, end-of-frame flags and HD
JPEG headers. It restores the original hook and requests VGA after 12 seconds
without an HD frame on the same connected device. If restoration fails, power-
cycle the dongle. Use `/frame` to validate independently decoded JPEGs, sequence
numbers and measured delivery rate. A raster setting alone is insufficient.

The first S3 trial received 4,790,720 UVC payload bytes over 11,620 packets and
observed 19 end-of-frame flags, but produced zero HD JPEGs. The revised trial
also updates the stock Full Speed descriptor and the internal VGA table entry
that the D7 still selects. All changed fields are verified and restored like
the hook itself. The diagnostic keeps at most 2 MiB of USB packet records in
PSRAM after confirming the hook ran. Retrieve them locally using authenticated
HTTPS at `/d7-trace`. `python -m wireless_kvm.d7_trace <local-trace-file>`
checks complete JPEG entropy scans and reports coded block counts. Store the
trace under `wireless.private` because the payload can contain screen images.

## Selecting a live capture mode

The `-Provisioned -D7Trial -FastUsb` build uses a custom USB FIFO
allocation of 180 RX words, 20 non-periodic TX words and zero periodic TX words.
It allows the D7's 700-byte IN endpoint instead of the usual 512-byte endpoint.
The driver reports the selected packet size in `video.d7.packet_mps`.
The physical S3 and D7 selected this endpoint and received complete Full HD
JPEGs. The measured USB payload rate reached about 679 KB/s.
Its recoverable baseline image is saved locally as
`wireless.private/d7-hd-experiment/fullhd-default-recovery.bin`.

The throughput configuration uses a 240 MHz CPU and 32 KiB TCP send/receive
buffers. Startup validates the stock EEPROM hash and exact hook bytes.
When the dongle retains our RAM hook after an S3 reset, recovery accepts only
the known patched or factory values in each affected field, restores them,
and applies the Full HD profile again. This recovery was verified after an
OTA reboot with the dongle continuously powered.

From the LocalKVM-Agent project directory on Windows, run either command.
The helper uses the project's provisioned TLS certificate and token and waits
for the board to report HD frames at the selected resolution.

```powershell
.\.venv-agentic\Scripts\python.exe -m wireless_kvm.video_mode 1080
.\.venv-agentic\Scripts\python.exe -m wireless_kvm.video_mode 720
```

The updated D7 trial boots at 1920×1080 with USB interval 10 FPS and raster
setting 2. These are requested timings. Actual delivered FPS depends on frame
size and USB throughput. To select 1920×1080 over the existing
authenticated HTTPS connection, send
`POST /d7-mode?width=1920&fps=10&raster=2`. For the optional 720p mode, use
`POST /d7-mode?width=1280&fps=5&raster=2`. Both requests are video-only.
The change is held in RAM. Allow the previous mode to stop and check
`/status` for `video.d7.phase` equal to `hd_frames` and the requested
`video.width` and `video.height` before measuring.

`fps` selects the USB frame interval (5, 10, 15 or 20). `raster` programs
the dongle's timing record (2, 5, 10, 15 or 20). Measure delivery by counting
distinct frame IDs on the same boot and decoding the JPEGs over elapsed time.

### Final 700-byte endpoint verification, 2026-11-05

The installed build uses 240 MHz, 32 KiB TCP buffers and TCP_NODELAY for
video. Full HD remains the boot default, with USB interval 10 FPS and raster 2.

| Full HD test | Mean JPEG bytes | Fresh frames / elapsed | Delivered FPS |
|---|---:|---:|---:|
| Before CPU/TCP tuning, detailed screen | 157,903 | 166 / 60.31 s | 2.75 |
| Final firmware, detailed screen | 157,922 | 223 / 60.22 s | 3.70 |
| Earlier buffer-tuned build, lighter screen | 97,811 | 271 / 60 s | 4.52 |

The comparable detailed-screen runs show about 35% more delivered frames.
The lighter-screen result illustrates the effect of JPEG size; it is not a
same-content comparison or a guaranteed maximum. All 223 frames in the final
run decoded at 1920×1080 and had complete JPEG entropy scans. That run had
zero request, malformed-frame, USB and UART errors, ten capture drops, and
no reboot. Separate 20-second checks at requested USB intervals of 10, 15
and 20 FPS delivered 3.65, 3.61 and 3.64 FPS respectively. Raising the requested
interval did not improve delivery for that screen.

The corrected OTA updater establishes a new neutral UART session before
releasing input. Its TLS receive loop tolerates transient timeouts within
bounded inactivity and total deadlines. An upload with an intentional
3.2-second pause returned success and restarted into Full HD with the dongle
continuously powered. A subsequent live JPEG contained all 16,200 Full HD
MCUs. The saved `verified-fullhd-700-firmware.bin` matches the deployed image
SHA-256 in `fullhd-final-deployment.json`.

The focused firmware/protocol/client test suite passed 41 tests. Pro Micro
OPEN and neutral RELEASE acknowledgements were verified with S3 TX GPIO2
and RX GPIO1. A subsequent authorized Fedora desktop test verified physical
typing with the French layout, pointer movement, a right-click context menu
and Escape dismissal. The bridge fix for delayed key releases reuses a dedicated
control TLS connection; its focused suite passed 42 tests. Evidence stays local under
`wireless.private/d7-hd-experiment/`, particularly
`fullhd-final-acceptance.json`, `fullhd-rate-*.json` and
`fullhd-final-deployment.json`.

### Earlier 512-byte endpoint measurements, 2026-11-05

| Captured JPEG | Average bytes | Fresh JPEGs delivered | Delivered FPS |
|---|---:|---:|---:|
| 1280×720 | 82,629 | 300 in 60.05 s | 5.00 |
| 1280×720, USB interval set to 10 FPS | 82,620 | 230 in 45.11 s | 5.10 |
| 1920×1080 | 181,260 | 232 in 90.22 s | 2.57 |
| 1920×1080 | 97,811 | 131 in 30.02 s | 4.36 |

Each row used sequential GETs over a persistent local TLS connection. All
returned JPEGs decoded at the listed dimensions. In the 45.11 s and 30.02 s
runs, the client also checked the complete encoded MCU count for every JPEG.
The 90.22 s run had one capture drop and zero USB or client frame errors.
The higher USB interval settings through 20 FPS gave about 2.6 delivered FPS
at 1080p with 181 KB frames. Frame size varied with the HDMI content.
The counts measure fresh capture IDs. Motion-to-display latency requires a
separate timed HDMI source. Aggregate results are stored locally in
`wireless.private/d7-hd-experiment/sweep-runs.jsonl`.

The local stdio MCP client also exercised the actual `screenshot` tool at
both resolutions. Over 40 seconds per mode it delivered 186 fresh 720p images
(4.65 FPS, zero failed requests) and 98 fresh 1080p images (2.45 FPS, one
failed request). Decoded dimensions and increasing frame IDs were checked
on every success. The aggregate evidence is in `mcp-live-hd.json` alongside
the sweep results.

References: [D7 mode-table research](https://github.com/NKTKLN/ms2109-d7-1024x600),
[D7 ROM notes](https://github.com/kraln/macrosilicon_firmware/blob/master/ms2109/rom/d7_rom_notes.md),
[MacroSilicon HID protocol](https://github.com/BertoldVdb/ms-tools).
