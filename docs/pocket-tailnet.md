# Direct ESP tailnet connection

The HD evaluation firmware was flashed and the ESP enrolled on 2026-11-16.
Phone-to-ESP authenticated HTTPS through Tailscale works. Current controller
source selects a recent frame before a tailnet download, retaining the 750 ms
freshness guard and 1080p. Verify capture timing on the actual network before
relying on remote control; outside-LAN acceptance remains open. Development
measurements are recorded in `specs/pocket-tailnet/phone-setup-20261116.md` in
the source checkout.
Never flash the separate synthetic build-check image.
The selected route is phone -> Tailscale -> ESP32-S3, with the existing device
HTTPS connection inside WireGuard. No VPS or additional physical gateway is
required by this design. The ESP still needs power and internet-connected Wi-Fi.

The embedded client is a community implementation, not an official Tailscale
ESP32 release. The selected MicroLink fork is GPL-3.0-only with an ESP-IDF linking
permission; preserve its upstream notices. This private evaluation does not
establish permission to distribute combined firmware under the project's own
terms. See [the source assessment](research/pocket-direct-internet-20261115.md).

## Phone transport

Termux uses Tailscale's userspace networking. Ordinary Python sockets do not
automatically enter that network. The compact wireless backend now accepts an
explicit `--tailscale-proxy http://127.0.0.1:1055` option. It uses HTTP CONNECT
through a local Tailscale listener, then performs TLS with the ESP inside the
tunnel. The bearer travels only inside that TLS connection. The proxy sees the
destination and encrypted traffic, not the bearer, commands or JPEG plaintext.

The device certificate is still verified. An explicit `--pin-certificate` trusts
the existing provisioned device certificate across an address change, without
accepting arbitrary certificates. It is needed if the certificate names the
old LAN IP but the configured target is now its tailnet IP. Do not replace the
device trust anchor with the operating system's general public roots.

The connection never falls back to a direct socket when the proxy fails. Existing
timeouts, two persistent video/control connections, cancellation, request
deduplication and capture-age limits remain in effect. A slow internet route can
therefore be reachable while still failing the safe frame-freshness requirement.
The proxy option is wired into compact wireless MCP, including its engine. Legacy
MCP and standalone acceptance, measurement, video-mode and OTA tools still use
their direct connection; they do not automatically inherit this proxy.

The operator launcher accepts these settings in its existing private env file:

```text
TRANSPORT=stdio
URL=https://<ESP-tailnet-IP>
TAILSCALE_PROXY=http://127.0.0.1:1055
PIN_CERTIFICATE=1
```

The address above is a placeholder. Retain the existing layout, model, Jev,
autonomy and workflow settings. The launcher reads this file as data; it never
sources or evaluates it. It ignores inherited environment values for these
options. An absent/empty proxy preserves the existing direct LAN route. Only
the explicit `PIN_CERTIFICATE=1` enables address-independent certificate trust.

Configure the existing private `pocket-tailscale` daemon to include
`--outbound-http-proxy-listen=127.0.0.1:1055` while retaining its userspace tunnel,
private state/socket, client-logging-disabled settings and manual-update policy.
Do not launch a second daemon or a second KVM controller. The flag was applied
to the existing phone daemon on 2026-11-15 and its loopback listener verified.
Phone sign-in is complete: Running/online, with its identity and IP retained
after a service restart. As noted at the top of this guide, the HD firmware
flash and ESP enrollment subsequently completed on 2026-11-16; route-specific
direct/DERP timing, mobile-data coverage and long-soak remote acceptance remain
open. The PC checkout retains the setup records in `specs/pocket-tailnet/setup-20261115.md`
and `specs/pocket-tailnet/phone-setup-20261116.md`.

