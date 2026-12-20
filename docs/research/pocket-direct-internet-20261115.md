# Direct internet access from Pocket: research and privacy boundaries

On November 16, the controller reached the enrolled ESP over authenticated HTTPS through Tailscale. The tailnet guide records that result and the open outside-LAN acceptance test. The relay alternative below explains the earlier trade-off. [Pocket tailnet](../pocket-tailnet.md) · [Phone controller](../phone-controller.md)

Research date: 2026-11-15. This is a source audit and design assessment, not an
installed remote-access feature or a completed security audit. No credentials,
runtime settings, screens, target input or firmware binaries were inspected.

## Requirement

Later decision, same date: the operator explicitly selected a direct ESP Tailscale
client and requested implementation by Opus 5.5 xhigh. The relay proposal below
is retained as review history, not the current plan. The new candidate and scope
are recorded under "Expanded fork survey" at the end of this report.

The operator wants the ESP32-S3 to reach a travelling Redmi controller over the internet,
without another physical gateway beside the target and without installing an app
on the target. Pocket still needs power and an existing internet-connected Wi-Fi
network. He requests current primary-source research and an Opus 5.5 xhigh design
review before completing the feature. Confidentiality remains the first priority.

## Verified privacy boundaries

- The current Python device transport rejects non-HTTPS origins and uses a
  validating SSL context with the device trust anchor. The explicit pin mode
  disables hostname matching but retains certificate verification. See
  `wireless_kvm/bridge.py:70`. ESP firmware runs the matching HTTPS server with
  bearer authentication. This establishes the code's network security contract;
  it is not a fresh live-device acceptance test.
