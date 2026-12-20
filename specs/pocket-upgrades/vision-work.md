# V slice implementation record — 2026-11-15

For future targeting work, compare against the supported [engine targeting paths](../../docs/pocket-engine.md) and keep the [retirement decision](retired-icons-20261116.md) with these results. The positive synthetic checks below did not establish a phone performance gain.

**Superseded 2026-11-16:** the unsuccessful icon contact-sheet experiment has
been removed from PC source and the Redmi. The record below is historical.
See [retirement evidence](retired-icons-20261116.md).

Assignment: `pocket-icon-candidates-20261115.txt`, branch
`pocket-icon-candidates-20261115`. Only assigned paths may change; shared tasks.md
is owned by the lead. No commit, cleanup deletions, escalation, provider requests,
device operations or additional workers.

- [x] Read assignment, AGENTS, constitution, feature spec/plan/tasks, Herdr handoff
  and the Jev sections of the architecture report.
- [x] Confirm existing Thresholds reaches engine and autopilot: no new plumbing
  or Asker contract is needed for config forwarding. Autopilot has no locate path;
  it refuses small targets directly in its own module, outside this assignment.
- [x] Write and run failing synthetic tests for extraction, sheet geometry,
  selection/refusal, request counts and opt-in startup.
- [x] Implement optional local extraction/contact sheet, existing-path fallback,
  startup and phone launcher forwarding.
- [x] Add backward-compatible evaluation strategy and local-only candidate recall.
- [x] Run affected offline tests, Ruff and diff checks; record exact results.

Decisions: retain every existing coarse gate; candidate probability floor .85;
labels outside crop pixels; local original-frame box table; feature off by default.
The lead owns frozen-frame provider benchmarking and evidence-based enablement.
Required .codex skills are inaccessible under this sandbox's denied-read policy;
the supplied simple-change/verification guidance is applied without claiming those
files were loaded.

Test-first evidence: initial collection failed on the missing icon_candidates
module. After extraction/selection implementation, the next run had 97 passed,
12 failed, specifically the unimplemented startup/evaluator additions. First
combined run after forwarding: 354 passed, 1 failed, 1 deselected; the remaining
failure was a synthetic startup fixture missing the existing wireless arguments.
The fixture is corrected. The real loopback HTTP transport test is deliberately
deselected to honor the no-network/no-service assignment.

Frozen synthetic frame, local extraction only: 22/24 labelled targets recalled
in the eight proposals (91.67%), zero provider requests. This uses labelled
oracle refinement windows; it does not establish coarse-gate acceptance,
end-to-end improvement or absence false-positive performance. No thresholds
were relaxed and the strategy remains off by default. Lead owns actual Jev and
phone benchmarking, independent review and any later enablement.

Final verification (Python 3.12 isolated agentic interpreter, 2026-11-15):

```text
C:/Users/Example/Desktop/LocalKVM-Agent/.venv-agentic/Scripts/python.exe
  -B -m pytest
  tests/test_icon_candidates.py tests/test_vision.py tests/test_jev_startup.py
  tests/test_jev_eval.py tests/test_remote_launcher.py tests/test_jev.py
  tests/test_engine.py tests/test_autopilot.py tests/test_agentic_engine.py
  -k "not loopback_default_transport" -q -p no:cacheprovider
  --basetemp=.pt-tmp-icon-final-20261115-a --tb=short
683 passed, 1 deselected in 51.18s
```

Git Bash `usr/bin` was prepended to PATH for the synthetic launcher subprocesses.
Ruff `check --no-cache` on all eleven affected Python files: `All checks passed!`.
`bash -n wireless_kvm/termux/pocket-agent.sh` and `git diff --check`: exit 0.
Existing engine/autopilot/agentic-engine tests are read-only regression coverage;
only the six assigned test files were edited/created. New checks also exercise
the existing Jev client's single-image Choice serialization with FakeTransport,
all eight tile IDs, missing/unknown IDs, NMS/ordering, OCR exclusion and snap,
stricter thresholds, the final .85 floor and exact/nth text equivalence.

