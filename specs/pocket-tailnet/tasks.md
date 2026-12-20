# Pocket tailnet endpoint: tasks

The archived setup and deployment checks refer to their named images. Use the [readiness record](readiness-20261117.md) to reconcile later remote operation with the unchecked hardware tasks below. A working remote session alone cannot establish its direct or relay route, access-denial result or heap behavior.

**Latest acceptance update (2026-11-17):** see
[readiness review](readiness-20261117.md). Deployed sequence-silence recovery passed
a live neutral-only test; client idle-loss detection is reviewed and installed.
Current direct route and401auth rejection verified. Actual account-policy access
is blocked by Brave tool permission. the operator waived the hours-long soak as a gate;
his30+ minute two-Wi-Fi run is accepted for beginning phone-target development.
Hard USB recovery, display-sleep/HD recovery, forced DERP and denied-peer policy
acceptance remain explicit limits; historical H rows are not all complete.

Record the exact command and real result under each task. RED: tests added and
seen failing for the missing behaviour; GREEN: implementation, rerun. Only root
commits. Clone: `herdr-work/localkvm/wt/review`, branch `pocket-tailnet-20261115`
from `084ed7a`. No flash, OTA, enrollment, controller run or live input.

Build environment (root, 2026-11-15): temporary `P:` -> `.platformio` and
`Q:` -> `herdr-work/localkvm`, created and later removed by root. Command shape:
`PLATFORMIO_CORE_DIR=P:/ PLATFORMIO_BUILD_DIR=<fresh .pio dir>
P:/penv/Scripts/pio.exe run --project-dir Q:/wt/review/firmware/esp32s3_capture -e <env>`
with `PYTHONUTF8=1 PYTHONIOENCODING=utf-8`, telemetry off.

## Firmware (Claude)

- [x] T01 Read brief, AGENTS, constitution, research, firmware, test pattern.
- [x] T02 Fetch pinned public source into scratch; verify all 83 non-example
  blob hashes against the commit tree: `checked=83 bad=0`.
- [x] T03 Source audit of enforcement paths (summary in plan.md):
  - `ml_policy_rx/tx/sent` are *weak* references in `wireguardif.c:58-60`; the
    strong definitions are linked only because other objects reference
    `ml_policy.c`. Integration calls `ml_policy_rx` directly (strong reference).
  - RX order in `wireguardif.c:803-868`: allowed-source check, `ml_policy_rx`,
    then `netif->input = tcpip_input` (`ml_wg_mgr.c:560`), so lwIP's IPv4/IPv6
    input hooks see every admitted packet on the `wg` netif.
  - IPv6 on `wg` is passed with `dest_ok=true` (for 4via6) into `ml_policy_rx`;
    firmware must reject it itself.
  - DERP TLS: `MBEDTLS_SSL_VERIFY_REQUIRED`, CA bundle, hostname (`ml_derp.c:985-1000`);
    no VERIFY_NONE/InsecureForTests in the pinned source.
  - Coordinator: empty `ctrl_host` uses `controlplane.tailscale.com:80` with the
    built-in Noise key; the HTTP key fetch only runs for a custom host
    (`ml_coord.c:905-917`). Config web server disabled => NVS override stubbed.
  - Policy expiry needs `time(NULL) >= 1700000000`; nothing in MicroLink sets the
    clock (`ml_policy.c:592,608`). Handled by ControlTime (plan.md).
  - WG netif is 100.64.0.0/10 on the netif list head (`ml_wg_mgr.c:547-551`):
    a LAN numbered inside 100.64/10 would route into the tunnel (risk, recorded).
  - Empty auth key omits `Auth` from RegisterRequest (`ml_coord.c:1404-1408`).
- [x] T04 Spec, plan, tasks written.
- [x] T05 Baseline `esp32s3_capture_check` build before changes: root's build on
  the same base (`wt/pocket`, P/Q command, fresh build dir) passed in 205.93 s,
  RAM 68148/327680 B, flash 1037617/6553600 B (fake credentials only). My own
  duplicate baseline was stopped on the lead's request (process tree of my
  `pio.exe` only).
