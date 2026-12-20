# Pocket tailnet endpoint: plan

Trace the optional endpoint from the [firmware implementation](../../firmware/esp32s3_capture/src/tailnet.cpp) to the [hardware readiness record](readiness-20261117.md). The original rollout sequence below predates the subsequent HD, preflight and disconnect-recovery changes.

Spec: [spec.md](spec.md). Progress and real commands: [tasks.md](tasks.md).
This file describes the current design only; the review history is in tasks.md.

## Source and licence

- Library: public `Mattboxx/microlink` at `4436a3e12aafe9012e65a032767d05cec5942f68`
  (branch `mattboxx`, 2 stars on 2026-11-15), vendored by root under
  `firmware/esp32s3_capture/tailnet/microlink/` in upstream layout: 70 files,
  each checked against the pinned Git tree, recorded in `PROVENANCE.json`
  (upstream blob, upstream and installed SHA-256, modified flag). Local changes
  are listed in `POCKET-CHANGES.md`: component CMake excludes the config web
  server, cellular, AT socket and network switch sources; both components build
  with `LOG_LOCAL_LEVEL=0` and `TSR_PERF_PROFILE=0`, raw WireGuard printf debug
  is disabled; the Google STUN fallback (hostname, DNS resolution, address) is
  removed, leaving Tailscale DERP-map and primary STUN only. Root owns those
  files and `tests/test_wireless_tailnet_vendor.py`.
