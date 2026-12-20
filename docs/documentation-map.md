# Pocket Agent documentation map

Start with [the project rules](../AGENTS.md) and [the development handoff](../PROJECT_RECONCILIATION.md). The handoff identifies the common source revision, the two installed copies, the last measured release and the open acceptance work. For a standalone phone archive, use [the packaged phone handoff](phone-controller.md).

This index covers every Markdown file tracked in the unified source tree. Local release evidence sits beside the Windows checkout. Device-specific runtime files and separately installed private skills have their own access rules.

## Entry points and governance

Read the root agent instructions and the development handoff before changing code. The constitution governs Spec Kit stages.

- [.specify/memory/constitution.md](../.specify/memory/constitution.md)

- [AGENTS.md](../AGENTS.md)

- [CONTRIBUTING.md](../CONTRIBUTING.md)

- [SECURITY.md](../SECURITY.md)

- [.github/ISSUE_TEMPLATE/bug_report.md](../.github/ISSUE_TEMPLATE/bug_report.md)
- [PROJECT_RECONCILIATION.md](../PROJECT_RECONCILIATION.md)
- [README.md](../README.md)

- [docs/documentation-map.md](documentation-map.md)

## Operator and developer guides

Pick the guide for the interface you are working on. The hardware acceptance guide distinguishes earlier board tests from the current software release.

### docs

- [agentic-mcp.md](agentic-mcp.md)
- [codex-on-phone.md](codex-on-phone.md)
- [computer-use.md](computer-use.md)
- [d7-hd-experiment.md](d7-hd-experiment.md)
- [hardware-acceptance.md](hardware-acceptance.md)
- [iphone-target.md](iphone-target.md)
- [llm-providers.md](llm-providers.md)
- [phone-controller.md](phone-controller.md)
- [pocket-engine.md](pocket-engine.md)
- [pocket-offline.md](pocket-offline.md)
- [pocket-tailnet.md](pocket-tailnet.md)
- [remote-access.md](remote-access.md)
- [spec-kit.md](spec-kit.md)
- [wireless-agent.md](wireless-agent.md)
- [wireless-evals.md](wireless-evals.md)
- [wireless-kvm.md](wireless-kvm.md)
- [wireless-protocol-v3.md](wireless-protocol-v3.md)

- [windows-desktop.md](windows-desktop.md)

## Dated verification and firmware records

Read these as observations of the build, hardware and environment named in each record. Use the release handoff for current validation.

### docs

- [firmware-ota-20261103.md](firmware-ota-20261103.md)
- [verification-computer-use.md](verification-computer-use.md)
- [verification-firmware-20261103.md](verification-firmware-20261103.md)
- [verification-host-fixes.md](verification-host-fixes.md)
- [verification-latency-20261103.md](verification-latency-20261103.md)
- [verification-native-pacing-20261103.md](verification-native-pacing-20261103.md)
- [verification-remote-mcp-20261103.md](verification-remote-mcp-20261103.md)
- [verification-remove-supervision.md](verification-remove-supervision.md)
- [verification-source-freshness-20261103.md](verification-source-freshness-20261103.md)
- [wireless-verification-20261104.md](wireless-verification-20261104.md)

## Design decisions and benchmarks

The ADR records the metadata-only discovery decision. The plan documents capture design history. The benchmark guide explains how to reproduce simulator results.

- [bench/README.md](../bench/README.md)

- [docs/adr/metadata-only-workflow-discovery.md](adr/metadata-only-workflow-discovery.md)

- [docs/plan/PRD.md](plan/PRD.md)
- [docs/plan/architecture.md](plan/architecture.md)
- [docs/plan/system_design.md](plan/system_design.md)
- [docs/plan/task_list.md](plan/task_list.md)
- [docs/plan/tech_doc.md](plan/tech_doc.md)

## Feature records

Start with the feature specification and task checklist. Use plans, reviews and follow-ups to recover the design and its acceptance limits. A dated review applies to its named revision.

### specs/agentic-mcp-upgrade

- [plan.md](../specs/agentic-mcp-upgrade/plan.md)
- [spec.md](../specs/agentic-mcp-upgrade/spec.md)
- [tasks.md](../specs/agentic-mcp-upgrade/tasks.md)

### specs/approval-review-screen

- [plan.md](../specs/approval-review-screen/plan.md)
- [spec.md](../specs/approval-review-screen/spec.md)
- [tasks.md](../specs/approval-review-screen/tasks.md)

### specs/autonomous-mode

- [plan.md](../specs/autonomous-mode/plan.md)
- [spec.md](../specs/autonomous-mode/spec.md)
- [tasks.md](../specs/autonomous-mode/tasks.md)

