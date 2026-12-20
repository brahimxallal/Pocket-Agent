---
name: pocket-agent-performance
description: Measure Pocket Agent task latency, capture reliability, OCR and pointer workflows when the operator asks for diagnosis or optimization.
---

# Pocket Agent performance

Use synthetic frames and fake devices for development. Follow the active control
guide for observation binding, freshness, Pause, cancellation and verification.
A benchmark grants no authority for capture, remote input or a provider call.

Measure capture, OCR, target selection, input delivery, application response and
verification separately. Report task success, failures, median and tail latency
against the same baseline. Record the frame size, OCR region, thread count and
warm-up state. Use a separate set of representative inputs to check accuracy.
Label native phone measurements and workstation replay results separately.

An image-free reply can still run OCR. Check the actual observation options and
engine guide before changing image size or thread count. Use a bounded OCR region
when it covers the evidence required. If a result is stale, distinguish a stalled
frame source from a timeout, disconnection or Pause before adjusting settings.
Identical pixels alone cannot prove freshness.

For known authorized tasks, reuse a suitable post-action observation and check
application state at meaningful steps. HID acknowledgement confirms delivery.
Inspect focus and the resulting application state before counting success.
Reconcile uncertain input using status and fresh evidence.

For pointer workflows, verify the canvas, selected tool and starting location
with the button released. Use a short stroke or a native shape and verify its
result before batching. Save a reusable procedure after verifying it end to end.
Keep reusable measurements free of credentials, screenshots and private case data.

For runtime `76b76b3`, native Redmi OCR passed 20 checks on generated panels. Five confirmed Save cases took 617 ms median and 4,583 ms at p95 with the first cold sample included. Use the same panels and account for warm-up before comparing timings. The packaged `docs/phone-controller.md` identifies the build and the outstanding hardware measurements.
