# Jev router: a fast perception tier for Pocket Agent

Separate perception from dispatch. A Jev answer can guide selection, while the host binds and verifies the action. Check the [Jev client](../../agent_kit/jev.py) and [startup tests](../../tests/test_jev_startup.py) for the current provider boundary. Synthetic routing tests give no live network latency or accuracy estimate.

Status: design by the lead (Claude), 2026-11-13. Implementation tracks J1 to J3
below; cleanup track C1. the operator approved the data route on 2026-11-13 (see
Privacy); live use still requires the operator startup flags.

## Why

On the phone controller, one full-frame local OCR read takes 7 s (nearly empty
screen) to 34 s (full editor), and every model decision is a cloud round trip of
seconds. Typing and pointing already run at device speed (about 4 ms per report).
So a step is slow because of **seeing and deciding**, not acting.

Jev (TypeSafe System One, `POST https://api.typesafe.ai/v1/systemone`) answers
typed questions about an image in one request: `choice` (option + calibrated
probabilities), `noul` (probability a statement is true) and `box` (one
normalized box + confidence). Vendor-reported latency is 70 to 500 ms per request.
That makes it a candidate for the frequent, narrow questions of computer use:
"is the dialog open?", "where is the Save button?", "which plan step applies now?".

## Principles

1. **Jev is perception, not authority.** Its answers are untrusted like OCR marks.
   They never approve input, never change mode, never bypass observation binding,
   epochs, Pause, release, approvals or autonomy budgets.
2. **Cheapest sufficient tier first.** Deterministic code (scripts, frame
   metadata, CRC change) before Jev; Jev before the brain (Codex/Claude via MCP).
3. **Abstain, never guess.** Every Jev use has a gate. Below it the step goes to
   the next tier (OCR or the brain) with a reason. A timeout is never a pass.
4. **Verify every action** on a new frame (CRC change and, where asked, a SEE
   checkpoint). A HID acknowledgement only proves delivery.
5. **Off by default; operator startup only.** No tool argument, script line or
   screen text can enable Jev, change its thresholds or pick its URL.

## Tiers

| Tier | What | Where | Typical cost |
| --- | --- | --- | --- |
| 0 | Scripts, workflows, frame metadata (`/frames` CRC, `stable`), settle wait, HID sequences | controller | ms |
| 1 | Jev: `SEE` checkpoints, `SEE` targets, autopilot steps | TypeSafe (US) | 0.1 to 0.5 s per request (vendor) + upload |
| 2 | Local OCR (RapidOCR): `READ`, exact text checks, text targets; private fallback | controller | 7 to 34 s on the phone, under 1 s on the PC |
| 3 | The brain: planning, ambiguity, recovery, final judgement of success | MCP client | seconds per step |

Jev cannot read text out (it is not trained to generate text), so `READ` and
exact typing verification stay on OCR.

## Uses

### U1. SEE checkpoint (track J2)

`EXPECT SEE "a terminal window with a ready shell prompt" [IN region] [WITHIN ms] [ELSE STOP|CONTINUE]`

- One `noul` on a settled, fresh frame (or crop for `IN region`).
- Pass when noul >= `see_pass` (0.85). A value <= `see_fail` (0.15) is a definite
  "not yet" for that frame; anything between is uncertain. Both keep polling until
  the deadline, then the existing final look; still not passed: fail.
- Prevalidation refuses any `SEE` with code `vision_unavailable` when Jev is not
  enabled, before any input. No silent fallback to OCR.

### U2. SEE target (track J2)

`CLICK SEE "the New Note button" [IN region]` (also DCLICK, RCLICK, MCLICK, MOVE, DRAG, SCROLL AT)

One initial request with three questions on the same frame:

- `present` noul: "<description> is visible" must be >= `presence` (0.85);
- `count` choice, options in this order: `none`, `several`, `one`; refuse with
  `ambiguous_target` when `several` >= `several` (0.50), refuse with
  `target_not_found` when `none` is chosen;
- `where` box: confidence >= `tap` (0.55), area <= `max_box_area` (0.25).

If the box width or height is below `small_box` (0.03), ask a second box on a crop
centred on it (at least 280 px each side, at most 1568) and accept the refined box
only if its centre lies inside the coarse box expanded by its own size. The click
uses the box centre and the frame that was asked about; there is no second capture.

