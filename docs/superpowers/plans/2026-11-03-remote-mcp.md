# Remote MCP implementation plan

This plan records the first remote MCP work. Before diagnosing a connection, identify the current transport, listener bind address and authentication requirements in the maintained guides. An existing connection does not establish approval to send data to an additional provider. [Remote access](../../remote-access.md) · [Compact MCP](../../agentic-mcp.md)

**Goal:** Reuse LocalKVM's working MCP server from supported remote ChatGPT clients.

**Architecture:** Keep the existing stdio server and loopback REST API. Use desktop host
pairing for ChatGPT mobile, or OpenAI's official Secure MCP Tunnel for a private ChatGPT
plugin. Do not add a public REST listener, custom OAuth service, or another MCP implementation.

**Tech stack:** Existing Python standard library, official Windows tunnel-client, pytest.

## Scope and assumptions

- ChatGPT phone/web is the first destination, based on the operator's preceding request.
- Other providers are not covered by OpenAI's tunnel. Existing local stdio compatibility remains.
- Disabling training does not prevent transmission to the model provider or establish zero retention.
- Account eligibility, runtime credentials, workspace association, and remote discovery require
  an account-side setup step. They cannot be established by editing this repository.
- No target screenshot or input is needed for local preparation.

## Implementation and acceptance

- [x] Verify current official remote-connection and tunnel documentation.
- [x] Download official Windows tunnel-client v0.0.19 into `.tools/openai-tunnel/v0.0.19`;
  verify archive SHA256 before execution. Run local help only.
- [x] Add `agent_kit/remote_tunnel.py`: local status preflight; explicit run command;
  hidden key input or environment reference; fixed outbound OpenAI origin;
  loopback admin listener; isolated child environment; no shell execution.
- [x] Add `tests/test_remote_tunnel.py` first and demonstrate failure before implementation.
  Verify no cloud child on check/failure, no key in argv/output, paths with spaces,
  rejected invalid IDs, environment isolation, and propagation of child failure.
- [x] Add a double-click launcher and `docs/remote-access.md`; link from computer-use docs.
- [x] Run focused tests, Ruff, local readiness, and pinned binary integrity checks.
- [ ] Link an authorized account, verify active polling, discover the 16 tools remotely,
  and execute remote `status`. This is the remote setup completion gate.
- [ ] With informed authorization for target-screen disclosure, inspect a non-sensitive
  test screen, type into a new unsaved text document, and verify a fresh resulting image.

Only the final two checks prove remote control. Local tests and a healthy client process
do not prove that a phone or browser session can access the tools. One controlling session
at a time is the supported operating constraint; this change adds no multi-user arbitration.
