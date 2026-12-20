# Tailnet HD download latency: interim review (2026-11-16)

The values predicted below distinguish header overhead from body transfer. For what was actually measured, consult the [phone experiment record](phone-setup-20261116.md). The [capture-phase work](capture-phase-20261116.md) later addressed frame age at delivery.

Scope: a bounded read-only review, stopped early at the parent's request. Source is
`wt/pocket` HEAD `dc17fb6` (firmware `c87d3f8`). Paths below are relative to
`firmware/esp32s3_capture/`, and `ML` = `tailnet/microlink/components/microlink/`.
Nothing was built, flashed, sent to a device or read from credentials or logs. The
lwIP, RTOS and TLS values come from the generated `sdkconfig.esp32s3_capture_d7_fast`
(same IDF and defaults base) and the parent's SDK check. The flashed `tailnet_hd`
sdkconfig was not read.

## Verdict

**No root cause is proven.** The measurements are consistent with one model: a fixed,
size-independent cost of about **2.6 ms per tunnel packet** on the tailnet path,
multiplied by a high packet count. This is an inference from the totals, not a
per-packet timing.

| Phase | LAN pkts | Tailnet pkts | Δ time | Δ / tailnet pkt |
|---|---|---|---|---|
| Headers (~42 tiny TLS records) | ~42 | ~42 | +110 ms | **~2.6 ms** |
| Body (39 × 4 KB records) | ~116 (MSS 1440: 3/record) | ~155 (MSS ~1240: 3 full + 405 B runt) | +400 ms | **~2.6 ms** |

- Header packets are about 50 B and body packets about 1.2 KB, yet both phases add
  the same amount per packet. So per-byte work (ChaCha20/Poly1305, airtime) is
  **probably not** the main limiter. Per-packet or per-write latency is.
- Packet-count model check: 38×4 + 3 body segments + (1 + 10×4 + 1) header writes ≈
  197 data packets/frame, about 177 KB of UDP payload. The phone measured 188
  packets and 173.8 KB/frame (565/3, 521420/3). The ACKs are 422/3 ≈ 141 per frame
  at 81.7 B, so the phone acknowledges almost every packet. The packet count only
  fits an MSS of about **1240**, which matches the phone's 1280-byte Tailscale TUN
  MTU (also an inference). An MSS of 1380 would give about 158 packets.
- Ruled out or unsupported by evidence: DERP (counters), hairpin (private endpoint),
  socket options (no effect), ESP Wi-Fi power save (`WIFI_PS_NONE` on both paths),
  and per-packet guard cost (`src/tailnet.cpp:184-190` is a 24-byte copy and atomics).

## Coalesced-header proposal: assessment

**Worth one benchmark. It is a cheap, contained fix candidate and a direct test of
the model above. It is probably not sufficient on its own.**

The SDK facts are confirmed by the parent: `httpd_resp_send` makes four
`httpd_send_all` calls per extra header. `src/video.cpp:281-295` sets 7 `X-*`
headers, the type and the body; `src/main.cpp:476` adds Cache-Control; and
`src/main.cpp:214` sets TCP_NODELAY. Over HTTPS each call becomes its own TLS
record, its own segment, its own WireGuard packet, and almost always its own
encrypted ACK on the way back.

Prediction, if the model holds: tailnet headers drop by about 100 ms (from ~220 to
~115 ms, near LAN), and LAN headers change by less than 10 ms. A total of ~735 ms
still leaves the age bound at about 800-920 ms, so it **still fails the 750 ms
guard**. Do not claim enough until measured.

Design points to check:

1. **Send loop.** Use public `httpd_send(req, p, n)` in a loop. Advance on a positive
   return. On any negative `HTTPD_SOCK_ERR_*`, return `ESP_FAIL`. This matches
   `httpd_send_all`, which also fails on any negative value. Use the same loop for
   the unchanged JPEG. `httpd_send` uses the session's `send_fn`, so the existing
   TLS send override still applies to every write.
2. **Build the whole header before sending anything.** Use a bounded buffer
   (about 512-768 B, preferably static or with a stack-margin check) and `snprintf`.
   If it is truncated, fail closed before the first byte; the normal error response
   is still possible at that point. After the first raw byte, never call any
   `httpd_resp_*`.
