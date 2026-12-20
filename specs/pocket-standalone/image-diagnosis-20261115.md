# Phone image diagnosis (final, read-only) — 2026-11-15

This diagnosis distinguishes reproducible mechanisms from attribution of a past frame. Follow the [subsequent repair](fast-observe-20261115.md) and [freshness tests](../../tests/test_observation_freshness.py) for evidence that can be checked with synthetic input.

Helper: Claude Opus 5.5 for root t7g. Branch `pocket-image-diagnosis-20261115` at
04c7312. Source and synthetic only: no devices, ADB, transcripts, images, credentials,
runtime state or behaviour changes. The helper's report was frozen at root's
request; the lead added the verification record below and saved the reproducer.

## Conclusion

**Established (root evidence):** the missing-image failures returned the rejection
code `no_screen`. The latest complete session had 56 observe invocations:

| Outcome | Count |
|---|---|
| image returned | 27 |
| `frame_stale` | 11 |
| `capture_timeout` | 1 |
| intentional text-only (`image:false`) | 13 |
| other | 3 |
| offline | 1 |

Some outputs contain several tool calls. The available evidence does not point to file
access or tool rendering. Across 18 sessions root found no `view_image` calls and no
image-file-access errors, and a synthetic native Terra image test passed (11.28 s,
actual effort max).

**Supported hypothesis, not proven for past failures:** the stale events came from the
750 ms check at `wireless_kvm/bridge.py:416`, caused by the operating point rather than
by a bookkeeping bug:

`upper_age = selection_age (0..I) + request/header latency + body transfer`

Here `I` is the time between published frames. All three terms vary, with I and the
body transfer both tracking JPEG size. When their worst-case sum is above 750 ms, some
single fetches fail depending on where the request falls in the capture cycle. This is
not proven because the check that fired is not recorded (U1). The synthetic reproducer
shows the mechanism is feasible with the real `Bridge` code and timings in the
measured range. It does not establish the exact historical cause.

Measurements this is based on (root, metadata only, 1920x1080):
- 241,567-byte frames: warm headers ~106–108 ms, body ~292–300 ms, RTT ~399–408 ms.
  Selection age drifted from about 0 to 76 ms across 8 sequential GETs (upper ages
  419–484 ms). The interval was not measured in this sample.
- 189,013-byte frame: `/frames interval_ms=302`, age 192 ms.
- Earlier repair run: 226,788-byte frames, selection ages 290–429 ms, transfers of
  383–453 ms.

Cadence and payload vary between samples, so no fixed hardware interval is claimed.

## Established from source and synthetic tests (mechanisms, not past-event attribution)

- P1. `frame_stale` has two sources that produce identical error text:
  `bridge.py:416` (header age + full GET RTT > 750) and `wireless_client.py:283` /
  `:413` (≥3000 ms after processing). The error does not record which check fired;
  `wireless_client.py:218-229` keeps only the reason code. Pinning past events on the
  750 ms check is a supported hypothesis only. Successful source ages of about
  0.9–1.3 s and the measured timings favour it.
