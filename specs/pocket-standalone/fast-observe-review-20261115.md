# Independent review: root image-only observe diff — 2026-11-15

The lead’s disposition appears at the end of this review. Reproduce image-only behavior with the [synthetic observation tests](../../tests/test_observe_image_only.py) and use the [implementation record](fast-observe-20261115.md) for the original installed-phone result.

Reviewer: Claude Opus 5.5 (helper to root t7g). Read-only review of the
uncommitted `wt/pocket` tree. I made no edits there. Source and tests only; no
devices, runtime state or credentials. Scope: `agentic_server.py`,
`perception.py`, `action_safety.py`, `phone_bundle.py`, `tests/test_observe_image_only.py`,
`tests/test_drawing_batches.py`, the test assertion changes, `docs/agentic-mcp.md`,
`docs/pocket-engine.md` and `wireless_kvm/termux/codex/AGENTS.md`. My own
capture files are not reviewed here. `cmp` shows they match the frozen
`wt/review` copies byte for byte.

## Verdict

The code is sound; I found no blocking issue. One medium documentation/config
mismatch should be fixed before phone install.

## Findings

**M1. Phone drawing guidance relies on raw points that are off by default.**
`termux/codex/AGENTS.md` tells the model to batch `DRAG @x1,y1 TO @x2,y2`
segments. Several things contradict that on a default phone:
- `pocket-agent.sh:11` sets `ENGINE_RAW_POINTS=0`, and `--engine-raw-points` is
  passed only when it is 1 (`:185`).
- `script.py:581-582` rejects point targets with `raw_points_disabled`.
- `RUN_DESCRIPTION` advertises only `DRAG "a" TO "b"`.

The closing line, "normalized full-screen coordinates only when raw points are
enabled", does not tell the model what to do when they are disabled.
`test_drawing_batches.py` covers only an enabled server.

Suggestion: say that `@x,y` needs the operator setting `ENGINE_RAW_POINTS=1`, and
that otherwise the model should stop and report `raw_points_disabled` rather
than invent coordinates. Optionally add a test that runs drawing on a default
server and expects `raw_points_disabled` with no input.

**L1. Image-only output is PNG-encoded twice.** `wireless_client.screenshot`
already PNG-encodes the frame after crop and resize. `perception.image_only`
then decodes it (`_decode_source`) and saves it as PNG again. On the phone
this second encode is probably most of `image_ms`. Measure `image_ms` first.
Returning the validated source bytes when `metadata_present` is False would
save one encode, but it would weaken the "always re-encoded, metadata-free"
property, so do it only if the measurement justifies it.

**L2. Full autonomy with image-only observe and `type_text` loses the OCR
injection hints.** This is acceptable, because the flags were only ever
informational (see V1) and the observation is marked `screen_text_not_checked`.
The docs could add one line: use `ocr:true` before entering text on a page
whose content may be adversarial, if the flags matter to the task.

## Verified (no action)

- V1. No gate is bypassed. Risk flags are reported only (`agentic_server.py:430,
  1226,1402,1448,1472`), and nothing enforces on them. Review-mode approvers see
  `screen_text_not_checked`.
- V2. No pointer input is possible without marks: `_prepare` resolves `mark_id`
  only from that observation's marks (tested by
  `test_image_only_cannot_invent_pointer_marks`).
- V3. Exact pre-dispatch revalidation is still in force for pixels, epoch and
  Pause, and OCR is not called (parametrized test). Cancellation after capture
  leaves no `_marked` entry, and undecodable pixels are rejected.
- V4. Argument conflicts are rejected before capture: a non-boolean `ocr`,
  `ocr:false` with `find`, and `ocr:false` with `image:false` (tested on the
  engine server).
- V5. The post-act mode follows the approval observation
  (`perception.detector != "none"`). `"none"` is produced only by `image_only`,
  so OCR and Jev observations keep OCR after an action.
- V6. Bookkeeping is consistent: `screen_text_not_checked` is in
  `KNOWN_RISK_CODES` and the audit set derived from it, the catalogue hash
  test is updated, the new tests are listed in `phone_bundle._TESTS`, and
  `image_ms` is documented.
- V7. The docs say correctly that `image:false` still runs OCR and that `find`
  needs OCR.

## Capture-fix propagation limits (for integration)

- The act path drops `capture_diagnostics`, because
  `typing_secrets.public_action_error` copies only `capture_reason`.
- The engine `run` result carries only `code=no_screen`.
- Observe errors do carry the diagnostics in `structuredContent`.
- Both gaps are intentionally deferred at root's direction.

## Lead resolution

M1 verified and addressed: portable instructions now name `ENGINE_RAW_POINTS=1`
and explicitly stop/report `raw_points_disabled`. A default-disabled drawing
test proves no frame read or input; all3 drawing tests pass. Existing live phone
settings are preserved, not inferred from the default launcher. L1 is deferred
until a hardware measurement shows material PNG overhead. L2 is explicitly
represented by `screen_text_not_checked`; no enforcement rule depended on OCR.
The two full-suite failures mentioned in the helper's final message were old
catalogue snapshots in `test_mcp_v2.py`, now updated and passing (2 tests).
