# Pocket tailnet + D7 1920x1080: integration design

Use this document for the design options considered. The [HD release record](hd-release-20261116.md) names the implementation verified in software and the [post-flash record](hd-postflash-20261116.md) separates the image update from successful endpoint enrollment.

Date: 2026-11-16. Design/reviewer: Claude Opus 5.5. Lead/implementer: Codex t7g.
Base `4ea6ed8`, clone `wt/map`, branch `tailnet-hd-20261116`. Design only: no
build, device, network, flash or commit by me. Source read: firmware `src/`,
build files, MicroLink task layout, `tests/capture_health.cpp` harness, the
tailnet/D7 source tests and `wireless_kvm/accept.py`. Nothing private was read.

Goal (the operator): keep the working D7 fast capture (1920x1080, USB 10/raster 2,
MPS 700) and add embedded Tailscale. VGA is not an acceptable substitute.

## 1. Findings

1. **Why the prohibition exists.** `tailnet.cpp` has a blanket
   `#error "D7 trial routes and the tailnet profile are never combined"`. It was
   written when the D7 routes had no route gating, and spec requirement 4 already
   says D7 trial routes must refuse tailnet requests. Deleting the `#error` alone
   would expose both D7 routes to the tunnel behind the bearer only:
   - `GET /d7-trace` returns up to 2 MB of raw isochronous payload, which is raw
     screen MJPEG. It holds the single HTTPS task for the whole send: seconds on
     the LAN, much longer over DERP. Both sockets stall and the 1.5 s control
     watchdog can fire.
   - `POST /d7-mode` writes dongle XDATA and reconfigures capture. Its failure
     phase is `power_cycle_required`, which needs physical access. That is
     maintenance, not ordinary control.
2. **Trace load.** `try_mode` allocates a 2 MB PSRAM buffer on first install and
   never frees it. While `recording` is set, `trace_usb` copies every packet
   in the USB callback until the buffer is full, once per boot (a few seconds of
   HD). The per-packet counter loop runs for the whole HD session, through
   `--wrap=usb_host_transfer_submit`. That wrap is part of the proven d7_fast
   image; the copy and the route are diagnostics.
3. **Truthfulness gap (existing D7 builds).** `on_frame` publishes any valid JPEG.
   `/frame` and `/frames` carry no geometry. `/status video.width/height` is the
   actual SOF geometry, but `d7.mode_w` is the *requested* mode and `streaming`
   reflects freshness only. After any fallback (`vga_restored`, `hook_declined`,
   `identity_unverified`, `power_cycle_required`, …) VGA is served under an HD
   profile with `streaming:true`.
4. **Warm-up dependency.** `camera_step` starts the trial only when
   `history.count>=3`. Those are VGA frames, so refusal has to happen at HTTP
   serving time, never in `on_frame`/history.
5. **Fallback is sticky by design.** A request is consumed once and never
   replayed (`test_d7_trial_returns_to_supervisor_without_automatic_mode_replay`).
   The HD loop ends after 12 s without an expected-geometry frame, on a new
   request or on disconnect. Recovery is a new `/d7-mode` request or a reboot or
   power cycle. With `/d7-mode` LAN-only, **a remote user cannot recover HD**.
   A target display sleep or HDMI loss longer than 12 s can trigger this
   (unmeasured).
6. **Invalidation already covers mode changes.** Each trial brackets its USB
   writes with `video_reconfigure(true)` → `invalidate()` (`capture_epoch++`,
   `length=0`, `history.clear()`) and no publication while `reconfiguring`. HD↔VGA
   transitions driven by the trial therefore bump the epoch. A dongle-side
   geometry change *inside* an epoch does not; the new predicate below covers it.
7. **CPU/core contention (hardware risk).** The UVC driver task runs at priority
   5 on core 1. MicroLink pins `ml_wg_mgr` (priority 18, RX decrypt) and
   `ml_udp_rx` (priority 23) to core 1, and `ml_coord` (5) to core 1. DERP TX/RX
   and net I/O (18) run on core 0. WireGuard TX encryption (reference-C
   ChaCha20-Poly1305) runs in the lwIP tcpip thread (18, no affinity). HD frames
   are about 4–7x VGA bytes, so remote streaming adds high-priority work that
   can delay URB resubmission. The visible effect would be `d7.err_packets`,
   `frames_dropped` or `usb_errors`. Do not change priorities or affinity by
   default. Measure first (HD-5).
