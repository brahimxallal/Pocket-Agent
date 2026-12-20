# Pocket tailnet endpoint (optional ESP32-S3 firmware slice)

The endpoint is an optional device capability. The [operator guide](../../docs/pocket-tailnet.md) describes its configuration. The [November 17 readiness record](readiness-20261117.md) distinguishes observed remote use from route-specific performance and outstanding physical checks.

Date: 2026-11-15. Lead: Codex t7g. Firmware implementer: Claude Opus 5.5.
Authoritative brief: `herdr-work/localkvm/tasks/pocket-tailnet-implementation-20261115.txt`.
The operator selected this architecture after the research in
`docs/research/pocket-direct-internet-20261115.md`: the ESP32-S3 itself joins
his existing Tailscale network. No VPS, relay box or extra gateway.

```text
phone (Termux, userspace tailscaled, explicit proxy) -> Tailscale (Noise control, DERP/direct WireGuard)
  -> ESP32-S3 WireGuard netif -> existing HTTPS KVM server (bearer + pinned certificate) -> Pro Micro
```

This slice is the firmware part only. Phone transport, docs, provisioning UI
and live acceptance are owned by root. Source claims are not hardware acceptance.

## Requirements (from the brief, numbered as there)

1. **Separate build.** The LAN/default image and `esp32s3_capture_check` are
   unchanged and contain no MicroLink code. New `esp32s3_capture_tailnet` (private
   evaluation) and `esp32s3_capture_tailnet_check` (fake credentials) profiles.
   The existing HTTPS server is reached over the WireGuard netif; bearer and the
   phone's certificate validation still apply. No plaintext relay, port forward,
   exit node, subnet route, DNS takeover, PeerAPI, config web server, cellular
   stack, telemetry/logtail, custom coordinator, insecure certificate override
   or fallback. Approved Tailscale coordination (pinned Noise key) and DERP
   (verified TLS) only. Unconfigured means off.
2. **Inbound guard.** Over the tunnel only TCP from one configured controller
   tailnet IPv4 to the local tailnet IPv4 on port 443 is accepted, after the
   library's PacketFilter and peer-key/IP ownership checks (`ml_policy_rx`).
   Fragments, IPv6, ICMP, other ports/sources/destinations and anything arriving
   while authority is not fresh are dropped. A LAN/WAN packet addressed to the
   tailnet IPv4 (lwIP weak-host acceptance) is dropped. Bearer and session
   checks are unchanged and independent.
3. **Loss revokes.** Tunnel, policy or controller-permission loss revokes a
   control session created over the tailnet: cancel the sequence, best-effort
   RELEASE, advance the control epoch, require explicit connect. Reconnection
   restores nothing. LAN sessions are unaffected by tunnel events. One owner,
   one session; no LAN/tailnet competing owners.
4. **Maintenance stays local.** `/ota` (and D7 trial routes) refuse tailnet
   requests. Provisioning is operator-only and local (private header or NVS).
   No compiled reusable key is required once the persisted identity exists; a
   transient NVS auth key is erased after enrollment without touching the
   WireGuard identity.
5. **No leaks, bounded resources.** Third-party log output is compiled out.
   Explicit peer/socket/buffer limits. Frame freshness bounds stay 750/3000 ms.

## Operator inputs (root provisions later)

| Input | Where | Secret |
| --- | --- | --- |
| Tailscale auth key, one-off, pre-authorized, tagged | NVS `pk_tailnet/auth_key` (erased after enrollment) or `WK_TAILNET_AUTH_KEY` in ignored `settings.local.h` | yes |
| Controller tailnet IPv4 (the phone node) | `WK_TAILNET_CONTROLLER_IP` in `settings.local.h` | private |
| Device hostname on the tailnet | `WK_TAILNET_HOSTNAME` (default `pocket-agent`) | no |
| Existing certificate/token | unchanged `WK_CERT`/`WK_KEY`/`WK_TOKEN`; phone pins the certificate because the tailnet IP does not match its name | yes |

Tailnet ACL expected by the operator: grant only the controller node TCP 443 on
the Pocket node, so at most 16 peers are visible (library bound) and the
PacketFilter permits exactly the intended flow. The firmware enforces its own
narrower rule regardless of the ACL.

## Out of scope

Phone transport, user-facing provisioning, flashing, OTA, enrollment, live
measurement, flash encryption/eFuses, partition changes, ownership redesign,
two-TLS-slot redesign, any provider other than Tailscale.