After the coarse gates and any refinement, verify every final point. On a copy of
a local 360 x 280 px crop of the full frame, clamped inside its edges (smaller only
when the frame is smaller), draw a red ring (radius 9 px, width 3) and a red
crosshair (16 px arms, width 2). Ask one noul named `on`, with no crop argument:
"The red crosshair is inside the clickable area of {describe}".

| Gate | Rule |
| --- | --- |
| verification | `on` >= `verify` (0.85); otherwise try the bounded OCR snap below, then `unverified_target` before input if still unverified |

When final-point verification fails, a caller-supplied local reader can snap a
text-labeled target: `SEE "the 'Créer' button"`. Exactly two single quotes must
delimit one nonempty label; no reader or no such label leaves behavior unchanged.
Expand the coarse box 3x in each dimension, to at least 400 x 240 px, clamp it
inside the frame and intersect it with any IN region. Read only that crop on the
same frame, find the literal label with existing `find_text` priority rules and
require one unambiguous match. Normalize its span centre using the existing OCR
point formula, then call `verify_point` again. Only `on` >= `verify` accepts the
snapped point; missing/ambiguous OCR or a failed second verification returns
`unverified_target`. This bounded snap never turns SEE into an unverified text
fallback and never bypasses the initial coarse gates or refinement rules.

Acceptance takes two requests, or three with refinement; an attempted snap with
a matching label adds one verification request. `LocateResult` records the last
`verification` (null for refusals before verification) and includes every Jev
request in `requests` and latency. OCR has no Jev request cost. Refused targets
return to explicit OCR text targets or the brain. Verification never authorizes
input. No grammar change is needed: single quotes survive inside a double-quoted
SEE description through parsing and expansion.

Measured **synthetic, PC, 2026-11-13**: 12 screens, 60 targets; these are not
real-screen accuracy guarantees.

| Measurement | Result |
| --- | --- |
| Accepted box centres outside target | 14/60; Save wrong on 12/12 screens, about 65 px left, confidence 0.80–0.92; 16–24 px icons wrong about half the time |
| Zoomed-crop Save refinement | 4/12 hit, median confidence 0.28 |
| Marked-point verification at 0.85 | 0/60 wrong points passed; Save wrong 0.00–0.15 versus true centre 0.99 |
| Small-icon verification | True-centre median 0.88; wrong points at most 0.78 |
| Extra request cost | About 0.35 s on the PC |

### U3. Autopilot (track J3)

The brain gives a goal and a numbered plan; the controller runs Jev-first steps
until it must hand back. Tool form, engine mode only:

```json
{"goal": "Create a note called Shopping List", "plan": ["Click the New Note button", "Type \"Shopping List\"", "Press [ctrl+s]"], "max_steps": 8}
```

Each step: settle, capture, one Jev request with these questions:

- `step`: choice; options in order `other`, `done`, `step 1` ... `step N`;
- `operation`: choice over `WAIT`, `SCROLL`, `CLICK`, `TYPE`, `KEY` (hand-back options first);
- `box_<k>`: one box per plan step that could be clicked;
- `blocked`: noul "a dialog, error, login or permission prompt not in the plan is shown".

Gates, all must pass; otherwise stop and return `needs_model` with the reason:

| Gate | Rule |
| --- | --- |
| step | chosen step is a numbered step with probability >= `step` (0.60); `done` and `other` always hand back (only the brain ends a task) |
| operation | probability >= `operation` (0.70); only CLICK, TYPE, KEY execute; WAIT and SCROLL hand back |
| click | min(operation p, box confidence) >= `tap`, plus `tap_no_change_raise` right after a step that did not change the screen; area <= `max_box_area`; width or height below `small_box` hands back without refinement |
| text | TYPE needs exactly one double-quoted string in the step text; KEY needs exactly one `[combo]`; nothing else is typed |
| repeat | a click within `repeat_radius` of any of the last `repeat_window` clicks hands back |
| verification | after the existing CLICK gates, verify the final point as in U2 on the same frame, using the plan step text as `{describe}`; `on` < `verify` (0.85) hands back with `unverified_target`, with no input or approval request |
| consequential | step text matching send, submit, confirm, pay, purchase, order, delete, remove, save, publish, post, install, uninstall, format, shutdown, restart, sudo, password, transfer: hand back before acting |
| blocked | `blocked` >= 0.5 hands back |
| budget | at most `max_steps` (1 to 20) actions, the autonomy action/time budget, and the run's deadline |

The consequential gate means a plan step such as "Press [ctrl+s]" is handed back
to the brain, which then performs it itself through the normal approval path.

