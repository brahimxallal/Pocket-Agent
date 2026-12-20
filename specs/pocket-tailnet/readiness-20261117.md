# Pocket readiness — 2026-11-17

The operator’s cross-network run is evidence of functional remote use. Its path classification, timing distribution and induced-disconnect behavior remain separate questions. Use the [unified source reconciliation](../../PROJECT_RECONCILIATION.md) to identify the later revision tested in RAM on the phone.

The operator authorized recovery, actual access checks, targeted stability verification,
measured performance and an Opus review. He explicitly waived an hours-long soak:
his successful30+ minute run across two Wi-Fi networks is accepted as functional
evidence. Local AI remains on hold. Android/iPhone target development may start;
this does not claim every hardware fault is automatically recoverable.

## Outcome by priority

| Priority | Verified outcome | Remaining limit |
| --- | --- | --- |
| Recovery | Flashed sequence-loss fix passed a live tailnet test. Idle client detection implemented, reviewed and installed on PC/Redmi. | Hard USB stall needs physical replug/power; no firmware idle ownership lease. |
| Access | Phone direct path, pinned HTTPS and bearer rejection verified; firmware source-peer/port tests pass. | Actual account grants, node expiry, denied-peer/withdrawal and forced DERP acceptance unverified. Brave access was refused by the computer-use tool. |
| Stability | User30+ minute run, current healthy capture samples, targeted live fault tests and regression tests accepted for starting feature work. | No hours-long claim. Older firmware's57.75-minute idle test ended with3timeouts; its cause was not established. |
| Performance | Existing measured23%/37% changed-crop OCR gains preserved; same installed reader hash. Current warm status30.83–38.67ms. | Full-screen OCR still~10–11s in previous measurements; no new general speedup claimed. |

## Implemented idle detection

`WirelessAgentClient.from_device` enables one worker after successful explicit
Resume. Every2s it attempts the existing operation lock without waiting. When
idle/unpaused it calls existing status through the control TLS socket. Transport
failure, device/capture generation change, kill or control loss uses the existing
Pause and observation-epoch invalidation. It never connects, sends input or replays
an action. Pause suppresses polling; close stops and joins the worker. Active
capture/input/sequence operations are skipped. A new operation can wait behind an
already-running status request, including timeout/retry time during an outage.

Idle polling tolerates only the existing `late` capture classification. Confirmed
stalls and all generation/control checks still stop; ordinary status, observation
and input retain their existing strict checks and750/3000ms freshness bounds.
Unexpected errors fail closed instead of silently killing monitoring.

This detects connection loss while the controller process runs. It does not make
the firmware detect a killed/suspended idle process or distinguish another client
on the same phone taking over. An owner-bound firmware lease would be a separate
reviewed change; unbound status requests must never renew it.

## Live evidence

- No target screenshots, OCR, keys, text or pointer movement were exported. Live
  input checks used **neutral reports only**. No real Wi-Fi outage was induced.
- Current phone Tailscale backend Running/online, loopback proxy listening,
  configured pinning enabled, no competing phone controllers. After authenticated
  traffic the peer was active/direct;3direct ping replies12,15,18ms. Relay-region
  presence alone was not treated as DERP usage.
- Ten phone status samples were fresh, UART failures0, internal heap47,415–47,419B.
  Warm status30.83–38.67ms; initial connection769.53ms. Subsequent local samples
  confirmed configured/armed/connected/policy/clock/enrolled all true, fresh1080p
  advancing frames and no UART failures. Heap minimum later17,055B; these are short
  measurements, not endurance proof. `policy:true` is firmware authority health,
  not proof that account grants are narrow.
- Unauthenticated `/status` returned401 on LAN and through the phone tailnet route.
- Existing firmware: start an8-step all-neutral sequence, stop all controller
  requests while coordinator authority stays armed. Cancelled for lease at2508ms,
  3/8steps completed, release confirmed, control revoked, UART failures0. Repeated
  identical sequence returned the retained cancelled result without input replay.
- Installed idle monitor: healthy idle checks did not pause; a per-process proxy
  port fault was detected in1929.23ms. Pause latched, epoch changed, local session
  cleared. Restoring the proxy restored reachability while staying paused. Exactly
  one `/connect`; no automatic reconnect. The neutral sequence cancelled at2512ms
  with release confirmed. Close stopped the monitor. This is controlled transport
  fault injection, not a physical network-switch test.

## Tests and deployment

- Baseline76 recovery/capture/tailnet tests passed. Existing pytest temp-cleanup
  permission warning avoided in later runs with dedicated basetemp.
- Initial idle tests:7RED failures, then242affected passes. Review follow-ups each
  reproduced their failure before the fix. Expanded regression708passed/2skipped
  in26.76s; final unexpected-error change11/11idle tests and Ruff clean.
- Redmi final installed code: **246passed in28.49s**, all172manifest payload hashes
  verified. Live PC source equality verified;37idle/firmware-recovery tests passed
  in3.15s after applying the source.
- Four files changed: `agent_kit/wireless_client.py`, `wireless_kvm/phone_bundle.py`,
  `tests/test_wireless_idle.py`, `docs/pocket-engine.md`. No firmware flash, model,
  credential, runtime-settings or account-policy change. Existing PC MCP host was
  not restarted; the next normal controller launch loads the update.
- Client SHA256: `14ce542580ef472d48c86ec083a1dadb74a63e0c30a683c3ec6c8a4a359892a6`.
- PC backup: `herdr-work/localkvm/backup-before-readiness-20261116T233142Z`.
  Phone backup: `~/.local/state/pocket-agent/backup-before-readiness-20261116T233049Z`.
  UTC stamps are Nov16; local Tunis date is Nov17.
- Isolated branch `readiness-20261117` remains under `.worktrees/readiness-20261117`.
  It includes28known earlier live paths over local shadow base385d1c; no push/merge.

## Opus review and remaining hardware work

Claude Opus5.5 reviewed source through the approved Herdr Claude Code route,
approved the monitor and both follow-ups, and independently passed11idle tests.
It found no source blocker to starting phone-target development. Report:
Opus review (local archive).
Only own-project source/docs/test fixtures were provided; no credentials or screens.
Helper t8h was closed/removed; paid usage credits stayed off.

The pinned UVC driver does not prove pending transfers have drained before a forced
close, so automatic USB close/reopen remains disabled. No demonstrated benefit
justifies a restart experiment. Also, after12s without HD frames, the D7 path may
restore VGA and require a LAN mode request or reboot to return to tailnet HD. The
next phone-target milestone must test actual adapters and display sleep/return
(5/15/60s), orientation, keyboard/pointer and reconnect. Keep the no-app-on-target
requirement. Hard-stall recovery and display-sleep recovery are separate issues.

Official references checked Nov17:
[Tailscale grants](https://tailscale.com/docs/reference/syntax/grants),
[policy assertions](https://tailscale.com/docs/reference/syntax/policy-file#tests),
[pinned UVC changelog](https://components.espressif.com/components/espressif/usb_host_uvc/versions/2.6.0/changelog?language=en).
The local pinned lifecycle source, not changelog wording alone, determined the
no-forced-close decision.
