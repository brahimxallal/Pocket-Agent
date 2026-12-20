# Capture health firmware — deployed over Wi-Fi

This document records one authorized capture-health release in November. The [later HD release](../pocket-tailnet/hd-release-20261116.md) and [recovery deployment](../pocket-tailnet/recovery-flash-20261116.md) have separate images and acceptance conditions. Identify the installed revision before reusing these results.

Built 2026-11-15; source `4edacba`; environment `esp32s3_capture_d7_fast`.
Both provisioned builds succeeded and passed the existing OTA tool's offline image
validation. the operator explicitly approved Wi-Fi flashing on 2026-11-15. The initial
attempt below was rejected; after operator-confirmed physical recovery, the
reviewed image was successfully installed. No Resume or target input was sent.

## Successful deployment after physical recovery

The operator confirmed the USB connection/power cycle. Read-only preflight observed new
boot `bd519cb9`, zero UART failures, fresh 1920x1080 video and no control owner.
Both artifact hashes were verified again. A new, single OTA attempt began at
14:17:23 UTC and completed in111.25s: HTTP200, `updated:true`, new boot `847b891a`
and `features.capture_health:1`. The uploader's required neutral release succeeded;
no release gate was bypassed and no blind replay occurred.

Startup initially reported `reconfiguring`, then returned to `fresh`. Seven
status/metadata samples over15.625s confirmed 1920x1080, advancing frame IDs414–511,
matching capture epoch2, status frame ages24–153ms, metadata ages0–168ms and zero
UART failures. Control remained unconnected and not killed; no JPEG, key, pointer
action or Resume was requested. Automatic USB recovery remains off.

Evidence in Herdr research:
`capture-health-flash-after-recovery-20261115.json` and
`capture-health-postflash-20261115.json`. This verifies installation and basic
fresh-frame operation, not long-idle/stall/unplug recovery or real input acceptance.

## Authorized OTA attempt —2026-11-15

At11:50:53UTC, verified both recorded hashes and authenticated Wi-Fi status.
The old firmware had fresh1920x1080 capture, no active controller and no kill latch.
Called the existing OTA uploader once. It returned1 (non-200 device response).
The first wrapper suppressed the response body and did not retain its HTTP code,
so neither is claimed here. It polled status without repeating the upload.

Boot identity remained `4c7cc3af`; `capture_health` remained absent. Subsequent
read-only status showed UART250000baud, `uart_failures:1`, `uart_last_status:4`
(`USB_FAILED`), and absolute-pointer reason `uart_usb_unconfirmed`. Source places
confirmed UART OPEN/neutral release before `esp_ota_begin`; this evidence points
to that release gate. Wi-Fi and video remain available; previous firmware active.

Asked the operator to connect the Pro Micro HID USB to a powered-on PC and power-cycle
Pocket. That physical blocker was resolved in the successful deployment above.
The subsequent attempt retained allowlisted HTTP status/error metadata. Evidence
for the original failed attempt: Herdr research/capture-health-flash-20261115.json.
No rollback was attempted. Full hardware acceptance remains pending.

| Artifact | Bytes | SHA256 |
| --- | --- | --- |
| Capture-health application | 1058096 | e919fec27bc6397ed76c18e4bed830efd1bfaabd1723048dc08fa49999c4437a |
| Prior-source rollback application | 1055232 | d8fe1f5baaf1e83515522ecc9c0ca340ae9f8ea0bfa90c06035761b352a3f31b |

Local directories under `C:/Users/Example/herdr-work/localkvm/firmware-private/`:
`capture-health-4edacba-20261115` and `rollback-83df50d-20261115`.
Each contains application, bootloader, partition table and build manifest. These
provisioned binaries contain credentials: keep local; do not attach or inspect them.
The candidate built in 238.30 s; prior-source rollback in 259.73 s. Active flash was not
read back, so the rollback is a rebuild of previously installed source, not a
byte-for-byte copy of the device's running image. The partition hashes match.

## Expected change and limits

Capture status distinguishes open stream from fresh JPEG publication, reports a
stall at 5 seconds and power-cycle guidance at 30 seconds, and exposes lifecycle epochs.
Host observations and cached frames invalidate on changed epochs. Static image
content does not itself trigger a stall. Automatic USB reset/recovery remains OFF.
This detects a wedged dongle; it does not prove the dongle can recover without power
cycling. D7 partial hook restoration and real callback ordering remain hardware risks.

## Operator-approved update and rollback

1. Obtain explicit flashing approval and confirm capture may be interrupted. Observe
   device status without taking a controller session; verify target and build identity.
   Pause the current owner deliberately; do not start a competing controller.
2. Recheck the chosen application's hash against this record. Use the existing
   `python -m wireless_kvm.ota_upload <candidate firmware.bin> --yes` once, from the
   live project with its existing private provisioning. OTA changes the application;
   do not separately flash bootloader/partitions for this update.
3. Require a new boot identity, `capture_health:1`, truthful frame state/age and epoch,
   and leave control paused. An uncertain upload is not permission to resend it.
   Inspect status/physical state first; never replay input or automatically Resume.
4. If rollback is chosen, use the same operator-approved OTA procedure with the
   prior-source application's recorded hash. If OTA is unavailable, identify the
   actual USB serial device and review the recovery procedure before physical flashing.
5. Perform the static/black/unplug/stall/recovery/long-idle checks in
   `docs/hardware-acceptance.md`. Neither build success nor unit tests satisfies these.

The earlier `WK_BUILD_CHECK` artifacts use invalid synthetic provisioning and
must NEVER be flashed. No Pro Micro firmware change is required by this slice.
