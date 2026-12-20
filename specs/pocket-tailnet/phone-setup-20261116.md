# Phone tailnet setup and capture verification

Read the final installed-route result before the exploratory measurements below. The [November 17 readiness record](readiness-20261117.md) adds the later remote-session evidence. The [current guide](../../docs/pocket-tailnet.md) documents how route and trust configuration are interpreted.

## Current result

The installed phone controller now uses pinned HTTPS through its existing
Tailscale proxy to the ESP. Native read-only acceptance passed 20/20 engine
frames and 3/3 fresh screenshots at 1920x1080, with every existing freshness
check retained. The earlier blocker and LAN-only configuration described below
are historical. The later operator report below confirms remote use across two
Wi-Fi networks. Route-specific direct/DERP measurements, mobile-data coverage
and hours-long acceptance remain open.

Later restart/other-Wi-Fi attempt failed at metadata preflight. This was traced
to the overly strict65ms selection target and corrected in source53d5f64;
the phone update is installed and20/20 native frames plus3/3 fresh screenshots
pass again on the original Wi-Fi. See the [remote correction and measured
acceptance](remote-phase-fix-20261116.md). Later on 2026-11-16, the operator confirmed
more than 30 minutes of problem-free agent operation across two Wi-Fi networks.
The operator retest succeeded; direct/DERP identification, measured route-specific
timing and hours-long acceptance remain open.

The operator supplied wireless debugging192.168.100.29:42067 after the successful HD
flash/enrollment. ADB connected. Phone-local programs read required configuration
and load device credentials internally; only allowlisted metadata is emitted.
No credential, image or raw runtime configuration was displayed or exported.

## Verified phone state

- Tailscale Running/online, controller IPv4 100.64.0.11; one ESP peer
  `pocket-agent`, IPv4 100.64.0.12, online.
- Existing userspace HTTP CONNECT proxy127.0.0.1:1055 listens. Installed bridge
  supports explicit proxy and certificate pinning. No native controller running.
- Existing operator launcher is stdio, proxy absent and pinning disabled. It
  still selects the working LAN route. It has NOT been changed yet.
- Authenticated HTTPS status through the proxy succeeds with the existing
  device certificate trusted explicitly. ESP reports all tailnet readiness
  flags true, HD1920x1080, controller inactive, kill false. No Resume/input.
- After these requests the peer is active with CurAddr present (direct route);
  its Relay field also says fra, which alone is not evidence of relay use.

## Measured blocker before switching the active route

All video TLS preparation is excluded from frame request timing. Three frames
were decoded locally per route; each158257 bytes at1920x1080. Images remained
in phone memory and were not saved/exported. Consecutive real frames were used;
this is a transport check, not a Jev benchmark.

| Route | Frame fetch ms | Headers ms | Body ms | Age upper bound ms |
| --- | --- | --- | --- | --- |
| LAN |329.97 /328.60 /332.18 |110.73 /112.65 /111.24 |219.24 /215.96 /220.94 |535.97 /519.60 /374.18 |
| Tailscale |822.38 /844.08 /847.32 |221.22 /214.63 /224.07 |601.16 /629.45 /623.25 |903.38 /1028.08 /913.32 |

All LAN bounds pass the unchanged750ms limit; all tailnet bounds fail. Initial
tailnet sample also failed3/3 (832–846ms fetch). Applying the existing control
socket options to the diagnostic video socket before each GET did not improve
it (825–847ms fetch, all bounds failed). No production code or configuration
was changed by that experiment. Small warmed status requests take21–37ms on
LAN and32–34ms on tailnet. Source already sets TCP_NODELAY on ESP authenticated
sockets; WG TX copyfree is already enabled. Root cause beyond transport remains
unproven; do not claim packet crypto, queueing or relay as established causes.

Switching the saved route now would make current autonomous capture fail stale,
so the working LAN configuration remains active. Do not raise the freshness
limit, disable TLS/policy checks, or silently reduce resolution. Opus5.5 xhigh
helper t87 is performing a bounded read-only diagnosis/design in wt/map,
`specs/pocket-tailnet/throughput-review-20261116.md` (quota session26%, weekly82%,
paid credits off). No additional source edits/builds/flashes authorized to the
helper. No browser/account-policy changes, new daemon or controller started.