3. **Header parity.** Emit exactly `HTTP/1.1 200 OK`, `Content-Type: image/jpeg`, the
   exact `Content-Length`, the 7 `X-*` fields, `Cache-Control: no-store` and a final
   CRLF. Cache-Control is set by the caller through `httpd_resp_set_hdr`, which the
   public API cannot read back. Pass it in explicitly, or it is silently lost.
   Test: compare the raw response bytes of the old and new image on LAN (for example
   `curl -sv` or `openssl s_client`) and check that only the write pattern changed,
   not the field set. Also confirm that IDF 5.5.3 `httpd_resp_send` adds no implicit
   field, such as Connection.
4. **Keep-alive and cleanup.** Request cleanup and request-body purge run after the
   handler, whatever path the response took. The session persists on `ESP_OK`.
   Keep-alive correctness then depends only on the exact `Content-Length`; a wrong
   length desynchronises the next request on the reused TLS session. A test should
   make two sequential snapshots and a status request on one connection.
5. **Scope.** Change only the success snapshot path. Error paths, freshness, epoch
   and cancel checks before the send stay unchanged. Values are generated numbers
   and boot ID, so there is no CRLF injection risk, but assert there is no CR or LF.

Do not raise the TLS buffer (the parent measured 7563 B minimum internal heap).

## What would explain the body (~2.6 ms × ~155 packets): unproven candidates

1. **ESP TCP/IP-thread TX work per packet.** For every TCP segment,
   `wireguardif_output_to_peer` runs inline on the tcpip thread. It calls
   `ml_fragment_tx_check` and `ml_policy_tx` (`ML/components/wireguard_lwip/src/wireguardif.c:417-418`),
   allocates a SPIRAM pbuf, zeroes and copies into it, encrypts under the TX mutex
   and sends with `udp_sendto` (`:470-542`), then calls `ml_policy_sent` (`:591-592`).
   The always-on counters `s_wg_tx_prof_us` and `s_wg_tx_prof_pkts` (`:541-542`)
   time only the alloc-to-send part, **not** the policy or fragment hooks, and
   nothing exposes them.
2. **ACK receive path, about 141 per frame.** Each ACK goes Wi-Fi → tcpip → UDP
   recvmbox (`CONFIG_LWIP_UDP_RECVMBOX_SIZE=6`, which drops silently when full) →
   `ml_net_io` (core 0, priority 18) PSRAM malloc and copy (`ML/src/ml_net_io.c:170-196`)
   → queue → `wg_mgr` (core 1, priority 18) decrypt → `tcpip_input`
   (`ML/src/ml_wg_mgr.c:569`) → tcpip. The `wg_mgr` loop always rests when frames
   are still waiting, and also after 40 ms of work without a rest. That rest is
   `vTaskDelay(10 ms)`, which is one tick at `FREERTOS_HZ=100`
   (`ml_wg_mgr.c:2301-2305, 2537-2542`). Periodic and DISCO work in the same task can
   take 30-66 ms (comments at `:2466-2508`). The LAN path has none of these hops.
3. **DSCP EF on every WireGuard data packet.** `pcb->tos=0xB8` (`ml_wg_mgr.c:109-118`)
   and the socket `IP_TOS` (`ML/src/microlink.c:435-439`) mark tailnet packets
   differently on the air from LAN TCP. The AP downlink may then use VO/VI queues,
   which often carry no A-MPDU and have their own power-save delivery. This is the
   only on-air difference, and its effect is untested.
4. **Phone userspace per-packet cost** (wireguard-go, gVisor and the proxy under
   Termux). Unknown; nothing here measures it.

## One discriminating experiment

The coalesced-header build is already a flash. Put **numeric, LAN-only counters** in
the same image, with no addresses or keys:

- `wireguardif_tx_profile` (packets, µs), `wireguardif_tx_drops`,
  `wireguardif_rx_input_refused` and the `wg_rx` queue-drop count.
- µs totals for `ml_policy_tx` and `ml_policy_sent`, added with
  `-Wl,--wrap=ml_policy_tx,--wrap=ml_policy_sent`. The wrappers always return the
  real verdict, so policy stays enforced and vendor source is untouched.

Reset the counters, fetch 3 HD frames over tailnet, then read them on LAN:

- **TX µs per packet plus policy µs per packet ≈ 2-3 ms:** the limiter is TX work on
  the ESP tcpip thread. Profile which part dominates.
- **Below 0.5 ms with zero drops:** the limiter is latency in the ACK path, on the
  air or on the phone. The next single A/B is `tos=0` versus `0xB8`.
- **Non-zero drops or refusals:** loss and recovery is the limiter.

