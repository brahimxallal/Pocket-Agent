# Unsuccessful icon experiment retired — 2026-11-16

Use the [original experiment](vision-work.md) to recover its workload and measured cost. For supported targeting paths, start with the [engine guide](../../docs/pocket-engine.md). Follow-up benchmarks should identify the replacement candidate and the specific phone workload it improves.

The operator asked to remove experiments that do not demonstrate an improvement.
The optional icon contact-sheet strategy is removed from the live PC source and
the Redmi installation. The earlier frozen-frame phone benchmark accepted 0/24
targets with either strategy and showed no latency benefit for candidates.
Historical measurements remain in `vision-work.md`; they are evidence, not
instructions to re-enable this strategy.

Removed the candidate extraction module, its dedicated tests, optional Jev
thresholds and flags, evaluator candidate mode, launcher enablement and phone
bundle entries. Normal Jev box refinement, marked-point verification, OCR snap,
exact text/nth targeting, engine/autopilot and the successful OCR reuse update
remain. An old disabled `JEV_ICON_CANDIDATES=0` setting is accepted as a no-op;
attempts to enable the retired strategy fail before startup.

Verification in the isolated `remove-unsuccessful-experiments` checkout:

- Affected vision/Jev/evaluator/launcher/bundle/engine/autopilot/server/phone-profile/
  OCR suite: 1359 passed, 2 skipped in 94.91s.
- After adding compatibility for old disabled settings: launcher suite
  156 passed in 35.84s.
- Live source equals the tested changes after line-ending normalization.
- Phone patch changed only the 16 reviewed source/test/guide paths plus its
  manifest, including deletion of two files. All 171 remaining payload hashes
  verified. No local source edits were overwritten and no controller was running.
- Native phone vision/startup/engine checks: 336 passed in 21.58s. Final live Ruff
  and launcher Bash syntax checks passed. Tests used synthetic screens/devices.

PC backup: `C:/Users/Example/herdr-work/localkvm/backup-before-retire-icons-20261116`.
Phone backup: `~/.local/state/pocket-agent/backup-before-retire-icons-20261116T222336Z`.
Operator helper: Herdr `research/retire_icons_phone_20261116.py` (do not replay an
already applied patch). Broad bundle previews found unrelated line-ending changes;
neither archive was installed. The narrow patch preserves every unrelated phone file.

Firmware, credentials, runtime settings, installed models and running sessions
were not changed. No capture, target input, Resume or flash occurred.

The separate offline-model suggestions remain unchanged while the operator clarifies
whether he wants those removed too. Fully offline inference is optional and is
not a prerequisite for the working online Pocket Agent architecture.
