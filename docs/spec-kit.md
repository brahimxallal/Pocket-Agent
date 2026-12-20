# Spec Kit in LocalKVM Agent

The November 3 setup recorded `specify` 1.3.0 in an isolated uv tool environment using
Python 3.12.10. This project uses the Codex integration, nine generated skills,
the bundled Lean preset, and PowerShell scripts. Runtime events are disabled with
`--integration-options="--skills --events false"`; no extensions are installed.
The CLI environment is separate from LocalKVM's Python runtime.

Open Codex in your worktree of `unified-development` to use its project-scoped
skills. Use the checks below to confirm the CLI version and integration status in
that environment. If the picker has an older catalogue, start a new session in
the worktree. The [documentation map](documentation-map.md) identifies managed
skills, Lean preset commands and templates individually.

## Use

Read the [constitution](../.specify/memory/constitution.md) before each stage.
In Codex chat, invoke:

1. `$speckit-specify` with a real feature description and directory, for example:
   `$speckit-specify Specify <desired behavior>. Use specs/<feature-name>.`
2. `$speckit-plan` with any implementation constraints.
3. `$speckit-tasks` to produce dependency-ordered tasks.
4. `$speckit-implement` to execute the agreed scope and verify it.

Lean specify requires a feature directory; including it in the first request
avoids a follow-up question. It writes the active directory to
`.specify/feature.json`. The other stages use that file. The remaining skills are
`$speckit-constitution`, `$speckit-clarify`, `$speckit-checklist`,
`$speckit-analyze`, and `$speckit-converge`; use them when the task calls for them.

These are chat skills, not PowerShell commands. No feature was created during
setup, and the earlier input `f` was not interpreted as a feature specification.

## Verify locally

Run from this project root:

```powershell
specify --version
specify check
specify integration status --json
specify preset list --json
specify preset resolve speckit.specify
specify extension list --json
powershell.exe -NoProfile -File .specify/scripts/powershell/create-new-feature.ps1 -DryRun -Json -ShortName setup-check 'Verify local setup'
```

Integration status should report `status: "ok"` and zero missing or modified
managed files. Inspect the JSON: warnings can still exit successfully. The preset
should resolve to Lean and the extension list should be empty. The feature dry run
must not create `specs/` or `.specify/feature.json`.

Do not run `specify workflow run` as a setup check: workflows can invoke another
agent. Runtime events and extension command hooks are separate; disabling runtime
events does not promise that a future extension's command hooks are disabled.

## Maintenance

Customize through supported presets or overrides, leaving generated skill files
intact. To refresh this integration after reviewing managed-file changes:

```powershell
specify integration upgrade codex --script ps --integration-options="--skills --events false"
specify integration status --json
```

Repeating both integration options preserves the skills layout and disabled event
setting; supplied options replace the stored options. Review any conflict before
using `--force`. CLI upgrades are separate from project integration refreshes.

References: [Spec Kit v1.3.0](https://github.com/github/spec-kit/releases/tag/v1.3.0),
[Codex integration](https://github.github.io/spec-kit/integrations/codex.html),
[runtime events](https://github.github.io/spec-kit/integrations/cli.html#runtime-events),
and [Lean preset](https://github.com/github/spec-kit/blob/v1.3.0/presets/lean/README.md).
