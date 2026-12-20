# Explicit credential display (2026-11-14)

The current operator exception applies to a specifically identified credential and direct disclosure to the operator. Use the exact scope recorded in [AGENTS.md](../../AGENTS.md). Ordinary login flows use the separately documented [named-secret mechanism](../typing-secret-placeholders/spec.md).

The operator clarified that asking Pocket Agent to show his own password or token is
authorization to retrieve and display that identified credential to him. This
supersedes the earlier blanket never-read/never-print wording for those explicit
requests only. This update itself requests configuration, not any real credential.

Smallest implementation: add `pocket-secret show NAME` using the existing bounded
resolver, and align portable/project instructions. `set` remains hidden and
interactive, `list` remains names only, and routine typing continues redacted.
No bulk vault discovery, unrelated secrets, new providers or target input.

1. Add failing synthetic tests for named display, scoped reads and static errors.
2. Add the CLI branch and update the instructions/docs for requested display.
3. Focused tests, independent review, full suite/Ruff; commit and back up/apply.
4. Verify synthetic display and model behavior on the native phone; record the
   existing session's restart requirement. Never access a real password in tests.