8. **Memory.** Removing the trace buffer frees 2 MB PSRAM. PSRAM use stays at
   roughly 1 MB of snapshot buffers, 1.5 MB of UVC frames and 256 KB of MicroLink
   buffers. Internal RAM is the constraint: 46 KB of MicroLink stacks (plus 4 KB
   `ml_udp_rx` and 4 KB monitor), the UVC 12 KB, HTTPS 16 KB, two server TLS
   sessions and DERP TLS. `/status heap_free` includes PSRAM, so it cannot show
   internal headroom.
9. **Configuration.** The tracked `sdkconfig.esp32s3_capture_d7_fast` matches
   `sdkconfig.defaults` (240 MHz, 32 KB TCP). The tracked `_d7_trial` copy is
   stale (160 MHz, 5760). A combined env reads defaults + tailnet defaults, so it
   should equal d7_fast plus the tailnet deltas only. The app slot (0x640000) is
   ample; expect about 1.30 MB (d7_fast 1.058 MB + about 240 KB MicroLink).

## 2. Options

| Option | Effect | Verdict |
| --- | --- | --- |
| A. New explicit env pair extending `d7_fast` + `-DWK_TAILNET=1` | Original profiles untouched; one reviewed combination | **Recommended** |
| B. Make `esp32s3_capture_tailnet` HD | Removes the VGA tailnet profile; root's built VGA image loses its source profile | Reject |
| C. Add tailnet to `d7_fast` | LAN image would link GPL MicroLink (breaks spec req. 1); changes installed profile | Reject |
| Remove only the `#error` | Exposes trace and mode routes; VGA served as HD | Reject |

## 3. Design (aligned with t7g's 2026-11-16 proposal, with amendments)

**Profile.** `platformio.ini`:
- `[env:esp32s3_capture_tailnet_hd]` with `extends = env:esp32s3_capture_d7_fast`,
  `board_build.cmake_extra_args = -DWK_TAILNET=1`, and
  `build_flags = ${env:esp32s3_capture_d7_fast.build_flags} -DWK_D7_PACKET_TRACE=0 -Wl,--wrap=ml_policy_apply -Wl,--wrap=ml_policy_reset -Wl,--wrap=ml_policy_suspend`.
- `[env:esp32s3_capture_tailnet_hd_check]` with the same flags plus `-DWK_BUILD_CHECK`.

The names must keep the `esp32s3_capture_tailnet` prefix (existing source test).
The env inherits d7_fast exactly: `WK_D7_HD_TRIAL`, MPS 700, both USB/UVC wraps,
FIFO split, default 1920/10/2, 640x480 open request. Add
`/sdkconfig.esp32s3_capture_tailnet_hd*` to `firmware/esp32s3_capture/.gitignore`.
CMake needs no change: `WK_TAILNET` already adds MicroLink and the tailnet
defaults and excludes `esp_lcd`.

**Guard.** In `d7_trial.h`, inside `#ifdef WK_D7_HD_TRIAL`, default
`WK_D7_PACKET_TRACE` to 1. Replace the blanket `#error` in `tailnet.cpp` (which
then includes `d7_trial.h`) with this rule: D7 + tailnet compiles only when
`WK_D7_PACKET_TRACE==0` and `WK_D7_USB_MPS==700`. Optional, cheaper to test: put
these lines in a pure-preprocessor `src/profile_guard.h` included by
`tailnet.cpp`, so a native `g++ -fsyntax-only` test can prove the forbidden
combinations fail (§5).

**Trace off (`WK_D7_PACKET_TRACE==0`).**
- Never allocate `packet_trace`: `if (WK_D7_PACKET_TRACE && !packet_trace)`.
  `recording` then stays false and no memcpy runs.
- Compile out `d7_trace_snapshot` (header and definition), its handler and the
  `/d7-trace` route.
- Amendment A4: **keep** `--wrap=usb_host_transfer_submit`, `trace_usb`'s counter
  loop and the `d7` status counters unchanged. They are inherited mechanism and
  useful for HD-5. `trace_bytes` reports 0.