### specs/jev-router

- [followup-notes.md](../specs/jev-router/followup-notes.md)
- [spec.md](../specs/jev-router/spec.md)
- [tasks.md](../specs/jev-router/tasks.md)

### specs/loop-detection

- [plan.md](../specs/loop-detection/plan.md)
- [spec.md](../specs/loop-detection/spec.md)
- [tasks.md](../specs/loop-detection/tasks.md)

### specs/performance-20261111

- [plan.md](../specs/performance-20261111/plan.md)
- [spec.md](../specs/performance-20261111/spec.md)
- [tasks.md](../specs/performance-20261111/tasks.md)

### specs/pocket-speed

- [plan.md](../specs/pocket-speed/plan.md)
- [spec.md](../specs/pocket-speed/spec.md)
- [tasks.md](../specs/pocket-speed/tasks.md)

### specs/pocket-standalone

- [capable-phone-plan.md](../specs/pocket-standalone/capable-phone-plan.md)
- [capture-fix-20261115.md](../specs/pocket-standalone/capture-fix-20261115.md)
- [credential-display-plan.md](../specs/pocket-standalone/credential-display-plan.md)
- [fast-observe-20261115.md](../specs/pocket-standalone/fast-observe-20261115.md)
- [fast-observe-review-20261115.md](../specs/pocket-standalone/fast-observe-review-20261115.md)
- [image-diagnosis-20261115.md](../specs/pocket-standalone/image-diagnosis-20261115.md)
- [ocr-upgrade-20261116.md](../specs/pocket-standalone/ocr-upgrade-20261116.md)
- [ocr-upgrade-review-20261116.md](../specs/pocket-standalone/ocr-upgrade-review-20261116.md)
- [phone-profile-plan.md](../specs/pocket-standalone/phone-profile-plan.md)
- [plan.md](../specs/pocket-standalone/plan.md)
- [spec.md](../specs/pocket-standalone/spec.md)
- [tasks.md](../specs/pocket-standalone/tasks.md)

### specs/pocket-tailnet

- [capture-phase-20261116.md](../specs/pocket-tailnet/capture-phase-20261116.md)
- [capture-phase-review-20261116.md](../specs/pocket-tailnet/capture-phase-review-20261116.md)
- [hd-integration-20261116.md](../specs/pocket-tailnet/hd-integration-20261116.md)
- [hd-plan-20261116.md](../specs/pocket-tailnet/hd-plan-20261116.md)
- [hd-postflash-20261116.md](../specs/pocket-tailnet/hd-postflash-20261116.md)
- [hd-release-20261116.md](../specs/pocket-tailnet/hd-release-20261116.md)
- [hd-review-20261116.md](../specs/pocket-tailnet/hd-review-20261116.md)
- [packet-batch-review-20261116.md](../specs/pocket-tailnet/packet-batch-review-20261116.md)
- [phone-review.md](../specs/pocket-tailnet/phone-review.md)
- [phone-setup-20261116.md](../specs/pocket-tailnet/phone-setup-20261116.md)
- [plan.md](../specs/pocket-tailnet/plan.md)
- [readiness-20261117.md](../specs/pocket-tailnet/readiness-20261117.md)
- [readiness-plan-20261117.md](../specs/pocket-tailnet/readiness-plan-20261117.md)
- [recovery-20261116.md](../specs/pocket-tailnet/recovery-20261116.md)
- [recovery-flash-20261116.md](../specs/pocket-tailnet/recovery-flash-20261116.md)
- [recovery-plan-20261116.md](../specs/pocket-tailnet/recovery-plan-20261116.md)
- [recovery-review-20261116.md](../specs/pocket-tailnet/recovery-review-20261116.md)
- [remote-phase-fix-20261116.md](../specs/pocket-tailnet/remote-phase-fix-20261116.md)
- [remote-phase-review-20261116.md](../specs/pocket-tailnet/remote-phase-review-20261116.md)
- [setup-20261115.md](../specs/pocket-tailnet/setup-20261115.md)
- [spec.md](../specs/pocket-tailnet/spec.md)
- [startup-review-20261116.md](../specs/pocket-tailnet/startup-review-20261116.md)
- [tasks.md](../specs/pocket-tailnet/tasks.md)
- [throughput-review-20261116.md](../specs/pocket-tailnet/throughput-review-20261116.md)

### specs/pocket-upgrades

