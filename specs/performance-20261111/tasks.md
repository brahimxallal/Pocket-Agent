# Performance upgrade tasks

The recorded timing and model evaluations belong to this milestone. A passing synthetic test cannot establish which tools an active client exposes. Recheck the original pending client task at session startup using the [MCP guide](../../docs/agentic-mcp.md). [Historical review](../../docs/research/performance-review-20261111.md)

- [x] P01 Recover completed history and inspect current bottlenecks.
- [x] P02 Define scope, ownership, accuracy gate and safety boundaries.
- [x] P03 Run full synthetic baseline and preserve source-only originals.
- [x] P04 RED/GREEN: content-free observe/action stage timings with unchanged safety.
- [x] P05 RED/GREEN: remove internal base64 round trip; benchmark synthetic frames.
- [x] P06 RED/GREEN: bounded image-token launcher profiles and exact reuse checks.
- [x] P07 Benchmark 1024/768/512/256 sequentially; repeat/holdout 768 for additional evidence.
- [x] P08 Review each implementation against spec, then review final code quality.
- [x] P09 Run focused regressions, Ruff and full tests; resolve introduced failures.
- [x] P10 Retain baseline when no candidate qualifies, verify health and document limits.
- [x] P11 Clean named scratch artifacts, preserve rollback source and useful records.
- [x] P12 RED/GREEN: exact-bound one-entry OCR detection cache; real synthetic CPU
  benchmark, fresh-binding/error/concurrency regressions and independent review.

## Evidence

- Baseline: Python 3.12 full `tests` suite, 3439 passed, 1 skipped,
  260 subtests passed in 91.40 seconds. The first sandbox run hit Windows temp
  permissions; the elevated synthetic run passed. No baseline code failure.
- Source-only originals plus SHA-256 manifest are retained at
  `.tmp/performance-20261111/before` for review and rollback.
- Exploratory CPU perception: generated 22-text panel, warm OCR plus overlay
  1501.7 ms at 1280px, 1473.4 ms at 960px, 1419.2 ms at 640px. This single-panel
  difference does not justify reducing default resolution.
- CPU thread probe: default 1469.6 ms, one thread 3267.7 ms, two 1845.8 ms,
  four 1470.0 ms; identical text/box hashes on this panel. Retain defaults.
- Timing RED: 12 missing-field failures; GREEN: 614 focused tests in 20.70 s
  and Ruff. Independent source review found no actionable issue. Tests for exact
  response-key sets were extended only for the additive `timings` field.
- Raw JPEG RED: 13 expected failures; GREEN: 274 passed, 2 deselected, plus
  2 benchmark tests and Ruff. Independent source review found no actionable issue.
  Paired synthetic full-adapter medians improved 0.64-4.20 ms; exact output and
  stable metadata matched. One p95 worsened, so tail improvement is not claimed.
- Launcher RED: 19 failed, 5 passed; GREEN: 24 passed. Benchmark accounting/gate
  RED: 4 failed; GREEN: 4 passed. Reviewer identified an exact-20-percent floating
  comparison false rejection; direct latency comparison and boundary regression
  fixed it, and the independent reviewer closed the finding.
- All 480 synthetic Holo requests completed without errors/timeouts. The 768
  profile reproduced its roughly 28% speed gain but lost baseline-hit cases;
  holdout accuracy fell from 58/60 at 1024 to 53/60 at 768. Retain 1024.
- OCR cache focused verification: 88 passed, 1 native-backend test deselected
  during isolated model benchmarking. Native verification is included in the
  final full-suite result below.
- Ruff passed all 16 changed production/test Python files.
- Full integration initially caught the protected MCP instruction hash. Restore
  original review/full instruction strings; retain efficiency advice in docs.
  Existing golden assertions were not changed. Focused MCP/timing: 91 passed.
- Final Python 3.12 suite: 3505 passed, 1 skipped, 260 subtests in 105.63 seconds.
  Python 3.14 affected paths: 513 passed, 1 skipped, 19 subtests in 23.23 seconds.
- Native OCR paired comparison: identical generated frame/fresh IDs
  1563.10 to 22.23 ms, exact pixels and full metadata equal. Changed epoch
  1557.29 to 1569.40 ms; no changed-frame speed claim. Native backend included
  in the final Python 3.12 suite. Independent source/evidence reviews closed.
- Integrator confirmed healthy Holo alias, PID 12132, one model process,
  127.0.0.1:8080 only, offline and 1024-token bounds. No controller started.
- Removed 17 verified generated test directories; kept source snapshots and
  useful synthetic measurement records. Active feature marker points here.

## Outstanding operational acceptance

