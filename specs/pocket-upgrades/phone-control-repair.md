# Phone control repair — 2026-11-15

The repair separates pending acquisition, pre-dispatch capture failure and transport uncertainty. Follow the [wireless client](../../agent_kit/wireless_client.py) and [disconnect recovery tests](../../tests/test_wireless_disconnect_recovery.py) before adding a retry to an uncertain input path.

Approved scope: fix the misleading phone-control diagnostics and investigate the
capture failures seen in the operator's latest phone conversation. Keep existing
observation binding, freshness limits, Pause, ownership and no-replay safeguards.

Design: distinguish a reachable device awaiting initial acquisition from a broken
link; provide backend-neutral recovery hints; preserve only allowlisted capture
failure codes before dispatch, without exposing exception text or credentials.
Serialize the agent's controller calls through explicit installed guidance. Do not
change MCP concurrency or silently retry actions. Measure capture locally using
metadata only before choosing any transport fix. Internet reachability is a
separate deployment decision, pending where the controller phone will be located.

Implementation plan:
1. Add regressions in the existing wireless, compact-server and error-projection
   tests. Run red with a fresh pytest basetemp.
2. Make the smallest status/error changes; keep unknown and post-dispatch failures
   redacted. Add sequential-call and phone-specific recovery guidance.
3. Run affected tests, full suite and Ruff; obtain independent review of the API
   changes. Commit conventionally on the integration shadow branch.
4. Install tracked source with baseline verification and backups on PC and phone.
   Verify source equality and affected native tests. Preserve the user's session;
   a new process is needed to load changed Python modules.
5. Record capture evidence and remaining hardware limitations. Do not claim that
   better diagnostics alone repaired intermittent video or enabled WAN access.

## Verified cause and correction

The compact wireless observation first downloads and discards one frame, then
requires a newer frame. It incorrectly applied the 750 ms freshness limit to the
discarded frame, aborting before the newer frame was requested. A new discard-only
method validates metadata, boot, ID and JPEG envelope and advances the watermark
without returning bytes or an observation. Only that discarded frame may exceed
750 ms. The actual returned frame and every control/epoch check remain unchanged.

Test-first evidence: initial diagnostics tests 10 failed; review corrections
3 failed/6 passed; discard regression 2 failed. Latest affected checks:1192 passed
in43.02s, Ruff clean. Native staged phone:474 passed in10.83s,166 payload hashes
verified. Full final suite and installation are recorded in tasks.md.

Claude Opus/high reviews t7z/t80: first review found an incorrect frame_invalid
fallback; replaced with capture_failed and errno-based transport classification.
Kill-latch and post-dispatch uncertainty regressions added. Final static review
found no blockers. Legacy firmware's engine discard remains a separate follow-up;
the current capture-health firmware supports frame metadata and does not use it.

Read-only native measurement, no input or Resume, no images saved/output:
- Initial three GET frame requests timed out at3011.72/3005.41/3005.50ms.
- A TCP probe then succeeded in97.96ms; later TLS423.8ms and frame HTTP453.08ms
  succeeded. Frame age429ms plus transfer453.08ms exceeds the750ms guard.
- Patched observation:discard age406ms +392.54ms transfer=798.54ms; returned newer
  frame age290ms +383.14ms transfer=673.14ms.1920x1080,226788-byte JPEGs;
  complete capture3388.45ms, processed source_age1328.34ms (under3000ms).
- Two preceding patched attempts timed out in status. The diagnostic was a
  separate reader while the existing phone controller was idle; the ESP has two
  TLS slots, so contention is a confounder. This does not prove stable networking
  or completion of the original Enter task. A fresh sole-controller session is
  required for end-to-end acceptance; no action was replayed.
