# Remote capture preflight correction

The operator’s later two-network run supersedes the original functional retest item. Its route class and latency distribution were unmeasured. [Readiness record](readiness-20261117.md) · [Synthetic preflight tests](../../tests/test_tailnet_capture_phase.py)

## Evidence and design

After phone restart/network change, the latest operator-authorized phone session
reports `frame_stale`, stage `preflight`, five reads in1024.7ms. No image was
downloaded by that failed attempt. The ESP's status is healthy1080p and tailnet
ready. The phone is back on the original Wi-Fi for debugging. A synthetic test
also proves the current metadata age+RTT<=65ms condition is impossible when
metadata RTT exceeds65ms, although the subsequent image can meet the750ms guard.

The65ms check is a scheduling optimization, not evidence that an actual image
is stale. Make it best effort: preserve the existing selection/wait loop, but
when a valid metadata response alone takes65ms or more, proceed to the normal
image GET. On exhaustion of the existing8-read/1s scheduling window, also
proceed with the last validated metadata hint. This avoids a guaranteed extra
wait on slow metadata and a false no-screen result when sampling misses the
publication window. An absent hint has the same semantics as the existing
transport fallback. Keep the same-boot lower-frame rejection whenever a hint
exists; the hint never authorizes a frame.

Alternatives: changing the65ms constant only moves the failure to slower links;
removing preflight entirely discards the measured benefit on the local tunnel.
Keep the optimization and rely on the existing image validators for admission.
Do not relax750ms/3000ms limits, remove discard/input barriers, retry input,
change firmware, lower resolution or modify routing. Bad metadata, generation
changes, new Pause/close and non-ConnectionError failures still stop capture.
Remote image downloads can still fail the real age bound; measure them rather
than claim this removes all remote latency limits.

## Implementation plan

- [x] Add regression tests to `tests/test_tailnet_capture_phase.py`: valid frames
  with80/150ms metadata RTT for both native capture paths; bounded sampling
  exhaustion falls through once; actual stale/reused frames still fail;
  malformed metadata on a slow response still fails before any image.
- [x] Run focused tests RED with a fresh pytest basetemp; verify failures are
  the premature preflight error. Change only `_tailnet_capture_phase` in
  `agent_kit/wireless_client.py`: retain validated hint, return it on slow RTT or
  scheduling exhaustion. Re-run focused and affected capture/transport suites.
- [x] Opus focused review; full suite and Ruff; update current design wording,
  commit locally and apply live with backup and exact tracked diff verification.
- [x] Build verified source bundle, preview local-edit checks, install with
  backup while the native stdio controller is stopped. Verify payload hashes
  and phone synthetic tests, then read-only native capture.
- [x] Operator retest from another network: on 2026-11-16 the operator confirms more
  than 30 minutes of problem-free operation across two Wi-Fi networks.
- [ ] Identify direct versus DERP and measure route-specific frame timing.
  The operator report does not establish the relay path or hours-long stability.

No credentials, unrelated session history or images are included in this record.

## Verification so far

Focused RED:7 failed/36 passed, all failures caused by the premature preflight
error or absence of the actual image validation. One affected-suite command
named a nonexistent test file and collected nothing; corrected immediately.
GREEN:196 affected capture/transport tests passed in8.39s; Ruff clean. Full
suite with Git bin on PATH:5472 passed,11 skipped,260 subtests in214.49s;
Ruff clean on agent_kit, wireless_kvm, kvm, tests and examples.

Phone source archive preview verifies173 payload files and finds only two
changed payloads: wireless_client.py and test_tailnet_capture_phase.py. No local
source edits, settings changes or instruction changes. Archive SHA256
`d9b5cb59fd21d01ad7f503907ff0649afa13b891eeade27bb3ee6a52c03603c3`.
The old native stdio controller has exited (confirmed by process inventory),
although the legacy ESP session still reports allocated. Native acceptance will
remain an unowned, locally paused client with GET-only transport; it will not
release, replace or Resume that session. This observation does not claim exclusive
ownership lease behavior is fixed.

Opus5.5 review: [no blockers](remote-phase-review-20261116.md). Cancellation,
generation checks, watermark, input barrier and750/3000ms admission remain;
optional extra timing tests are not required for this correction. Actual image
downloads can still exceed the age bound on a slow link. Leave obsolete error
allowlist entries compatible rather than widening this patch.

## Installation and native acceptance

Code committed as53d5f64dfb4b592e82e703932b518afd4fec1976, pushed to the local
shadow.git and applied to live with `backup-before-remote-phase-20261116`.
Tracked live equality verified;196 affected live tests passed in9.22s. Opus
report copied byte-identically, committed, and helper t8c closed/removed.

Phone install changed only wireless_client.py, its regression tests and MANIFEST.
All173 payload hashes verified; no local edits overwritten, no runtime settings
or Codex instructions changed. Source backup:
`~/.local/state/pocket-agent/backup-before-tailnet-phase-20261116T031849Z`.
Phone synthetic capture tests:61 passed in3.15s.

Actual installed native client over pinned Tailscale passed20/20 engine frames
at1920x1080. Median total1004.94ms, maximum1624.46ms; worst image age bound680.26ms
against unchanged750ms. Three fresh screenshots passed in1616.30/1505.48/1501.40ms,
source ages873.51/874.65/841.68ms. The client stayed locally paused and unowned;
all requests were GET, no Resume, input or session takeover. Existing ESP session
remained allocated. Images stayed in phone memory and were never saved/exported.
Numeric record: `herdr-work/localkvm/research/tailnet-remote-phase-native-20261116.json`.

These native measurements were on the original Wi-Fi after the operator returned for
debugging, not on the other network. The operator was then asked to reopen
Pocket Codex and repeat the other-Wi-Fi observation; the result follows.
No firmware flash was required for this correction.

Later operator update, 2026-11-16: the operator confirms the agent worked for more than
30 minutes without problems with the phone and ESP on two different Wi-Fi
networks. This supersedes the pending operator retest above. Treat it as
successful user-observed remote operation; the route (direct/DERP), timing
distribution, intentional disconnect recovery and hours-long soak were not
measured in that report.
