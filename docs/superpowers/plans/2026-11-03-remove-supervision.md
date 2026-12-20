# Remove mandatory supervision implementation plan

The supervision flag removed here belonged to the core desktop service. Compact MCP now starts with per-action review by default, with a separate operator startup option for full autonomy. Trace the caller before drawing conclusions about who can approve an action. [Compact MCP](../../agentic-mcp.md) · [Control contract](../../../AGENTS.md)

> Apply Superpowers test-first implementation and Karpathy's smallest sufficient change.

**Goal:** Agents connect and operate without enabling a supervised mode, startup Resume,
operator-only Resume, or the 50-action/10-minute run gates, as explicitly requested.

**Architecture:** Use one ordinary control path. Ignore the retired configuration flag for
compatibility. Keep manual Pause/Stop, authentication, observation geometry/expiry, epoch
invalidation, queue capacity, cancellation and uncertain-outcome handling. Default adapters
keep observation binding; they must not silently fall back to legacy behavior.

**Privacy:** This changes control permissions, not authorization to send private data to a
provider. No real screen, email, typed input or credential is used in tests.

- [x] Core: reproduce startup/Resume/budget gates in fake tests, remove the configuration and
  runtime gates from `kvm/config.py`, `link.py`, `agent.py`, `server.py`; update relevant tests
  and schemas. Legacy `supervised_mode: true` must no longer pause startup or restrict Resume.
- [x] Adapters: reproduce rejection of ordinary servers, remove supervision prerequisites from
  MCP/browser-use/client/visual worker. Expose explicit Resume; retain manual-pause semantics,
  observation IDs and cancellation latches. Update synthetic demo and contract tests.
- [x] Diagnostic: prove a ready ordinary server is reported ready without a supervision flag;
  retain all actual readiness checks and private-label omission.
- [x] Documentation: replace current supervised instructions with ordinary setup and manual
  Pause/Resume behavior. Keep old verification reports as historical evidence, clearly marked.
- [x] Integration: run the full fake-device Python suite, dependency-free UI tests and Ruff.
  Check metadata-only MCP discovery without using its live backend. Compare source changes.
- [x] Runtime: reload only the local LocalKVM app so old in-memory gates cannot survive. Read
  readiness only; do not capture the screen or send target input. Report any remaining hardware
  readiness independently of the removed feature.

Commands: `py -3.14 -m pytest tests -q -p no:cacheprovider`,
`node tests/test_frame_ui.js`, and Ruff on modified Python files.

There is no Git metadata. The source-only rollback archive is
`backups/before-remove-supervision-20261103-010823.zip` with adjacent SHA-256 manifest.
It includes 79 source/documentation files and no private runtime data.

Completed: 1,385 Python tests + 32 subtests, 25 UI tests, Ruff, and metadata-only MCP
discovery passed. The reloaded app reports ready and unpaused, with the retired mode and
run-limit status fields absent. See [verification](../../verification-remove-supervision.md).
