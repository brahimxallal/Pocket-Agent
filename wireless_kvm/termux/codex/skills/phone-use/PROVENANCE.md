# Bundled Phone Use skill

Source: https://github.com/nidhoggfgg/phone-use-skills
Commit: 275da270074c626fc34899a44968d6c5c884966b
Retrieved: 2026-11-14. License: MIT (included).
All upstream files in phone-use/ are retained, with LF normalization. Local changes:
this provenance file; SKILL.md overrides self-update/ADB advice and private-screen
storage; phoneuse_client.py rejects connect_adb and saved ADB routing before device
access. This prevents fallback around app revocation/accessibility denial and an
unrequested ADB voice helper. English Pocket instructions take precedence over
upstream translations and API references describing the disabled ADB backend.

Installed by the operator-authorized Pocket profile installer. Python 3.10+
standard library; no pip, Node, browser or cloud account is required. The upstream
ADB backend is disabled in this edition. Do not replace the client to bypass this.
Invoke it with plain Python as documented, not Python -I/-P or PYTHONSAFEPATH.

The Android companion app is a separate installation:
https://github.com/nidhoggfgg/PhoneUse
Android 11+; enable its local service and accessibility in Android settings, then
pair by comparing the eight-digit code on both sides. Keep HTTPS and TLS pinning.
The client cannot grant Android permissions, read protected confirmation screens,
approve pairing, resume a user pause, or bypass a denied permission on the user's
behalf. Installing this skill does not establish a paired or tested phone.

Controlling the same phone that runs Termux leaves Termux in the background.
Android may stop it; keep the controller awake and set battery behavior deliberately
as the operator. Same-phone acceptance is still required. Use the app's displayed
HTTPS address; loopback works only if the app's address allowlist permits it.
Pairing confirmation on the controller is model-callable, so the instructions are
not an OS isolation boundary. The operator's comparison and phone approval matter.

The client routes to the configured device locally; it does not supply an LLM or
authorize another cloud provider. Device content remains subject to the operator's
existing confidentiality rules. Programs own ~/.phoneuse.json; do not inspect its
tokens. A phone task never grants permission to send messages or audio beyond the
user's request. Named Pocket typing secrets are for the PC controller; this skill
does not implement that secret resolver for Android input.

Use the existing Pocket MCP for the HDMI target PC. This skill is for Android UI.
iPhone UI automation is not supplied by this package.

The unified package retains the upstream translations and API references at the commit above. Use the bundled English SKILL.md for the Pocket-specific route and permission limits. The native OCR checks in the November 23 controller handoff used generated panels and did not exercise this companion app.
