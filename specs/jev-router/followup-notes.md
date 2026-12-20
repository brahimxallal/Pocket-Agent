# Follow-up proposals, 2026-11-13

For the icon proposal, [the retirement record](../pocket-upgrades/retired-icons-20261116.md) gives the final disposition. For capture-stall detection, [the capture work record](../pocket-upgrades/capture-work.md) distinguishes implementation evidence from physical endurance acceptance.

Status (updated from the original 2026-11-13 proposals; see [tasks.md](tasks.md)
and [the Pocket upgrade record](../pocket-upgrades/tasks.md)):
- **Image choices for icons:** implemented on 2026-11-15 (left disabled after
  frozen-frame phone benchmarks showed no gain) and retired/removed on
  2026-11-16 (see [docs/pocket-engine.md](../../docs/pocket-engine.md)).
- **Capture-stall status:** implemented as `capture_health` and flashed to the
  S3 via operator-approved OTA on 2026-11-15 (`4edacba`, boot `847b891a`, seven
  post-flash metadata checks passed at 1920x1080); full idle/stall endurance
  acceptance remains open.
The sections below preserve the original 2026-11-13 proposal notes.

## Image choices for icons

Hydrogen (public prompt only) located the official sources; Codex read them
directly on 2026-11-13. TypeSafe supports image references inside Choice option
descriptions through the top-level assets map, with the images opt-in header.
References must appear in values, not option keys. The API's minimum image side
is 280 px, so small candidate crops need local padding/resizing. Image support
is experimental. Sources: https://docs.typesafe.ai/images#criteria and
https://docs.typesafe.ai/primitives/choice.

Proposed experiment: keep one synthetic/frozen frame, provide a small bounded
set of candidate icon crops as choice descriptions plus a none option and a
presence check. Map the returned candidate ID to its known frame coordinates,
then retain existing point verification and observation/epoch guards. Measure
abstentions, reference-box accuracy, payload size and phone latency against the
current box approach. Never treat a chosen option as input approval. The current
fixed Asker contract supports one source image, so implementing multiple assets
requires an explicit contract design and regression tests; this note does not
silently extend it or claim an implemented speed improvement.

## Capture-stall status

Local source inspected: firmware/esp32s3_capture/src/video.cpp. on_frame updates
frame_at/history only after a valid JPEG is copied. camera_task sets streaming
when stream start succeeds; disconnect clears it. video_status currently reports
that start flag even after callbacks stop. Existing /frame and /frames freshness
checks already reject frames older than 500 ms. No firmware edits were made.

Proposal: distinguish stream-open state from freshness, report no-frame/stale
reason and latest completed-frame age, and derive healthy streaming using the
same freshness rule as the frame endpoints. Keep the stream-open flag independent
so a later valid callback can recover healthy status without reopening. CRC
equality must not mean stalled: a static screen can produce fresh identical JPEGs.
Use successful publication time, not merely the received counter (which includes
invalid/dropped callbacks). Preserve existing locks and timestamp consistency.

First implementation would be status-only, with no automatic USB reopen, mode
reselection, reconnect, Resume or input replay. Synthetic tests: no first frame,
fresh unchanged frame, age boundary, callback stopped, malformed/dropped frame,
disconnect and resumed callbacks. Hardware acceptance should separately test
true USB stall versus fresh black HDMI frames; a black image alone is not a
transport stall. Build identity and an operator-reviewed rollback precede any
future flash. the operator decides flashing and physical acceptance.
