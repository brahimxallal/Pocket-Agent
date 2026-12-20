# Recovery firmware deployment

The successful update is evidence for the specific recovery image in this record. The [recovery design](recovery-20261116.md) defines the behavior to reproduce, and the [readiness report](readiness-20261117.md) lists the remaining physical conditions.

2026-11-16. the operator explicitly authorized: "flash it its connected". The reviewed
recovery update is now flashed and its new boot has been verified through
authenticated, status-only requests. No further flashing approval is pending.

## Image and verification

- Production profile: `esp32s3_capture_tailnet_hd`, ESP-IDF 5.5.3.
- Application: 1,288,928 bytes; SHA-256
  `38548ca57d70e1b044584a098df55799a02e57f622ff30bf91783418cc7ccb40`.
- All 103 staged firmware files match the reviewed source; the live source
  matches too. The existing deployed provisioning was copied locally without
  displaying credentials. All 16 release checks pass, including real provisioning,
  HD/tailnet guards, linked recovery state, unchanged partitions and verified
  previous-image rollback. A CRLF-sensitive symbol check was corrected after
  confirming both recovery symbols; no firmware change was needed.
- Static build estimates: 74,188 bytes RAM and 1,288,529 bytes program flash.
- Private image, source, manifest and deployment records remain in
  `herdr-work/localkvm/firmware-private/tailnet-recovery-20261116T204303Z`.
  They contain provisioning and must stay local. The previous known-good
  tailnet/HD application is retained as `rollback-tailnet.bin`.

## Flash result

The initial request returned HTTP 503 because the OTA handler could not confirm
neutral release. That refusal occurs before `esp_ota_begin`; the boot identity
remained unchanged and no update was accepted. The S3's COM14 USB port then
disappeared. The Pro Micro subsequently appeared on COM11, and the S3 had a fresh
boot with zero UART failures. No serial flash was attempted against the Pro Micro.

After that observed hardware change, a separately recorded OTA attempt passed
the neutral-release gate, returned **HTTP 200**, and completed in **48.826 s**.
Boot changed from `91b73ee5` to `87f1a5a0`. This was not a replay of an uncertain
write: the previous attempt was explicitly rejected before flash writing.
The successful record is `deployment-after-promicro-reconnect.json`; the earlier
refusal remains separately recorded in `deployment.json`. Do not rerun either.

Postflash status confirms:

- API 3, kill false, control inactive, UART failures zero.
- Capture reports streaming and HD available at 1920x1080; received-frame counts
  advanced from 64 to 210 between checks with the same new boot and capture epoch.
- Tailnet configured, armed, connected, policy, clock and enrolled are all true.
- Internal free heap recovered to 51,887 bytes; reported minimum 12,219 bytes.
  This is a brief health check, not a long-run memory claim.
- The configured MCP is reachable again, with screen available. It remains
  **paused**, autonomy off, no active HID/control session and zero admitted actions.
  No Resume, screenshot, new key press, pointer movement or click was performed.
  The OTA maintenance handler performed its required neutral OPEN/RELEASE check.

## Remaining acceptance

Deployment and basic startup health are verified. H02-H05 still require route
measurements, active policy/denied-peer checks, controlled mid-sequence disconnect
with physical release/reconnect verification, and hours-long stability. The idle
phone data-path limitation in [the recovery report](recovery-20261116.md) remains.
These items are not implied by a successful flash or by the earlier 30-minute run.

Operator helpers are `research/build_recovery_release_20261116.py` and
`research/flash_recovery_once_20261116.py` under the Herdr project directory.
Temporary P:/Q: build mappings were removed. Source, private release and rollback
artifacts are retained for reproducibility and recovery.