- Licence: GPL-3.0-only with an ESP-IDF linking permission (`LICENSE`,
  `LICENSE-EXCEPTION.md`); `NOTICE.md` keeps the MIT (MicroLink upstream,
  X25519) and BSD-3-Clause (wireguard_lwip) notices. A tailnet image links
  GPL-3.0-only code. This private evaluation build is not published or
  distributed; distributing it would bring GPL obligations (corresponding
  source of the whole linked work under the exception's terms) that this slice
  does not resolve. The project licence and the LAN/default images are unchanged.

## Build separation

- Top `CMakeLists.txt`: only `-DWK_TAILNET=1` adds the two vendored component
  directories, `sdkconfig.tailnet.defaults` after `sdkconfig.defaults`, and IDF
  build property `WK_TAILNET` (visible during early component expansion).
- `src/CMakeLists.txt`: with the property, adds `tailnet.cpp`, `REQUIRES microlink
  lwip`, the `WK_TAILNET=1` definition, and the lwIP IPv4 hook header through
  `ESP_IDF_LWIP_HOOK_FILENAME`. Without it the component registers the same
  sources and requirements as before.
- `platformio.ini`: `esp32s3_capture_tailnet` (private evaluation) and
  `esp32s3_capture_tailnet_check` (`WK_BUILD_CHECK`, synthetic values) set the
  CMake switch and `-Wl,--wrap=ml_policy_apply,ml_policy_reset,ml_policy_suspend`.
  Existing environments are unchanged.
- The separate `esp32s3_capture_tailnet_hd` and `_check` profiles add the tested
  D7 fast USB flags and wrappers, with `WK_D7_PACKET_TRACE=0`. They preserve
  1920x1080 default capture without adding remote maintenance authority.
- `sdkconfig.tailnet.defaults`: MicroLink optional stacks off, explicit budgets
  (below), `CONFIG_LWIP_HOOK_IP6_INPUT_CUSTOM`, `CONFIG_MBEDTLS_HAVE_TIME_DATE`,
  and mbedTLS ChaCha20-Poly1305 (MicroLink's Noise control channel needs it).
- `tailnet.cpp` refuses to compile with the config web server, cellular,
  network switch or zero-copy receive enabled, without certificate date checks
  or the custom IPv6 hook. D7 combinations require MPS700 and packet tracing off.
  `/d7-mode` is LAN-only and `/d7-trace` is absent from the combined image.

## HD capture integration

The D7 camera/USB negotiation mechanism stays intact, including its internal
three-frame VGA warm-up and existing no-replay policy. Only the raw 2 MB packet
trace buffer/copy and endpoint are omitted; packet counters remain. The combined
profile serves frames/metadata only while the HD loop is active, no new mode is
pending and current JPEG geometry matches the selected HD dimensions. A separate
`hd_active` atomic brackets that loop because `hook_installed` is deliberately
conservative after failed restoration. The existing bounded snapshot wait allows
a transient wrong-geometry frame to be replaced; freshness and capture epochs
are unchanged. Status preserves health enums and actual geometry, adds
`hd_available`, and sets streaming only for fresh usable HD. Failed negotiation
or restoration yields 503, never a silent VGA downgrade.

Internal heap diagnostics distinguish byte-addressable internal memory from
PSRAM during real acceptance. Task priorities and affinity are unchanged until
hardware measurements justify tuning. Design and review evidence are recorded in
[the HD integration design](hd-integration-20261116.md) and
[implementation plan](hd-plan-20261116.md).
- `main.cpp` changes are under `#if WK_TAILNET` or collapse to constant-false
  helpers (`binding_lost`) and an empty status suffix in the default build.

## Enforcement layers (all must pass; each fails closed)

1. WireGuard authentication and replay protection (wireguard_lwip).
2. `ml_policy_rx`: complete, unexpired, current PacketFilter; longest-prefix
   source ownership by the decrypting peer key; local destination. Control-loss
   mode is STRICT, so a transport loss blocks immediately.
3. `LWIP_HOOK_IP4_INPUT` (`pocket_tailnet_ip4_input`), on every IPv4 packet before
   lwIP's weak-host address acceptance:
   - on the `wg` netif: IPv4 without options, unfragmented, TCP, source = the
     configured controller, destination = current local tailnet IPv4, port 443,
     gate armed; everything else dropped;
   - on any other netif, once configured: any 100.64.0.0/10 destination is
     dropped, so a LAN/WAN packet cannot reach the tunnel address (a LAN
     numbered inside 100.64.0.0/10 is unsupported in a configured tailnet image;
     the WireGuard netif claims that range).
4. `lwip_hook_ip6_input` (custom): keeps IDF's no-link-local drop, drops all IPv6
   on `wg` and any Tailscale IPv6 (`fd7a:115c:a1e0::/48`) destination elsewhere.
5. HTTPS: `authenticate()` first runs tailnet admission for the request socket
   (local address in 100.64.0.0/10 => tunnel route; live probe; refuse when not
   armed), then the unchanged bearer comparison; sessions are unchanged. `/ota`
   returns 403 for any non-LAN route before authentication.

## Authority gate and revocation

- Pure logic in `src/tailnet_guard.h`, native-tested: packet verdicts, route
  classification from `getsockname`, RFC 3339, auth-key choice, `Gate`, bindings.
- `Gate` keeps one 64-bit atomic word: armed (bit 0), authority epoch (31 bits),
  probe generation (32 bits). Every transition is one CAS. Every disarm (armed or
  not) and every applied map advances the generation, so an arm decided from an
  earlier probe cannot win; armed->disarmed advances the epoch in the same CAS and
  arming keeps it, so each armed period has a unique epoch. The ESP32-S3 has no
  native 64-bit atomics: ESP-IDF implements them with a short spinlock critical
  section, so the gate is non-blocking (no mutex, safe on the TCP/IP thread) but
  not lock-free on the target.
- Only the monitor task arms (100 ms): configured, MicroLink connected,
  `ml_policy_authority_active()`, a local tailnet IPv4, and the real
  PacketFilter admitting a synthetic controller SYN to local:443 (`ml_policy_rx`
  with the controller's peer key; MicroLink's peer table is read unlocked, so a
  torn key can only deny). Any task may disarm: the state callback on leaving
  CONNECTED, the wrapped `ml_policy_apply` (rejected map or lost grant after a
  re-probe), `ml_policy_reset` and `ml_policy_suspend`, a failed request-time
  probe, and the monitor. Unchanged valid maps do not disarm.
- Bindings: `/connect` stores `bind(route, epoch)` for the session (0 = LAN);
  an accepted sequence copies it. Lock-free readers use only `lost(binding)`:
  `sequence_stop`, `control_active`, the UART input-retry gate and connect's
  final check. Shared cleanup (cancel the sequence, best-effort RELEASE, advance
  `link_epoch`, revoke absolute capability) happens only in `safety_task` under
  `control_mutex`, after `cleanup_needed()` rechecks the SAME current session,
  once per session. A LAN session that replaced the owner is never touched;
  re-arming restores nothing; an explicit new `/connect` is required.
- No proactive socket closing: the HTTPS server's client list cannot be bound to
  a connection identity from another task (fd reuse). A revoked tunnel socket
  receives no packets through the guard and holds no authority; the existing LRU
  purge frees its TLS slot.

## Clock and certificate dates

ml_policy needs wall-clock time whenever a key has an expiry, and the tailnet
profile enables `MBEDTLS_HAVE_TIME_DATE`, so DERP TLS rejects expired and
not-yet-valid certificates. MicroLink sets no clock and SNTP would be a new data
route. The wrapped `ml_policy_apply` reads the Noise-authenticated
`MapResponse.ControlTime` (optional upstream: `*time.Time`, omitempty) and sets
the clock when unset or more than 30 s off. Until then DERP TLS fails and retries
and expiring peers stay denied (fail closed); status reports `clock:false`. The
LAN/default images keep `MBEDTLS_HAVE_TIME_DATE` off as before (they have no TLS
client).

## Provisioning and credentials

- Disabled unless `WK_TAILNET_CONTROLLER_IP` is a 100.64.0.0/10 IPv4; then
  MicroLink is never initialised and every request is a LAN request.
- Auth key precedence (`auth_key_source`): NVS `pk_tailnet/auth_key` (transient:
  erased, and the RAM copy zeroed, after the first CONNECTED, which also sets
  `pk_tailnet/enrolled`), else the compiled `WK_TAILNET_AUTH_KEY` only while not
  enrolled, else empty (MicroLink re-registers with its persisted identity and
  sends no key). MicroLink's own `microlink` NVS namespace is never erased.
- `ctrl_host`, exit node, advertised routes and PeerAPI stay empty: Tailscale
  SaaS with its built-in Noise key. Status shows booleans and counters only.

## Resource budget (explicit, unmeasured on hardware)

| Item | Setting |
| --- | --- |
| WireGuard peers | `CONFIG_ML_MAX_PEERS=4`, priority peer = controller |
| Policy peers / rules / flows | library bound 16 / 128 / 32; larger maps fail closed |
| NVS peer cache | `CONFIG_ML_NVS_MAX_PEERS=16` (about 1.5 KB of the 20 KB NVS) |
| H2 / JSON buffers | 128 KB each in PSRAM (library default 512 KB) |
| lwIP sockets | `CONFIG_LWIP_MAX_SOCKETS=16` (default image keeps 10) |
| MicroLink task stacks | 46 KB internal RAM (coord 12, DERP TX 10, DERP RX 10, WG 8, net I/O 6), unchanged |
| Monitor task | 4 KB, priority 4 |
| HTTPS server | unchanged: 2 sockets, LRU purge; a stale tunnel socket can hold a slot until purged (hardware risk) |

Throughput, internal heap with capture + two TLS sessions + DERP TLS, the effect
of MicroLink's priority-18 data-plane tasks on video, and hours-long stability are
unproven. Frame bounds 750/3000 ms are unchanged.

## Tests

- `tests/wireless_tailnet.cpp` + `tests/test_wireless_tailnet_native.py`: packet
  verdicts, spoofing, fragments/IPv6/options, routes, admission, gate lifecycle
  and races (stale probe, epoch linearisation, generation wrap, owner
  interleaving, playback loss, LAN unaffected, no replay), RFC 3339, key choice.
- `tests/test_wireless_tailnet_source.py`: only tailnet envs enable MicroLink and
  the wraps; MicroLink joins only under the CMake switch; every HTTPS route
  passes tailnet admission and `/ota` checks the local-only route first.
- Root-owned `tests/test_wireless_tailnet_vendor.py`: provenance, notices and
  privacy regressions of the vendored source.
- Builds: `esp32s3_capture_check` and `esp32s3_capture_tailnet_check` only.
