# iPhone as a Pocket hardware target

Preparation status, 2026-11-15: the actual iPhone model and adapter are unknown.
Display output, HID compatibility and every input behavior remain **pending
hardware acceptance**. The `ios` declaration is available for script requirements;
it does not install an iOS driver, select calibrated pointer mappings or prove
that the current Pro Micro reports work on an iPhone.

The intended portable route uses the existing Android controller, ESP32-S3 capture
host and Pro Micro. The development PC is not part of this runtime design. WDA,
Appium, Developer Mode, developer signing and an iOS companion app are not needed
for the display-and-HID route described here.

## Supported USB-C topology to validate

Use an iPhone model that supports wired display output and a compatible target-side
multiport adapter with simultaneous HDMI output, USB data and PD charging:

```text
                                      power source
                                           |
iPhone USB-C -> AV multiport adapter <--- USB-C PD
                 |              |
              HDMI OUT       USB data port
                 |              |
           capture HDMI IN   Pro Micro USB HID
                 |              ^
           capture USB          | UART
                 |              |
             ESP32-S3 -----------+
                 ^
                 | Wi-Fi
          Android controller
```

The **ESP32-S3 hosts the UVC capture USB device**. The Android controller talks to
the S3 over Wi-Fi. The iPhone hosts the Pro Micro's USB HID connection. Keep those
USB roles separate; do not connect the S3 host and iPhone host through one hub.

Required connection classes, not a purchase recommendation:

- An iPhone-compatible USB-C AV multiport adapter with HDMI output, a downstream
  USB data port for the Pro Micro, and charging input. A charging-only USB-C port
  does not substitute for the USB data port.
- HDMI cable from the adapter to the existing capture dongle; the dongle's USB
  remains attached to the S3 host.
- A data-capable cable from the adapter's USB data port to the Pro Micro's USB
  device port, plus the existing S3-to-Pro Micro UART connection.
- Power arrangements suitable for the iPhone/adapter and existing S3 capture kit.
  Verify simultaneous charging and operation; do not infer a sufficient power
  budget from connector shape alone.

[Apple's iPhone USB-C guide](https://support.apple.com/en-us/105099) explicitly
supports compatible HDMI adapters, including its USB-C Digital AV Multiport
Adapter. It also lists which iPhones support display output: a USB-C port alone
does not establish support (for example, the current list excludes iPhone 16e and
17e). Check the actual model against that list. Apple's
[multiport adapter guide](https://support.apple.com/en-us/119850) describes HDMI,
USB-A and charging operating simultaneously; the exact adapter on this kit still
needs acceptance.

Normal external output mirrors the iPhone display, but apps can provide a separate
second-screen experience. Verify the active image, orientation, letterboxing and
negotiated capture format before using coordinates. Do not assume the adapter's
maximum resolution is a supported capture mode. Protected video may require HDCP;
do not attempt to bypass it. See Apple's
[display guide](https://support.apple.com/en-ie/guide/iphone/iph93af723b9/ios) and
[Digital AV limitations](https://support.apple.com/en-gb/108399).

## Operator setup and declaration

1. Unlock the iPhone and approve applicable accessory prompts. Keep its normal
   accessory security policy; this preparation does not require changing it to
   Always Allow. See [Apple's accessory guidance](https://support.apple.com/en-gb/111806).
2. Enable Settings -> Accessibility -> Touch -> AssistiveTouch for pointer use.
   Apple supports wired mice through USB-C/Lightning adapters and configurable
   pointer speed and button assignments. This supports the approach but does not
   verify our composite HID descriptor or absolute-pointer reports. See
   [Apple's pointer-device guide](https://support.apple.com/en-gb/111775).
3. Check the external keyboard layout. Full Keyboard Access can provide customized
   navigation shortcuts; do not assume a PC Home shortcut or an `Fn` command is
   emitted by this firmware. Establish any Home/button mapping on the real device
   before using it. See [Apple's keyboard guide](https://support.apple.com/guide/iphone/control-iphone-with-an-external-keyboard-ipha4375873f/ios).
4. After the hardware is available and the operator deliberately selects this
   target, the engine accepts `--engine --target-os ios`. The Termux launcher's
   corresponding setting is `TARGET_OS=ios` with `ENGINE=1`. This guide makes no
   change to the installed settings. `ios` names the target; Android still hosts
   the controller.

`REQUIRE os ios` can guard a future iOS-specific script. It checks the configured
declaration, not hardware identity or readiness, and is not an input safety gate.
Existing Pause, observation binding, approval and release rules still apply.
There are no verified iPhone workflows or pointer calibration in this slice.

## Lightning and alternative paths

Apple supports display mirroring through a Lightning Digital AV Adapter and
documents the extra Lightning port for charging. That does **not** establish
simultaneous USB data for a chained Camera Adapter and HID board. Do not treat the
USB-C topology above as a tested Lightning setup.

For USB HID alone, Apple documents a powered
[Lightning to USB 3 Camera Adapter](https://support.apple.com/en-us/111811). It does
not solve the concurrent HDMI connection. HDMI plus BLE HID, or USB HID plus a
local AirPlay receiver, would require a separate backend and operator setup;
neither is implemented or accepted here.

The public [ESP32 iPhone Agent](https://github.com/onehumanbeing/esp32-iphone-agent)
is useful evidence for USB HID plus AssistiveTouch. Its current video route uses
AirPlay, not our HDMI capture topology. Its AirPlay subtree and linked firmware
are GPL-3.0, so they must not be copied as though the entire project were MIT.
This preparation reuses the existing Pocket path and adds no upstream firmware,
provider, telemetry, service or screen-data route.

## Acceptance record still required

The Redmi used in the November 23 cross-host replay ran Pocket in Termux as the controller. That
replay used a simulated application. Record the iPhone model, adapter and target-side observations
here when the physical iOS acceptance takes place.
[Controller installation and version checks](phone-controller.md)

All rows remain pending until checked on the actual kit under operator authority:

| Check | Required evidence | Status |
| --- | --- | --- |
| Device and adapters | Exact iPhone/iOS, adapter, cable and power arrangement | Pending |
| Concurrent display and HID | Fresh mirrored image while the Pro Micro enumerates | Pending |
| Geometry | Capture mode, active image bounds, portrait/landscape and letterboxing | Pending |
| Pointer | Descriptor acceptance, absolute/relative behavior and measured accuracy | Pending |
| Keyboard and navigation | Correct layout, harmless text entry and explicit Home mapping | Pending |
| Gestures | Tap, release, drag and scrolling with fresh visual verification | Pending |
| Interruptions | Pause/physical stop, release, disconnect and reconnect behavior | Pending |
| Portability | Operation with the development PC off and stable power | Pending |

A HID acknowledgement proves report delivery, not that iOS applied it. Stop on
unconfirmed or uncertain input; do not automatically replay it. If pointer support
or video is unavailable, report that precise blocker before adding new mappings,
BLE/AirPlay support or a WDA/Windows dependency.
