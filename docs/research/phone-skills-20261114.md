# Pocket computer and Android skill selection — 2026-11-14

For a fresh phone installation, check the source bundle manifest for shipped skills and the guide reader for its allowed documents. The November 14 survey below also considered skills outside that bundle. A particular Termux home can contain separately installed skills. [Phone bundle manifest](../../wireless_kvm/phone_bundle.py) · [Guide reader](../../wireless_kvm/phone_guides.py) · [Codex on the phone](../codex-on-phone.md)

Scope: targeted public GitHub shortlist for computer/browser/Android automation
and portable Codex skills; not an exhaustive ranking. Stars retrieved from the
public GitHub API on 2026-11-14, ordered descending. Popularity is not compatibility
or security evidence. No private project text, screens or credentials were queried.

| Repository | Stars | License | Fit for this installation |
| --- | ---: | --- | --- |
| [vercel-labs/agent-browser](https://github.com/vercel-labs/agent-browser) | 51,107 | Apache-2.0 | Browser runtime, not the HDMI desktop; runtime/browser absent on phone |
| [microsoft/playwright-mcp](https://github.com/microsoft/playwright-mcp) | 39,644 | Apache-2.0 | Requires Node/browser; not installed in Termux |
| [openai/skills](https://github.com/openai/skills) | 28,745 | Per skill | Useful desktop recipes; no generic Pocket/Android UI driver in inspected curated list |
| [mobile-next/mobile-mcp](https://github.com/mobile-next/mobile-mcp) | 10,571 | Apache-2.0 | Broad Android/iOS support with extra host tooling; cloud device option not authorized |
| [Tencent/BrowserSkill](https://github.com/Tencent/BrowserSkill) | 10,408 | MIT | Browser integration, not a native phone UI driver |
| [stixez/droid-mcp](https://github.com/stixez/droid-mcp) | 45 | Apache-2.0 | Broader Android permissions/runtime than this focused task requires |
| [nidhoggfgg/PhoneUse](https://github.com/nidhoggfgg/PhoneUse) | 15 | MIT | Selected Android companion architecture; local accessibility + HTTPS |
| [Freespirits/android-control-skill](https://github.com/Freespirits/android-control-skill) | 1 | MIT | Python wrapper requires ADB, absent in Termux; earlier input permission denial remains relevant |
| [nidhoggfgg/phone-use-skills](https://github.com/nidhoggfgg/phone-use-skills) | 0 | MIT | Selected companion client: Python 3.10+ standard library, no Node/MCP requirement |

The Redmi has native Python 3.14.10; `adb`, `node`, `npm`, `git`, `chromium`,
`playwright` and `agent-browser` were absent in the inspected Termux PATH. Installing
desktop skill text would not supply those dependencies or control the HDMI PC.

Retain and improve the existing Pocket normal-control skill with concise browser,
batching and drawing recipes, backed by the existing engine and observation rules.
A Sol 6.1/xhigh simulated baseline already correctly planned browser navigation,
Paint rectangle drawing, target separation and uncertain-input reconciliation.
No additional PC automation framework was needed. the operator reports having tested
drawing and general PC tasks successfully; this is user acceptance, not a newly
measured benchmark from this installation task.

The Android client is pinned to commit `275da270074c626fc34899a44968d6c5c884966b`.
It was downloaded using the Codex skill installer into a staging folder, reviewed,
and bundled with every upstream skill file, MIT license and local provenance note.
It uses HTTPS with pinned device identity and explicit eight-digit pairing.
Claude's independent static review found ADB fallback could bypass app revocation
or missing accessibility and start an audio helper. The local client therefore
rejects both new and saved ADB routes before any device access (test-first).
Skill self-update is disabled in the local guidance; private screenshots stay in
Termux storage. These local modifications are recorded in the provenance file.
The existing local
Pocket controller and primary Terra 6.1/medium model are unchanged.

Primary references:

- [Phone Use integration guide](https://github.com/nidhoggfgg/PhoneUse/blob/main/docs/integrations.md)
- [Phone Use transport contract](https://github.com/nidhoggfgg/PhoneUse/blob/main/docs/transport-security.md)
- [Android ADB authorization](https://developer.android.com/tools/adb)
- [Windows keyboard shortcuts](https://support.microsoft.com/en-us/accessibility/windows/keyboard-shortcuts-in-windows)

Latest public companion release inspected: v1.3.0, published 2026-10-04. Its
bundled client contains the same TLS pinning/SAS pairing protocol. The current
client may expose capabilities the release app lacks; query capabilities after
pairing. No Android app was paired or driven during skill installation. An iPhone
requires a different supported control setup; this Android client does not add one.

Do not describe installation as real-device acceptance. Device choice, companion
installation, accessibility grant, matching-code confirmation and an observe/action
check remain before claiming Android UI operation. Tests use empty isolated pairing
registries and synthetic homes; existing real pairings are never inspected.