After each action: wait for a frame that differs (CRC) within 2 s; no change is
recorded and raises the click floor for the next step; two consecutive no-change
steps hand back.

Authority: under `--autonomy full` the loop executes, counting every action
against the existing budget and audit. Under review mode (`--autonomy off`) the
autopilot computes **one** step and returns it as a normal approval request for
that exact action bound to that observation; it never self-approves.

CLICK uses one extra verification request in execute and propose modes; TYPE
and KEY are unchanged. Consuming an approved proposal never asks Jev again.

Result: steps taken (operation, plan step, probabilities, box confidence,
`verification`, frame changed, timings including `verification_ms`), the stop
reason, the last observation ID and
`application_success: unverified`. Never `done`.

### U4. OCR text targets with a Jev crop hint (track J5)

With vision enabled, existing quoted text targets (CLICK, DCLICK, RCLICK,
MCLICK, MOVE, both DRAG ends and SCROLL AT) first ask Jev on the same settled
frame, restricted to the target's IN region when supplied. One request asks:

- `present` noul: `The text "<pattern>" is visible on the screen`;
- `count` choice: `How many separate places show the text <pattern>?`, options
  in order `none`, `several`, `one`;
- `where` box: `the text "<pattern>"`.

For alternatives such as `"Save|Enregistrer"`, ask only about the first
alternative; crop OCR still matches all alternatives. Presence must reach
`thresholds.presence`, count must choose `one` with probability >= 0.5 and box
confidence must be >= 0.3. Expand/clamp/intersect the crop as in U2, read only
that ROI, and apply existing `find_text` matching rules. Accept the crop only
when its winning priority is `exact`, there is exactly one match, and no nth
was supplied. Word/substring/fuzzy crop matches and every explicit nth, including
`#1`, must use the existing full-frame read (or original IN region) instead.
A valid crop selection uses exactly the original OCR point formula and baseline
update, without Jev point verification: OCR remains authoritative for text.

Any Jev refusal, none/several/low confidence, JevError, empty crop, missing
match or crop ambiguity also silently uses the existing full-frame read (or
original IN region) and its original priority, nth, ambiguity and error rules.
Cancellation is never swallowed and is checked between the Jev request and OCR.
No vision means the existing OCR path. `vision_ms` and `read_ms` retain their
meanings; the result adds `text_fast_path: {hits: N, fallbacks: N}`. A cache hit
can reuse an unchanged bound frame/ROI; crop data is never reused as full-frame
OCR.

Duplicates outside the crop rely on Jev's untrusted count question, not OCR.
Even with exact-only acceptance and no nth, that count and first-alternative
hint do not prove uniqueness across the frame or all alternative labels, or
absolute equivalence to full-frame selection. Fallback retains the original OCR
selection rules; crop acceptance uses the narrower gates above. Neither path
authorizes input or alters observation/epoch/Pause/approval/budget safeguards.

Lead-reported **real frame, PC, 2026-11-13**: one fixed 1920 x 1080 YouTube
browser frame, hand-marked truth boxes; these are not broad accuracy guarantees.

| Measurement | Result |
| --- | --- |
| Jev screen checks | 6/6 correct and decisive in one 484 ms request |
| Jev targets with point verification | 2 hits, 0 wrong, 6 refused; verification 0.01-0.83, presence 0.97-0.99 |
| Full-frame local OCR on PC | 2.5-4 s, every label found |
| Hybrid prototype on previously refused targets | 5/6 became exact hits, 0 wrong; crop OCR 0.2-0.9 s on PC |

Phone context: full-frame OCR measured 7-34 s; a small ROI read about 0.9 s.
The expected phone benefit is lower OCR cost when the crop path hits, plus Jev
request latency. Total phone latency and hit/fallback rates are estimates to be
measured on representative frames; fallback adds a Jev request (and possibly
crop OCR) before the existing full-frame cost.

## What is taken from the reference project, and what is not

Taken (MIT, onehumanbeing/esp32-iphone-agent, attribution in code comments):
the plan-step + operation + per-step box request; the click floor of 0.55
(0.50 to 0.90) and 0.70 for other operations; +0.10 after no change; the
repeat-click guard; the consequential-step guard; one retry on 429/503/529;
the circuit breaker (3 failures in 60 s open it for 120 s, doubling up to 600 s);
"only the planner ends a run".