- [x] T06 RED: `tests/wireless_tailnet.cpp` + `tests/test_wireless_tailnet_native.py`
  (14 cases). `python -B -m pytest tests/test_wireless_tailnet_native.py -q
  -p no:cacheprovider --basetemp=<scratch>/pt-red1` -> **14 errors** (fixture:
  `tailnet_guard.h` missing). An independent `calendar.timegm` check corrected
  one expected constant before GREEN (2026-11-15T12:34:56Z = 1794746096).
- [x] T07 GREEN: `firmware/esp32s3_capture/src/tailnet_guard.h`. Same command
  (`--basetemp=<scratch>/pt-green1`) -> **14 passed in 1.15s**.
  Mutation check (scratch copies of the header, compiled against the same test):
  removing the port check is caught by `invalid_packets`; removing the
  request-time probe disarm by `admission`; making `after_map` a no-op by
  `map_updates`; removing the Wi-Fi anti-spoof drop by `spoofing`.
  Lead review items folded in: post-map re-probe and immediate disarm
  (`note_map`/`after_map`, generation-guarded arming), request-time live probe
  (`admit`), unchanged valid maps cause no disarm.
- [x] T07a Lead correctness blockers (2026-11-15), test first:
  1. Stale probe re-armed after a loss (disarm left the generation unchanged;
     root reproduced `stale_probe_rearmed=1`). 2. armed/epoch in separate atomics
     let a racing re-arm expose the old epoch. 3. `revoke_if_owned` bound
     cleanup to a bool, so an old tunnel event could cancel a LAN session that
     replaced the owner.
  - RED: new cases `stale_probe`, `epoch_linearized` (8-thread-free stress:
    reader/disarmer/monitor), `owner_interleaving`, admission probe-between-reads,
    map-before-probe; API changed to `admit(..., probe)`/`map_applied(applied, probe)`
    and packed `bind`/`lost`. `pytest ... --basetemp=<scratch>/pt-red2` ->
    **17 errors** (API absent).
  - GREEN: one atomic word = armed | 8-bit probe generation | 23-bit epoch;
    every disarm and map advances the generation; armed->disarmed advances the
    epoch in the same CAS; admission probes between two state reads; `bind`/`lost`
    replace `revoke_if_owned` (cleanup only under `control_mutex` after a
    same-session recheck). `--basetemp=<scratch>/pt-green2` -> **17 passed in 1.36s**.
  - Mutation check (scratch header copies): no generation bump in disarm ->
    `stale_probe`; none in maps -> `map_updates`; two-step epoch -> `epoch_linearized`;
    `lost()` ignoring the epoch -> `owner_interleaving`; admission without the
    second read -> `admission`. All killed.
  - Cleanup-once: `cleanup_needed(binding, cleaned)` in the header; the model
    and `safety_task` release a lost session exactly once. `pt-green3` -> 17 passed.
- [x] T07b Lead blocker: the 8-bit generation wrapped after 256 events (root
  probe `stale_probe_after_256_losses=1`). RED: `generation_wrap` (255/256/257/
  65536/65537 disarms and maps against a saved observation; 70000 arm/disarm
  epochs) -> `pt-red3` **1 failed, 17 passed**. GREEN: one 64-bit atomic word,
  armed | 31-bit epoch | 32-bit generation (ESP-IDF emulates 64-bit atomics with
  a spinlock critical section on the S3) -> `pt-green4` **18 passed in 1.41s**.
- [x] T08 (root) Vendored `tailnet/microlink/**`: 70 pinned files, six narrowly
  patched, notices, `PROVENANCE.json`, `POCKET-CHANGES.md`, root-owned
  `tests/test_wireless_tailnet_vendor.py` (Google STUN resolver removed; LOG
  level 0; config/cellular/net-switch sources excluded).
