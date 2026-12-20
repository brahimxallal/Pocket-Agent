# OCR and visual MCP repository research

The repository counts and rankings below are a November 3 discovery snapshot. For a change to OCR today, first trace the local perception path and check the current MCP result contract. This ties a candidate dependency to a specific caller and measurable failure. [Perception implementation](../../agent_kit/perception.py) · [Compact MCP](../agentic-mcp.md)

Research date: 2026-11-03. GitHub API collection began at 22:25:07 UTC.
Working scope: the LocalKVM computer-control MCP in this workspace. Document
parsers are included as adjacent options, not assumed requirements.

## Evidence and collection method

The [metadata snapshot](github-ocr-repositories-2026-11-03.json) contains 60 unique
public repositories, sorted by exact GitHub `stargazers_count`, descending. Three
public repository searches requested the first 30 results each with
`sort=stars&order=desc`, supplemented by named candidates:

- `topic:ocr archived:false stars:>1000`: 162 matches, first 30 collected.
- `document-parsing archived:false stars:>1000`: 25 matches, all 25 collected.
- `screen parsing archived:false stars:>1000`: 1 match.

This is a scoped survey, not an exhaustive ranking of GitHub. Overlapping results
were deduplicated. Search results and named candidates were merged and sorted
again. URLs, query provenance, pushed dates, archive flags and API license labels
are retained in JSON. Repository stars measure popularity; they do not establish
accuracy, security, maintenance quality or suitability. `pushed_at` is not proof of
a maintained release. API license badges do not cover every model or dependency.

Official READMEs, selected source, deployment docs and model-license files were
reviewed for the substantive shortlist. No OCR benchmarks, installations, model
downloads, remote-PC observations or input actions were performed. Public metadata
requests used no account token and sent no private project content.

## Shortlist, strictly sorted by stars

This includes OCR engines, document converters and adjacent GUI-agent references.
The usefulness column is an engineering assessment, not a measured quality rank.

