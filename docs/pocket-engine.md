# Pocket Agent engine mode

Engine mode lets the agent send many inputs in one call, at device speed, and
look at the screen only where a script says to. It is off unless the operator
starts the compact wireless server with `--engine`. Without that flag the five
tools and all existing behavior are unchanged.

After explicit Resume, the compact wireless client checks device health every
two seconds while idle, including time spent waiting for AI reasoning. It uses
the existing status connection and skips active capture/input operations. A
connection failure or changed device/capture generation latches Pause and
invalidates old observations; recovery requires explicit Resume and a fresh
observation. Detection includes network timeout/retry time, so it is not a
two-second guarantee. Pause suppresses these checks and close stops the worker.
This is client-side detection while its process is running, not a firmware idle
ownership lease. It does not restart stalled USB capture hardware.
An idle poll tolerates a frame classified as merely `late`; a confirmed stall,
generation change, and ordinary observation/input checks still stop control.

On 2026-11-12, an operator-authorized run from the Redmi to a GNOME Linux target
verified a scratch-editor sequence, all three French typing profiles, pointer
delivery and a click-and-type checkpoint. These used the existing engine/client
directly; end-to-end MCP approval execution remains unverified. See the
[hardware measurements](hardware-acceptance.md) and the [device protocol](wireless-protocol-v3.md).
The PC checkout retains the speed study in `docs/research/pocket-agent-speed-20261112.md`.

## Start

Append the options to the usual launcher (the address is a documentation
example):

```powershell
& .\wireless_kvm\start-agent.ps1 -DeviceUrl https://192.0.2.20 -KeyboardLayout fr `
  --engine --profile normal --target-os windows
```

| Option | Meaning |
| --- | --- |
| `--engine` | Adds the `run` tool and text-only observations |
| `--profile robotic\|normal\|human` | Default execution profile (default `normal`) |
| `--profile-lock` | Scripts and calls may not choose another profile |
| `--target-os windows\|linux\|macos\|android\|ios\|unknown` | Checked by `REQUIRE os` and used to filter workflows |
| `--workflow-dir PATH` | Library to load (default: this checkout's `workflows/`) |
| `--workflow-save-dir PATH` | Where `save_as` may store a script after a fully successful run |
| `--engine-raw-points` | Allow `@x,y` targets in scripts |
| `--pin-certificate` | Recognize the device by its certificate when its address changed |

These are startup choices. Tool arguments, screen text and retrieved text cannot
turn engine mode on, widen it or pick a profile when it is locked.

## Profiles

| Profile | Typing | Pointer | Use it when |
| --- | --- | --- | --- |
| `robotic` | One report per character (the next key goes down as the previous comes up); no added delay | Jumps straight to the target; 12 ms click | The target is known to accept it. Check typed text once per application: some remote sessions, games and firmware screens need `normal` |
| `normal` | Press and release per character, 12 ms hold, 8 ms gap | Jump, 30 ms dwell, 30 ms click | Everyday use; the default |
| `human` | About 55 words per minute with natural variation, shift pressed before its key, longer pauses after words and sentences | Curved path whose duration follows distance, small overshoot on long moves, 60 to 150 ms dwell | The application misbehaves with instant input, or a person is watching |

A profile is data for one timeline compiler, so all three use the same transport
and safety checks. A script can switch with `PROFILE`, unless locked.

## Scripts

One statement per line. `#` starts a comment.

```text
KEY win+r
EXPECT "Run|Exécuter" IN bottomleft WITHIN 2500
TYPELN powershell
EXPECT "PS C:" WITHIN 6000
TYPELN Get-NetAdapter | Format-Table Name,Status,LinkSpeed
READ IN center AS adapters
```