No-flash precheck, only if another tailnet peer already exists: download about 5 MB
through the same phone proxy from that peer. More than about 1000 packets/s would
clear the phone as a 2.6 ms/packet limiter.

## Remaining unproven

- The per-packet cost and where it is spent.
- MSS 1240, which is inferred only from the packet count.
- Whether the +110 ms on headers really comes from header writes rather than frame wait.
- Whether DSCP matters.

No change to 1080p, the age cap, freshness, epoch, cancel, crypto, policy or
authority is proposed.

## Addendum: review of the coalesced-header diff (wt/pocket, uncommitted)

Scope: a read-only review of `firmware/esp32s3_capture/src/video.cpp`,
`tests/capture_health.cpp` and `tests/test_capture_health_native.py`, using the diff
plus enough context to check it. Nothing was built or run here; the RED/GREEN results
are the parent's.

**Verdict: no blockers. Fine to flash for the measurement.**

What I checked:

- **Only the tailnet image changes.** `#if WK_TAILNET` wraps both `send_frame_bytes`
  (`video.cpp:229-241`) and the raw success path (`:293-308`). The `#else` path is
  byte-for-byte the old `httpd_resp_send` code. The LAN-image test variants
  (`False`, `True`, `policy`) still compile it. The new checks sit inside
  `#ifdef WK_HD_TAILNET_TEST` (`tests/capture_health.cpp:128`).
- **Same checks, same values.** The header is built after the same freshness, mode,
  age and barrier checks. `id`, `epoch`, `age`, `metadata`, `now` and `input_at`
  are all captured under the same mutex as before, and the JPEG goes out of the same
  `outgoing` copy. Nothing about freshness, epoch, age or cancel changes.
- **Header parity.**
  - Order matches `httpd_resp_send` with the caller's header first: status, type,
    length, then Cache-Control (set in `main.cpp:476`) and the 7 `X-*` fields in the
    old order. Formats match: `%llu`, `%lld`, `%08lx`, `%lu`, `%lld`.
  - Content-Length was printed with `%d` (as ssize_t) and is now `%u`, which is the
    same for this buffer size.
  - The worst-case header is about 350 B with a boot ID under 40 bytes, well inside
    640 B, and the stack is 16 KB.
  - No request text reaches the header, so there is no CRLF injection risk.
- **Send loop.** It calls public `httpd_send`, which uses the session's HTTPS
  `send_fn`, and loops on partial writes. It fails on `<=0`, which is stricter than
  the SDK's `httpd_send_all`: that one fails only below 0 and would spin on 0.
  Failing on 0 is correct and fails closed. A partial response is never restarted.
  After the first raw byte the handler makes no `httpd_resp_*` call; on failure it
  returns `ESP_FAIL` and the server closes the session.
- **Tests.** They cover the full field set, and that two native fake requests
  produce identical bytes. That checks framing and serialization only, not a
  reused TLS connection; the keep-alive hardware test is still pending. They also
  cover partial sends of 7 bytes, failures on calls 1-3 with return values
  0/-1/-2/-3 and no restart, a failure on the body send, and the largest values.

Minor, non-blocking:

1. **A truncated header returns ESP_FAIL with no HTTP response.** It cannot happen at
   about 350 of 640 B. Failing closed is acceptable here.
2. **Cache-Control is hardcoded in `video.cpp`.** The `httpd_resp_set_hdr` call in
   `main.cpp:476` becomes a no-op in the tailnet image. The only caller is
   `frame_handler`, so this is fine; add a one-line comment if desired.
3. **`delivered_id` is updated before the send.** This was already true before the
   change.
4. **The header is still its own TLS record, separate from the body.** That is one
   small packet instead of about 42. Merging it with the first body bytes would need
   extra staging memory and is not worth it now.

How to read the measurement:

- **The change also affects LAN-route clients of the tailnet image.** Re-measure LAN
  on the new image. Do not compare new tailnet numbers with old LAN numbers.
- **Expected if the per-packet model holds:**
  - Tailnet headers drop from about 220 ms to 130 ms or less.
  - LAN headers change by about 10 ms or less.
  - Body stays near 620 ms.
  - Phone counters show about 41 fewer data packets per frame (188 down to about
    147), with ACKs also lower.
- **If tailnet headers barely move:** the model is wrong for headers, and frame wait
  or the request path dominates instead.
- **Either way, the body remains the main gap to the 750 ms guard.** Do not claim
  enough from this change alone.
