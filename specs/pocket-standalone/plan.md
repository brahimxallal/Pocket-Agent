# Pocket Agent standalone: implementation plan

Use the [phone controller guide](../../docs/phone-controller.md) for the supported runtime and the [reconciliation](../../PROJECT_RECONCILIATION.md) for the source revision tested on each host. Apply the original hardware acceptance steps only to the exact build under review.

Read `spec.md` first. Two tracks run in parallel in separate clones of the
shadow repository, each on its own branch from `pocket-standalone`. The lead
(Claude) wrote the spec, reviews every diff, merges, runs the full suite and
does the checks that need the phone or the boards. Claude's review of Codex's
work was the planned cross-provider review for the input-control code in track A.
Codex took over on the operator's request after Claude reached its usage limit, merged
both committed tracks, and completed the local review and verification. Claude's
review was partial; no completed independent cross-provider review is claimed.

## Alternatives considered

- Replacing the phone's OS. Held: the bootloader is locked, no build for
  `selene` is cleared, and nothing measured yet shows that stock MIUI with
  Termux cannot do the job. See `docs/research/pocketagent-redmi-controller-20261112.md`.
- Debian in PRoot. Fallback only, for a dependency that cannot be built natively.
- A Rust or APK controller. Not now: the Python code carries 4,200 tests of the
  input-safety contract. Reconsider only if Python packaging on the phone fails.
- Binding the endpoint to all addresses on the phone. Rejected: it would also
  listen on Wi-Fi and hotspot interfaces with a plaintext bearer token.
- Putting the S3 itself on the VPN. Rejected in the speed work as immature.
- Acceptance through an MCP client and a model. Rejected for the transport
  measurements: a direct operator command gives repeatable numbers with no
  model in the loop. The engine and workflows are accepted afterwards through
  the normal `run` tool.

## Tracks and file ownership

A track changes only its own files and its own section of `tasks.md`.

| Track | Branch | Clone | Owns |
| --- | --- | --- | --- |
| A acceptance | `ps-accept` | `wt\loop` | `wireless_kvm/accept.py`, `tests/test_wireless_accept.py`, `docs/hardware-acceptance.md` |
| B phone | `ps-phone` | `wt\secrets` | `wireless_kvm/phone_bundle.py`, `wireless_kvm/preflight.py`, `wireless_kvm/remote.py`, `wireless_kvm/termux/`, `tests/test_phone_bundle.py`, `tests/test_preflight.py`, `tests/test_remote_launcher.py`, `docs/phone-controller.md` |
| Lead | `pocket-standalone` | `wt\pocket` | spec, plan, `docs/remote-access.md`, `AGENTS.md`, README, handoff, phone and board checks |

Existing modules other than `wireless_kvm/remote.py` are read, not edited. If a
track finds a defect in one, it stops and reports it.

## Order

1. Tracks A and B, test-first with fakes. Neither needs the boards or the phone.
2. Lead review, merge into `pocket-standalone`, full suite and Ruff.
3. Phone checks by the lead over USB: install, preflight, bundle, synthetic MCP.
4. Apply to the live project with a backup, on the operator's word.
5. Board acceptance when the operator has powered the kit and placed the Pro
   Micro on the target: safe stages first, actuating stages on his word.
6. Private network and the end-to-end check.

## Verification

Each task records its command and real result in `tasks.md`. The Termux
install script and service files cannot be exercised in the helper sandbox;
they are marked unverified until the lead runs them on the phone.