| Statement | Effect |
| --- | --- |
| `KEY combo [combo ...] [xN]` | Tap key combinations in order, N times |
| `HOLD combo`, `RELEASE [combo]` | Keep keys down across statements (released at the end and on any failure) |
| `TYPE text`, `TYPELN text` | Type the rest of the line; `TYPELN` adds Enter |
| `WAIT ms` | Pause, timed on the device |
| `CLICK`, `DCLICK`, `RCLICK`, `MCLICK`, `MOVE` + target | Pointer actions |
| `DRAG target TO target` | Press, move, release |
| `SCROLL up\|down n [AT target]` | Wheel notches |
| `EXPECT condition [WITHIN ms] [ELSE STOP\|CONTINUE]` | Checkpoint; default 3000 ms and stop |
| `READ [IN region] AS name` | Return the text of a region in the result |
| `PROFILE name` | Switch profile |
| `CALL workflow name=value` | Run a stored workflow |
| `REQUIRE os name`, `REQUIRE layout fr\|us` | Refuse before any input if the target differs |

Targets are quoted text as seen on screen: `"Save"`, `"OK|Valider"` for either
label, `"Open" #2` for the second match, optionally `IN top`. A target that
matches more than once without `#n` stops the script instead of guessing.
Use `EXPECT EXACT "12 of 13" IN bottomright` when one digit changes the meaning.
It requires a complete OCR line to match after Unicode, case and whitespace
normalization. The existing text matcher also accepts partial and fuzzy matches.
`EXPECT CHANGE IN region` compares that part of the screen against the preceding
checkpoint or initial frame. `EXPECT STABLE IN region` compares successive fresh
captures of that region. Both use pixels without OCR. Choose a region that
contains the expected change and inspect the resulting state. Regions are `top
bottom left right center topleft topright bottomleft bottomright` or
`x,y,w,h` as fractions. Lines such as `GUI r`, `CTRL ALT DELETE`, `STRING text`
and `DELAY 500` are accepted with their usual meaning.

### Verify the final action with a screen receipt

Use `EXPECT RECEIPT` when the application displays a new, identifiable
confirmation for the requested change. For example, suppose saving revision
47 in a test application displays its revision number and destination.

```text
KEY enter
EXPECT RECEIPT "Revision 47 saved" IN bottom AT "Report folder" IN top WITHIN 3000
```

Use a distinct literal for each label and an explicit region for each. Each
literal may contain up to 511 characters after parameter expansion. Receipt
matching compares complete OCR lines, including case and whitespace. Choose a
revision number or other confirmation specific to the requested change.

Pocket takes a baseline immediately before dispatching the input associated
with the receipt. If the receipt already appears in its region, Pocket returns
`receipt_preexisting` and holds that input. Earlier inputs in the script may
already have run. A click, drag or scroll whose target was located on screen
must also have matching grounding and baseline images. A changed screen returns
`stale_observation` before the bound input is sent.

