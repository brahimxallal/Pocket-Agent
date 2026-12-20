# Pocket endpoint vendor changes

Use this record to identify local edits to the vendored endpoint. For evidence about a board running a particular build, use the [hardware acceptance record](../../../../docs/hardware-acceptance.md) and match its date and firmware identity to the board.

Upstream: Mattboxx/microlink, commit
`4436a3e12aafe9012e65a032767d05cec5942f68`, fetched 2026-11-15. All 70 retained
upstream files were independently checked against the pinned Git tree before
copying. PROVENANCE.json records original Git blob/SHA-256 and installed SHA-256
for every retained file. `.gitattributes` prevents checkout newline conversion;
some original license files use CRLF. Preserve all notices and linking permission.

This distribution is GPL-3.0-only with an ESP-IDF linking permission. See LICENSE,
NOTICE.md and LICENSE-EXCEPTION.md. Original MIT/BSD grants remain documented.
It is an optional private evaluation dependency, not a cleared public firmware
distribution or a change to the application's root license.

Local modifications:

- Component CMake excludes the configuration HTTP server, cellular sockets,
  cellular manager and network switch. Their disabled API stubs remain in
  headers; the application also rejects enabling those features. No example,
  installer, config HTML or performance source is included.
- Both components compile with `LOG_LOCAL_LEVEL=0` and `TSR_PERF_PROFILE=0`.
  The raw printf WireGuard debug macro is permanently disabled. Performance
  source selection no longer depends on an ambient environment variable.
- STUN resolution uses Tailscale only. The Google fallback hostname, DNS
  resolution and writable fallback address field were removed. The existing
  coordinator fallback branches use a compile-time zero address/port, so they
  cannot dispatch an external fallback probe. The probe sender rejects zero
  addresses before any socket work. The remaining Tailscale primary and
  authenticated DERP-map discovery paths are retained. Real NAT traversal and
  DERP throughput require hardware acceptance.

The host resolver regression compiles the actual resolver function unchanged
against a fake DNS boundary. With upstream code it caught an unapproved DNS call
on success, failure, and an already cached primary; all three must now pass.
The full firmware build separately checks real SDK types and complete sources.

No changes to WireGuard encryption, Noise authentication or PacketFilter logic
are intended by this vendor patch. These source checks are not a cryptographic
audit or evidence of live enrollment, memory headroom or WAN performance.
