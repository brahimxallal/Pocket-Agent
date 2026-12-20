# Capable phone profile implementation plan

Use the [Codex-on-phone guide](../../docs/codex-on-phone.md) for the installed profile workflow and the [phone secret-store tests](../../tests/test_phone_secrets.py) for fixture-based acceptance. This dated profile selection and deployment record predates the unified source.

User authorization, 2026-11-14: expand the phone's capabilities, speed and
intelligence, including password use. Terra 6.1/medium remains the main model.
This follows the existing direct-control and coordinate approvals; no additional
routine approval is needed. Credentials must never appear in model/tool output.

Architecture: retain the native Termux Codex/stdio controller and existing Jev
route. Enable phone shell/file tools and public web research, a small Codex helper
limit, local persistent notes/retrieval and reusable workflow saving. Keep new
providers/apps unconfigured until a specific integration is requested. Do not
start a competing controller, replay old input, override human Pause, or flash.

The password extension reuses existing named-secret templates and dispatch
redaction. Add a dedicated POSIX file resolver plus a local interactive enrollment
CLI. Passwords are app-private files with restricted permissions, not an isolated
Android Keystore; all Termux processes share the UID. The model uses aliases and
must not read the store. No existing credentials will be copied or inspected.

- [x] Add failing tests and implement FileCredentialResolver plus a native
  interactive `pocket-secret set NAME` enrollment command, in the trusted secrets
  clone. Existing Windows resolver stays the default. No real credentials/tests.
- [x] Wire optional secret-directory/name flags into the MCP server and Termux
  launcher; add explicit workflow-save and corpus settings with validation.
- [x] Expand the separate pocket profile and portable operating guidance,
  test first. Preserve global authentication/config and all existing paths/options.
  Use local notes rather than indiscriminate history import. Windows is the target
  specified in the handoff; do not run a Windows workflow as part of installation.
- [x] Verify actual Android shell execution, file editing, public web access,
  helper operation and guide availability using synthetic fixtures. Native shell
  compatibility must be tested; saved options alone are not proof of capability.
- [x] Review credential changes independently; full suite/Ruff, commit/merge,
  backup/apply live PC, build/verify/deploy phone archive and operator configuration.
- [x] Record capability evidence, remaining manual password enrollment and fresh
  session requirements. No real password is needed for acceptance tests.

Implementation ownership: helper only owns agent_kit/file_secrets.py,
wireless_kvm/phone_secrets.py and their new tests. Lead owns integration flags,
launcher/profile, docs, bundle and deployment. Tests use fresh basetemp paths.
