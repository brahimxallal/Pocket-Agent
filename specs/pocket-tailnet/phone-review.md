# Phone transport review (read-only)

The tests below concern phone-side proxy transport. [Proxy tests](../../tests/test_wireless_tailnet_proxy.py) exercise that code without dialing the device. Use the [phone setup record](phone-setup-20261116.md) for the dated installed-route and capture evidence.

Date: 2026-11-15. Reviewer: Claude Opus 5.5 (firmware implementer), at lead t7g's
request. Scope: root's uncommitted phone transport in `wt/pocket`, read only, no
credentials or runtime configuration opened, nothing edited there.

Files read: tracked diffs of `wireless_kvm/bridge.py`, `agent_kit/wireless_client.py`,
`agent_kit/mcp_server.py`, `wireless_kvm/termux/pocket-agent.sh`,
`tests/test_remote_launcher.py`; untracked `tests/test_wireless_tailnet_proxy.py`
(172 lines, read in full) and `docs/pocket-tailnet.md`. Tests were not rerun by
the reviewer; root reports 201 passed, 2 skipped for the affected set.

## Result

No blocking findings.

## Verified properties

1. **CONNECT carries no bearer.** `Device._connection()` connects to the proxy and
   calls `http.client.HTTPSConnection.set_tunnel(device_host, device_port)` with no
   tunnel headers. The `Authorization` header is set on requests sent inside the
   TLS session. `test_proxy_preserves_inner_tls_and_two_persistent_channels`
   checks that CONNECT headers and the forwarded wire bytes contain neither
   `Authorization`, `Bearer ` nor `/command`, over two persistent channels.
2. **TLS validates the target, not the proxy.** CPython's `HTTPSConnection.connect`
   uses the tunnel host as `server_hostname`, so hostname checks apply to the
   device address. `test_proxy_checks_target_hostname_not_proxy_hostname` expects
   an IP-address mismatch on the target. Pinned mode
   (`--pin-certificate`) disables only hostname matching and keeps
   `CERT_REQUIRED` with the device CA: `test_proxy_never_disables_certificate_validation`
   fails with a wrong CA both pinned and unpinned;
   `test_explicit_device_certificate_pin_works_at_tailnet_address` shows the pinned
   case at a tailnet address.
3. **No direct fallback.** A proxy refusal raises `OSError("Tunnel connection
   failed ...")`; the only path when a proxy is configured is the proxy.
   `test_rejected_proxy_never_falls_back_to_direct_connection` checks that
   `/connect` is attempted once, not retried, and no session or report reaches the
   device.
4. **Rejected before credentials.** `parse_tailscale_proxy` runs first in
   `Device.__init__` (before the token or CA file is read) and in
   `mcp_server._validate_server_options`. Accepted: `http` scheme, literal
   loopback IP (no zone id), explicit port 1-65535, no userinfo, path empty or
   `/`, no query/fragment, no whitespace/control characters.
   `test_proxy_rejected_before_credential_file_access` covers LAN, https,
   hostname, missing/zero/overflow port, userinfo, path, query, fragment, zone,
   whitespace, newline, empty and non-string values with credential access
   trapped.
5. **Launcher validation.** `TAILSCALE_PROXY` must match
   `^http://(127\.0\.0\.1|\[::1\]):[1-9][0-9]{0,4}$` and be at most 65535;
   `PIN_CERTIFICATE` must be `0` or `1`. Inherited environment values are ignored
   (the test exports both and checks the file alone decides). An injection
   attempt (`;touch injected`), LAN host, `localhost`, port 0/65536, path and
   `true` stop with exit 2 before Python. Options are passed as separate
   arguments (`set --`), never evaluated.

## Non-blocking observations

1. **Destination not restricted to the tailnet.** With a proxy set, the device
   URL may still be any HTTPS origin. By Tailscale's userspace-proxy design
   (not verified here), a non-tailnet destination would be dialled over the
   phone's normal network through the proxy. TLS still protects the bearer, so
   this is not a leak, but such a route is not tailnet-only. Optional hardening:
   when `--tailscale-proxy` is set, require a 100.64.0.10/10 IPv4 host and reject
   others before credentials.