- [capture-work.md](../specs/pocket-upgrades/capture-work.md)
- [exclusive-control-proposal.md](../specs/pocket-upgrades/exclusive-control-proposal.md)
- [firmware-release.md](../specs/pocket-upgrades/firmware-release.md)
- [ios-work.md](../specs/pocket-upgrades/ios-work.md)
- [offline-work.md](../specs/pocket-upgrades/offline-work.md)
- [phone-control-repair.md](../specs/pocket-upgrades/phone-control-repair.md)
- [plan.md](../specs/pocket-upgrades/plan.md)
- [retired-icons-20261116.md](../specs/pocket-upgrades/retired-icons-20261116.md)
- [spec.md](../specs/pocket-upgrades/spec.md)
- [tasks.md](../specs/pocket-upgrades/tasks.md)
- [vision-work.md](../specs/pocket-upgrades/vision-work.md)

### specs/typing-secret-placeholders

- [plan.md](../specs/typing-secret-placeholders/plan.md)
- [spec.md](../specs/typing-secret-placeholders/spec.md)
- [tasks.md](../specs/typing-secret-placeholders/tasks.md)

### specs/visual-grounding-marks

- [plan.md](../specs/visual-grounding-marks/plan.md)
- [spec.md](../specs/visual-grounding-marks/spec.md)
- [tasks.md](../specs/visual-grounding-marks/tasks.md)

### specs/wireless-absolute-pointer

- [plan.md](../specs/wireless-absolute-pointer/plan.md)
- [spec.md](../specs/wireless-absolute-pointer/spec.md)
- [tasks.md](../specs/wireless-absolute-pointer/tasks.md)

## Research and earlier engineering plans

Look here for original experiments, timing methods and the reasons an approach was tested. Use a later measured result when comparing releases.

### docs/research

- [holo-model-comparison-20261111.md](research/holo-model-comparison-20261111.md)
- [holo-token-profiles-20261111.md](research/holo-token-profiles-20261111.md)
- [ocr-cache-performance-20261111.md](research/ocr-cache-performance-20261111.md)
- [ocr-mcp-research-2026-11-03.md](research/ocr-mcp-research-2026-11-03.md)
- [performance-review-20261111.md](research/performance-review-20261111.md)
- [performance-upgrade-20261111.md](research/performance-upgrade-20261111.md)
- [phone-skills-20261114.md](research/phone-skills-20261114.md)
- [pocket-agent-speed-20261112.md](research/pocket-agent-speed-20261112.md)
- [pocket-direct-internet-20261115.md](research/pocket-direct-internet-20261115.md)
- [pocketagent-redmi-controller-20261112.md](research/pocketagent-redmi-controller-20261112.md)
- [upgrade-map-2026-11-08.md](research/upgrade-map-2026-11-08.md)
- [wireless-frame-performance-20261111.md](research/wireless-frame-performance-20261111.md)

### docs/superpowers/plans

- [2026-11-03-latency-sprints.md](superpowers/plans/2026-11-03-latency-sprints.md)
- [2026-11-03-localkvm-firmware.md](superpowers/plans/2026-11-03-localkvm-firmware.md)
- [2026-11-03-remote-mcp.md](superpowers/plans/2026-11-03-remote-mcp.md)
- [2026-11-03-remove-supervision.md](superpowers/plans/2026-11-03-remove-supervision.md)
- [2026-11-04-wireless-kvm.md](superpowers/plans/2026-11-04-wireless-kvm.md)
- [2026-11-11-performance-upgrade.md](superpowers/plans/2026-11-11-performance-upgrade.md)
- [2026-11-11-system-correction.md](superpowers/plans/2026-11-11-system-correction.md)
- [2026-11-11-wireless-agent-integration.md](superpowers/plans/2026-11-11-wireless-agent-integration.md)
- [2026-11-12-redmi-controller.md](superpowers/plans/2026-11-12-redmi-controller.md)

## Firmware source records

Identify the board and firmware family before using its build or acceptance notes.

- [firmware/esp32s3_capture/tailnet/microlink/POCKET-CHANGES.md](../firmware/esp32s3_capture/tailnet/microlink/POCKET-CHANGES.md)

- [firmware/esp32s3_hid/README.md](../firmware/esp32s3_hid/README.md)

## Packaged phone instructions and skills

The phone distribution has its own entry point. The build includes the packaged phone guide and a subset of the PC guides.

### wireless_kvm/termux/codex

- [AGENTS.md](../wireless_kvm/termux/codex/AGENTS.md)

### wireless_kvm/termux/codex/skills/localkvm-controls

- [SKILL.md](../wireless_kvm/termux/codex/skills/localkvm-controls/SKILL.md)

### wireless_kvm/termux/codex/skills/phone-use

- [PROVENANCE.md](../wireless_kvm/termux/codex/skills/phone-use/PROVENANCE.md)
- [SKILL.md](../wireless_kvm/termux/codex/skills/phone-use/SKILL.md)