Operator helpers under herdr-work/localkvm/research:
`run_phone_operator_20261116.py`, `phone_tailnet_probe_20261116.py`, and
`phone_esp_tailnet_20261116.py`. The last helper's configure mode is prepared
but has NOT run; it will back up the existing env, change only URL/proxy/pinning,
and validate the real launcher with substituted inert executables.

## Header coalescing experiment

Further phone counters during three HD downloads show 565 direct IPv4 packets
and 521420 bytes received, versus one DERP packet of 92 bytes. The bulk transfer
is direct. Opus's [review](throughput-review-20261116.md) identifies a possible
per-packet overhead, but does not establish a root cause.

The installed ESP-IDF 5.5.3 `httpd_resp_send` sends each additional HTTP header
with four separate calls to the TLS session writer. The frame has seven X-fields
plus Cache-Control. The experiment changes only the successful snapshot path
in WK_TAILNET builds: format all ten response fields in one bounded 640-byte
header, then send that header and the original JPEG using public `httpd_send`.
The API retains the HTTPS send override and SDK request cleanup. Partial sends
advance only by bytes actually sent; zero/errors stop the response. Capture
guards, HD geometry, epochs, authentication, policy and error responses are
unchanged. The default non-tailnet path is unchanged.

Native tests compile actual video.cpp: RED 1 failed/5 passed before the patch,
GREEN 6 passed after it. Coverage includes exact header values and JPEG bytes,
short writes, zero/negative send errors without replay, response boundaries,
largest counters and the unchanged 500ms device freshness threshold. A later
max-counter test initially copied an atomic incorrectly; its type was fixed.
The final full suite passes: **5429 passed, 11 skipped, 260 subtests in 210.29s**.
Ruff is clean. All three synthetic profiles build with zero warnings, 14 artifact
checks each and 103 tracked source hashes verified. Opus diff review finds no
blockers. Hardware benefit is unmeasured; header savings may still leave body
transfer too slow. No claim of usable tailnet capture follows from these tests.

### Header experiment hardware result

Source8b7ff4e applied exactly with `backup-before-tailnet-headers-20261116`;
live27 affected tests pass. All21 private artifact checks pass for image1288784
bytes, SHA256 `936ce47833e2952602a775d8ea849fe0d9ebffe1595b63cf0c5dfc90ed260168`.
One authorized OTA completed in44.078s, boot10b530a3 -> db9ecc7e. Prior firmware
and HD rollback remain saved. The preflight boot differed from the earlier
recorded1ba72b38; the reason for that intervening restart was not observed.

All readiness flags recovered. No input/Resume. Same phone, ~157916-byte1080p
frames, with video TLS already prepared:

| Route | Fetch ms | Headers ms | Body ms | Age upper bound ms |
| --- | --- | --- | --- | --- |
| LAN |244.16 /241.85 /258.42 |23.06 /22.67 /35.33 |221.10 /219.18 /223.09 |285.16 /379.85 /258.42 |
| Tailscale |665.82 /671.40 /665.50 |28.04 /26.62 /28.82 |637.78 /644.78 /636.68 |833.82 /815.40 /806.50 |

Both routes successfully reused the SAME video TLS socket for a status GET
after the three JPEGs, with correct content length, headers and decoded geometry.
Direct receive packets fell from565 to465 per three frames; body timing remained
slow. Header coalescing improves both routes, but tailnet still fails3/3 freshness
checks. It is not sufficient to switch the phone configuration.

### Bounded body-write experiment

Next narrow experiment caps plaintext writes at3600 bytes. This may fit TLS
records in three typical tailnet TCP segments instead of a fourth small segment
for4096-byte records. MSS and segmentation remain inferred, not measured; TCP
still chooses actual segments. JPEG bytes/resolution, TLS buffer sizes, MTU,
freshness, epochs and authorization do not change. Native RED1F/5P -> GREEN6P
checks exact11000-byte payload delivery, bounded writes and partial sends.
The full suite passes:5429 passed,11 skipped,260 subtests in210.73s; Ruff clean.
All three synthetic profiles build without warnings and pass14 checks each.
Opus t88's [review](packet-batch-review-20261116.md) finds no blockers for one
measured experiment. Hardware benefit is not yet measured. Retain the change
only if measurement supports it; stop packet-size tuning if body timing does
not improve. Phone configuration still has not changed.

### Packet experiment result and capture scheduling

