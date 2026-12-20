# HD + Tailscale release record

The software and image checks here precede device enrollment. Consult the [post-flash investigation](hd-postflash-20261116.md) for the observed startup failure and fix, then the [phone capture trial](phone-setup-20261116.md) for native results on the installed route.

Date: 2026-11-16. Requested by the operator after rejecting a 640x480 downgrade.
The upgrade candidate is `esp32s3_capture_tailnet_hd`, retaining the installed
D7 fast default 1920x1080, USB10/raster2/MPS700 capture path. The previous VGA
candidate in `setup-20261115.md` is superseded for this installation; do not flash it.

## Behavior and review

Bootstrap VGA stays internal. Frame endpoints require an active HD loop, no
pending mode selection and the expected JPEG geometry, in addition to the
existing freshness/epoch checks. Permanent unavailable states return 503 without
the polling wait; transient geometry errors can recover within the existing
450 ms bound. Status retains the original health enums and actual dimensions,
with a separate `hd_available` field and internal-heap diagnostics.

The combined profile removes raw packet recording and its 2 MB allocation and
HTTP endpoint while retaining packet/error counters. Mode changes remain
authenticated and LAN-only. Networking guards, capture limits, USB lifecycle,
input cancellation and no-replay behavior are unchanged.

Opus 5.5 xhigh designed and independently reviewed this change. Its recheck
found no remaining blockers; L1/L2, T1-T4 and D1 were addressed. See
[design](hd-integration-20261116.md), [review](hd-review-20261116.md) and
[implementation plan](hd-plan-20261116.md). Existing untracked scratch folders
and the unrelated generated sdkconfig remain outside the change.

## Software verification

- Baseline: 35 tests passed. New native behavior and maintenance/compile guards
  first failed against the old implementation, then passed after the changes.
- Final review regression: 1 failed / 8 passed (native immediate-response
  assertion), then all 130 affected tests passed in 22.59 s.
- Ten isolated native mutation checks rejected every deliberately introduced
  gate/activity/wait/trace-allocation regression. They failed at runtime
  assertions, not because the mutations did not compile.
- Ruff on `agent_kit wireless_kvm kvm tests examples`: clean.
- Final full suite: **5412 passed, 11 skipped, 260 subtests passed in 323.13 s**.
  Command: project interpreter, `-B -m pytest tests -q -p no:cacheprovider`,
  fresh external basetemp `.pt-hd-final-full-20261116`, Git bin first on PATH.

All three final builds pass with zero compiler warnings in the incremental run.
All 14 artifact checks pass for each profile; all 102 tracked firmware source
hashes match the tested working tree. Previous profiles retain their expected
flags, trace behavior, certificate settings and absence/presence of tailnet code.

| Synthetic profile | Static RAM | Flash | Application bytes | Application SHA-256 |
| --- | ---: | ---: | ---: | --- |
| tailnet_hd_check | 74148 | 1285757 | 1286160 | `ab152634d970276b3170c1c1580e0c329a82442c96b64721f47d4786123d4f48` |
| tailnet_check | 72028 | 1279041 | 1279440 | `0d2e416e21653d5bf7788ae397b179171446eed2c35700c526603c2d48da9b44` |
| d7_fast_check | 70284 | 1057477 | 1057888 | `7956d83e112646f257486ccbd31b982d2b404137cd6bfc3668c7721104ee9e2e` |

The operator-only `d7_fast_check` adds `WK_BUILD_CHECK` and excludes the unused
esp_lcd component to avoid the previously established Windows compiler crash.
No production non-tailnet configuration was changed. Static RAM is not a
runtime heap measurement. The combined profile needs 2120 more static RAM bytes
than the VGA tailnet check image, and removes its own raw 2 MB trace allocation.

Synthetic builds and source hashes are recorded outside the repository in
`herdr-work/localkvm/research/hd-tailnet-check-20261115T234617Z/manifest.json`.
The initial build predates the final amendments and is retained as history only.
The final checks use PlatformIO's SCons compilation database: CMake's database
omits additional PlatformIO flags and is insufficient for this verification.
All check images contain synthetic provisioning and must never be flashed.

## Hardware and release gates

Source commit: `d7ae0b73480cae060b33dee9a825e80b73de3617`, pushed to the local
shadow repository. All 20 changed files were applied to the live project with
backup `herdr-work/localkvm/backup-before-hd-tailnet-20261116`. The required
tracked live diff against that commit is empty. Affected live suite: **130
passed in 15.20 s**; live Ruff on all five trees is clean. Opus helper t85 was
closed and removed after its review was committed. Generated test directories
remain because automatic approval review rejected their deletion as
"blocked by policy"; no other deletion method was attempted.

The real private image is ready at
`herdr-work/localkvm/firmware-private/tailnet-hd-20261116T001249Z/firmware.bin`:

- Application: **1287568 bytes**, SHA-256
  `4f2788afdb87b92018fdcfc3d72360dce7c3b9de3a9dfa752d5f69689d74646b`.
- Production profile `esp32s3_capture_tailnet_hd`; static RAM74148, flash1287165.
  Build exit 0, 241.58 s; no compiler errors.
- All **19 artifact checks pass**: real provisioning and no check flag, exact HD
  flags, linked HD/security hooks, no trace buffer/snapshot/route, retained
  counters, certificate date checks, custom IPv6 rejection, unchanged partition
  layout, preserved original provisioning and verified rollback.
- All 102 tracked firmware files match commit d7ae0b7 after the repository's CRLF
  normalization; raw staged hashes are retained in the local build manifest.
- Local operator programs loaded the existing one-use key and private settings
  without emitting values. The original files are unchanged. The artifact and
  staged header contain provisioning and must remain local. P:/Q: mappings are
  removed. Build/verify helpers are `research/build_hd_tailnet_release.py` and
  `research/verify_hd_tailnet_release.py`; neither uploads firmware.
- The HD application and rollback both pass the offline OTA dry run without
  `--yes`. No network request or flash occurred in those checks.

At the end of this initial software integration no firmware had been flashed.
The subsequent authorized OTA succeeded; current hardware evidence and the
DNS correction are recorded in [the postflash record](hd-postflash-20261116.md).
The retained `4edacba` D7 fast HD rollback application is 1058096 bytes,
SHA-256 `e919fec27bc6397ed76c18e4bed830efd1bfaabd1723048dc08fa49999c4437a`.
Partition-table SHA-256 remains
`bd0f7954aca2ef7d925ee21aaa1f3dc8822d1d6ce5cbbd26a135e5886bfff6ce`.
Use application-only OTA after checking connectivity and physical recovery.

At the initial release checkpoint the phone debugging address was requested but not supplied.
ADB inventory is empty; only COM1 is visible. A fresh status-only MCP check also
reports `offline` / "The ESP32 link is down". No screen capture or input was used.
No target input, Resume, account change or additional provider was used.
Before remote acceptance, narrow the last-observed allow-all Tailscale policy
to the intended phone-to-ESP TCP443 access while preserving unrelated rules.
Browser automation remains stopped at the operator's request.

H01-H06 and design HD-1 through HD-8 require the postflash evidence: encoded 1080p frames,
direct/DERP timing, internal memory, USB contention, hours-long coexistence,
loss/release/no replay and rollback require hardware. Display sleep or capture
loss can require LAN mode selection or physical restart; remote recovery and
unattended reliability are not established by compilation.