Implementation files: agent_kit/icon_candidates.py, vision.py, jev_types.py,
mcp_server.py; wireless_kvm/termux/pocket-agent.sh and env.example;
wireless_kvm/jev_eval.py. Tests: test_icon_candidates.py, test_vision.py,
test_jev.py, test_jev_eval.py, test_jev_startup.py, test_remote_launcher.py.
Docs: docs/pocket-engine.md and this record. Shared tasks.md untouched.

Worker committed as 38e08ae, integrated as 76b2175. Fresh .pt-tmp-* test folders are intentionally
left in place per assignment; no cleanup deletion or escalation was attempted.
No real provider/network/device call, screenshot, input, Resume, service,
firmware action, download, installed-setting edit or additional worker was used.

## Lead measurements (same invented saved frame)

Frame SHA256: 128dc8b6f43eb31c11cbb0458c41f374cba43c803acb3dedf80c473a06ceca3a.
24 labelled icons plus four absent targets. No real screen capture or input.
Reports and reproducible harness: Herdr research/pocket-icons-20261115/.

Initial PC box run: 0/24 verified accepts, 0 wrong accepts, 0/4 absent accepts;
provider p50 359.5 ms, p95 795 ms. Initial candidates run: also 0/24, 0 wrong,
0/4 absent; provider p50 446 ms, p95 1158.9 ms. A subsequent instrumented pair:

| Strategy | Accepts | Wrong | Requests | Payload bytes | Wall p50/p95 ms |
| --- | --- | --- | --- | --- | --- |
| Box | 0/24 | 0 | 35 | 1383759 | 329 / 625 |
| Candidates | 0/24 | 0 | 34 | 1383832 | 328 / 766.7 |

Requests include four absent targets; payload counts exclude HTTP headers and
responses. Full refusal counts are in paired-pc.json. Many targets fail coarse
presence/confidence/ambiguity checks before candidates can help. No threshold was
lowered. No end-to-end gain is demonstrated: keep this strategy OFF. Oracle local
recall is not equivalent to successful target selection. No claim of real UI or
autopilot improvement, tile-order robustness, or phone acceptance follows.

Claude Opus/high review found that context tiles could include adjacent icons
without identifying the proposed object. Added an adjacent square/circle regression
(RED:1failed16passed), then a cyan candidate outline and explicit outlined-object
Choice wording. Original pixels/local coordinate table stay unchanged. Re-measure
after this correction; pre-fix results above remain historical evidence only.

Post-fix5b9abff, same frame, fresh independent provider answers each run:

| Device/strategy | Accepts | Wrong | Requests | Payload bytes | Wall p50/p95 ms |
| --- | --- | --- | --- | --- | --- |
| PC box | 0/24 | 0 | 35 | 1385247 | 445.5 / 894.7 |
| PC candidates | 1/24 | 0 | 34 | 1384825 | 430 / 739.15 |
| Redmi box | 0/24 | 0 | 34 | 1382933 | 616.32 / 1329.27 |
| Redmi candidates | 0/24 | 0 | 34 | 1384805 | 642.43 / 1463.44 |

All four runs accepted0/4 absent targets. PC accepted centre hit1/1; all other
centre-hit rates undefined because nothing was accepted. Phone box run had one
bad_response refusal. Full per-target results/refusal codes: reviewed-pc.json and
reviewed-phone.json beside the harness. Phone inference experiments had stopped
before this measurement. No phone improvement demonstrated; keep OFF. Tile-order
provider trials are deferred because this basic acceptance gate failed. Original
saved frame digest verified before/after; no real screenshots or input.

Root post-fix tests242passed2skipped; independent native reviewer found no blocker
in outline mapping, bounds, local-table identity or source immutability.