- [x] T09 Build integration: top `CMakeLists.txt` (`-DWK_TAILNET=1` adds the two
  component dirs, `sdkconfig.tailnet.defaults`, build property), `src/CMakeLists.txt`
  (tailnet.cpp, `REQUIRES microlink lwip`, `WK_TAILNET=1`, lwIP
  `ESP_IDF_LWIP_HOOK_FILENAME`), `platformio.ini` envs with
  `--wrap=ml_policy_apply/reset/suspend`, nested `.gitignore`.
- [x] T10 Adapter `src/tailnet.{h,cpp}`, hook header, `main.cpp`/`settings.h`
  integration (route admission before bearer, OTA 403 over tunnel, per-session
  and per-sequence bindings, UART input retry gate, `safety_task` same-session
  cleanup under `control_mutex`, status `tailnet` object without addresses).
- [x] T10a Lead review: proactive tunnel-socket close removed (httpd client
  list + `httpd_sess_trigger_close` from another task can hit a reused fd of a
  newer LAN socket). No server handle in the adapter; LRU purge remains.
- [x] T10b `tests/test_wireless_tailnet_source.py` (3): only tailnet envs enable
  `-DWK_TAILNET=1` and the policy wraps, and the tailnet check env is a
  `WK_BUILD_CHECK` build; MicroLink dirs and tailnet SDK defaults join only
  inside `if(WK_TAILNET)`; every registered HTTPS route reaches
  `authenticate()` (tailnet admission before the bearer compare) and `/ota`
  checks the local-only route first. `pytest ... --basetemp=<scratch>/pt-src1`
  -> **3 passed**. `ruff check --no-cache` on both new test files -> clean.
