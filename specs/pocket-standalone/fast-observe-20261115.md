# Phone observation and drawing repair

The image-only route has a distinct fixture test. Compare its behavior with the [image-only observation tests](../../tests/test_observe_image_only.py) and the [review resolution](fast-observe-review-20261115.md). The deployment measurement below belongs to its original phone build.

The operator requested implementation with Opus after the image investigation. The
reported task had 10–35 s full-screen OCR, a dense read around54 s, intermittent
capture failures and stray drawing lines. These are historical user reports, not
a controlled before/after benchmark.

## Chosen changes

- Add explicit compact `observe(ocr=false)` for validated unmarked pixels. Keep
  OCR as the API default for existing consumers; phone guidance chooses the fast
  visual path and requests `ocr=true` with a pixel ROI only when text is needed.
  `image=false` remains text-only output, and cannot be combined with `ocr=false`.
  `find` requires OCR. No background OCR, cached observation or new provider.
- Keep source validation, observation/epoch binding, expiry, cancellation, exact
  pre-input revalidation and post-input verification. An image-only observation
  has zero marks and `screen_text_not_checked`; it cannot invent pointer marks.
  Key actions retain fast image-only post-observation. Existing raw-point engine
  control remains separately enabled and guarded.
- Keep 750ms download and3000ms processing age bounds. Opus owns safe capture
  diagnostics and evaluates bounded read-only recovery using the saved cadence
  reproducer. Do not infer historical failure stage from a shared error code.
- For drawing, inspect canvas focus, use robotic motion, batch a small shape's
  DRAG segments in one run and check its result with image-only observe. Human
  motion intentionally curves/overshoots; it is unsuitable for precise drawing.
  Validate held-button movement and release between segments synthetically;
  actual rendered-stroke accuracy remains a separate hardware result.

## Verification and rollout

Test-first fast observe, default OCR/ROI, pixel validation, cancellation, action
revalidation and post-image behavior; then affected suites, independent Opus
review, full suite and Ruff. Apply reviewed source with a backup and tracked-tree
equality check. Stage/verify a source-only phone bundle, preserve settings and
credentials, and update installed guidance. Measure frozen-frame image-only and
OCR on the phone, report median/worst and successes without promising sub-second
end-to-end behavior. Existing controller activation needs an orderly handoff.

## Progress

- Fast-observe regression red:7 behavior failures (unsupported OCR option); one
  test-fixture assertion corrected. Initial green:192 affected tests passed.
- Opus reviewed the root change with no blocking code finding. Raw-points-disabled
  guidance and its no-input test address the medium documentation finding.
- Final phone candidate:173 archive members,2175031 payload bytes,
  SHA256 `d2f0351918b4fb6753d9df0fd8f9537afda8e4f7d11da166aa8989a087ff4dd8`.
  Staged only at `~/.tmp/pocket-fast-release-20261115/pocket-agent`;
  all172 manifest payloads verified,237 synthetic phone tests passed in40.43s.
- Live capture/OCR and drawing-task measurements remain pending: the native
  phone agent was still actively making tool calls at20:11UTC. No competing
  hardware reader, input, service restart or phone installation was attempted.
- Final integration verification:5402 passed,11 skipped,260 subtests passed
  in197.30s. Ruff across agent_kit,wireless_kvm,kvm,tests,examples: clean.
  Full suite initially found2 catalogue snapshot mismatches; both expectations
  were updated for the reviewed `ocr` argument, then the full suite reran green.

## Measured and installed (20:19UTC)

The native phone task completed at20:13:53UTC. After checking that completion,
root ran the read-only benchmark from the staged source. No Resume, /connect,
target input or real image/text export. One successful1280x720 frame was retained
in phone RAM for every OCR comparison; identical-source OCR caching was disabled
between samples. A400x240 crop of that same returned image was used for ROI timing
(600x360 source-screen pixels at this scale). Counts are detections, not accuracy.

| Measurement on Redmi | Samples | Median | Worst |
| --- | --- | --- | --- |
| Complete successful image-only observe | 6 | 1.209s | 3.317s |
| Last5 warm image-only observes | 5 | 1.194s | 1.238s |
| Capture stage inside successful observes | 6 | 0.960s | 3.089s |
| Frozen-frame image-only PNG processing | 5 | 0.182s | 0.185s |
| Frozen full-frame OCR,50 marks each | 3 | 11.737s | 16.088s |
| Frozen crop OCR,12 marks each | 3 | 5.302s | 11.539s |

The first2 of8 observe attempts failed in6.017s and6.008s without structured
capture_reason/timings. They are not counted as successful latency samples. This
probe opens diagnostic sockets while the existing controller is idle; the ESP's
two-slot LRU remains a possible confounder. Failure cause and sustained reliability
are unresolved. No stale candidate was knowingly admitted. Model thinking/network
time and action/application success are not measured by this table. Small-area
OCR remains variable; do not promise1s ROI reads or sub-second full cycles.

Source committed as776f94a and installed in the desktop project with backup
`herdr-work/localkvm/backup-before-fast-observe-2026-11-15`; tracked-tree equality
verified. Live314 tests passed/3 skipped in28.11s, Ruff clean.

Phone installation changed23 source/instruction files, verified172 payloads, and
preserved operator settings, credentials and launchers. Backup:
`~/.local/state/pocket-agent/backup-before-fast-observe-20261115T201905Z`.
Installed-code31 tests passed in4.56s. The already-running Codex/MCP processes were
not killed or restarted. Close the idle phone Codex session and run
`pocket-codex resume --last` to activate the update while resuming the conversation;
the installed CLI's `resume --help` confirms `--last`. Actual rendered stroke
quality and long unattended operation remain unverified.

Operator scripts are saved under `herdr-work/localkvm/research/`:
`measure_fast_observe_phone.py` and `install_fast_phone_source.py`. Both are also
under the phone's owned `.tmp/pocket-codex-20261113/` staging directory. The source
installer was smoke-tested synthetically before deployment and never touches
operator settings. Initial benchmark setup failures occurred before capture
because the staged launcher had no certificate; its normal credential loader was
then pointed at the existing installed private directory. No credential was shown.
