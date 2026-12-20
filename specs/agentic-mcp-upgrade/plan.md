# Agentic MCP Implementation Plan

Use this plan to trace the original five-tool implementation. For the currently supported protocol and startup flags, follow the [MCP guide](../../docs/agentic-mcp.md). The [server tests](../../tests/test_agentic_server.py) exercise the contract without a target.

**Goal:** Upgrade the local MCP with verified stateless transport, grounded perception,
bounded retrieval and enforceable operator approvals.

**Architecture:** Retain the tested hardware client and observation protocol. Add a
compact-tool server over the request handler, separate perception, retrieval and
approval modules, and an operator-only approval CLI. Keep optional inference isolated.

**Stack:** Python standard library for protocol/safety/retrieval; Pillow and RapidOCR
with ONNX Runtime for local perception; pytest/Ruff and public vulnerability audit.

## Work and verification

1. Capture baseline and inspect instructions/dependencies. Record official protocol
   sources and existing environment conflicts. Run agent-kit/adapter/worker baseline.
2. `agent_kit/mcp_server.py`, `tests/test_mcp_v2.py`: test metadata/discovery/error
   shapes first, implement v2, retain explicit compatibility coverage in existing tests.
   Preserve responsive stop controls through configurable tool scheduling hooks.
3. `agent_kit/perception.py`, `tests/test_perception.py`: synthetic numbered PNG,
   detector injection, exact geometry/observation metadata and bounded OCR fallback.
4. `agent_kit/retrieval.py`, `tests/test_retrieval.py`: configured-root indexing,
   provenance, claim-tree expansion, budgets, insufficient-evidence states and stub
   RAGFlow calls; verify no proxy/redirect/remote-route defaults.
5. `agent_kit/action_safety.py`, `tests/test_action_safety.py`: suspicious-content
   flags and SQLite pending/approved/consumed action records with expiry and digest.
   Separate CLI authorizes exact pending requests; never accept model-supplied grants.
6. `agent_kit/agentic_server.py`, `tests/test_agentic_server.py`: expose observe,
   act, retrieve, status and control. Integrate marks and approvals, bounded cached
   observations, post-action reobservation, resume invalidation and safe failure states.
7. CLI defaults select compact tools, compatibility is explicit. Pin dependencies,
   verify with synthetic real OCR if available and run focused/full affected tests.
8. Independent review and atomic evidence ledger. Move long operator instructions
   into docs, update AGENTS/skill metadata via supported paths, write final JSON report.

Do not claim speedups without a controlled comparison. No global Python repairs or
extra protocol framework dependency merely for a version label; existing stdlib
implementation can meet the verified contract directly.
