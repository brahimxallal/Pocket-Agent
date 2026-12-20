# Agentic MCP upgrade

The compact interface starts with five tools. The operator can add a sixth, `run`, with engine mode. A successful input acknowledgement still requires a fresh observation to verify its effect. [Current compact contract](../../docs/agentic-mcp.md) · [Workflow engine](../../docs/pocket-engine.md)

The operator authorized autonomous implementation of the supplied four-phase upgrade
on 2026-11-03. `kvmagentic` is interpreted as this workspace's LocalKVM Agent MCP.
The feature directory is chosen under the operator's explicit instruction to make
reasonable reversible decisions without further questions.

## Outcomes and requirements

1. The default MCP transport implements the official 2026-07-28 request contract:
   request-scoped protocol metadata, discovery without initialization, independent
   requests, standard errors/results and no hidden dependency on negotiated state.
   Existing clients can explicitly select a documented legacy protocol mode; unsafe
   observation-free hardware mode is separate and not the default.
2. The default model interface has a small structured tool vocabulary. Observe
   returns a numbered image plus bounded candidate geometry, text and confidence.
   Actions select marks belonging to an exact observation and retain crop mapping,
   epochs, cancellation and uncertain-ticket semantics. OCR candidates are not proof
   that an element is clickable. Missing perception yields an explicit blocker.
3. Retrieval supports an explicitly configured local corpus and optionally a
   reviewed loopback RAGFlow service. Return source-bound evidence, claim navigation,
   bounded reformulations, stop reasons and missing-evidence fields. Do not infer
   semantic entailment or promise the cited 91% reduction from lexical matches.
4. Treat observed/retrieved content as untrusted. Flag detectable suspicious text
   and malformed images; expose limitations for invisible or adversarial pixels.
   Mutating/unknown-impact actions require operator approval through a separate
   local path, bound to the exact action and observation, expiring and single-use.
   The MCP must not provide a self-approval tool or let alternate raw tools bypass
   this default. Read/stop controls remain available without approval.
5. Verification uses synthetic screenshots, stub hardware and synthetic documents.
   Preserve existing behavior with explicit compatibility tests. A second agent
   checks atomic claims against official references and local test evidence.
6. Compress root instructions through progressive disclosure while preserving
   confidentiality, human override and uncertain-action constraints. Document setup,
   dependencies, protocol differences, approvals, failure modes and verification.
   Produce JSON with upgrade_phases, installed_dependencies, protocol_version,
   verification_summary and blockers.

## Boundaries

No real remote-PC input, private screenshot capture, cloud inference, publication,
Git initialization, global package repair or automatic RAGFlow deployment. Install
public packages only in an isolated project environment. Model files must be
provisioned explicitly; inference must not fetch models or send telemetry. Existing
account/privacy constraints remain authoritative. At most two retries after an
installation/check failure; log failures and continue independent work.

## Acceptance scenarios

- A fresh process answers discover/tools calls carrying valid metadata without
  initialize; malformed/missing versions and old default handshake are rejected.
- Synthetic marked screenshots map selected IDs to the original cropped frame;
  unknown/stale IDs, invalid geometry, oversized inputs and malformed actions fail.
- Suspicious screen instructions cannot authorize input. Action requests cannot
  grant their own approval, change after approval, or replay a consumed approval.
- A stop can interrupt a stalled action or perception request. Resume invalidates
  earlier marks. Unknown action outcomes are inspected, never auto-replayed.
- Retrieval respects configured roots, rejects escape paths, bounds snippets and
  queries, gives provenance and reports absent/insufficient evidence honestly.
- Installed packages pass environment consistency checks; vulnerability status
  records the audit tool/service outcome without assuming a successful install is safe.

## Success criteria

All relevant new tests and existing affected regressions pass; protocol and tool
contracts are exercised through stdio with fake devices; local OCR is exercised
on synthetic input if the public dependency/model artifacts can be provisioned;
approval and retrieval negative cases are covered. Unavailable live integrations,
model-quality guarantees and private-route guarantees remain explicit blockers.
