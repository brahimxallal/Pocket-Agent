# Contributing to Pocket Agent

Start with the [hardware-free setup](README.md#install) and run the relevant offline tests. Use synthetic images and fake devices for changes to capture, input, OCR and workflow verification.

- Keep changes scoped and preserve the Windows and Termux entry points.
- Include the failing scenario and verification result in bug-fix proposals. Report Python, dependency and firmware versions as relevant.
- Preserve firmware pins, board mappings and third-party notices. Build locally before proposing a firmware change.
- Update the relevant operating guide when a command, configuration contract or hardware requirement changes.
- Keep settings, tokens, provisioning headers, hardware addresses, raw captures and generated binaries out of patches. Check staged files before committing.
- Use the [security reporting process](SECURITY.md) for suspected credential exposure or control bypass.