**Maintenance local-only.** `d7_mode_handler` calls
`tailnet_maintenance_allowed(sockfd)` before `authenticate()`, exactly like
`/ota`, and returns 403 "Capture mode changes are local-only" otherwise. A shared
small helper for `/ota` and `/d7-mode` is fine. No new route is allowed over the
tunnel and no authority widens.

**HD availability predicate (video.cpp, `WK_TAILNET && WK_D7_HD_TRIAL` only).**
`hd_usable()` is evaluated under the video mutex, together with `length`,
`width`, `height` and `frame_at`:
`length && <positive HD signal> && !d7_mode_pending() && d7_expected_frame(width,height)`.
- Amendment A3: `d7_hook_installed()` stays **true after a failed restore**
  (`power_cycle_required`). With hook_installed as the positive signal, frames
  from an uncertain dongle state would count as usable HD. Recommended: add
  `d7_hd_active()`, an atomic set immediately before `try_mode`'s HD `while` loop
  and cleared immediately after it. Every exit then becomes unusable even if the
  geometry still reads 1080p. It is 3–4 lines and changes no USB behaviour.
  Accepting hook_installed instead is non-blocking, but document that
  `power_cycle_required` may keep serving 1080p frames.
- `on_frame`, history, the supervisor, epochs and `ready` are unchanged.
  Bootstrap VGA is published internally and enables the trial.
- Amendment A2: use the same predicate in three places:
  1. In `video_snapshot`, both in the wait loop (so a transient wrong frame waits
     for the next frame within the existing 450 ms) and in the final decision.
     It returns `503` with a distinct body: "Capture is not in the required HD
     mode".
  2. In `video_metadata`, which returns the same 503.
  3. In `video_status`, as `streaming = health.fresh && hd_usable`.
- Amendment A1: do **not** add a `state` or `stall_cause` value.
  `accept.py:_choice` maps unknown values to `None`, and the supervisor is
  publication health. Add a separate field `"hd_available":true|false` to the
  video status, combined profile only. Keep `width/height` as actual geometry.
  Root may record it in `accept.py`.
- Optional, non-blocking: add `X-Frame-Width/Height` headers and `width/height`
  fields to `/frames`, read in the same mutex hold as the bytes, so the host can
  assert geometry without decoding.
- An explicit LAN `/d7-mode` 1280x720 makes 720p the expected geometry. That is an
  operator choice, not a fallback.

**Failure behaviour (combined image).**

| Phase | What happens |
| --- | --- |
| Warm-up | 503, `streaming:false`, `hd_available:false` |
| HD loop with expected geometry | Frames served |
| Any exit or fallback (incl. `identity_unverified`, `hook_declined`, `vga_restored`, `power_cycle_required`, disconnect) | 503 on LAN and tunnel; `d7.phase` gives the reason; actual `width/height` reported |

Recovery: LAN `/d7-mode`, reboot or power cycle. No automatic retry, no
automatic Resume, no input replay. The 500 ms device age check and the
750/3000 ms host bounds are unchanged. Tailnet gate, epochs, bindings,
HTTPS/packet hooks, certificate dates, local-only OTA and 16 sockets are
untouched.

**Optional diagnostic (recommended for HD-5).** Add
`heap_caps_get_free_size(MALLOC_CAP_INTERNAL)` and
`heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL)` to `/status`, tailnet
builds only. Without them, internal-heap acceptance cannot be shown.

**Docs to update after implementation.** In `docs/pocket-tailnet.md`, the
"640x480 … cannot be combined" paragraph. In `plan.md`, the build-separation
bullet about the D7 refusal. In `tasks.md`, the new tasks and results. GPL
private-evaluation status is unchanged.

## 4. Precise file changes

| File | Change |
| --- | --- |
| `firmware/esp32s3_capture/platformio.ini` | two envs (above) |
| `firmware/esp32s3_capture/.gitignore` | two generated sdkconfig names |
| `src/d7_trial.h` | `WK_D7_PACKET_TRACE` default 1; `d7_trace_snapshot` only if trace; `d7_hd_active()` (A3) |
| `src/d7_trial.cpp` | allocation guarded; `d7_trace_snapshot` under trace; HD-loop flag |
| `src/video.cpp` | `hd_usable()` + 3 uses + `hd_available` (combined only) |
| `src/main.cpp` | `/d7-trace` handler/route under trace; `/d7-mode` local-only first; optional internal heap fields |
| `src/tailnet.cpp` (or `profile_guard.h`) | combination rule replaces `#error` |
| `tests/capture_health.cpp`, `tests/test_capture_health_native.py` | variants below |
| `tests/test_wireless_tailnet_source.py` | `/d7-mode` joins `/ota` as maintenance-first; env invariants |

