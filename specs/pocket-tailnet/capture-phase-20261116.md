# Selecting a recent frame before a tailnet download

The preflight polls metadata before downloading a frame, which adds time while improving the chance of receiving a fresh image. Keep total observation latency distinct from the age of the frame at delivery. The [later remote preflight fix](remote-phase-fix-20261116.md) addresses a bound specific to remote RTT. [Capture-phase tests](../../tests/test_tailnet_capture_phase.py)

Hardware on73bd070 delivers1080p in604ms median, but only15/20 downloaded frames
fit the unchanged750ms age bound. An operator-only experiment polls numeric
metadata on the video TLS socket before downloading:20/20 pass, worst bound675ms.
Total capture including this preflight is815ms median/1188ms worst. This selects
a younger frame; it does not make transfer faster or relax any age limit.

Production scope is the wireless client's screenshot and engine frame paths,
only for a real Device with an explicit Tailscale proxy, frame_meta capability
and a known capture epoch. A private Device method sends GET/frames on the
existing video TLS connection, without retries, third sockets or control writes.
Other callers of GET/frames retain their existing control-connection route.

Before downloading, check up to8 metadata samples in a1s scheduling window.
Prefer a frame whose metadata age plus metadata RTT is at most65ms and whose ID
is newer than the existing bridge watermark. This is a best-effort scheduling
target: a valid metadata RTT of65ms or more, or exhaustion of the bounded
selection window, proceeds to the normal validated image GET with the latest
valid hint. Missing this target does not establish that an image is stale.
See [remote correction](remote-phase-fix-20261116.md) for the reproduced failure.
Validate numeric fields and bind
boot/capture epoch to the preceding status. Wait according to the reported frame
interval, bounded10–250ms, checking the client's operation epoch/closed state
every25ms. Socket operations retain their existing3s timeout; the1s scheduling
window is not a hard network-I/O deadline. A final fresh response may be used
if its read started within that window. Interval0 is valid just after startup.

Never clear cancellation or Resume. Observation while already paused stays
allowed; a new Pause/close/epoch change aborts before the image. Metadata never
advances the frame watermark. Invalid metadata returns no image. Only an actual
download-stage stale failure is eligible for the existing stale refetch.
ConnectionError alone falls through to the existing frame GET and its
idle-socket reconnect; other metadata failures do not. Metadata reads and boot-
scoped watermark snapshots take the bridge lock, but waits do not. A successful
hint cannot admit an image: existing JPEG validation,
750ms download bound,3000ms processing bound and post-download epoch checks all
remain. The normal discard and input barrier remain unchanged. LAN and legacy
devices skip this optimization.

Tests first:16 failing/4 passing on the old code cover missing phase selection,
metadata validation, paused reads, cancellation, bounded scheduling, unchanged
freshness and video-socket routing/error cleanup. No source change on the phone
or saved connection change until review, tests, backup and hardware acceptance.

Opus review findings were reproduced and fixed: RED9F/19P -> GREEN240 targeted;
final boot-change/startup/last-read edges RED3F/33P -> GREEN113 capture/client
tests. The phone test allowlist was extended test-first;15 packaging tests pass,
2 skip on Windows. Final review approves the scope without remaining findings.
Phone-native timing and installation are recorded below. The existing fresh
screenshot also downloads a discard frame, so its total is measured separately
from the815ms single-frame experiment.

Final full suite:5465 passed,11 skipped,260 subtests in261.15s; Ruff clean.
The review is saved in [capture-phase-review-20261116.md](capture-phase-review-20261116.md).

Installed on the phone from source dd596dc with a backup and all 173 payload
hashes verified. Phone synthetic tests: 54 passed in 3.01s. The actual installed
controller passed 20/20 engine frames (median 1012.475ms, max 1548ms, worst
download-age bound 676.6ms) and 3/3 fresh screenshots (1581.62-1828.29ms), all
1920x1080. Paused observation worked; no Resume or input was sent. Saved routing
now selects the Tailscale proxy with the existing device CA and certificate
pinning. See [phone setup record](phone-setup-20261116.md) for backup paths and
measurement details. Outside-LAN/DERP and sustained reliability remain unverified;
idle-peer-close and first-frame interval-zero handling have synthetic coverage
but were not deliberately induced on hardware during this acceptance.
