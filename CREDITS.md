# Credits

I designed Pocket's hardware, firmware and safety rules. These projects gave me ideas or parts.

## Ideas, rewritten for Pocket

No code was copied from these. I read how they solve a problem and wrote my own version.

| Project | Licence | What I took from it |
|---|---|---|
| [NOCA](https://github.com/NVIDIA/NOCA) (NVIDIA) | Apache-2.0 | plan, act and check as separate jobs; "done" needs evidence from a new screenshot; approvals tied to one frame |
| [cua](https://github.com/trycua/cua) | MIT | stop a batch at the first surprise |
| [agent-desktop](https://github.com/vercel-labs/agent-desktop) | Apache-2.0 | honest results: not sent, sent, confirmed, unknown |
| [DeskDive](https://github.com/lymvista/DeskDive) | Apache-2.0 | always ask before some actions; notice when nothing is moving forward |
| [Opensky](https://github.com/saadkamal/opensky) | MIT | saved tasks; a close-up when a click missed |
| [UFO](https://github.com/microsoft/UFO) | MIT | learning steps from a task that worked |
| [Agent-S](https://github.com/simular-ai/Agent-S) | Apache-2.0 | separate roles for planning and pointing |
| [freefall](https://github.com/walidboulanouar/freefall) | MIT | its open WebSocket protocol, which Pocket can speak |
| [agentkvm](https://github.com/mahseven/agentkvm) | Apache-2.0 | waiting for a change costs an agent fewer tokens than looking again and again |

## Parts that ship with Pocket

| Part | Licence | Where |
|---|---|---|
| PP-OCRv6 small, detection and recognition ([PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR), exported to ONNX by [RapidOCR](https://github.com/RapidAI/RapidOCR)) | Apache-2.0 | `crates/pocket-read/models` |
| [usb_host_uvc](https://components.espressif.com/components/espressif/usb_host_uvc) (Espressif), patched for bulk cameras | Apache-2.0 | `firmware/s3_capture_rs/components` |
| [esp_websocket_client](https://components.espressif.com/components/espressif/esp_websocket_client) (Espressif) | Apache-2.0 | `firmware/node_gate_rs/components` |

SHA-256 of the two models, so you can check them:

```
090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f  PP-OCRv6_det_small.onnx
6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884  PP-OCRv6_rec_small.onnx
```

## Libraries

[rten](https://github.com/robertknight/rten) runs the text models in plain Rust. [whisper.cpp](https://github.com/ggml-org/whisper.cpp) through [whisper-rs](https://codeberg.org/tazz4843/whisper-rs) hears speech when voice is built in. The rest (tokio, reqwest, rustls, rusqlite, image, zune-jpeg, rmcp, clap and others) is in `Cargo.lock`. All of them can be used in an Apache-2.0 project; `serialport` is MPL-2.0 and used unchanged.