- [x] T11 Builds (fake credentials only):
  - Tailnet check #1 (`.pio/claude-tailnet-check`): all sources compiled
    (2 warnings, both unused functions in vendored `ml_h2.c`/`nacl_box.c`; none
    in project files); link failed: `ml_noise.c` needs `mbedtls_chachapoly_*`.
    Fix: `CONFIG_MBEDTLS_POLY1305_C/CHACHA20_C/CHACHAPOLY_C=y` in
    `sdkconfig.tailnet.defaults` (tailnet-only); deleted the generated, ignored
    `sdkconfig.esp32s3_capture_tailnet_check` so the defaults apply.
  - Tailnet check #2 (`.pio/claude-tailnet-check-2`, fresh): failed after 61.8 s
    with `esp_lcd/rgb/esp_lcd_panel_rgb.c:700:1: internal compiler error:
    Segmentation fault` (unmodified IDF file; cause not established). Incremental
    retry in the same build dir: **SUCCESS in 2:22**. A final incremental `-j 2`
    run picked up the last `main.cpp` edit: **SUCCESS in 14.7 s**,
    `RAM: 72020/327680 B`, `Flash: 1277889/6553600 B` (versus T05 default check
    68148 / 1037617: +3872 B static RAM, +240272 B flash). No warnings in
    project files; 2 in vendored sources (unused functions).
  - ELF checks on `.pio/claude-tailnet-check-2/esp32s3_capture_tailnet_check/firmware.elf`
    (`xtensa-esp32s3-elf-nm`/`strings`): defined: `pocket_tailnet_ip4_input`,
    `lwip_hook_ip6_input`, `__wrap_ml_policy_apply/reset/suspend` (link resolved
    `__real_*`, so all three wraps are active), `ml_policy_rx`,
    `ml_policy_set_control_loss`, `microlink_init`. Absent: `ml_config_httpd_*`,
    `ml_cellular_init`, `ml_at_socket_init`, `ml_net_switch_start`,
    `httpd_get_client_list`, `httpd_sess_trigger_close`. Strings: 0 x
    `stun.l.google.com`, `Auth key overridden`, `WG_RX_IP`, `STUN fallback
    resolved`, `Fetching Noise server pubkey`; 1 x `controlplane.tailscale.com`,
    1 x `derp9.tailscale.com`; the only 4 `google` strings are "Google Trust
    Services LLC" root CA subjects in the IDF certificate bundle.
  - Post-change `esp32s3_capture_check` (`.pio/claude-default-check`, fresh,
    `-j 2`): **SUCCESS in 4:13**, 0 warnings, `RAM: 68148/327680 B` (identical to
    T05), `Flash: 1037717/6553600 B` (**+100 B** versus T05's 1037617). The
    difference is the default-build residue of the integration in `main.cpp`
    (status format with an empty suffix, the `authenticate()` optional
    parameter/connect binding and constant-false `binding_lost()` checks);
    behaviour is unchanged, the image is not byte-identical. ELF:
    0 symbols matching `microlink|ml_policy|wireguard|tailnet|__wrap_ml`,
    0 `tailscale|tailnet` strings, IDF's weak `lwip_hook_ip6_input` (W) as
    before; generated sdkconfig keeps `LWIP_MAX_SOCKETS=10`,
    `LWIP_HOOK_IP6_INPUT_DEFAULT=y`, `MBEDTLS_HAVE_TIME_DATE` off.
    `dependencies.lock` unchanged by both profiles.
  Both safe profiles build; real-credential images were not built.
- [x] T12 Affected tests with Git's bash first on PATH: `python -B -m pytest
  tests/test_wireless_tailnet_native.py tests/test_wireless_tailnet_source.py
  tests/test_wireless_tailnet_vendor.py tests/test_capture_health_native.py
  tests/test_d7_hd_trial.py tests/test_wireless_sequence_native.py
  tests/test_wireless_netplan_native.py tests/test_wireless_tls.py -q
  -p no:cacheprovider --basetemp=<scratch>/pt-final1` -> **78 passed in 18.50s**.
  `ruff check --no-cache` on the three tailnet test files -> clean.
  Tracked diffstat: 5 files, +129/-9 (`CMakeLists.txt` 10, `platformio.ini` 12,
  `src/CMakeLists.txt` 18, `src/main.cpp` 77, `src/settings.h` 21). New
  (mine): `.gitignore`, `sdkconfig.tailnet.defaults`, `src/tailnet.cpp` (235
  lines), `src/tailnet.h`, `src/tailnet_guard.h` (210), `src/tailnet_hook/tailnet_lwip_hooks.h`,
  `tests/wireless_tailnet.cpp` (321), `tests/test_wireless_tailnet_native.py`,
  `tests/test_wireless_tailnet_source.py`, `specs/pocket-tailnet/*.md`. Root's:
  `tailnet/microlink/**`, `tests/test_wireless_tailnet_vendor.py`.

## Open risks (no hardware evidence)

- Throughput/latency over DERP and direct paths against the 750/3000 ms bounds;
  the 3 s phone timeout also covers CONNECT + TLS.
- Internal heap with capture + two server TLS sessions + DERP TLS + 46 KB of
  MicroLink task stacks; priority-18 MicroLink data-plane tasks versus video.
- Two HTTPS slots: a revoked tunnel socket can hold a slot until LRU purge.
- `ControlTime` is optional upstream; without it DERP TLS and expiring keys stay
  closed (fail closed, visible as `tailnet.clock:false`).
- Compiled `WK_TAILNET_AUTH_KEY` would remain in flash (use a one-off key or the
  transient NVS key); flash encryption state unknown.
- A configured tailnet image cannot serve a LAN numbered in 100.64.0.0/10.
- One unexplained compiler segfault in an unmodified IDF file; the retry passed.
- Independent implementation: not the official client's audits; source review
  is not a cryptographic audit.
- [x] T13 Read-only review of root's phone transport in `wt/pocket` (tracked
  diffs of `bridge.py`, `wireless_client.py`, `mcp_server.py`, `pocket-agent.sh`,
  `test_remote_launcher.py`; untracked `tests/test_wireless_tailnet_proxy.py` and
  `docs/pocket-tailnet.md`). No edits there; findings sent to t7g. No blocking
  findings: CONNECT carries no bearer, TLS checks the tunnel target, pinned mode
  keeps `CERT_REQUIRED`, a rejected proxy never falls back or retries
  `/connect`, the proxy is validated before credential files, the launcher
  validates both options before Python. Non-blocking: URL not restricted to
  100.64.0.0/10 when a proxy is set; other tools (accept, legacy mcp, measure,
  video_mode, ota_upload) stay direct (consistent with local-only OTA); the 3 s
  timeout also bounds CONNECT + TLS over DERP (hardware risk). Suggested doc
  additions listing the firmware facts operators need. Full text:
  [phone-review.md](phone-review.md).

## Remaining hardware acceptance (operator/root, separately approved)

- [ ] H01 Enrollment with a one-off tagged key; confirm NVS key erased, identity
  persists across reboot, `clock` true (ControlTime present).
  Initial enrollment and clock are confirmed on corrected HD firmware Nov16;
  another restart/identity persistence check remains.
- [ ] H02 From outside the LAN: read-only `/status` and `/frame` over DERP and
  direct paths; fixed synthetic frame p50/p95, total age within 750 ms.
  Update 2026-11-16: the operator confirms more than 30 minutes of problem-free agent
  operation with the phone and ESP on two different Wi-Fi networks, in response
  to the outside-LAN question. This establishes operator-reported remote success.
  Direct versus DERP was not measured; route-specific timing remains open.
- [ ] H03 Denied-peer check: another tailnet node and an ACL without the grant
  are refused; a LAN packet to the tailnet IPv4 is dropped.
- [ ] H04 Lost link during a sequence: release confirmed, epoch advanced, no
  replay, explicit connect required; Resume never automatic.
  Review 2026-11-16: test authority loss and phone data-path loss separately.
  Coordinator/policy loss invalidates the firmware session epoch. The reviewed
  November 16 recovery source fix also revokes the tailnet session when the
  2500ms sequence lease expires, advances the epoch through safety cleanup and
  rejects new input until explicit connect. The 1500ms Pro Micro watchdog is
  unchanged. This update is now flashed with boot/HD/tailnet health confirmed,
  but physical disconnect acceptance is pending; idle phone data-path loss
  remains undetected. See [recovery evidence](recovery-20261116.md) and the
  [authorized flash record](recovery-flash-20261116.md).
- [ ] H05 Coexistence soak: capture + two TLS sessions + DERP TLS, internal heap
  minimum, video health, hours-long stability.
- [ ] H06 Local fallback: LAN control works with the tunnel down, starting and
  reconnecting; the tailnet image without settings behaves as the LAN image.

## Lead integration verification (2026-11-15)

- [x] R01 Codex reviewed the firmware and reproduced the stale-probe and
  generation-wrap failures before the fixes above. Also removed cross-thread
  socket cleanup and required certificate date validation. Native guard/vendor
  rerun: 22 passed in 2.75s. Independently checked the final ELF for both packet
  hooks, all policy wrappers, the real policy function and 64-bit atomic support.
- [x] R02 Claude reviewed the phone transport: no blocking findings, full report
  in `phone-review.md`. The local guide now covers the operational limitations.
- [x] R03 Committed phone transport `940d763`, firmware `136cd96`, merged as
  `e4d09ee` on `jev-router`. Source provenance verifies all 70 retained upstream
  files and six narrow vendor patches. Vendor bytes retain original newlines;
  whitespace checking excludes this pinned third-party tree.
- [x] R04 Full suite in `wt/pocket`, Git `bin` first on PATH:
  `C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe
  -B -m pytest tests -q -p no:cacheprovider
  --basetemp=.pytest-tmp-tailnet-integrated-20261115`:
  **5370 passed, 11 skipped, 260 subtests passed in 244.53s**.
  Ruff on `agent_kit wireless_kvm kvm tests examples`: clean.
  Authored-source `git diff --check`: clean; tracked worktree clean at test time.
- [x] R05 Built the phone archive with `wireless_kvm.phone_bundle --with-tests`:
  `herdr-work/localkvm/research/pocket-tailnet-phone-20261115.tar.gz`,
  170 members, 2145559 payload bytes, SHA-256
  `2740b7164544db38774ed156c55297653f6bdd17e110b4289b21887204dfbd65`.
  Fake-only firmware artifact paths/hashes are in adjacent research record
  `pocket-tailnet-build-artifacts-20261115.json`; never flash check images.
- [x] R06 Closed and removed helper `t82`; removed temporary P:/Q: build mappings.
  No other workers or services changed. Generated test folders remain because
  automatic approval review blocked their removal (reason: "blocked by policy").
- [x] R07 Phone proxy source installed with the later fast-observe bundle. Existing
  tailscaled service now has the127.0.0.1:1055 HTTP proxy enabled and listening;
  userspace/no-log/manual-update settings verified, backup saved. Phone enrollment
  now reports Running/online after operator sign-in; identity and IP survived a
  deliberate service restart. No peers enrolled yet.
  Controller URL/proxy flags remain on the LAN configuration until ESP enrollment.
- [x] R08 Provision the real ESP image with the controller address and a one-use
  enrollment key supplied locally. Preparation, HD flash and initial enrollment
  are now confirmed (R14); remaining H01-H06 acceptance is tracked separately. No remote
  operation is claimed from enrollment alone.
- [x] R09 Phone sign-in completed; Running/online, identity/IP persisted after
  restart, one daemon/proxy listener and no-log/manual-update settings verified.
  ESP authenticated LAN status responds again from the phone. Capture and remote
  operation remain unverified.211 relevant software tests passed earlier. Exact
  state and next steps: [setup record](setup-20261115.md).
- [x] R10 Real private tailnet image built/verified on Nov16, app 1280112 bytes,
  SHA-256 `a408486091d369b54e9574c44d97f41b43a3558ca2737fd54186e221468a854f`.
  Fixed the reproducible upstream Windows GCC crash by excluding unused esp_lcd
  only in the tailnet profile; also cleared its stale generated PlatformIO linker
  list. 25 relevant tests pass, Ruff clean, 15 image checks pass, OTA dry run passes.
  Original provisioning preserved; known-good 4edacba HD rollback hash verified.
  This image is 640x480@10; the installed D7 fast profile is 1920x1080. No flash:
  phone ADB disconnected (new address requested), PC ESP reachability absent,
  and latest observed tailnet policy still allow-all. Details in the setup record.

- [x] R11 HD integration requested Nov16; R10's VGA candidate is superseded for
  this installation. Explicit tailnet_hd profiles preserve D7 fast 1920x1080,
  omit raw trace allocation/route, retain counters and LAN-only maintenance,
  gate frame publication on actual HD readiness, expose typed HD/heap diagnostics.
  Opus 5.5 xhigh design/review/recheck: no blockers; all small findings addressed.
  Final full suite **5412 passed, 11 skipped, 260 subtests in 323.13s**; Ruff clean.
  Three synthetic profiles compile; 14 image checks each pass and 102 tracked
  source hashes match. See [HD release record](hd-release-20261116.md).
- [x] R12 Commit/apply HD source with backup, validate exact live equality and
  affected live tests, then prepare/verify the private HD image and rollback.
  Source d7ae0b7 applied exactly with backup; live 130 passed in 15.20s, Ruff clean.
  Real HD image 1287568 bytes, SHA-256
  `4f2788afdb87b92018fdcfc3d72360dce7c3b9de3a9dfa752d5f69689d74646b`;
  19 artifact checks pass and 102 tracked source files match. Both application
  and rollback pass offline OTA dry runs; nothing sent. Opus t85 closed.
- [ ] R13 Complete H01-H06 and HD hardware checks; narrow the tailnet policy
  before remote acceptance. First authorized app-only OTA succeeded Nov16:
  boot changed c5bff2fd -> 191c1d6f, three decoded/entropy-checked 1920x1080 JPEGs
  confirmed. LAN is reachable directly despite MCP offline. Tailnet did not
  enroll; both static-IP paths omitted DNS. Correction and numeric diagnostics
  passed 65 affected tests and Opus review. See
  [postflash record](hd-postflash-20261116.md). No remote operation claimed.
- [x] R14 Correct static DNS, add safe startup diagnostics, review with Opus,
  commit/apply with backup and flash the corrected HD image. Source c87d3f8;
  full5429 passed/11 skipped/260 subtests, Ruff clean, live65 passed, exact tracked
  equality. Three synthetic profiles and 21 real-image checks pass. One OTA of
  d95ebad1... succeeded, boot1ba72b38. Three 1080p JPEGs decoded/entropy-checked;
  DNS and Tailscale configured/enrolled/connected/policy/clock/armed all true.
  Phone remains on LAN route until its current debugging address is supplied;
  outside-LAN access, policy narrowing and long-run acceptance remain open.
- [x] R15 Connect phone debugging, resolve tailnet HD freshness, install the
  reviewed controller and switch its saved route after native acceptance.
  Header coalescing and bounded TLS writes reduced median transfer from ~855ms
  to604ms. Metadata selection preserves the750ms guard. Source dd596dc passes
  full5465 tests/11 skips/260 subtests, Ruff and Opus review; live263 passed/2
  skipped, exact tracked equality. Phone archive173 payloads verified with
  backup, 54 synthetic tests passed. Actual installed controller:20/20 engine
  frames (median1012.475ms, max1548ms, worst age676.6ms),3/3 fresh screenshots
  (1581.62-1828.29ms), all1920x1080. Saved env backed up; only URL/proxy/pinning
  changed, real launcher flags verified, other settings preserved. No input,
  Resume or controller start. See [phone setup record](phone-setup-20261116.md).
  H02/R13 outside-LAN/mobile-data, DERP, policy and long-run checks remain open.
- [x] R16 Correct false preflight failures after a network change. Authorized
  latest phone messages confirm frame_stale/preflight after5 reads/1024.7ms.
  Keep metadata selection best effort; preserve real image age, epoch, Pause,
  input barrier and watermark validation. RED7F/36P -> GREEN196 affected;
  full5472 passed/11 skipped/260 subtests and Ruff clean. Opus no blockers;
  source53d5f64 committed/applied with backup and exact equality, live196 passed.
  Phone173 payloads verified with backup,61 tests passed; actual native20/20
  engine frames and3/3 fresh screenshots at1080p passed on the original Wi-Fi,
  no input/Resume. Median frame1004.94ms, worst age680.26ms <=750ms. See
  [remote correction](remote-phase-fix-20261116.md). the operator subsequently confirmed a
  successful 30+ minute run across two Wi-Fi networks. H02 still tracks measured
  direct/DERP paths and frame ages, not absence of any remote success.

## Remaining acceptance review (2026-11-16)

Codex and Claude Opus 5.5/xhigh reviewed current source and official web sources.
Retain the deployed Tailscale/MicroLink/inner-HTTPS stack; select narrow Tailscale
Grants plus positive/negative policy assertions for the next account change.
Actual account policy, node expiry and current path were not inspected or changed.
Route identification can use the phone without a firmware update. Separate the
firmware source restriction from tailnet policy when testing denied peers.
Fresh synthetic verification: 87 tailnet/capture/proxy tests and 191
sequence/Pro Micro/bridge tests passed (278 total). No live acceptance was run.
Decision, source links and ordered follow-up:
[remote operation review](../../docs/research/pocket-direct-internet-20261115.md#remote-operation-review-on-2026-11-16).