- Jev's default endpoint uses HTTPS and normal certificate validation in
  `agent_kit/jev.py`. Jev receives the content submitted for inference. Its
  [privacy policy](https://typesafe.ai/legal/privacy-policy) promises not to train
  on inputs but permits retention without a fixed general duration. Transport
  encryption does not make inference content inaccessible to the provider.
- The official Tailscale client encrypts device traffic with WireGuard, including
  when a DERP server relays packets. Tailscale still receives network/account
  metadata and coordination logs. Client logging opt-out does not remove those
  server-side records. Sources: [security](https://tailscale.com/security) and
  [privacy policy](https://tailscale.com/legal/privacy-policy).
- Codex/Claude process content supplied to them under the standing project
  approval. Training opt-out is not proof of zero retention. No new provider or
  data route is authorized merely by this research.
- Application-level encryption of every local file, ESP flash encryption,
  secure boot and physical-extraction resistance are not established. This audit
  did not read credentials, interrogate eFuses or inspect runtime settings.
- The current ESP firmware has no installed internet tunnel. An independent
  Tailscale-compatible implementation does not inherit the official client's
  audits or security guarantees.

## Repository discovery scope

Narrow scope: ESP-IDF-compatible embedded Tailscale/WireGuard implementations and
the source of the previously identified ESP32-S3 router. Metadata retrieved from
GitHub's public API on 2026-11-15; sorted by stars descending. Popularity is not a
security, suitability or performance assessment. This is not an exhaustive survey.

| Repository | Stars | Role / license evidence |
| --- | ---: | --- |
| [CamM2325/microlink](https://github.com/CamM2325/microlink) | 455 | Original embedded Tailscale client; root license says MIT with bundled-code notices; no security guarantee |
| [trombik/esp_wireguard](https://github.com/trombik/esp_wireguard) | 271 | ESP-IDF WireGuard implementation; complete license/dependency audit outstanding |
| [Csontikka/esp32-tailscale-subnet-router](https://github.com/Csontikka/esp32-tailscale-subnet-router) | 56 | Router integration, MIT; reference evidence only, not a replacement for Pocket firmware |
| [esphome-libs/wireguard](https://github.com/esphome-libs/wireguard) | 30 | Maintained WireGuard fork; complete license/dependency audit outstanding |
| [Csontikka/microlink](https://github.com/Csontikka/microlink) | 4 | More recent integration fixes; same root MIT license and bundled-code notices |

Selected public source snapshots are retained outside the live project under
`herdr-work/localkvm/research/internet-source-audit-20261115`. No downloaded code
has been executed or integrated. Pins inspected:

- Original MicroLink: `216da3300f0493b0860247d43f7af5ce29df63a5`.
- MicroLink fork: `a85e8c42ee2ed3223f8c3bd3766fc37af1985384`.
- ESPHome WireGuard metadata pin: `9b7660fed27151abdcbf32b43861044cf4a32497`;
  its implementation has not yet been audited here.

## Findings from actual source

1. Original MicroLink's `components/microlink/src/ml_derp.c:724` selects
   `MBEDTLS_SSL_VERIFY_NONE`. This leaves the outer relay TLS session without
   authenticated server identity; it does not by itself decrypt the inner
   WireGuard payload. It is unsuitable as an unreviewed production dependency.
2. The fork's `ml_derp.c:913` requires certificate verification and attaches the
   ESP CA bundle, but `:921` still permits disabling verification based on
   `DERPMap.InsecureForTests`. A production integration must reject this option.
3. The fork's `ml_coord.c:178` documents a pinned Noise server public key for
   the default Tailscale coordinator. Its port-80 transport must not be described
   as plaintext payload merely because it uses HTTP: Noise supplies encryption.
   Custom coordinator bootstrap supports a separate unauthenticated HTTP key
   fetch; that mode must not be imported into the proposed production profile.
4. The reviewed coordinator and peer-manager files do not implement a
   `PacketFilter` parser. Peer-list removal handling alone does not demonstrate
   enforcement of every tailnet port/protocol rule. Full receive-path and ACL
   verification remains required; the source sample is not a complete audit.
5. The library component includes optional configuration-server and cellular
   code. A small endpoint integration must not automatically import or activate
   the router's web UI, telemetry, exit-node/NAT features or configuration routes.
6. Informational/debug logs contain network identity and response fragments.
   Inspect and minimize logging before use; this audit has not established that
   all paths are free from confidential output.

## Performance gate

Pocket's actual returned-frame upper-age limit remains 750 ms; its processed
source-age limit remains 3000 ms. They must not be relaxed to make a tunnel pass.
The prior repair measurement used a 226,788-byte JPEG. Payload transfer alone
requires at least 2.419 Mbit/s to fit 750 ms with **zero** capture age, RTT, TLS or
processing overhead. Real required throughput is higher.

The router author reports approximately 0.3-1.4 Mbit/s for its routing paths.
Those are author claims about a different workload, not measurements of a Pocket
endpoint. They flag a risk but cannot establish that an embedded endpoint will
fail. Benchmark direct and DERP paths with one fixed synthetic frame, then a
separately authorized saved real frame. Record p50/p95, total age, packet loss,
CPU/internal heap/PSRAM, capture health and prolonged stability.

## Candidate architectures

| Option | Infrastructure | Evidence and unresolved work |
| --- | --- | --- |
| Embedded Tailscale endpoint | Existing approved Tailscale coordination/relays | No extra local box; independent client needs security fixes, dependency audit, IDF build, memory and frame-latency acceptance |
| Embedded WireGuard | A reachable internet endpoint under operator control | Smaller protocol scope, but plain WireGuard alone does not supply Tailscale-style discovery/relay; endpoint ownership and data-route terms unresolved |
| Outbound byte tunnel | An internet relay reached by both phone and ESP | Espressif supports TLS WebSockets; preserve an inner ESP-to-phone TLS session so relay cannot read screen/input contents; multiplexing, reconnection and hosting remain work |

[Espressif's WebSocket client](https://docs.espressif.com/projects/esp-protocols/esp_websocket_client/docs/latest/index.html)
supports TLS, but its documentation says certificate verification is not required
without the appropriate trust configuration. WSS alone is not sufficient evidence
of authenticated end-to-end privacy. A relay terminating the only TLS layer would
see the plaintext, so it would not meet the intended content-privacy design.

The existing Termux Tailscale daemon runs in userspace. Ordinary Python
`http.client` traffic does not automatically use its tunnel. Any Tailscale design
also needs explicit proxy-aware phone transport, while retaining device TLS and
existing cancellation/unknown-outcome semantics. See
[userspace networking](https://tailscale.com/docs/concepts/userspace-networking).

## Independent review and lead assessment

Claude Code's live header confirmed **Opus 5.5 with xhigh effort**. Herdr task t81
completed a read-only architecture/security review. Full report retained at
`herdr-work/localkvm/research/pocket-internet-opus-review-20261115.txt`.

The reviewer rejects the inspected MicroLink versions for production and proposes
an outbound WSS byte relay with retained inner device HTTPS as the next design
candidate. The lead agrees that this is the stronger candidate to investigate;
it has not passed a build, benchmark or acceptance test.

Additional findings independently checked by the lead:

- The fork's `include/ml_config_httpd.h:240` returns `true` from the peer allowlist
  stub when its configuration server is disabled. Disabling that server is
  therefore insufficient to supply a restrictive device-side packet policy.
- `sdkconfig.defaults:20-21` sets the TCP send buffer and receive window to 32768.
  A window/RTT calculation indicates a throughput risk on a long path. It is a
  simplified model, not a WAN benchmark or proof that every option will fail.
- The current HTTPS server has two sockets with LRU eviction. A tunnel must not
  introduce another competing controller or let a contender evict its owner.
- The firmware's OTA handler uses the same bearer authentication as ordinary
  device access. A remote transport needs an explicit maintenance boundary;
  exposing every existing HTTPS route without review is not acceptable.

Corrections/limits to the independent report:

- Unknown flash-encryption/eFuse state does **not** prove that a flash dump will
  reveal credentials. The risk is conditional; actual device protection was not
  inspected. No irreversible eFuse operation is part of this task.
- One successful LAN frame is not a latency distribution. USB packet-size
  calculations do not establish actual selected-frame age. The report's
  predicted relay timings and suggested 650 ms design margin are provisional,
  not measured acceptance results or existing product requirements.
- PacketFilter absence in selected source, plus the verified allow-all stub,
  justifies a production hold. It is not a full audit of every dependency.

## Concrete proposed path and acceptance work

The proposed path is phone -> existing private Tailscale network -> relay ->
ESP-originated WSS connection -> ESP HTTPS endpoint. The inner HTTPS session is
between phone and ESP; the relay transports ciphertext. Use a reviewed, pinned
Espressif TLS/WebSocket client, explicit certificate validation, a separate
revocable relay credential, bounded buffers and only the two required streams.
Do not replace device TLS with trust in the relay or with an unauthenticated
WebSocket. No cryptographic protocol needs to be invented.

Implementation must establish, in order:

1. A synthetic transport/latency feasibility test, including memory pressure with
   capture and two inner TLS sessions. All current freshness bounds remain.
2. A firmware remote-maintenance boundary, deterministic single ownership and
   tunnel-loss cancellation/release. Reconnection must not resume input or replay
   an uncertain action. HTTP setup, debug, NAT and router features stay outside
   the tunnel's surface.
3. A minimal relay with authenticated endpoints and no payload logging. Negative
   tests must reject untrusted identities, malformed framing and stale sessions.
4. Explicit phone proxy transport retaining the device trust anchor, cancellation
   and existing deduplication semantics. A userspace daemon is not a system VPN.
5. A reproducible IDF 5.5.3 build, relevant Python/native tests and independent
   code review, followed by separately approved flashing and live acceptance.
6. Direct measurements from different networks: fixed-frame latency/age, refusal
   rate, loss/reconnection, contention, physical Pause and prolonged stability.
   A failed bound must produce a refusal, never silent relaxation of a safeguard.

The hosting provider/region and a usable endpoint have not been selected or
approved. Prior Tailscale approval does not authorize a different hosting
provider; establish its terms and the precise metadata/ciphertext route first.
Prototype work can remain local with fake endpoints until that decision.

## Status

Initial research and independent assessment are complete. Implementation,
hardware feasibility and deployment remain open. Only research/documentation
changed; documentation whitespace, link existence and the bandwidth calculation
were checked. No runtime suite was rerun for this documentation-only work.
No firmware/phone configuration, paid server or external data route activated.

## Expanded fork survey and selected implementation

Retrieved 2026-11-15, after the operator selected direct embedded Tailscale.
Scope: MicroLink descendants discovered through generic public GitHub and
Espressif registry searches, with ESP32-S3, IDF 5.5 compatibility, certificate
verification and receive-policy enforcement as selection criteria. Current
GitHub API star counts, descending (ties are not suitability rankings):

| Repository | Stars | Finding |
| --- | ---: | --- |
| [CamM2325/microlink](https://github.com/CamM2325/microlink) | 455 | Original source findings above still apply to its audited pin |
| [Csontikka/esp32-tailscale-subnet-router](https://github.com/Csontikka/esp32-tailscale-subnet-router) | 56 | Router reference, not our minimal endpoint or a node throughput benchmark |
| [Asimmimx/tailtiny](https://github.com/Asimmimx/tailtiny) | 6 | Renamed client with host tests; screened, not selected/audited fully |
| [Csontikka/microlink](https://github.com/Csontikka/microlink) | 4 | Earlier audited fork; security gaps above |
| [fugo101/microlink](https://github.com/fugo101/microlink) | 4 | Registry version requires IDF 6.x; would force an unrelated SDK migration |
| [Mattboxx/microlink](https://github.com/Mattboxx/microlink) | 2 | Selected for optional private evaluation, with explicit local restrictions |

Mattboxx pin: `4436a3e12aafe9012e65a032767d05cec5942f68`. Its source adds
`ml_policy.c` for bounded PacketFilter/PacketFilters evaluation, peer-key/IP
ownership and fragment/flow tracking. `ml_coord.c` applies policy from control
maps; `ml_wg_mgr.c` reconciles peers. `ml_derp.c` requires certificate validation.
These are materially different from the older pins in the initial review.
The control-loss default is KEEP: Pocket must explicitly choose STRICT and
revoke remote control when authority is lost. All receive paths and integration
races still require review and tests; a parser's presence is not a full audit.

The selected fork's [NOTICE](https://github.com/Mattboxx/microlink/blob/4436a3e12aafe9012e65a032767d05cec5942f68/NOTICE.md)
licenses the modified distribution GPL-3.0-only, with an
[ESP-IDF linking permission](https://github.com/Mattboxx/microlink/blob/4436a3e12aafe9012e65a032767d05cec5942f68/LICENSE-EXCEPTION.md).
Preserve MIT/BSD notices for the original components. Do not describe this pin
as MIT-only, change the project license, or infer that public distribution of a
combined firmware image has been cleared. No image has been published.

The implementation contract is an optional endpoint on IDF 5.5.3: no subnet
routing, exit node, config HTTP server, peer API, cellular stack, custom
coordinator or insecure certificate override. Retain device HTTPS and bearer
authentication inside WireGuard; restrict ingress to the configured controller
and local HTTPS destination, additionally to upstream policy. Tunnel/policy loss
must cancel remote control and require a new session. Remote OTA is denied by
default. LAN/default firmware, capture freshness and input deduplication stay.

The independent Opus 5.5 xhigh implementer runs through Claude Code/Anthropic,
the already approved project route. Its prompt pins source, files, privacy,
test-first workflow, fake-credential build profiles and hardware acceptance.
The lead independently implements and reviews the phone HTTP CONNECT path.
See [operator transport notes](../pocket-tailnet.md) and
`specs/pocket-tailnet/` for implementation status, not the historical relay plan.

## Remote operation review on 2026-11-16

The operator confirms more than 30 minutes of problem-free Pocket Agent operation
with the phone and ESP on two different Wi-Fi networks, answering the
outside-LAN question. Record this as successful operator-reported remote use.
The route (direct or DERP), frame-age distribution and hours-long behavior
were not measured by that report. The earlier blanket pending-remote-test
wording is superseded; route-specific acceptance remains open.

Codex inspected local source and current primary web sources, then requested
one read-only Claude Code Opus 5.5/xhigh review through Herdr. Claude agreed
with keeping the existing stack and identified the distinct failure paths
below. No account policy, phone configuration, firmware or service was changed.

### Technology decision

| Option | Assessment |
| --- | --- |
| Existing Tailscale coordinator, pinned MicroLink and pinned HTTPS inside WireGuard | Selected. Already deployed and now has user-reported remote success. Preserve direct UDP with the existing DERP fallback, bearer authentication and certificate validation. |
| Tailscale peer relay | Not suitable for the deployed ESP client. The pinned component has direct/DERP support but no peer-relay implementation was found. The official feature requires compatible clients and a supported relay host; Android cannot host that relay. |
| Custom DERP server | Defer. Adds maintained infrastructure, a new deployment/data-route decision and embedded-client compatibility checks. Reconsider only if measured DERP performance fails the existing capture limits. |

The first choice is an engineering recommendation based on this deployment,
not a claim that it is universally fastest. Tailscale documents direct/relay
selection and the additional requirements of
[peer relays](https://tailscale.com/docs/features/peer-relay).
Its [DERP reference](https://tailscale.com/docs/reference/derp-servers)
describes the maintenance costs and limitations of custom relays.
Keep the deployed dependency pin; this review does not justify an SDK upgrade,
replacement VPN, new gateway or reflash.

Public repository refresh, retrieved 2026-11-16. Scope: the three MicroLink
repositories in the deployed dependency's lineage, ranked by GitHub page stars
descending; this is not a new exhaustive fork audit:

| Repository | Stars | Relevance |
| --- | ---: | --- |
| [CamM2325/microlink](https://github.com/CamM2325/microlink) | 455 | Original lineage |
| [Csontikka/microlink](https://github.com/Csontikka/microlink) | 4 | Intermediate fork |
| [Mattboxx/microlink](https://github.com/Mattboxx/microlink) | 2 | Deployed pinned fork with local restrictions |

Popularity does not establish security or suitability. The pin's GPL-3.0-only
plus ESP-IDF linking permission and existing notices remain as recorded above.

### Access policy

Use Tailscale **Grants**, with host aliases mapping to the verified controller
and ESP /32 addresses, and allow only controller -> ESP TCP 443. Keep the
firmware's independent controller-address, peer-key/IP and port checks.
[Grants are additive](https://tailscale.com/docs/reference/syntax/grants):
a narrow rule does not override an overlapping broad grant or legacy ACL.
Inspect the current policy before preparing its exact change, preserve other
required flows, and remove or narrow only the overlapping permissions.
No current account state was read in this review.

Use built-in [policy tests](https://tailscale.com/docs/reference/syntax/policy-file#tests)
to assert phone -> ESP:443 allowed, another specifically identified node ->
ESP:443 denied, and phone -> ESP:22/80 denied. These are assertions, not deny
firewall rules. Account validation must pass before saving. Test the firmware
restriction separately if the existing policy already lets a test peer reach
the ESP; do not broaden policy merely to make a negative test possible.

### Recovery findings and acceptance gap

- **Coordinator/policy loss:** `tailnet.cpp` disarms on non-connected state,
  policy suspension or loss of fresh authority. `main.cpp` then cancels the
  sequence, attempts release and invalidates the bound session. Changing only
  the MicroLink STRICT setting would not remove the wrapper's freshness checks.
- **Phone data-path loss:** it need not change coordinator state. The existing
  sequence lease expires after 2500ms without renewal (`sequence.h:11`), and
  Pro Micro releases held input after 1500ms without new input
  (`firmware/promicro_hid/src/main.cpp:34,68`). These are different clocks and
  are not a measured end-to-end physical-release deadline. The host also
  disconnects on uncertain sequence transport; inputs are not replayed.
- **Unresolved requirement:** phone-only loss does not itself advance the
  firmware session epoch. Thus H04's stronger requirement for epoch change
  and explicit reconnect on every lost link is not established by the current
  implementation. Keep H04 open; do not silently redefine it as passing.
  Whether to add a session-wide lease needs an explicit design covering idle
  periods, slow OCR, ownership and reconnection before changing firmware.

The stricter coordinator-loss behavior is a potential availability tradeoff,
not a diagnosed cause of failure in the successful run. Official Tailscale can
retain established data paths and cached policy during a coordinator outage;
the local wrapper intentionally requires fresh authority.
[Official outage behavior](https://tailscale.com/docs/reference/coordination-server-down).

### Smallest next checks

1. During ordinary use, classify the phone's active route from Tailscale status
   and traffic counters. Record direct/relay, region and numeric timing only.
   A populated Relay field on an idle peer does not prove relayed data traffic.
   The ESP need not be reflashed for this check.
   [Connection diagnosis](https://tailscale.com/docs/reference/connection-types).
2. Inspect the account's actual rules and node expiry metadata; preserve a local
   rollback before an exact policy edit. Default expiry is not evidence of the
   active setting. [Key-expiry controls](https://tailscale.com/docs/features/access-control/key-expiry).
3. In an agreed idle window, verify firmware and account-policy rejection as
   separate layers; apply only the reviewed policy change with its assertions.
4. Separately exercise authority revocation and phone-path interruption on a
   harmless target. Verify release, no replay and reconnect behavior, retaining
   the unresolved firmware-epoch distinction above. A source test does not
   demonstrate physical HID release.
5. If longer reliability evidence is wanted, use a finite numeric-only run
   covering capture age/failures, heap minima, boots, session revocations and
   socket acceptance. Preserve one controller and stop on pause or errors.
   No such background run was started for this review.

### Verification in this review

On 2026-11-16, Python 3.14 with synthetic devices and native C++ fixtures:

- `test_wireless_tailnet_native.py`, `test_wireless_tailnet_source.py`,
  `test_tailnet_capture_phase.py`, `test_wireless_tailnet_proxy.py`:
  **87 passed in 9.09s**.
- `test_wireless_sequence_native.py`, `test_wireless_promicro_native.py`,
  `test_wireless_sequence.py`: **191 passed in 5.00s**.

The first sandboxed run hit a Windows temporary-directory permission error;
the successful runs used approved execution with fresh isolated temporary
directories. These 278 passing tests verify software behavior, not current
account settings, a particular internet route or physical hardware acceptance.

## Comparison scope and readiness verdict (2026-11-16)

The operator asked whether the deployed system is the best. Current evidence supports
a working system tailored to the existing phone, ESP32-S3, Pro Micro and capture
hardware. It does not establish first place in performance, reliability,
security, price or usability. The November 16 recovery image deployment is recorded in the Windows checkout
at `specs/pocket-tailnet/recovery-flash-20261116.md`. The [packaged tailnet guide](../pocket-tailnet.md) covers that connection.

Research scope: three established open-source hardware KVM projects, their
official GitHub pages and vendor documentation, retrieved 2026-11-16. This is
not an exhaustive survey of every KVM, ESP32 project or AI agent. The following
order is descending by GitHub's displayed, rounded star counts. Stars measure
popularity, not suitability or technical quality. Repository license labels
are recorded separately from hardware requirements; they are not a conclusion
about licensing of an integrated or redistributed system.

| Repository | Displayed stars | Repository license | Deployment distinction |
| --- | ---: | --- | --- |
| [PiKVM](https://github.com/pikvm/pikvm) | 10.5k | GPL-3.0 | Raspberry Pi based KVM hardware |
| [NanoKVM](https://github.com/sipeed/NanoKVM) | 6.6k | GPL-3.0 | Dedicated RISC-V KVM hardware |
| [JetKVM](https://github.com/jetkvm/kvm) | 5.4k | GPL-2.0 | Dedicated supported KVM hardware; full-size model uses RV1106G3 |

The current [JetKVM product page](https://jetkvm.com/jetkvm) advertises hardware
1080p60 encoding. Its [Mini](https://jetkvm.com/jetkvm-mini) advertises ESP32-P4X
hardware H.264 at 1080p30 or 720p60. These are vendor specifications, not our
independent measurements, and use different hardware from the existing S3.
[PiKVM's official guide](https://docs.pikvm.org/v4/) documents remote power/reset,
BIOS access and OS installation through virtual media. Therefore neither 1080p
resolution nor remote hardware control alone establishes a unique advantage.

Our demonstrated fit is the operator's existing hardware and phone-driven agent
workflow, successful reported cross-network operation, and reviewed control
safeguards. No claim of superior agent accuracy, lowest power, unique MCP
support or stronger security than these projects has been established.

Recommendation: retain the current architecture while measuring action-to-
confirmed-screen latency, task completion rate and recovery/long-run reliability
under stated networks and workloads. The 316 passing software tests and healthy
postflash status are useful evidence; they do not replace physical disconnect
acceptance, active policy checks or hours-long operation. Comparative superiority
would additionally need the same workloads and metrics on comparison hardware.