After dispatch, Pocket looks for one receipt and one destination on the same
newer frame, in separate OCR boxes. Missing or ambiguous matches continue
polling within the deadline. With the default `ELSE STOP`, a timeout stops the
script with `expectation_timeout`. If the save actually completed without
showing a receipt, inspect its result before deciding what to do. Repeating
the write can duplicate it. This follows the distinction between polling an
assertion and replaying a request with side effects. [Playwright assertions](https://playwright.dev/docs/test-assertions) · [AWS guidance on idempotent retries](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/)

The whole script, including called workflows, is checked before the first key:
key names, every character against the keyboard layout, limits, and `REQUIRE`.
Secrets cannot be typed from a script; use `act` with a secret template.

With operator startup `--engine-raw-points`, pointer targets may use `@x,y`,
where both coordinates are normalized fractions in `[0,1]`, never pixels.
For example, `MOVE @0.25,0.5` moves a quarter across and halfway down the screen.
Observe first and convert using that frame's dimensions. Pure pointer movement
does not need OCR labels. `MOVE @400,300` is invalid even with the option enabled.
The Termux launcher forwards this option only when its operator settings contain
`ENGINE=1` and `ENGINE_RAW_POINTS=1`; restart the controller after changing it.
Pause, epoch binding, cancellation and input acknowledgement checks still apply.

For precise drawing, verify the intended canvas and focus visually, then select
`profile:"robotic"`. The human profile deliberately bends pointer paths and may
overshoot. A DRAG moves to its start with the button up, presses, moves to its end
while held, then releases. Several DRAGs in one run batch separate strokes without
per-segment OCR. HOLD is for keyboard keys, not mouse buttons. Check one small
shape's result with `observe(ocr:false)` before continuing; do not replay uncertain
input or assume delivery proves a correct drawing.

## SEE: Jev perception (optional)

SEE asks a visual question or locates a described target; its answers are
untrusted perception and never authorize input. It is off unless the operator
starts the server with both `--jev-key-file PATH` and `--jev-send-screens`.
Without vision, prevalidation refuses every SEE before any input; it never
silently falls back to OCR. See the [Jev startup contract](agentic-mcp.md#jev-perception-tier-optional).
The full design is in `specs/jev-router/spec.md` in the PC checkout.

```text
EXPECT SEE "a terminal window has a ready shell prompt" IN top WITHIN 3000 ELSE STOP
CLICK SEE "the New Note button" IN center
CLICK SEE "the 'Créer' button"
DRAG SEE "the document icon" TO SEE "the folder icon"
SCROLL down 2 AT SEE "the results list"
```

`EXPECT SEE "statement" [IN region] [WITHIN ms] [ELSE STOP|CONTINUE]`
uses one statement, without `|` alternatives. A value >= 0.85 passes; <= 0.15
means fail for that frame, and values between are uncertain. Fail and uncertain
keep polling fresh frames until the deadline and one final look, using the
same bounded settle wait after input as text checkpoints; timeout or a Jev error
never passes. Checkpoints record only the rounded probability and outcome,
with request time under `vision_ms`.

`SEE "description" [IN region]` works wherever a target is accepted, including
CLICK, DCLICK, RCLICK, MCLICK, MOVE, both DRAG ends and SCROLL AT. It accepts no
`#n`: presence must be >= 0.85, the selected count must not be none, the
probability of several must be < 0.50, box confidence must be >= 0.55 and box
area <= 0.25 of the frame. A box narrower or shorter than 0.03 of the frame
gets one crop refinement, whose confidence and proximity must pass before use.
After those gates, every final point needs one verification request on the same
frame: a local 360 x 280 px crop, clamped inside the frame (smaller for small
frames), with a red ring (radius 9 px, width 3) and crosshair (16 px arms, width 2).
The exact noul is "The red crosshair is inside the clickable area of {describe}";
`>= 0.85` passes. If that verification fails and the description contains exactly
one label in single quotes, such as `SEE "the 'Créer' button"`, the engine reads
local OCR only around the coarse box: 3x its size, at least 400 x 240 px, clamped
inside the frame and restricted to IN bounds. One unambiguous label span supplies
a snapped point, which must pass another Jev verification at >= 0.85. Missing or
ambiguous OCR, no reader/quoted label, or a failed snapped-point verification
leaves `unverified_target` and stops before input. Use an explicit OCR text target
or return to the brain. The coarse gates and small-box refinement still apply.
A target uses two requests, or three with refinement; a matched OCR snap adds
one verification request. All use the same frame, with no second capture.
Single quotes inside the double-quoted description already work; no new syntax.
Thresholds are operator startup choices; `--jev-tap-threshold` adjusts the box
confidence floor. READ and exact typing checks stay on local OCR.

The experimental icon contact-sheet strategy was removed on 2026-11-16 after
its frozen-frame phone benchmark showed no improvement. Normal box refinement,
crosshair verification, quoted-label OCR snap and exact text targeting remain.
The retired candidate CLI options are no longer supported. An old
`JEV_ICON_CANDIDATES=0` setting is accepted as a no-op; enabling it is refused.

With vision enabled, ordinary text targets such as `CLICK "Albums"` also get a
fast path. One Jev request asks whether the text is present, how many separate
places show it (none, several, one), and its box. Presence >= the configured
presence threshold, one at probability >= 0.5, and box confidence >= 0.3 allow
local OCR of the same expanded crop. Accept only one unambiguous `find_text`
match at `exact` priority, with no explicit `#n`. Word, substring or fuzzy crop
matches and every explicit `#n` (including `#1`) fall back to the original
full-frame/IN-region OCR selection, retaining its priority, alternatives and nth
rules. Point normalization and baseline behavior stay the same. Jev is only a
crop hint; OCR determines the text point, so these targets need no Jev verification.
For `"Save|Enregistrer"`, Jev is asked only about Save; OCR matches either label.
Duplicates outside the crop rely on Jev's untrusted count question, not OCR;
this does not prove uniqueness across the frame/all alternative labels or
absolute equivalence to full-frame selection.
Any refusal, error, missing match or crop ambiguity also silently falls back
to the original OCR path. Cancellation still stops.
Results add `text_fast_path` hit/fallback counts and retain `vision_ms`/`read_ms`.
Without vision, quoted text targets keep their existing OCR behavior.

Measured **synthetic, PC, 2026-11-13** (12 screens, 60 targets): box centres missed
14/60 accepted targets; Save missed on all 12 screens. Marked-point verification
at 0.85 let through 0/60 wrong points, costing about 0.35 s per extra request.
These measurements describe the synthetic set. The PC checkout’s `specs/jev-router/spec.md`
records the U2 target-verification results.

Lead-reported **real frame, PC, 2026-11-13**, one fixed 1920 x 1080 YouTube
browser frame with hand-marked truth boxes: screen checks were 6/6 correct and
decisive in one 484 ms request. Verified Jev targets yielded 2 hits, 0 wrong and
6 refusals (verification 0.01-0.83 despite presence 0.97-0.99). Full-frame PC OCR
found every label in 2.5-4 s. The hybrid prototype converted 5/6 previously
refused targets into exact hits, 0 wrong, with crop OCR taking 0.2-0.9 s on PC.
These are one-frame measurements. Phone full-frame reads took 7-34 s and one
small ROI read about 0.9 s. Lower phone OCR cost is expected when the fast path
hits, but total phone latency and acceptance rates remain estimates to be
measured. Fallback adds Jev latency and possibly a crop read before full OCR.

Every request sends a screenshot or crop to TypeSafe in the United States;
its policy says inputs are not used for training but retention has no fixed
period, and zero retention requires an enterprise arrangement. Under the operator's
standing approval (2026-11-13) after reviewing those terms, Pocket Agent may send
any target screen to TypeSafe Jev for perception when
enabled by these operator startup flags (this approval covers TypeSafe Jev only
and no other provider). The PC checkout records this in root `AGENTS.md` and
`specs/jev-router/spec.md`. This work package uses synthetic fixtures unless the operator
approves a specific external run. Records retain counts,
timings, probabilities and error codes rather than images or question text.

## What happens at run time

At `76b76b3`, Windows and Termux produced the same results on 200 synthetic cases per host. With
truthful screens, explicit receipts confirmed 10 saves, left 80 negative controls unverified and
left five successful saves with no visible receipt unverified. All five fabricated application
receipts passed the visual check despite no storage write. When persistence matters, read the saved
object back independently. The Redmi’s native OCR also matched all 20 generated-panel expectations.

- Consecutive input statements become one timeline and one device request on
  v3 firmware. On older firmware the same timeline goes report by report.
- `EXPECT`, `READ` and text targets fetch one frame and read only the region
  asked for. An unchanged frame is not read again.
  When several regions change, a crop that needs more context may expand. Other
  crops whose coordinates stay identical are read only once during that read.
  Expanded or merged crops are inferred again; results never carry across a
  failed read. This saves repeated work, not the first full-screen inference.
- A click on a text target uses the frame that was just read; there is no
  second capture before the click.
- A text/NOT checkpoint that has not passed gets one final fresh capture requested
  at/after its deadline. This covers a UI transition during a slow read. A timeout
  never counts as a pass. Synchronous OCR can overrun the budget: the in-flight
  read can finish, followed by at most one final capture/read. CHANGE/STABLE
  retain their existing deadline semantics.
- After input, text/NOT checkpoints first poll frame metadata until a newer frame
  repeats its CRC (or reports stable >= 2). The wait is bounded by 600 ms and the
  remaining checkpoint budget, reported as `settle_ms`. Missing metadata keeps
  the previous immediate-capture behavior. Cancellation is checked between polls,
  captures and reads.
- The script stops at the first failed checkpoint, missing or ambiguous target,
  unconfirmed input, Pause, release, cancel or epoch change. Held keys are
  released once. Nothing is retried or replayed.
- The result is text: counts, timings, the `READ` values, each checkpoint's
  outcome, and on failure the failing line, a code and up to 40 nearby screen
  lines. With `"image": true`, a successful script returns the final EXPECT or
  READ image, or takes one settled image after the final input. This adds no
  OCR. Inspect that image directly. It carries no marks for a subsequent act.
  On failure, an available diagnostic frame may predate the failed step.
- `application_success` is `effect_observed` when a receipt for the final
  input passed and all declared checkpoints passed. This records the visible
  application response. Durable storage may require an independent check.
- A read-only run with at least one passing checkpoint and no failed
  checkpoints reports `checkpoints_passed`.
- Other runs report `unverified`, including an acknowledged input followed by
  ordinary text or stability checks. A later input requires its own receipt.

## Authority

- Review mode (`--autonomy off`): the first `run` stores one approval for the
  exact expanded script, profile and control epoch and sends nothing. Approve
  it with the usual local command, then repeat the call with `approval_id`.
- Full mode: one audit row per script holding only its SHA-256 and counts.
  Every input statement counts against `--autonomy-max-actions`; a script that
  needs more than what remains is refused before any input.
- While a script runs, `observe` and `act` are refused. `control pause`,
  `release` and `cancel` stop it.

## Workflows

Stored scripts live in `workflows/<os>/<name>.pks` with a short header. The
shipped set opens terminals, an elevated shell, the Run dialog, Settings pages
and Task Manager on Windows, the terminal and Settings on GNOME, and read-only
diagnostics for both. **The unmodified `gnome.terminal` workflow was attempted
on the target and stopped at its search checkpoint. The other shipped workflows
remain parsed/prevalidated only.** A separate prompt-guarded `free -h` sequence
passed on the real terminal. Treat each shipped workflow's first successful run
as acceptance still to be established.

```json
{"list": true}
{"match": "browser find", "workflow_os": "macos"}
{"match": "open admin powershell"}
{"workflow": "windows.ipconfig"}
{"workflow": "windows.settings", "params": {"page": "display"}}
```

`match` is a word-overlap search; it never calls a model. With
`--workflow-save-dir`, `"save_as": "name"` stores a script as `user.name` after
it ran successfully once.

A saved macro with `effect_observed` records `screen receipt observed on
saved run`. This describes that run only. Other successful macros record
`run completed; application effect unverified`. The catalog shows the same
unverified status for older automatically generated success and checkpoint
labels, while preserving the original script bytes. A failed checkpoint
prevents saving, including when the script used `ELSE CONTINUE`.

When recall omits parameters from a workflow card, use
`{"describe":"user.example","summary":true}` to retrieve exact parameters,
target OS and verification metadata. Plain `describe` also returns the script.

Use the optional `workflow_os` on `list` or `match` to find entries for the
desktop the operator is using. The response includes `configured_target_os`
for comparison. Omitting the filter searches all entries. On Windows, Linux,
and macOS, the browser Find workflows open the search field in the focused
browser and check for a visible English or French Find prompt. A browser that
hides this label can time out after the shortcut. Inspect the returned state
before entering a query, including after a timeout.
Choose a visible app control when a platform cannot be identified or its
workflow's OS requirement fails. When saving a raw script, `workflow_os` sets
the catalog label and must match the configured execution OS. A saved copy of
a named workflow inherits its original platform and must satisfy the same check.
Execution checks the launcher OS and all REQUIRE statements.

Chrome documents Ctrl+F on Windows and Linux, and Command+F on macOS.
[Chrome keyboard shortcuts](https://support.google.com/chrome/answer/157179?hl=en)

With Jev enabled, a script can follow a browser Find workflow with
`EXPECT SEE "The browser Find bar is open and its search field is focused"`
before typing. When evaluating desktop upgrades, choose an observable
completion condition (for example, the intended phrase is selected in the
document) and time the whole task. This applies the outcome-based evaluation
approach used by OSWorld. [TypeSafe image inputs](https://docs.typesafe.ai/images.md)
and [OSWorld](https://arxiv.org/abs/2404.07972).

## Local OCR measurements

`POCKET_OCR_THREADS` accepts a single integer digit 1 through 8 and sets ONNX
Runtime intra-op threads before the text reader creates its models. Unset leaves
the existing runtime default. Invalid values fail before loading OCR models.
Measured on the Redmi: leave it unset (table below). Detection stays at max-side
1920; recognition crops and returned boxes retain full-image coordinates.

**The synthetic size comparison did not transfer to a real captured frame and
must not be used to pick a detector size.** The lead's phone measurement of a
1920x1080 editor frame (51 lines, 100 characters each) found that 1920 read 51
lines with 41/41 known lines exact in 31.8/32.5 s. At 960 it produced 344
detections split into word fragments, 0/41 exact, and took 40.5/41.1 s.
These are lead-reported phone measurements; the development synthetic set did
not predict the fragmentation or slowdown. The generated --sizes comparison
remains a fixture diagnostic and no longer recommends a size.

### Phone measurements on real frames (Redmi, 2026-11-12 and 2026-11-13)

Full 1920x1080 frames captured from the GNOME target and read on the phone,
default thread setting unless stated. Two reads per configuration where two
values are given.

| Screen | Lines read | Read time |
| --- | ---: | ---: |
| Search overview, nearly empty (fresh process, model load included) | 8 | 6.7 s |
| Small editor window | 21 | 10.7 s |
| Maximized editor | 34 | 21.6 s |
| Maximized editor, full | 51 | 30.7 to 34.4 s |

Detector size on the 51-line frame (41 lines known exactly):

| Max side | Detections | Exact lines | Read time |
| ---: | ---: | ---: | ---: |
| 1920 | 51 | 41/41 | 31.8 / 32.5 s |
| 1600 | 137 | 1/41 | 34.8 / 29.3 s |
| 1280 | 400 | 0/41 | 53.6 / 55.2 s |
| 960 | 344 | 0/41 | 40.5 / 41.1 s |

Below the native size the detector splits lines into word fragments, so
whole-line matching fails and recognition gets more, smaller crops.

Threads on the same frame at 1920:

| `POCKET_OCR_THREADS` | Read time |
| --- | ---: |
| unset | 34.4 / 32.7 s |
| 1 | 84.3 / 79.7 s |
| 2 | 46.5 / 42.8 s |
| 4 | 36.2 / 32.7 s |
| 6 | 36.1 / 34.2 s |
| 2, pinned to the two 2.0 GHz cores | 47.0 / 43.6 s |
| 4, pinned to those two cores | 60.6 / 54.8 s |

**Leave the variable unset on this phone.** Reading is bound by the CPU: a few
seconds per frame plus roughly half a second per full 100-character line. What
helps is reading less and deciding correctly: a region on `EXPECT`, `STABLE`
before `READ`, and the final look after a slow read. The updated workflows have
not run on the target yet; the capture stalled before that test (see
[hardware acceptance](hardware-acceptance.md)).

Use an existing, locally supplied representative image to measure on the phone.
The helper never captures a screen or connects to the boards, blocks network
calls, and prints counts/timings only, without paths, OCR text or expected text.
From the updated checkout in Termux:

```sh
env -u POCKET_OCR_THREADS python -B tests/benchmark_textreader.py --image LOCAL_IMAGE.png --repeats 2
POCKET_OCR_THREADS=2 python -B tests/benchmark_textreader.py --image LOCAL_IMAGE.png --sizes --expected '["known whole line 1", "known whole line 2"]' --repeats 2
```

Without --sizes the supplied image uses 1920. With --sizes it compares
1920/1600/1280/960 on that same image. Optional --expected takes a JSON list of
whole lines; matching is exact and does not join word fragments or use fuzzy
matching. The report gives each sample's lines read, exact matches (null when
no expected list was supplied), read times, and median ms. Models are warmed
separately; every measured read uses a fresh cache binding. Repeat with thread
values 1, 4 and 8 on the phone and record the controller and image provenance
alongside the counts. Keep private images and expected text local.

The stock GNOME search checkpoint uses the top half and a 12 s budget. After
launch it waits for STABLE (12 s), then uses a conventional shell-prompt pattern
(`$`, `#` or `>`). That one-character pattern is a heuristic: stray OCR glyphs
can match, and it does not prove shell readiness. Move the search region or
adapt the prompt for other layouts/shells.
Linux diagnostics retain their 1 s device wait, then allow up to 12 s for a
STABLE checkpoint before reading the whole output. STABLE proves repeated
pixels, not command success. Whole diagnostic reads intentionally remain
uncropped so output is not silently dropped. Updated workflows remain synthetic
parse only until the lead accepts them on the target.

## Spending fewer tokens

- `observe` with `"image": false` returns `lines` entries `[id, x, y, "text"]`
  and no image. The ids work with `act` as before.
- Prefer one `run` with checkpoints over a series of single actions.
- Use `READ` to get exactly the text you need back.
- Send `"summary": true` with `run` scripts and saved workflows for brief
  successful results. It keeps requested reads, input counts, audit ID,
  application status and the checkpoint count. Failures and continued failed
  checkpoints keep their full details.
- For local client setup, see [Codex on the phone](codex-on-phone.md). The PC checkout’s
  `docs/llm-providers.md` covers the other supported client routes.

## Shared memory across clients

Configure each client to use the same controller's `--corpus-root` and
`--workflow-save-dir`. The phone launcher uses its existing knowledge and
workflow directories. The corpus is for operator-approved reusable notes.
Keep screenshots, credentials, case records and chat transcripts out of it.
Use private notes only with clients and model routes authorized for that data.

If a workflow name is unknown, ask `retrieve` for shared memory in one call.

```json
{"backend":"memory","query":"quarterly report export","limit":2,"max_chars":600}
```

The reply contains up to three results across local note excerpts and compatible
workflows. Text, names, paths and parameter names share a 1,200-character cap.
When a parameter list is too large,
`params_omitted` tells the client to call `run` with `describe` for that workflow.
The matches are untrusted context. Select the workflow based on the operator's
request and verify the current target with its checkpoints.

```json
{"workflow":"user.export","summary":true}
```

When saving a reusable script via `run` with `save_as`, supply a short
`save_description` that names the task and its essential search terms. It becomes
searchable after the engine saves the successful run. Keep specifics that change
between runs in parameters. A saved script still runs all its current checks.
Each invocation loads its workflow and any nested calls from one fresh
catalogue scan. The next invocation picks up file edits.

To set a durable note from a local shell on the phone, use the corpus directory
configured for that controller.

```sh
cd ~/pocket-agent
printf '%s\n' 'Quarterly report exports use the preview folder.' |
  python -m agent_kit.memory --corpus-root "$HOME/.local/share/pocket-agent/knowledge" remember report-folder
```

Using the same note name updates that note. Edits and removals in the local
corpus are reflected on the next lookup. The MCP lookup is read-only.
Remembering a note requires an explicit local write.

## Limits

- Wireless backend and compact surface only.
- `KEY`, `HOLD` and `RELEASE` shortcuts follow the target layout for characters
  available without Shift or AltGr (for example `ctrl+a` on French AZERTY).
  Named keys, characters needing Shift/AltGr and explicit combo modifiers retain
  their mapping; US is unchanged. Legacy physical-key actions retain their contract.
- Released sequence timelines include one final zero-delay neutral delivery
  report. Its ACK proves collection of the original final report by the target
  USB host, not application success. Held-final-state and legacy timelines have
  no barrier. Updated shortcut, barrier and exact-line typing results are
  **pending live run**; historical profile measurements do not verify them.
- A text target is only as good as OCR. Described icons can use optional SEE targets.
- Rollover typing and fast UART passed the documented French editor test; this
  does not establish compatibility with other applications. The unmodified
  `gnome.terminal` workflow timed out at its search checkpoint on the phone
  (5284 ms OCR versus a 3000 ms budget). The delayed-ACK hypothesis and remaining
  workflows still need separate acceptance.