### wireless_kvm/termux/codex/skills/pocket-agent-performance

- [SKILL.md](../wireless_kvm/termux/codex/skills/pocket-agent-performance/SKILL.md)

## Spec Kit managed files

The Codex and Spec Kit integration manifests track the generated skills and templates. The Lean preset is registered as an installed package. Make project-specific changes through the supported mechanism in the Spec Kit guide so a package refresh can be checked against its originals.

- [.agents/skills/speckit-analyze/SKILL.md](../.agents/skills/speckit-analyze/SKILL.md)

- [.agents/skills/speckit-checklist/SKILL.md](../.agents/skills/speckit-checklist/SKILL.md)

- [.agents/skills/speckit-clarify/SKILL.md](../.agents/skills/speckit-clarify/SKILL.md)

- [.agents/skills/speckit-constitution/SKILL.md](../.agents/skills/speckit-constitution/SKILL.md)

- [.agents/skills/speckit-converge/SKILL.md](../.agents/skills/speckit-converge/SKILL.md)

- [.agents/skills/speckit-implement/SKILL.md](../.agents/skills/speckit-implement/SKILL.md)

- [.agents/skills/speckit-plan/SKILL.md](../.agents/skills/speckit-plan/SKILL.md)

- [.agents/skills/speckit-specify/SKILL.md](../.agents/skills/speckit-specify/SKILL.md)

- [.agents/skills/speckit-tasks/SKILL.md](../.agents/skills/speckit-tasks/SKILL.md)

- [.specify/presets/lean/README.md](../.specify/presets/lean/README.md)

- [.specify/presets/lean/commands/speckit.constitution.md](../.specify/presets/lean/commands/speckit.constitution.md)
- [.specify/presets/lean/commands/speckit.implement.md](../.specify/presets/lean/commands/speckit.implement.md)
- [.specify/presets/lean/commands/speckit.plan.md](../.specify/presets/lean/commands/speckit.plan.md)
- [.specify/presets/lean/commands/speckit.specify.md](../.specify/presets/lean/commands/speckit.specify.md)
- [.specify/presets/lean/commands/speckit.tasks.md](../.specify/presets/lean/commands/speckit.tasks.md)

- [.specify/templates/checklist-template.md](../.specify/templates/checklist-template.md)
- [.specify/templates/constitution-template.md](../.specify/templates/constitution-template.md)
- [.specify/templates/plan-template.md](../.specify/templates/plan-template.md)
- [.specify/templates/spec-template.md](../.specify/templates/spec-template.md)
- [.specify/templates/tasks-template.md](../.specify/templates/tasks-template.md)

## Phone Use upstream references

These five files are retained from the upstream revision recorded in the Phone Use provenance file. Pocket-specific permission and routing changes live in the adjacent English skill and client.

- [wireless_kvm/termux/codex/skills/phone-use/README.zh-CN.md](../wireless_kvm/termux/codex/skills/phone-use/README.zh-CN.md)

- [wireless_kvm/termux/codex/skills/phone-use/references/api.md](../wireless_kvm/termux/codex/skills/phone-use/references/api.md)
- [wireless_kvm/termux/codex/skills/phone-use/references/api.zh-CN.md](../wireless_kvm/termux/codex/skills/phone-use/references/api.zh-CN.md)
- [wireless_kvm/termux/codex/skills/phone-use/references/transport-security.md](../wireless_kvm/termux/codex/skills/phone-use/references/transport-security.md)
- [wireless_kvm/termux/codex/skills/phone-use/references/transport-security.zh-CN.md](../wireless_kvm/termux/codex/skills/phone-use/references/transport-security.zh-CN.md)

## Shared engineering skill

This portable copy supplies the operator’s standing engineering guidance. Release status belongs in the development and phone handoffs.

- [wireless_kvm/termux/codex/skills/karpathy-guidelines/SKILL.md](../wireless_kvm/termux/codex/skills/karpathy-guidelines/SKILL.md)

## License texts and attribution

These files carry third-party terms and attribution. The documentation refresh preserves their exact contents.

- [agent_kit/grounding-NOTICE.md](../agent_kit/grounding-NOTICE.md)
- [agent_kit/overlay-review-NOTICE.md](../agent_kit/overlay-review-NOTICE.md)

- [firmware/esp32s3_capture/tailnet/microlink/LICENSE-EXCEPTION.md](../firmware/esp32s3_capture/tailnet/microlink/LICENSE-EXCEPTION.md)
- [firmware/esp32s3_capture/tailnet/microlink/NOTICE.md](../firmware/esp32s3_capture/tailnet/microlink/NOTICE.md)