Changed for this project: a floor on the plan-step probability (the reference
has none); abstaining options placed first because Jev leans to the first option;
a presence noul and a count choice beside every box (a box answer always exists,
even for an absent target); crops for small targets; frames resized to the API's
1568-pixel limit; review-mode single-step proposals; no `OPEN app` operation
(desktop launchers differ by OS; use workflows).

Not taken: AirPlay video, BLE, relative-pointer recalibration (we have absolute
pointing), the hosted Handsy gateway and its race with a model (our brain calls
us, not the reverse; the autopilot simply hands back).

## Will it work on every OS?

The control path is OS-independent: HDMI in, USB keyboard and mouse out, so any
target that shows a picture and accepts a USB keyboard works, including firmware
setup screens. Jev only sees pixels, so it can be asked about any of them.

Whether its answers are **precise enough** is unknown for every OS, and TypeSafe
itself marks image and box questions as not yet production-ready, with no
accuracy figures. So the system never relies on it alone (gates, abstention,
change checks), and track J1 builds an evaluation that measures box hit rate and
SEE accuracy per OS, theme and scale before thresholds are tuned. Until that
runs, the honest claim is: reachable on every OS, precision unmeasured.

## Privacy

Every Jev request sends a screenshot (or crop) to TypeSafe in the United States.
Their privacy policy says they do not train on inputs; retention is "as long as
reasonably necessary" with no fixed period; zero data retention is offered only
to enterprise customers on request. Therefore:

- **Authorization (the operator, 2026-11-13):** after being shown these terms he
  answered "allow jev for everything": Pocket Agent may send any target screen
  to TypeSafe for perception. Training off is not zero retention; screens with
  someone else's data may also be subject to that owner's rules. This does not change the rules for other
  providers, credentials or typed secrets.
- Enabling still needs both `--jev-key-file PATH` and `--jev-send-screens` at
  operator startup; with only the key, startup refuses.
- The key lives in `wireless.private/jev.env` as `TYPESAFE_API_KEY=<key>` (the
  operator pastes it; agents never read the file). The client also accepts a
  file holding only the key.
- The key file is read only by the client, never logged, printed or sent
  anywhere but the `Authorization` header. Records keep counts, latencies,
  probabilities and error codes, never images, instructions or answers text.
- Typing secrets never enter a Jev request (scripts cannot hold secrets; the
  autopilot types only text quoted in the brain's plan).

## Configuration (operator startup, compact wireless server)

| Flag | Default | Meaning |
| --- | --- | --- |
| `--jev-key-file PATH` | off | enables the client |
| `--jev-send-screens` | off | required acknowledgement that frames leave the controller |
| `--jev-url URL` | official endpoint | https only |
| `--jev-timeout-ms N` | 2500 | 500 to 10000, per request |
| `--jev-tap-threshold X` | 0.55 | 0.50 to 0.90 |

`status` reports enabled, breaker state, request/failure counts and the last
latency. Nothing else is configurable at run time.

## Tracks

| Track | Owner files | Depends on |
| --- | --- | --- |
| J1 client and evaluation | `agent_kit/jev.py`, `tests/fake_typesafe.py`, `tests/test_jev.py`, `wireless_kvm/jev_eval.py`, `tests/test_jev_eval.py` | `agent_kit/jev_types.py` |
| J2 engine: SEE checkpoints and targets | `agent_kit/script.py`, `agent_kit/engine.py`, their tests, `docs/pocket-engine.md` | `agent_kit/jev_types.py` (fake Asker) |
| J3 autopilot and server wiring | `agent_kit/autopilot.py`, `agent_kit/agentic_server.py`, `agent_kit/mcp_server.py`, their tests, `docs/agentic-mcp.md` | `agent_kit/jev_types.py` (fake Asker) |
| C1 cleanup | dead code, stale docs, `.gitignore`; not the J files | none |

`agent_kit/jev_types.py` is the fixed contract. A track that needs it changed
stops and says so.

## Acceptance

- PC: the full suite passes; new tests prove every gate, the refusal without
  `--jev-send-screens`, prevalidation refusal without Jev, no secret or image in
  records, breaker and retry behaviour, and box mapping back from crops.
- Evaluation (J1), only after the operator approves the data route: synthetic labeled
  screens first, then scratch screens of each target OS. Report per OS: box
  centre hit rate, SEE accuracy at the thresholds, p50/p95 latency from the phone.
- Live: a scratch-editor autopilot run and the GNOME terminal workflow with SEE
  checkpoints, on the phone, compared with the OCR timings in
  `docs/pocket-engine.md`.