2. **Other tools stay direct.** `wireless_kvm/accept.py`, `wireless_kvm/mcp.py`,
   `wireless_kvm/measure.py`, `wireless_kvm/video_mode.py` and
   `wireless_kvm/ota_upload.py` construct `Device`/`HTTPSConnection` without proxy
   support, so they always connect directly. This is consistent with OTA being
   local-only (the firmware now returns 403 for OTA over the tailnet) and is not
   a fallback in the launcher path.
3. **Timeout budget.** `HTTPSConnection(..., timeout=3)` also bounds the proxy
   connect, the CONNECT response and the TLS handshake over a DERP or direct WAN
   path; the device's TLS handshake limit is 3000 ms. Hardware-acceptance risk to
   measure, not a code defect.
4. **Accepted forms differ slightly.** Python accepts any 127.0.0.0/8 address and
   a `/` path; the launcher accepts only `127.0.0.1` and `[::1]` without path.
   The stricter launcher is harmless.

## Firmware facts to add to `docs/pocket-tailnet.md`

From the `esp32s3_capture_tailnet` profile in `wt/review` (see
[plan.md](plan.md) and [tasks.md](tasks.md)):

- Maintenance is local only: `/ota` returns `403 Firmware update is local-only`
  for any request arriving over the tailnet (D7 trial routes are never built into
  the tailnet image). Keep the LAN recovery route.
- The device admits only TCP to port 443 of its own tailnet IPv4, from the one
  configured controller IPv4 (`WK_TAILNET_CONTROLLER_IP`, the phone's tailnet
  address), after Tailscale's PacketFilter and peer-key/IP ownership checks and
  while authority is fresh. Other peers, ports, ICMP, fragments and IP options are
  dropped. Bearer and session checks are unchanged.
- Use the ESP's IPv4 tailnet address in `URL=`. Tailnet IPv6 is refused by the
  firmware (`fd7a:115c:a1e0::/48`).
- Tailnet ACL: grant only the controller node TCP 443 on the ESP node, and keep
  the ESP's visible peers at 16 or fewer; the embedded policy holds at most
  16 peers, 128 expanded rules and 32 return flows, and larger maps fail closed.
- Time: the ESP sets its clock only from the Noise-authenticated
  `MapResponse.ControlTime` (optional upstream). Until then DERP TLS (certificate
  dates are checked in this profile) and expiring keys fail closed;
  `/status` -> `tailnet.clock` shows it.
- Tunnel, policy or controller-permission loss revokes a tailnet session: the
  sequence is cancelled, a best-effort RELEASE is sent, the control epoch
  advances, and an explicit new connect is required. LAN sessions are not
  affected by tunnel events. Nothing is resumed or replayed.
- A configured tailnet image does not support a LAN numbered inside
  100.64.0.10/10 (the WireGuard interface claims that range, and the firmware
  drops that range arriving on Wi-Fi). An unconfigured tailnet image behaves as
  the LAN image.
- Enrollment inputs (root provisions later, never displayed): a one-off,
  pre-authorized, tagged Tailscale auth key, preferably as the transient NVS key
  `pk_tailnet/auth_key` (erased after the first successful connection;
  MicroLink's own identity namespace is kept), or `WK_TAILNET_AUTH_KEY` in the
  ignored `settings.local.h` (remains in the image's flash; useless once a
  one-off key is consumed); `WK_TAILNET_CONTROLLER_IP`; optional
  `WK_TAILNET_HOSTNAME` (default `pocket-agent`). The existing token and device
  certificate are unchanged; the phone pins that certificate.
- `/status` adds a `tailnet` object with booleans and counters only (configured,
  armed, connected, policy, clock, enrolled, epoch, drop counters); no addresses,
  keys or names.
- The tailnet image links GPL-3.0-only code (ESP-IDF linking permission). It is a
  private evaluation build: not published or distributed.