Source73bd070 was applied exactly with `backup-before-tailnet-packets-20261116`;
live27 affected tests pass. Image1288784 bytes SHA256
`e36f3eca2010c4bddf417ef48a276255ad00d2cb4689200efbd264650e35cc6f` passed21 checks
and one OTA completed in34.047s, bootdb9ecc7e -> e3057539. All readiness flags
recovered. LAN fetch263–269ms; tailnet608–614ms, body580–585ms. Direct receive
packets fell to399 per three frames, matching the expected133/frame. The change
is retained: it improved tailnet body transfer by about58ms, with a modest LAN
cost compared with the header-only image (still faster than the original).

A longer20-frame sample on the phone passed15/20 freshness checks: median fetch
604.09ms, range584.54–623.39ms; worst age bound824.67ms. All were1080p. The saved
phone route therefore remains LAN.

A read-only scheduling experiment then sampled existing numeric frame metadata
before requesting the image, choosing a recently published frame without moving
the discard watermark.20/20 passed the same750ms guard; median download602.33ms,
worst619.02ms, worst age675.12ms. Metadata/wait median208.13ms; total single-frame
capture median814.80ms, worst1188.01ms. This is not a faster transfer: it chooses
a younger frame. The normal fresh-observe discard was not included in that total.
Images remained in phone memory. Full numeric records are in operator research:
`tailnet-packets-phone-20-20261116.json` and `tailnet-phase-phone-20-20261116.json`.

Equivalent controller scheduling is now implemented and reviewed in the
[capture-phase design](capture-phase-20261116.md). It preserves paused reading,
epoch/cancellation checks, source invalidation and idle-socket recovery. Full
suite and native phone installation/acceptance are the next checks. No browser
policy changes, remote input, Resume or saved phone-route change has occurred.

Final controller verification:5465 passed,11 skipped,260 subtests in261.15s;
Ruff clean. Opus final recheck approves without remaining findings. The reviewed
bundle includes the36 new scheduling/transport tests and their existing helpers.

## Installed controller and saved Tailscale route

Source dd596dcbbe83cba92336331ead310a7fd1eb7a71 was committed to jev-router,
pushed to the local shadow repository and applied to live with
`backup-before-tailnet-phase-20261116`. The tracked live diff was empty;
263 affected live tests passed, 2 skipped in 14.90s. Opus t87/t88/t89 reports
are committed and all three helpers were closed and removed.

The phone archive `research/pocket-tailnet-phase-20261116.tar.gz` has SHA256
`32d0bdb1b9f8708e19e634eeaab1326693114f221614b254ba5aec039ecd635d`.
All 173 payload files were verified after installation. Seven payloads and the
manifest changed; private settings and independent Codex instructions were
preserved. Phone synthetic capture checks passed: 54 tests in 3.01s. Source
backup is under `~/.local/state/pocket-agent/backup-before-tailnet-phase-20261116T024007Z`.

Actual installed `WirelessAgentClient` and `Bridge` acceptance, through the
pinned proxy Device, passed while this unowned client was locally paused:

| Read-only operation | Result | Total time | Freshness evidence |
| --- | --- | --- | --- |
| Engine frame | 20/20 at 1920x1080 | median 1012.475ms, max 1548ms | worst download-age bound 676.6ms; limit remains 750ms |
| Fresh screenshot | 3/3 at 1920x1080 | 1828.29 / 1781.41 / 1581.62ms | source ages 847.75 / 849.26 / 885.96ms; processing limit remains 3000ms |

Fresh screenshot totals include the existing discard and image processing;
OCR is excluded. Images stayed in phone memory. Numeric evidence is saved in
`herdr-work/localkvm/research/tailnet-native-configured-20261116.json`.

Only after native acceptance, the operator program backed up the phone env to
`~/.local/state/pocket-agent/backup-before-esp-tailnet-20261116T024314Z` and changed
only URL to `https://100.64.0.12`, TAILSCALE_PROXY to
`http://127.0.0.1:1055`, and PIN_CERTIFICATE to `1`. Existing device CA trust and
CERT_REQUIRED remain. The real launcher was checked with inert executables and
produced the correct flags; other settings were preserved. No controller was
running, none was started, and no Resume or target input was sent. The next
stdio controller invocation loads the new source and configuration. Tailscale
stayed running. Mobile-data acceptance was requested from the operator and is pending.
