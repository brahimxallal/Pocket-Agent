# Packet-batch review: 3600-byte plaintext writes (2026-11-16)

The traffic arithmetic below is a prediction of the packet-batch change. The [phone setup record](phone-setup-20261116.md) records the trial results. [Capture health tests](../../tests/test_capture_health_native.py) provide native fixture coverage of the sender.

Reviewer: Claude Opus 5.5 (read-only). Source: `wt/pocket` HEAD `8b7ff4e` plus the
uncommitted diff in `firmware/esp32s3_capture/src/video.cpp`, `tests/capture_health.cpp`
and `tests/test_capture_health_native.py`. SDK read: local IDF 5.5.3
`esp-tls/esp_tls_mbedtls.c:422-453` and `esp_https_server/src/https_server.c:134-140`.
Nothing built, flashed or run.

## Verdict

**Blockers: none.** The diff is correct and keeps the existing write semantics. It is
worth **one measured OTA**, mainly because the result will show whether the body's time
scales with packet count. Whether it improves speed is **unproven**. On its own it will
probably not bring the age bound under 750 ms (inference).

## Hardware acceptance criterion

On the tailnet path, phone data packets per frame fall from about 155 to **about 133
(±5)**. LAN header and body times stay within run-to-run noise. Then judge the body time:

- **Drop of 40 ms or more:** packet count limits the body.
- **Drop under 15 ms:** packet count is not the limiter, so stop tuning the write size.
- **155 or more packets/frame:** revert. The effective MSS is below 1210, or lwIP is
  merging segments.

## Facts from source

- `send_frame_bytes` exists only inside `#if WK_TAILNET` (`video.cpp:229-245`). It is
  used for the coalesced header block and the body (`:310-311`). Headers are under 3600
  bytes, so they are unchanged.
- `httpd_ssl_send` passes its buffer to `esp_tls_conn_write`. `esp_mbedtls_write` then
  makes one `mbedtls_ssl_write` call per chunk of at most `MBEDTLS_SSL_OUT_CONTENT_LEN`
  (4096). So a 3600-byte `httpd_send` becomes exactly one 3600-byte TLS record. Before
  the diff, one large send became 4096-byte records inside the SDK.
- Error and partial-write behavior is unchanged. `sent<=0` fails as before, and nothing
  is retried or restarted. The tighter `sent>amount` check is correct. With 3600 bytes
  or fewer per call, the real SDK makes a single `mbedtls_ssl_write` call, so it cannot
  return a partial count from its loop. The fake's partial path is still a valid
  defensive check.
- The JPEG bytes, the TLS settings, the socket and the MTU are unchanged.

## Arithmetic (inference: MSS ~1240, AES-GCM TLS 1.2 overhead 29 B)

| Per frame of 158,000 B | Wire bytes per record | Data packets |
| --- | --- | --- |
| Before (4096) | 4125 → 1240+1240+1240+**405** | ~154 (+1 header) |
| After (3600) | 3629 → 1240+1240+1149 | ~132 (+1 header) |

The measured 465/3 = **155 packets/frame** matches the per-record runt model, not lwIP
merging runts into the next record (~130). This supports the hypothesis but does not
prove it: frame sizes vary and the capture's direction filter is unknown.

## Risks (none blocking)

1. **Thin MSS margin.** A 3629 B record fits in three segments only if the effective MSS
   is at least 1210. That holds for an IPv4 inner MSS of 1240. It holds narrowly for an
   IPv6 inner MSS of 1220. If the MSS is lower, the cap makes things **worse** (about
   176 packets/frame). The MSS is still unmeasured. A cap of **3500** needs an MSS of
   only 1177 or more and costs about 60 B/frame. That is an optional margin.
2. **The same tailnet build also serves LAN clients.** With a LAN MSS of 1440, the cap
   adds about **15 packets/frame on LAN** (117 to 132, inference). Measure LAN in the
   same OTA.
3. **Unknown performance.** The header patch cost about 5.8 ms per removed packet
   (measured: about 220 to 28 ms), more than the 2.6 ms/packet model. So header cost was
   not purely per packet, and the body has not yet been shown to scale with packet count.
   If it does, expect a drop of about 50-60 ms (639 to about 580 ms body), which still
   leaves the bound borderline. If it does not, expect about 0 ms.

## Test gaps (small, optional)

1. The cap is not pinned exactly: the current checks allow any cap from 2750 to 3600.
   Add a 3601 B case asserting `largest_send==3600 && send_calls==2`.
2. If not already covered, add a failure on the second body chunk. Expect `ESP_FAIL`,
   exactly header plus 3600 bytes on the wire, and no further calls.
3. Native tests cannot see TLS records or TCP segments. Only the phone packet counts can
   prove the hypothesis.