## 5. Tests (behavioural; extend the existing harness)

`test_video_publication_lifecycle_and_status` gets a new parameter value
`"tailnet_hd"`. It compiles the real `video.cpp` with `-DWK_VIDEO_TEST
-DWK_D7_HD_TRIAL -DWK_TAILNET=1`. The stubs become controllable:
`d7_expected_frame` uses the real rule (1920x1080 for the default mode),
`fake_pending` and `fake_hd_active` are settable, and `d7_test_stream` counts calls.

1. Warm-up: publish two 640x480 frames → `camera_step` does not start the trial.
   The third frame starts it (no deadlock). Meanwhile `/frame` and `/frames`
   return 503 with the HD body, and status shows `streaming:false`,
   `hd_available:false`, `width:640`.
2. HD: `video_reconfigure(true/false)` (epoch +1), HD active, 1920x1080 SOF →
   200 with the same `X-Capture-Epoch`. Status shows `streaming:true`,
   `hd_available:true`, `width:1920`.
3. In-epoch revert: a VGA frame after HD → 503, after the wait loop has spent its
   450 ms bound (fake time advances 450 ms).
4. Fallback: HD inactive, or pending, with 1080p geometry still in `latest` → 503
   (kills the A3 failure mode). Then reconfigure and VGA → 503, epoch advanced.
5. Max-length status JSON is still valid with `hd_available` (existing
   4091-char formats case).
6. The existing `d7=True` variant (no `WK_TAILNET`) still serves the 320x180
   frame: regression proof that existing profiles serve as before.

Policy variant: add `"policy_tailnet_hd"` (real `d7_trial.cpp`,
`-DWK_D7_PACKET_TRACE=0 -DWK_D7_USB_MPS=700`). After an installed trial,
`CHECK(!packet_trace)` and `trace_bytes:0`. The packet counters still report.
`d7_hd_active()` is false after loop exit, and `d7_expected_frame(640,480)` is
false while `(1920,1080)` is true. The default policy variant asserts
`CHECK(packet_trace)`, which proves the check can fail.

Mutation check (implementer, scratch copies): remove the predicate from the
snapshot wait loop, the final decision, metadata or status, or replace
`d7_hd_active()` with `true`. Each change must fail a case above.

Optional `profile_guard.h` test: run `g++ -fsyntax-only` over combinations.
TAILNET+D7 fails, TAILNET+D7+trace0+MPS512 fails, TAILNET+D7+trace0+MPS700
passes, and D7 alone or TAILNET alone pass.

Existing `test_wireless_tailnet_source.py`: maintenance-first applies to
`{"/ota","/d7-mode"}`. Add one config invariant: the `_hd` envs' build flags are
a superset of d7_fast's, and no other env sets `WK_D7_PACKET_TRACE` or links
MicroLink.

## 6. Validation matrix (root; fake credentials for check builds; fresh basetemp/build dirs)