- [ ] The current Codex session must expose observe/act/retrieve/status/control.
  They remain absent despite passing source/fake-stdio discovery tests. No host
  configuration was modified or extra controller launched to work around this.
  Later live-demo authorization allowed a single temporary stdio controller;
  it discovered all five real tools. Native conversation registration is still
  absent; saved configuration remains unchanged.
- [x] Freshly verify target connection and final paused/released state. Later
  operator-authorized demo connected with video, HID and absolute pointing;
  final close confirmed physical neutral release. See live evidence below.
- [x] Complete the requested live feature examples through one temporary stdio
  controller: observation/OCR reuse, local retrieval, Holo-selected clicking,
  keyboard input and verified editor typing. Native conversation registration
  remains the separate open item above.

## Live PocketAgent demonstration

Operator explicitly authorized target-PC feature examples and full execution.
One temporary stdio controller used full mode with 12-action/600-second limits,
French layout, the existing model and a dedicated synthetic retrieval corpus.
No saved host configuration changed. An initial failed connection ended without
clicks or typing; a later authorized attempt connected successfully.

- All five tools discovered over real stdio. Active status confirmed full mode,
  video, HID, absolute pointing and French layout after authorized Resume.
- A fresh full-screen observation showed the GNOME desktop. ALT+F2 was delivered
  and the returned image showed the command dialog. This verified keyboard input
  and automatic post-action observation. One earlier expired observation was
  rejected before action admission.
- Typing was refused on changed source bytes, with `dispatch_attempted=false`.
  No text was sent. A later fresh typing proposal was refused by the time limit.
- Stable 400x80 dialog-title ROI: first OCR 2071.275 ms, second 1.702 ms, with
  identical source SHA-256, geometry, source generation and control epoch but
  fresh observation IDs. Capture remained about 1074 ms, so the second complete
  observe still took 1076.876 ms. This live example does not imply universal speed.
- Local retrieval found ORANGE-742 in the dedicated generated demo note. Only
  that one 134-byte synthetic file was read by retrieval.
- The 600-second action-time limit auto-stopped input. Status later reported
  1169.687 seconds elapsed and two admitted actions; only ALT+F2 was dispatched.
  No limit reset or automatic Resume was attempted. Final explicit controller
  close reported `physical_release_confirmed=true`, then exited with code 0.
- The operator approved continuation with a 30-action/3600-second allowance.
  Four actions were admitted before the typing patch. The integrator then closed
  that controller with physical neutral release confirmed. At 22:57 UTC on
  2026-11-11, a patched temporary controller started with 26 actions/2900 seconds,
  preserving the remaining bounded allowance rather than resetting the budget.
- A long typing attempt reached the 30-second input deadline between reports.
  The host patch selects existing fast 6/4 ms pacing and attempts one neutral
  release on interruption while retaining unknown outcomes, no replay and the
  disconnect latch. The integrator verified four expected regression failures
  before the patch, then 21 focused passes, one synthetic TLS pass and Ruff clean
  across all three changed Python files.
- Live verification typed the 25-character `gnome-control-center power` correctly
  in 5263.942 ms of input execution. The returned screenshot confirmed the text
  with no repeated ending character. This is one observed command, not a maximum
  throughput claim.
- Holo initially returned a wrong point for Automatic Suspend, which was absent
  from the General pane. The integrator rejected the point visually without
  clicking it, then navigated to Power Saving. Holo selected that tab and an
  exactly bound click succeeded as ticket 4 after earlier validation rejections
  that sent no input. Its successful observation measured grounding 599.877 ms,
  cached OCR 1.994 ms, capture 1132.467 ms and total 2266.344 ms. Earlier changed
  crops took about 9.5-10.2 seconds for grounding; the fast result is not a general
  changed-screen speed claim.
- The Power UI visibly confirmed automatic suspend on battery and when plugged
  in, automatic screen blanking and Dim Screen were all off. Automatic Power
  Saver on low battery was left unchanged.
- A new blank editor document preserved the existing document. The synthetic
  25-character `PocketAgent - fast HID OK\n` input took 5280.525 ms; OCR recovered
  the exact visible text and the returned image confirmed it. The unsaved demo
  document was left open.
- Final pre-close status confirmed video, HID and absolute pointing up, French
  layout, full mode, 26-action/2900-second process limits, 16 admitted actions and
  684.25 seconds elapsed. Including the four pre-patch actions, the continuation
  used 20 of its authorized 30 actions. Exit paused and confirmed
  `physical_release_confirmed=true`; the driver exited with code 0 and no
  controller remained. The local Holo service finished with health `ok`.
- All requested live feature examples completed through the temporary transport.
  The native conversation still lacks the five tool registrations; all five real
  MCP tools were available through the single temporary controller.
- The integrator removed the current screenshot and the exact synthetic TLS test
  temporary directory. Target changes were visually confirmed; uncertain input
  was not replayed.
