# ESP32 OTA deployment — 2026-11-03

This record identifies the November 3 OTA run. The November 23 Windows and Termux software
comparison exercised host code in isolation. Check the board build and use the deployment record for
the matching transport before treating either result as evidence for an installed unit.
[Wireless deployment and update order](wireless-protocol-v3.md)

The operator authorized the Wi-Fi flash. The dedicated LocalKVM application image
was provisioned using existing settings read locally from the original firmware
configuration. Credentials were not printed or passed through process arguments.
The original source/configuration was not modified.

Authenticated OTA upload completed with exit code 0 and 100% transfer. The board
reconnected over Wi-Fi: empty PING returned `OK`; a correctly framed PING with a
payload returned `ERR_LEN`, confirming the new validation behavior is running.
This is a behavior check, not a readback of the installed binary hash.

- Application image: 777184 bytes.
- SHA-256: `418c0c873543b73b308d0727e684139b289dff750c5df82296561ce46025cb94`.
- Pinned build completed with the existing private Wi-Fi and OTA settings.
- Original/new build partition tables and bootloaders matched. Only the application
  image was uploaded; the installed partition table was not read back.
- Known-good operator-provided 798176-byte image is preserved in
  `firmware/esp32s3_hid/.deploy-private/operator-provided-known-good.bin`.
- The first sandboxed upload authenticated but failed. The authorized retry outside
  the sandbox completed successfully; no firewall settings were changed.

Initial postflash release checks returned `ERR_HID_RECOVERY` and
`ERR_HID_NOT_READY`. Subsequent checks succeeded: `release_all`, an immediate PING,
and a neutral Control-key release all returned `OK`; the malformed PING returned
the expected `ERR_LEN`. USB readiness recovered; whether a physical reconnect
occurred was not confirmed by the operator. No clicks, key-down events, typing or
screenshots were used for the deployment; only neutral releases and nonactuating
protocol probes were sent. Application-level click behavior remains untested.

See live deployment results (historical local artifact at `../runs/firmware-ota-20261103/result.json`) for the latest
postflash status, and the [hardware acceptance checklist](../firmware/esp32s3_hid/README.md)
before claiming the original click problem is resolved.

The private header and provisioned binaries contain credentials; keep them local.
The normal PlatformIO output now contains the provisioned image, replacing the
earlier credential-free test build recorded in the source verification report.
