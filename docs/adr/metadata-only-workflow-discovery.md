# Adapt Cloudflare Code Mode discovery for Pocket workflows

For the next change to discovery, keep two independent checks. Compare serialized MCP responses for the same workflow, then verify that retrieving workflow metadata leaves execution, approval and outcome verification untouched. The recorded savings below apply to three synthetic workflow descriptions. [Engine guide](../pocket-engine.md) · [Engine MCP tests](../../tests/test_agentic_engine.py)

**Accepted on November 23, 2026.** Pocket returns metadata on demand through its existing local engine tool. A general JavaScript executor adds runtime and authorization costs that the measured Pocket tasks do not justify.

Cloudflare's aggregate MCP service fronts a large OpenAPI surface. Its public source registers `docs`, `search`, `execute` and `whoami`; feedback registration depends on deployment configuration. The Agents SDK exposes independent search and describe operations and runs generated programs through an executor. Approval rejection can leave earlier effects in place. That matters for physical input. The inspected aggregate server commit was `b8602d6d5ce543ef5933ea3d98f06be8e20759fa` and the SDK package was `@cloudflare/codemode@0.5.6` at `be1749221ab3efc8be4e976d8e7d8344d1446032`. [Aggregate server source](https://github.com/cloudflare/mcp/tree/b8602d6d5ce543ef5933ea3d98f06be8e20759fa) · [SDK source](https://github.com/cloudflare/agents/tree/be1749221ab3efc8be4e976d8e7d8344d1446032/packages/codemode) · [Cloudflare API reference](https://developers.cloudflare.com/agents/tools/codemode/api-reference/)

Pocket already has name matching, an optional workflow engine and a small default tool catalog. When a memory card omits a parameter list, a caller can follow it with `{"describe":"user.example","summary":true}`. This returns the same workflow metadata and omits the script from both MCP result representations. Existing callers can fetch the full script as before.

| Synthetic workflow file | Recall + full describe, tokens | Recall + metadata describe, tokens | Tokens saved | Full / metadata wire bytes |
| --- | ---: | ---: | ---: | ---: |
| 325 bytes | 210 | 144 | 31.4% | 3,037 / 2,340 |
| 1,703 bytes | 434 | 144 | 66.8% | 5,899 / 2,350 |
| 11,333 bytes | 2,002 | 144 | 92.8% | 25,821 / 2,340 |

Token counts use local `o200k_base` encoding on each returned text block once. The wire measurement includes both requests and replies. The actual host's prompt rendering, token caching and provider billing were unmeasured. All six paths retrieved identical metadata and made zero device calls. Use `python bench/measure_workflow_discovery.py --output discovery.json` to reproduce. [Measurement script](../../bench/measure_workflow_discovery.py) · [Raw results](../../bench/results/workflow-discovery.json)

In an independent fixed three-call navigation fixture, direct calls and a QuickJS adapter both verified 21/21 results. First-call median elapsed time was 0.139 ms direct and 53.388 ms using QuickJS. Warm medians were 0.007 and 1.294 ms respectively. These are local fixture timings from a shared Windows host. Persisted approvals, replay and rollback in a general executor would require a separate evaluation before exposing it to Pocket's hardware broker. Revisit if a real multi-tool workload shows a net benefit after verification and enforcement costs. [Cloudflare design](https://blog.cloudflare.com/code-mode-mcp/)

To opt out of metadata-only lookup, omit `summary` from `describe`.