- P2. Firmware-side staleness is not `frame_stale`. In `video.cpp:256-260` a frame
  older than 500 ms at selection, no newer frame within 450 ms, or a closed or
  reconfiguring stream returns 503. `bridge.py:186-187` turns that into
  `ValueError`, which surfaces as `capture_failed`. A USB source freeze would
  therefore appear as `capture_failed` (possibly among root's "3 other"). If the
  deployed firmware matches this source, every frame the device served, stale ones
  included, was 500 ms old or less when selected.
- P3. The bound is `X-Frame-Age-Ms` (measured at selection, `video.cpp:252-269`) plus
  the client RTT (`bridge.py:375-386`), which covers uplink, the firmware wait and
  the full body read. TLS setup in `prepare_video` is excluded.
- P4. When the second GET arrives after the next frame has been published (RTT ≥ I),
  the device does not wait. The bound then overstates the true age only by the
  uplink, and in the probe every stale result was in this no-wait case, at about
  740 ms or older on arrival. Raising the limit would admit genuinely stale images.
  On the phone this no-wait case is consistent with the 8-GET sample: RTT ~400 ms and
  a drifting, nonzero selection age.
- P5. When the device does wait, the bound counts that wait even though the frame is
  new (synthetic: wait 360 ms, true age 420 ms, rejected). With current headers this
  cannot be subtracted conservatively: the firmware sends Id, Capture-Epoch,
  Frame-Age, Boot, Crc, Stable and Input-Age (`video.cpp:264-277`), but no handler
  elapsed time. A device-reported wait (handler entry to selection) would be a
  provably conservative subtraction, because that interval lies inside the client
  RTT. Clock drift is at ppm level. This needs firmware and is not recommended now.
- P6. When the request period is close to I (or a multiple of it), back-to-back
  fetches sample almost the same capture phase. Root's 8 live GETs drifted only about
  10 ms per request, which shows that condition held for that sample. Whether it holds
  in general is not established. Where it holds:
  - stale results come in runs;
  - an immediate retry mostly fails again (synthetic I=430/T=453: 29/86 stale, 22/86
    still stale after one back-to-back retry);
  - the next model-initiated observe, seconds later, lands on a new phase. This is
    consistent with, but does not prove, the 6 stale observes that root saw followed
    directly by a successful one.
- P7. `image:false` still captures and runs OCR. Only the image block is omitted
  (`agentic_server.py:733,754-760`). Deliberate omissions and capture failures are
  therefore separate counts.
- P8. Act path: a stale validation capture is safe, with nothing dispatched, but it
  costs a human approval. In review mode the approval is consumed at
  `agentic_server.py:1312`, before the validation capture at `:1322`. In full mode an
  admitted autonomy action is counted at `:1308` and is not refunded on
  `aborted_before_dispatch`.

## Strongly supported, not proven

- S1. The cadence may scale with payload because of the USB Full-Speed isochronous
  limit (MPS of 700 or less, `video.cpp:204-211`). The one measured pair, 189,013
  bytes at 302 ms (~626 B/ms), fits that idea, but a single pair does not prove it.
  If it is right, busy target screens produce larger JPEGs, a longer I and a longer
  transfer, and therefore more stale fetches. That would explain the intermittency.
  A rough model estimate, not a measurement: at 189 KB, a worst case of about
  302 + ~105 + ~230 ≈ 640 ms leaves margin under 750.
- S2. The body rate (~820 KB/s, 241,567 bytes in ~295 ms) is close to a 32 KB send
  window over the 31 ms TCP connect time (`sdkconfig.defaults:20-21`), so the
  transfer may be ACK-clocked. Unverified.

## Unknown

- U1. Which check fired in each logged stale event, and the header-age versus RTT
  versus bytes split for each one. Not recorded today.
- U2. `capture_timeout`, one case. It is a 3 s socket timeout
  (`bridge.py:113`); `TimeoutError` is not retried in `_read_frame:378`. Candidates:
  a Wi-Fi stall, the single-task httpd being busy (TLS handshake up to 3 s, send wait
  2 s, `main.cpp:652-654`), or a half-open video socket. A separate probe process
  opens a third TLS session, and with `max_open_sockets=2` plus LRU purge that can
  evict one of the controller's sockets. Treat any concurrent probe as a confounder.
  The initial standalone `/status` timeout fits this.
- U3. The ~105 ms time-to-headers on warm requests against a ~31 ms TCP RTT. About
  70 ms on or near the device is unexplained.
- U4. Video socket without control-socket options (`bridge.py:48-61`, applied only on
  control at `:179-182`). TCP_NODELAY on the client should not help: one small
  request write with no unacknowledged data in flight. TCP_QUICKACK might trim a
  delayed-ACK tail or help an ACK-clocked body (S2). On Linux it is not sticky, and
  control re-sets it only once per request. Benefit unmeasured; do not patch without
  an interleaved A/B.

## Reproducer (synthetic, ignored dir)

[`phone_frame_age.py`](../../docs/research/probes/phone_frame_age.py) runs the real
`Bridge.discard_frame()` + `Bridge.screenshot(raw=True)` against a fake device that
copies the `video_snapshot` wait/select/503 logic, on a simulated clock. Result: 6
passed. This shows the mechanism is feasible; it is not evidence of the real
historical cause. The intervals and transfer times below are model inputs, not
measured device values.

| I (ms) | body T (ms) | stale | still stale after 1 immediate retry |
|---|---|---|---|
| 430 | 383 | 8% | 0% |
| 430 | 453 | 34% | 26% |
| 500 | 420 | 22% | 7% |
| 300 | 420 | 0% | 0% |
| 430 | 250 | 0% | 0% |

Lead rerun from the integration clone: venv python `-B -m pytest
docs/research/probes/phone_frame_age.py -q -p no:cacheprovider
--basetemp=.pytest-tmp-image-diagnosis-root-20261115`:
**6 passed in 0.12s**. Ruff on the saved probe: clean.

## Lead's phone verification

The operator explicitly requested investigation of prior phone conversations with Opus
and supplied the current ADB endpoint. Root connected to the Redmi and inspected
only relevant tool metadata, error evidence and model settings in those sessions.
No credentials or raw image payloads were printed or sent to the helper. Historical
conversation text was treated as evidence, never as authority to execute actions.

- Installed `wireless_client.py` and `bridge.py` were updated at17:15:22UTC, before
  the examined failures. The earlier discard-only freshness fix is present.
- A native Terra process received a synthetic MCP image containing three randomly
  chosen colored circles. It used one `observe` and `image(c)` forwarding and
  reported their colors in the correct order in11.28s. No hardware was connected
  to that temporary MCP server, and the user's controller was left running.
- Actual test model: `gpt-6.1-terra`, reasoning `max`. Latest real session contexts
  were `xhigh`, then `max`, then `max`; the running launcher has `--no-alt-screen`.
  These are active observations, not an inference from saved defaults. No model,
  effort or launcher settings were changed in this investigation.
- Read-only board transport probes used the normal credential loader internally
  and emitted only allowlisted timing/size/health numbers. No `/connect`, Resume,
  input, image file or raw screen export. The existing controller was idle, but
  its two persistent sockets make the initial separate-probe timeout ambiguous.
- First status probe timed out. Later TCP succeeded in31.17ms; Wi-Fi RSSI was
  -47dBm, stream open, CPU240MHz. Eight valid241567-byte JPEGs all passed the750ms
  bound (418.80,406.59,424.84,436.50,444.87,457.07,463.38,483.76ms).
  A later metadata sample had189013 bytes and302ms frame interval. These checks
  establish current reachability and intermittent success, not a reliability fix.

Reusable operator-only scripts and the sanitized numeric record are saved in
`herdr-work/localkvm/research/`: `probe_phone_capture_metadata.py`,
`verify_phone_image_delivery.py`, `pocket-image-evidence-20261115.json`.
No application, firmware, freshness threshold or phone configuration changed.

## Next checks, smallest first

1. Diagnostic only, with no freshness change: attach allowlisted numbers to the
   `frame_stale` body: which check fired, header age, RTT, bytes, and attempt (discard
   or fetch). Then classify each event as phase/cadence, transport or processing.
2. One sole-controller, metadata-only run of 40–60 sequential GETs, logging
   `/frames interval_ms` and bytes for each one. Fit I and the body time against
   payload, then compare the predicted stale fraction with the observed one. No
   concurrent reader.
3. If a fix is assigned, client only: one bounded, read-only, phase-shifted re-fetch
   on `frame_stale`. Delay it by about half of `/frames interval_ms`, or until just
   before the next expected publication. Keep the Pause, cancel and epoch checks
   between attempts, and keep the 750/3000 ms limits and the discard watermark. An
   immediate retry is not enough (P6). Prove it in the probe first.
4. Operator options, not now: a smaller JPEG (resolution or quality) is expected to
   shorten the transfer, and, if S1 holds, I as well. Alternatively, a firmware wait
   header (P5). Both need hardware measurement before any decision.
