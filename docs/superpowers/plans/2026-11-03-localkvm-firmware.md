# LocalKVM firmware reliability plan

This plan concerns the original ESP32 firmware. For a board on the later wireless S3/Pro Micro path, identify the firmware family first and follow its v3 protocol and acceptance criteria. Physical release and firmware changes need a separately authorized hardware run. [Wireless protocol v3](../../wireless-protocol-v3.md) · [Hardware acceptance](../../hardware-acceptance.md)

**Goal:** package the operator's existing ESP32-S3 N16R8 firmware for LocalKVM and remove confirmed click, release, watchdog and acknowledgement defects without changing the wire opcodes or requiring a new supervision mode.

**Scope and assumptions:** keep the original source and flashed device untouched. Retain native USB HID, UART at 921600, UDP framing/CRC, keyboard ownership, emergency stop and authenticated OTA. ACK success describes firmware/USB handling, never application success. Hardware tests remain necessary. Configuration and provisioned binaries stay local; use credential-free defaults for the build.

1. Preserve a reviewed source baseline and host backup. Create `firmware/esp32s3_hid` with pinned dependencies, local-only credential configuration and provenance hashes.
2. Add failing native tests for report failures, release recovery, modifier cancellation, button ownership and watchdog transitions. Implement checked HID transfers and a neutral-release recovery barrier; retry only neutral reports after uncertainty. Pace clicks outside the input lock and use one button-report owner.
3. Reproduce host buffered-button acknowledgements and delayed presses with fake devices. Make explicit holds immediate and releases free of invented presses while preserving useful atomic clicks. Surface firmware error statuses without automatic replay.
4. Harden duplicate acknowledgement handling and UART framing where compatible. Return honest pending/collision/failure outcomes; ensure malformed input cannot block safety servicing. Document remaining transport/session boundaries.
5. Compile native tests with strict warnings, build the pinned firmware without upload, run focused host tests then the full Python/JavaScript suites. Review the changes independently and address findings.
6. Document setup, error meanings, recovery, OTA deployment/rollback limits and a concrete hardware acceptance procedure. Record build hashes and test counts. Do not declare the observed click fault resolved until the target demonstrates it.

**Acceptance criteria:** zero failed native fault-injection cases; USB send failures never ACK `OK`; unsuccessful release keeps recovery pending and blocks fresh input; unheld-button release cannot disable held-key timeout; one button-down/up pair per click; no duplicate actuation in the tested replay window; incomplete UART input cannot block on Stream's one-second timeout; clean firmware build; no host-suite regressions. Hardware gate: 100 observed clicks, mixed modifier/drag tests, unplug/reconnect and stop tests with local measurements and no stuck state. Timing claims use measured percentiles, not handler ACK time as proof of UI response.
