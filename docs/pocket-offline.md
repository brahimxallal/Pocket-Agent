# Offline command planning

The separate `pocket-offline` command prepares one of four fixed Windows workflows.
It leaves the primary Codex model/profile unchanged and has no online fallback.
Planning does not construct a controller, read device credentials, capture a screen,
or send input. The optional model is a local text-only suggestion service.

## Exact commands

```sh
pocket-offline task_manager
pocket-offline settings
pocket-offline run_dialog
pocket-offline terminal
# Equivalent without the installed wrapper:
python -m wireless_kvm.offline "open settings"
```

Names and full-string aliases are case-insensitive; surrounding spaces are allowed.
Accepted aliases are `task manager`, `open task manager`, `open settings`,
`run dialog`, `open run dialog`, and `open terminal`. Everything else abstains:
unknown tasks, extra words, multiple commands, negated commands, control characters,
and tasks longer than 500 characters. This is exact matching, not language understanding.

| Command | Existing workflow | Fixed parameters |
| --- | --- | --- |
| `task_manager` | `windows.task-manager` | none |
| `settings` | `windows.settings` | `uri=ms-settings:` |
| `run_dialog` | `windows.run-dialog` | none |
| `terminal` | `windows.terminal` | none |

The result includes `executed:false` and a manual `handoff` tool payload, for example:

```json
{"name":"run","arguments":{"workflow":"windows.settings","params":{"uri":"ms-settings:"},"image":false}}
```

An operator can pass this fixed payload to an **already owned** engine through its
normal reviewed/audited `run` contract. Inspect the target, retain its Pause/epoch
guards and stop on failure or uncertain delivery. Do not replay an uncertain run.
The underlying shipped workflows include Windows requirements and OCR checkpoints;
their labels do not establish acceptance on every Windows version/language.

## Experimental model suggestions

In one Termux session, run `pocket-local-model`. This checks the pinned GGUF hash
before replacing itself with the foreground native runtime. It downloads nothing,
starts no controller, and Ctrl+C stops it. In another Termux session, run:

```sh
pocket-offline --suggest "open Windows settings"
```

The CLI sends only the provided task to `127.0.0.1:8089/v1/chat/completions`, using
the alias `pocket-offline`. It accepts no model URL or remote endpoint argument.
Python's `HTTPConnection` does not use environment proxies or follow redirects.
The fixed request has no tools, 40 maximum output tokens, and a schema permitting
only `task_manager`, `settings`, `run_dialog`, `terminal`, or `abstain`. Responses
are bounded, and duplicate keys, extra suggestion keys, unknown actions, malformed
JSON, truncation and tool calls are refused. There is one HTTP attempt, no retry,
and no runtime startup or management inside the suggestion client.

Every model result is marked `experimental:true` and `executed:false`. Suggestions
never generate a handoff payload or execute. Schema validity does not establish
correct intent. In the lead's 2026-11-15 phone benchmark, the pinned Qwen2.5-0.5B
Q4_K_M model selected only **8/20** synthetic cases correctly, despite all outputs
meeting the schema. Unsupported and negated tasks were misrouted. This fails the
90% accuracy gate; use the exact catalog for useful deterministic planning.

The same benchmark reported 2.083 s load, 1.349 s median and 2.835 s p95 warm request
latency (cold first request 7.217 s), RSS 551192 KiB, peak RSS 570864 KiB, and minimum
available RAM 1749076 KiB. These measurements concern that phone, model, prompt set
and runtime configuration. They do not establish cloud-model parity, sustained
thermal behavior, semantic reliability or real-device actuation.

A production-client comparison gave 8/20 for 0.5B and 12/20 for a separately verified
1.5B model (median 1.298 s and 3.146 s). A stricter 223-token prompt on 0.5B improved the
original set to 11/20 but scored only 7/16 on new prelabelled holdouts; only 3/16
negative requests were correctly refused across both sets. Neither experiment
meets the accuracy gate. The production prompt and pinned default remain unchanged.

Keep the model runtime foreground-only and bound to `127.0.0.1`, with its pinned
local GGUF, offline mode, tools/UI/proxy disabled, and logging disabled. Offline
flags and loopback transport alone are not an isolation guarantee: verify active
arguments and network destinations, and use airplane-mode testing where appropriate.
No new provider or screenshot/OCR data route is introduced by this planner.

The fixed local port has no authentication. Another Android app could occupy it;
do not send sensitive task text unless the intended local runtime owns the listener.
This is an experimental local planner, not an Android app-isolation boundary.

## Standalone execution is blocked

A successful plan selects a candidate workflow. To report the outcome of an authorized run, inspect
its checkpoints and the application’s visible response to the final input. The offline planner
contributes no observation of the target.
[Engine results](pocket-engine.md#what-happens-at-run-time)

```sh
pocket-offline --execute settings
```

This deliberately returns `exclusive_controller_unavailable` and exit code 2,
before importing controller/configuration code, loading credentials or calling Resume.
`--suggest` and `--execute` are mutually exclusive. An invalid exact command instead
returns `unknown_exact_command`; errors never echo the task or transport diagnostics.

The existing firmware's `/connect` replaces an active controller session. A status
check followed by connection would race and cannot establish exclusive ownership.
Do not run a second controller or treat exiting primary Codex as an enforced lock.
A genuine exclusive-acquisition contract, independent review and synthetic/live
acceptance are prerequisites for future standalone execution. Later execution must
acquire once, deliberately initialize that owned session, observe fresh, use the
existing audited engine, stop on Pause/epoch change/failed checkpoint/unknown input,
close its owned client on every path, and never automatically Resume after failure.

Development verification uses synthetic HTTP responses and pure workflow expansion;
it contacts neither the model nor hardware. Hardware and offline-network acceptance
remain separate from those tests.