| # | Check | Pass criterion |
| --- | --- | --- |
| V1 | pytest: capture_health_native (all variants), tailnet_native, tailnet_source, tailnet_vendor, d7_hd_trial, sequence/netplan/tls natives | all pass; Ruff clean |
| V2 | `esp32s3_capture_tailnet_hd_check` build | SUCCESS; 0 project-file warnings |
| V3 | combined ELF symbols | present: `pocket_tailnet_ip4_input`, `lwip_hook_ip6_input` (T), `__wrap_ml_policy_{apply,reset,suspend}`, `__wrap_usb_host_transfer_submit`, `__wrap_uvc_desc_get_streaming_intf_and_ep`, `d7_test_stream`; absent: `d7_trace_snapshot`, `ml_config_httpd_*`, `ml_cellular_init`, `httpd_sess_trigger_close`, `httpd_get_client_list` |
| V4 | combined ELF strings | absent: `/d7-trace`, `No HD USB packets recorded`, `stun.l.google.com`; present: `/d7-mode`, local-only message |
| V5 | generated sdkconfig diff | `_tailnet_hd_check` == `_tailnet_check` (body); vs tracked `_d7_fast`: only tailnet-defaults keys + LCD absence |
| V6 | regressions | `esp32s3_capture_check`, `esp32s3_capture_tailnet_check` build. d7_fast as a check build via `PLATFORMIO_BUILD_FLAGS=-DWK_BUILD_CHECK` at `4ea6ed8` and at the new HEAD: identical RAM/flash and `nm --defined-only` lists (proves existing profiles unchanged). `dependencies.lock` unchanged |
| V7 | sizes | record RAM/flash; expect ≈ d7_fast + ~4 KB RAM, + ~240 KB flash; < 0x640000 |
| V8 | private image (root only) | real `esp32s3_capture_tailnet_hd` build, existing offline OTA validation, hash recorded; never inspect or attach |

Primary docs for root to confirm (generic queries only):
- PlatformIO "Environment variables" (`PLATFORMIO_BUILD_FLAGS`).
- PlatformIO "extends" and `board_build.cmake_extra_args`.
- ESP-IDF v5.5 heap API (`heap_caps_get_minimum_free_size`).

## 7. Hardware acceptance (cannot be faked)

Covered by the operator's explicit flash/setup authorization (relayed by t7g on
2026-11-16), so there is no per-step approval gate. Prerequisites still apply:
real connectivity, an available physical recovery path, and no replay of
uncertain input.

- HD-1 Baseline on the installed `4edacba` image over LAN, read-only: `hd_frames`
  rate, `err_packets`, `frames_dropped`, `frame_bytes`, frame age.
- HD-2 After a LAN OTA of the combined image: new boot ID, 1920x1080,
  `d7.phase=hd_frames`, `streaming:true`, `hd_available:true`. Over the tunnel,
  `/d7-trace` is 404 and `/d7-mode` is 403. The LAN `/d7-mode` works.
- HD-3 From boot, poll `/frame` until HD. No 200 response is ever below 1920x1080,
  checked host-side with `jpeg_evidence.count_mcus` (encoded MCUs, not the header).
- HD-4 Remote direct and DERP: fetch p50/p95 and frame age against the 750/3000 ms
  bounds. A miss is reported as a miss, never treated as a reason to relax the
  bounds. The 2 s `send_wait_timeout` also bounds large frames.
- HD-5 Two hours or more of remote HD with idle and active control. Track
  USB/frame error deltas against HD-1, stable boot ID and the internal heap
  minimum.
- HD-6 Target display sleep and HDMI unplug for more than 12 s. Expected: HD
  continues, or a visible 503 with `hd_available:false`; never VGA served. LAN
  `/d7-mode` restores it.
- HD-7 The existing tailnet acceptance H01–H06 on this image, including
  session revocation and the no-replay checks.
- HD-8 Rollback: LAN OTA back to the verified `4edacba` hash.

## 8. Blockers and risks

- No design blocker. A1–A4 should be folded in before RED.
- Remote HD recovery after a sticky fallback is impossible by design (finding
  5). If HD-6 shows that display sleep triggers it, the operator decides separately
  whether to allow a fixed default-mode retry over the tunnel. That would widen
  authority, so it is not part of this slice.
- Hardware: core-1 contention (7), internal heap (8), DERP throughput for
  1080p frames, and the two HTTPS slots (a LAN `/d7-mode` purges one remote socket).
- Operational prerequisites (from R10): phone ADB was disconnected and ESP
  reachability absent. The last observed tailnet policy was still allow-all: the
  firmware enforces its own rule, but narrow the ACL before enrollment.
  Flashing is covered by the user's authorization; connectivity and physical
  recovery must actually be available first.
- Geometry is read from the SOF header. The host-side MCU check (HD-3) is the
  independent proof.

## 9. Resumable state

Design complete; this file is the only edit. Next steps:
1. t7g writes RED (§5) and implements (§3, §4).
2. Root runs V1–V8.
3. Claude does the final independent review of the diff plus V-results.
4. Root and the operator run HD-1…HD-8.