| Repository | Stars | Useful role for this project |
| --- | ---: | --- |
| [MarkItDown](https://github.com/microsoft/markitdown) | 193,727 | Office/digital-document conversion; official MCP exists. Not a screen-grounding engine. |
| [browser-use](https://github.com/browser-use/browser-use) | 119,956 | Browser orchestration/custom tools; DOM/CDP cannot inspect controls inside HDMI pixels. |
| [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | 92,212 | Main OCR candidate; multilingual text and geometry, plus separate document pipelines. |
| [MinerU](https://github.com/opendatalab/MinerU) | 83,064 | Rich document parsing, search and citation-locator patterns; heavier and license-sensitive. |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) | 77,321 | CPU baseline for clean cropped labels; tune segmentation and scaling. |
| [Docling](https://github.com/docling-project/docling) | 70,076 | Structured document backend, reading order, tables and JSON; official MCP exists. |
| [Umi-OCR](https://github.com/hiroi-sora/Umi-OCR) | 48,402 | Offline OCR application and useful screenshot/region-selection UX reference. |
| [Marker](https://github.com/datalab-to/marker) | 40,767 | Document-to-Markdown/JSON; optional LLM refinement and model-license restrictions. |
| [UI-TARS desktop](https://github.com/bytedance/UI-TARS-desktop) | 39,537 | Screenshot-driven agent SDK with a replaceable operator. |
| [OpenDataLoader PDF](https://github.com/opendataloader-project/opendataloader-pdf) | 30,164 | PDF structure, bounding boxes and accessibility; adjacent document-backend candidate. |
| [EasyOCR](https://github.com/JaidedAI/EasyOCR) | 30,121 | Straightforward box/text/confidence baseline with CPU/GPU execution. |
| [OmniParser](https://github.com/microsoft/OmniParser) | 25,605 | Screenshot-to-UI-element parsing, including icon detection and captions. |
| [DeepSeek-OCR](https://github.com/deepseek-ai/DeepSeek-OCR) | 24,118 | GPU-oriented document OCR/context-compression research; OCR2 is a separate release. |
| [Surya](https://github.com/datalab-to/surya) | 21,578 | Document OCR/layout; current 2.5 VLM has restricted weights. |
| [olmOCR](https://github.com/allenai/olmocr) | 19,813 | GPU batch document conversion; not the first low-latency screen-reading option. |
| [Unstructured](https://github.com/Unstructured-IO/unstructured) | 15,677 | Broad document ingestion/partitioning; useful if connector coverage becomes a requirement. |
| [LiteParse](https://github.com/run-llama/liteparse) | 12,978 | Local document parsing candidate; evaluate separately from GUI perception. |
| [UFO](https://github.com/microsoft/UFO) | 10,169 | Windows-agent architecture reference; native UIA/Win32/COM access differs from HDMI/HID. |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) | 8,431 | First CPU deployment candidate using Paddle-derived models and ONNX Runtime. |

The snapshot also records the redirect from `rednote-hilab/dots.ocr` to
`studio-dots-ai/dots.ocr` (9,186 stars); its capabilities were not deeply evaluated.
`VikParuchuri/marker` and `VikParuchuri/surya` now resolve under `datalab-to`.

## What PaddleOCR contributes

Use ordinary **PP-OCRv6** for screen text. Its documented output includes recognized
text, recognition scores and geometry. Current main documentation describes
tiny/small/medium variants. **PP-StructureV3** adds document layout and finer
coordinate information, while **PaddleOCR-VL-1.6** targets richer document parsing.
These are different workloads; starting the full document VLM for every UI frame
would need evidence that its extra work improves the actual task.
[Repository](https://github.com/PaddlePaddle/PaddleOCR),
[OCR pipeline](https://www.paddleocr.ai/main/en/version3.x/pipeline_usage/OCR.html).

PaddleOCR already provides `paddleocr-mcp`, including `ocr`, `pp_structurev3` and
`paddleocr_vl` tools selected by model. Its current configuration supports explicit
local inference via `PADDLEOCR_MCP_PPOCR_SOURCE=local`, with a CPU dependency extra.
Evaluate this maintained server for document OCR before building another generic
wrapper. LocalKVM-specific observation binding remains separate work; an OCR MCP
by itself does not know which hardware observation a proposed click refers to.
[Official MCP documentation](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/integrations/mcp_server.en.md).

RapidOCR provides a lighter deployment comparison using Paddle-derived weights;
its current main configuration selects PP-OCRv6 small. It returns boxes, text,
scores and elapsed time. This is a deployment alternative, not proof of an
independent accuracy advantage. [Quickstart](https://rapidai.github.io/RapidOCRDocs/main/quickstart/),
[configuration](https://github.com/RapidAI/RapidOCR/blob/main/python/rapidocr/config.yaml).

## Fit with the existing MCP

Local inspection of `agent_kit/mcp_server.py` found screenshot, action, state and
ticket/request tools, with structured results and observation IDs. No OCR or
UI-element parsing tool is exposed in that inventory. `docs/computer-use.md`
describes optional `VisualWorker` perception/verification callbacks, so the
project already has a point where a perception backend can be evaluated.

My recommendation is to preserve the current control protocol and evaluate local
perception separately. Any derived geometry should retain the originating
observation ID, crop/scale and coordinate mapping. A stale observation must not
be made actionable by returning an OCR box. Recognition confidence is not a
calibrated probability that a control is clickable. Repeated labels and uncertain
matches should remain explicit ambiguities. Application success still requires a
fresh observation after the action.

For icon-only controls, OmniParser is the stronger component-level candidate.
UI-TARS is an optional orchestration reference: its SDK operator consists of
`screenshot()` and `execute()`, but the default host input executor would need to
be replaced for hardware control. Browser-use and UFO are not interchangeable
with a pixel-only remote-PC interface. [OmniParser](https://github.com/microsoft/OmniParser),
[UI-TARS SDK](https://github.com/bytedance/UI-TARS-desktop/blob/main/docs/sdk.md),
[browser session](https://github.com/browser-use/browser-use/blob/main/browser_use/browser/session.py),
[UFO architecture](https://github.com/microsoft/UFO/blob/main/ufo/README.md).

The [current MCP tools specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)
is a reference for future tool contracts. No protocol-version upgrade or compatibility
claim is made by this research.

## Deployment and license findings

- **Paddle/RapidOCR:** Apache-2.0 code; selected PP-OCRv6 weights are independently
  marked Apache-2.0. Check each pinned artifact rather than extrapolating to every
  optional model. [Paddle detector](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det),
  [RapidOCR model licenses](https://rapidai.github.io/RapidOCRDocs/main/model_licenses/).
- **MinerU:** current code has an Apache-derived license with additional conditions;
  GitHub reports `NOASSERTION`. Its current and older model checkpoints can have
  different licenses. Doclib telemetry is enabled initially; the documented opt-out
  is `MINERU_TELEMETRY_DISABLED=1`. [License](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md),
  [privacy configuration](https://github.com/opendatalab/MinerU#privacy-rules).
- **Marker/Surya:** current code is Apache-2.0; actual model licenses impose
  revenue/funding conditions and a competing-product restriction. An Apache badge
  is not sufficient for adopting the complete stack. [Marker model license](https://github.com/datalab-to/marker/blob/master/MODEL_LICENSE),
  [Surya model license](https://github.com/datalab-to/surya/blob/master/MODEL_LICENSE).
- **OmniParser:** repository CC-BY-4.0. Its current weights notes distinguish the
  new MIT YOLOv9 detector from earlier AGPL Ultralytics detectors; caption models
  are listed as MIT. Pin the chosen detector/checkpoint and check its exact terms.
  [Weights licenses](https://github.com/microsoft/OmniParser#model-weights-license).
- **Docling MCP:** the current wrapper README defaults to remote conversion despite
  older main-site guidance saying local. Explicit local setup requires the local
  extra and `DOCLING_MCP_CONVERSION_MODE=local`. [Current wrapper configuration](https://github.com/docling-project/docling-mcp#configuration).
- **UI-TARS:** local execution does not establish local inference; the official
  quickstart configures hosted model endpoints. [Quickstart](https://github.com/bytedance/UI-TARS-desktop/blob/main/docs/quick-start.md).
- **Optional services:** Marker's `--use_llm` defaults to a Gemini service; Unstructured
  documents telemetry opt-outs including `DO_NOT_TRACK=1`. Keep external processing
  out of the initial evaluation. [Marker hybrid mode](https://github.com/datalab-to/marker#hybrid-mode),
  [Unstructured](https://github.com/Unstructured-IO/unstructured).

Local inference can still return private OCR text to a hosted MCP client. Any future
private-data evaluation must follow the existing data/provider/task authorization
rules; local configuration is not proof of an end-to-end local route.

## Next evaluation, before choosing a winner

Start with synthetic screenshots in a separate Python 3.12 environment. Compare
RapidOCR/PP-OCRv6 small, PaddleOCR/PP-OCRv6 medium and Tesseract on the same corpus.
Select appropriate language models; do not assume a unified Latin model covers
Arabic. Use light/dark themes, small labels, display scaling, French accents, Arabic,
mixed scripts, repeated labels, compression, and partial/cropped text.

Measure character/word error, missed text, bounding-box alignment, p50/p95 latency,
cold-start time, RAM/VRAM and uncertain-match rates. Separate warm inference from
model downloads and loading. Pin package versions and model hashes. Test offline
operation after provisioning. Use the fake-device path to measure correct-target
selection and recovery without sending input to a real PC.

Add OmniParser only if icon-only tasks remain a measured failure class. Add a
document parser only when PDF/Office extraction is part of the actual task. For a
document-focused MCP, evaluate Docling plus MarkItDown first, with PaddleOCR as a
scan/OCR candidate. Rank actual engineering choices by verified task completion,
latency, privacy and maintainability while keeping repository lists star-sorted.

No claim of being the best is supported yet: that requires a shared evaluation
set, pinned competitors and measured outcomes. This research identifies candidates
and integration boundaries; it does not establish a performance winner.

## Full collected inventory

All 60 metadata results follow, including broader or lower-relevance repositories.
License values are GitHub API labels only; `NOASSERTION` or an empty value requires
reading the actual license. This appendix is a discovery inventory, not 60 approvals
or 60 full code audits.

| Rank | Repository | Stars | API license label |
| ---: | --- | ---: | --- |
| 1 | [microsoft/markitdown](https://github.com/microsoft/markitdown) | 193,727 | MIT |
| 2 | [browser-use/browser-use](https://github.com/browser-use/browser-use) | 119,956 | MIT |
| 3 | [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | 92,212 | Apache-2.0 |
| 4 | [opendatalab/MinerU](https://github.com/opendatalab/MinerU) | 83,064 | NOASSERTION |
| 5 | [tesseract-ocr/tesseract](https://github.com/tesseract-ocr/tesseract) | 77,321 | Apache-2.0 |
| 6 | [docling-project/docling](https://github.com/docling-project/docling) | 70,076 | MIT |
| 7 | [hiroi-sora/Umi-OCR](https://github.com/hiroi-sora/Umi-OCR) | 48,402 | MIT |
| 8 | [paperless-ngx/paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) | 47,648 | GPL-3.0 |
| 9 | [datalab-to/marker](https://github.com/datalab-to/marker) | 40,767 | Apache-2.0 |
| 10 | [ShareX/ShareX](https://github.com/ShareX/ShareX) | 40,608 | GPL-3.0 |
| 11 | [bytedance/UI-TARS-desktop](https://github.com/bytedance/UI-TARS-desktop) | 39,537 | Apache-2.0 |
| 12 | [naptha/tesseract.js](https://github.com/naptha/tesseract.js) | 38,809 | Apache-2.0 |
| 13 | [hankcs/HanLP](https://github.com/hankcs/HanLP) | 36,536 | Apache-2.0 |
| 14 | [ocrmypdf/OCRmyPDF](https://github.com/ocrmypdf/OCRmyPDF) | 35,228 | MPL-2.0 |
| 15 | [opendataloader-project/opendataloader-pdf](https://github.com/opendataloader-project/opendataloader-pdf) | 30,164 | Apache-2.0 |
| 16 | [JaidedAI/EasyOCR](https://github.com/JaidedAI/EasyOCR) | 30,121 | Apache-2.0 |
| 17 | [microsoft/OmniParser](https://github.com/microsoft/OmniParser) | 25,605 | CC-BY-4.0 |
| 18 | [deepseek-ai/DeepSeek-OCR](https://github.com/deepseek-ai/DeepSeek-OCR) | 24,118 | MIT |
| 19 | [datalab-to/surya](https://github.com/datalab-to/surya) | 21,578 | Apache-2.0 |
| 20 | [allenai/olmocr](https://github.com/allenai/olmocr) | 19,813 | Apache-2.0 |
| 21 | [lukas-blecher/LaTeX-OCR](https://github.com/lukas-blecher/LaTeX-OCR) | 16,604 | MIT |
| 22 | [Unstructured-IO/unstructured](https://github.com/Unstructured-IO/unstructured) | 15,677 | Apache-2.0 |
| 23 | [yusufkaraaslan/Skill_Seekers](https://github.com/yusufkaraaslan/Skill_Seekers) | 15,268 | MIT |
| 24 | [tisfeng/Easydict](https://github.com/tisfeng/Easydict) | 15,184 | GPL-3.0 |
| 25 | [sml2h3/ddddocr](https://github.com/sml2h3/ddddocr) | 14,900 | MIT |
| 26 | [HIllya51/LunaTranslator](https://github.com/HIllya51/LunaTranslator) | 14,012 | GPL-3.0 |
| 27 | [run-llama/liteparse](https://github.com/run-llama/liteparse) | 12,978 | Apache-2.0 |
| 28 | [datalab-to/chandra](https://github.com/datalab-to/chandra) | 12,677 | Apache-2.0 |
| 29 | [DayBreak-u/chineseocr_lite](https://github.com/DayBreak-u/chineseocr_lite) | 12,356 | GPL-2.0 |
| 30 | [getomni-ai/zerox](https://github.com/getomni-ai/zerox) | 12,253 | MIT |
| 31 | [dataelement/bisheng](https://github.com/dataelement/bisheng) | 12,110 | Apache-2.0 |
| 32 | [pymupdf/PyMuPDF](https://github.com/pymupdf/PyMuPDF) | 11,055 | AGPL-3.0 |
| 33 | [CVHub520/X-AnyLabeling](https://github.com/CVHub520/X-AnyLabeling) | 10,878 | GPL-3.0 |
| 34 | [zyddnys/manga-image-translator](https://github.com/zyddnys/manga-image-translator) | 10,569 | GPL-3.0 |
| 35 | [microsoft/UFO](https://github.com/microsoft/UFO) | 10,169 | MIT |
| 36 | [ripperhe/Bob](https://github.com/ripperhe/Bob) | 9,760 | Not detected |
| 37 | [YaoFANGUK/video-subtitle-extractor](https://github.com/YaoFANGUK/video-subtitle-extractor) | 9,686 | Apache-2.0 |
| 38 | [studio-dots-ai/dots.ocr](https://github.com/studio-dots-ai/dots.ocr) | 9,186 | MIT |
| 39 | [bytedance/Dolphin](https://github.com/bytedance/Dolphin) | 9,066 | NOASSERTION |
| 40 | [STranslate/STranslate](https://github.com/STranslate/STranslate) | 8,510 | MIT |
| 41 | [RapidAI/RapidOCR](https://github.com/RapidAI/RapidOCR) | 8,431 | Apache-2.0 |
| 42 | [jev-chat/jev-chat-jarvis](https://github.com/jev-chat/jev-chat-jarvis) | 8,230 | MIT |
| 43 | [Ucas-HaoranWei/GOT-OCR2.0](https://github.com/Ucas-HaoranWei/GOT-OCR2.0) | 8,227 | Not detected |
| 44 | [adithya-s-k/omniparse](https://github.com/adithya-s-k/omniparse) | 7,938 | GPL-3.0 |
| 45 | [Yuliang-Liu/MonkeyOCR](https://github.com/Yuliang-Liu/MonkeyOCR) | 6,651 | Apache-2.0 |
| 46 | [mindee/doctr](https://github.com/mindee/doctr) | 6,410 | Apache-2.0 |
| 47 | [run-llama/llama_cloud_services](https://github.com/run-llama/llama_cloud_services) | 4,271 | MIT |
| 48 | [swiftlang/swift-markdown](https://github.com/swiftlang/swift-markdown) | 3,453 | Apache-2.0 |
| 49 | [SoMarkAI/OXR](https://github.com/SoMarkAI/OXR) | 3,272 | NOASSERTION |
| 50 | [CatchTheTornado/text-extract-api](https://github.com/CatchTheTornado/text-extract-api) | 3,188 | MIT |
| 51 | [landing-ai/ade-cli](https://github.com/landing-ai/ade-cli) | 2,424 | Apache-2.0 |
| 52 | [opendatalab/OmniDocBench](https://github.com/opendatalab/OmniDocBench) | 2,146 | Apache-2.0 |
| 53 | [run-llama/semtools](https://github.com/run-llama/semtools) | 1,880 | MIT |
| 54 | [trailblazer/roar](https://github.com/trailblazer/roar) | 1,834 | MIT |
| 55 | [datalab-to/indra](https://github.com/datalab-to/indra) | 1,625 | Apache-2.0 |
| 56 | [enoch3712/ExtractThinker](https://github.com/enoch3712/ExtractThinker) | 1,604 | Apache-2.0 |
| 57 | [NanoNets/docstrange](https://github.com/NanoNets/docstrange) | 1,585 | MIT |
| 58 | [Topdu/OpenOCR](https://github.com/Topdu/OpenOCR) | 1,493 | Apache-2.0 |
| 59 | [html5lib/html5lib-python](https://github.com/html5lib/html5lib-python) | 1,221 | MIT |
| 60 | [aiptimizer/TurboOCR](https://github.com/aiptimizer/TurboOCR) | 1,152 | MIT |
