# Complete phone controller profile

This plan explains the direct-controller profile and local guide server. Recheck the current [guide implementation](../../wireless_kvm/phone_guides.py) and [phone launcher guide](../../docs/codex-on-phone.md) when changing its document allowlist or startup behavior.

User direction, 2026-11-14: target-PC requests should execute without routine
approval prompts; migrate the operating guidance instead of asking the operator to
find missing skills. Main model: gpt-6.1-terra, medium reasoning. This authorizes
the direct controller profile, not unrelated providers or automatic live tests.

The existing controller already supplies all six tools, the workflow engine,
Jev and local OCR. Keep that implementation. Add a repeatable Codex profile
installer and a read-only local guide server using the existing MCP protocol
handler. The guide server reads an explicit source-document allowlist only;
it never owns hardware or reads runtime data. Required normal-use guidance is
also delivered directly through the workspace AGENTS.md.

Use a separate ~/.codex/pocket.config.toml profile to preserve global settings.
The pocket-codex launcher selects it and retains --no-alt-screen. Configure
Terra/medium, approval_policy=never, Pocket tool approval=approve, stdio,
protocol compatibility, engine and AUTONOMY=full. Preserve device/Jev paths,
network configuration, credentials, existing stop limits and explicit Pause.
No shell access, secret typing or new providers are needed for target control.
An explicit user request to continue is still required after Pause or auto-stop.

Back up every replaced operator file before writing. Installation starts no
service, performs no capture, sends no input and does not Resume. The former
HTTP service must remain disabled; one controller owns the hardware.

Implementation and checks:

- [x] Add failing synthetic tests for guide protocol discovery/read/pagination,
  rejection of unknown paths/symlinks, and no hardware or runtime-file access.
- [x] Implement wireless_kvm/phone_guides.py with the existing McpServer/serve.
- [x] Add portable normal-control and Karpathy guidance plus phone AGENTS.md.
- [x] Add failing tests for installer profile, backups, idempotence, preserved
  unrelated settings, invalid-input refusal and shell argument forwarding.
- [x] Implement wireless_kvm/phone_codex.py and the profile launcher template.
- [x] Extend the explicit phone-bundle allowlist with the operating docs and
  tests, then verify archive hashes and guide availability in an extracted bundle.
- [x] Run affected tests, the full suite and Ruff. Review the diff, commit,
  integrate and apply to the live tree with backup and affected live checks.
- [x] Reconnect ADB, install with phone backups, verify native tests and effective
  profile/model/permissions. Synthetic model-driven action passed without an
  approval request; real hardware validation stayed status-only during setup.
- [ ] Restore board reachability and perform a separately requested target task.
- [x] Update HANDOFF-CODEX.md and tasks with measured results and any remaining
  hardware acceptance. Do not call preparation a completed phone deployment.

Deployment completed after the operator supplied the current wireless-debugging
endpoint. Current hardware blocker: board TCP endpoint returns no route to host
(errno 113); direct and model-driven status both report offline. Asked the operator
to check board power and Wi-Fi. Do not confuse deployment with live acceptance.

Implementation refinement: status now exposes startup_pause, initially true
and permanently cleared by any explicit stop, Resume attempt or connection
failure. Synthetic regressions verify that this never resumes on its own and
cannot reinterpret an explicit Pause as startup. The phone's user-authorized
initial readiness can therefore be distinguished from a human/transport stop.

Independent Codex review found a missing optional native-test dependency;
added the exact UART C++ fixture/header and verified the extracted archive.
The reviewer rechecked and found no remaining blocking issues.
