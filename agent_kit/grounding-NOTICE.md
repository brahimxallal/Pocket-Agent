# Attribution

`grounding_client.py` adapts the Holo localization prompt and the coordinate
back-mapping approach from `holo.py`, and the Qwen 0–1000 coordinate convention
from `generic_vlm.py`, in [trycua/cua](https://github.com/trycua/cua) at commit
[`a90b916`](https://github.com/trycua/cua/commit/a90b916).

The adaptation uses strict single-point parsing, independent horizontal/vertical
scaling into the original frame, and an explicit loopback-only HTTP endpoint.
It contains no agent loop or input actions. The code is independent of Cua,
Transformers and LiteLLM. Screenshot preparation uses existing Pillow. The MIT
license from the supplied reference folder is reproduced below.

Ported from the finalized LocalKVM reference at commit `73b8f59`.

# Integration contract

- `build_request` and `parse_reply` are pure functions. `ground_element` makes one
  POST and returns a frozen `GroundingPoint`; it does not approve or execute it.
- Pass unannotated PNG bytes and the original screenshot width/height. A crop
  is the whole supplied screenshot; screen offsets are handled by the caller.
  Image dimensions in the result come from the PNG IHDR header; original
  dimensions are also retained. Pixel decoding/integrity validation belongs to the
  caller.
- For Holo1.5, the caller must smart-resize the image using its model processor's
  settings before calling this module. Requests reject PNG dimensions that are
  not both multiples of 28. The server must not resize the image further: its
  returned absolute coordinates must describe that PNG's dimensions. No model
  loading, resizing dependency, or guessed processor configuration is included here.
- Qwen replies must contain exactly one `{"point_2d": [x, y]}` object, optionally
  wrapped in a one-element list and optionally containing a `label` string. Both
  coordinates use the inclusive 0–1000 range. Holo replies must be exactly
  `{"action":"click_absolute","x":number,"y":number}` with
  `0 <= x < image_width` and `0 <= y < image_height`. Fractional coordinates are
  accepted; numeric strings, booleans, non-finite numbers, extra keys, duplicate
  keys, bounding boxes, prose, and multiple points are rejected. Either family's
  JSON may be wrapped in one bare or `json` Markdown code fence, with optional
  surrounding whitespace and nothing else outside it.
- Mapping uses `x / coordinate_width * original_width`, independently for `y`.
  Round to nearest with ties up, then constrain the rounded value to the last
  valid original pixel. Reject out-of-range input before mapping. Floating-point
  round trips are tested before any model-side coordinate quantization; rounding
  a model prediction to integer resized pixels can itself lose spatial precision.
- Supply the complete `/v1/chat/completions` URL. Timeout defaults to 20 seconds
  and must be finite and in `(0,30]`. The original observation deadline also caps
  inference. Synchronous nonblocking socket I/O checks one deadline across
  connection, TLS, headers and body, and closes resources on interruption.
  Only `127.0.0.1`, `::1`, and `localhost` are accepted. `localhost` is pinned to
  `127.0.0.1`; HTTPS certificates must match the literal address. Default transport
  disables proxies, redirects, and retries. Injected transports are trusted code
  and must uphold these rules and the supplied remaining-time budget. The local server must itself be configured for
  local inference: a loopback address cannot establish the server's data route.
- Replies are never printed or logged. No raw reply is retained in the result.
  Response envelopes are bounded to 64 KiB. The library uses only Python's standard library.

# MIT License

Copyright (c) 2025 Cua AI, Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