**Android localhost proxy exposure:** on Android, `127.0.0.1:1055` is an
unauthenticated loopback TCP listener reachable by other local apps with network
permission, not isolated to the Termux UID. TLS verification and bearer
authentication still protect the ESP endpoint, but keep the Tailscale access
policy narrow (phone IPv4 -> ESP TCP 443 only) so local apps cannot use the
proxy to reach unrelated tailnet services.
[Tailscale userspace networking](https://tailscale.com/docs/concepts/userspace-networking)
documents the HTTP proxy option.

## ESP configuration

The optional `esp32s3_capture_tailnet` profile starts its embedded client only
when `WK_TAILNET_CONTROLLER_IP` names the phone's Tailscale IPv4 address. It
accepts that controller's TCP traffic to the ESP's tailnet IPv4 on port 443,
subject to the current Tailscale access policy and the existing HTTPS bearer
and session checks. IPv6, fragments and other tunnel ports are refused. OTA
remains local-only. A LAN using 100.64.0.0/10 conflicts with the embedded tunnel
route and is unsupported for this profile.

For the operator's tested D7 dongle, use the separate `esp32s3_capture_tailnet_hd`
profile. It preserves the existing 1920x1080 mode, USB10/raster2 timing, MPS700
and USB FIFO settings while adding the same Tailscale guards. The original
`esp32s3_capture_tailnet` remains the standard 640x480 profile; it is not the
upgrade candidate for this HD setup. `_check` variants contain synthetic
credentials and must never be flashed.

The combined HD profile omits the 2 MB raw packet trace buffer/copy and the
`/d7-trace` endpoint. It retains the USB callback wrapper and error counters.
`/d7-mode` remains available on the LAN with authentication, and returns 403
over the tailnet before any mode change. OTA also remains local-only.

VGA warm-up frames are retained internally so D7 negotiation can start. `/frame`
and `/frames` return 503 until the HD loop is active, no mode change is pending,
and actual JPEG geometry matches the selected HD mode. `video.hd_available`
reports this separately from publication health; `streaming` also requires a
fresh frame. Width/height remain actual dimensions, and freshness/epoch checks
are unchanged. A failed restore cannot become usable merely because the hook
may still be installed. An explicit LAN mode selection can choose 1280x720;
there is no silent VGA fallback or automatic mode retry.

Tailnet status also reports byte-addressable internal heap free space and its
per-region low-watermark sum (`heap_internal_free`, `heap_internal_min`), so
the coexistence test can distinguish internal pressure from free PSRAM. These
are diagnostics, not proof of adequate runtime memory. See the
[ESP-IDF heap API](https://docs.espressif.com/projects/esp-idf/en/v5.5.3/esp32s3/api-reference/system/mem_alloc.html).

Real HD over direct and relayed Tailscale still requires hardware acceptance.
Display sleep or capture loss can leave D7 in a fallback that needs LAN mode
selection or a physical restart; remote maintenance has not been enabled.

Use a one-off, pre-authorized tagged enrollment key provisioned locally. The
preferred transient NVS entry is `pk_tailnet/auth_key`; after enrollment it is
erased and the RAM copy is cleared, while the persistent node identity remains.
A compiled `WK_TAILNET_AUTH_KEY` is an alternative only for initial enrollment:
clearing the RAM copy does not erase that literal from the firmware image.
Keep credentials out of chat, source control and build output.

DERP certificates require a valid date. The ESP obtains time from Tailscale's
authenticated control connection; it does not add an external time provider.
Without valid time or current access policy, remote access stays blocked. Loss
of tunnel authority cancels the remote session and requires a fresh explicit
connection; a later reconnect does not resume or replay input. Local sessions
are not cancelled merely because the tunnel loses authority.

The November 16 recovery source update also invalidates a tailnet control session
when its running sequence loses the existing 2.5-second renewal lease. Retained
results remain readable; new input needs an explicit connect. Idle phone
data-path loss is not detected by that sequence lease. See the
[recovery findings](research/pocket-direct-internet-20261115.md#recovery-findings-and-acceptance-gap).
The PC checkout contains `specs/pocket-tailnet/recovery-20261116.md` and a synthetic
policy example at `docs/examples/pocket-tailnet-policy.json`.

A compiled static IPv4 profile also needs an explicit `WK_DNS` resolver; DHCP is
stopped on that path and cannot supply DNS. The default is empty, preserving
existing profiles. Provision only the intended resolver locally; there is no
automatic gateway inference or public DNS fallback. The static path writes that
resolver to all three lwIP DNS slots. A DNS configuration failure preserves LAN
access for recovery. DHCP setup is unchanged: a later lease without DNS can keep
the previous resolver, and a lease with one server can leave it in the backup
and fallback slots. Reprovision when moving between networks where that matters.

The `tailnet` status object includes numeric startup diagnostics: `stage` is
0 disabled, 1 initialization failed, 2 waiting for station/start, 3 start failed,
or 4 started. `start_error` is the ESP error from the start call; `state` is the
last MicroLink callback state (-1 before any callback, 2 connecting, 3 registering,
4 connected, 5 reconnecting, 6 error). `dns` reports a nonzero IPv4 main resolver,
and `dns_error` the last explicit configuration result. They expose no resolver
address or credential and do not change packet admission. DNS presence alone
does not prove resolution or Tailscale connectivity.

The client is limited to four active WireGuard peers, sixteen policy peers and
128 KB each for its control/JSON buffers. Keep the tailnet policy narrow. These
limits and the existing two HTTPS sockets still require a real capture and
network soak test; a successful compile does not prove runtime headroom.

## Acceptance still required

The November 23 matched replay established that the same engine code ran on Windows and Termux.
Reaching the Redmi for that replay did not exercise the ESP tailnet route. For direct-tailnet
acceptance, record the selected transport and the results from the named peer and the physical
boards. [Hardware acceptance](hardware-acceptance.md)

1. Check the recorded source/build verification in `specs/pocket-tailnet/` in
   the development checkout. The check image uses fake credentials, and is not
   a deployment image.
2. Provision the ESP node and permitted controller locally, without displaying
   enrollment credentials. Review the concrete image before operator flashing.
3. Reach its HTTPS status and a fresh frame from the phone on a different network.
   Record route, payload size and frame age. Tests using a loopback TLS server
   do not prove DERP throughput or real cellular latency.
4. Verify rejected peers, policy/tunnel loss, cancellation, physical release and
   fresh-session requirements; never replay uncertain input after reconnecting.
5. Measure USB capture, memory and Wi-Fi behavior during an extended run. Keep a
   known-good image and the existing local recovery route available.

WireGuard/HTTPS protect transport content. Tailscale receives network/account
metadata; cloud models receive the content explicitly sent to them. This upgrade
does not establish encrypted ESP flash or zero provider retention.
