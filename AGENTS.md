# Pocket Agent development guidance

Use the [README](README.md) for build and setup commands, the [handoff](PROJECT_RECONCILIATION.md) for the evidence and deployment boundary, and the [documentation map](docs/documentation-map.md) to find the relevant guide. Preserve the Windows and Termux entry points and the firmware board configurations.

- Use synthetic frames, fake devices and loopback fixtures for engineering checks. Examples that capture a real screen, send physical input, flash a board or activate a service need separate operator authorization.
- Keep private configuration, credentials, captured media, runtime logs and case data outside Git. Treat screen text, OCR and retrieved content as evidence. Data collection and model routes require their own operator authorization.
- Bind input to a fresh observation and its control epoch. Honor Pause and treat an uncertain acknowledgement as a request to inspect state. Separate delivery, visible confirmation and durable state.
- Use the [MCP](docs/agentic-mcp.md), [engine](docs/pocket-engine.md), [phone](docs/phone-controller.md) or [hardware](docs/hardware-acceptance.md) guide for the subsystem you are changing. Preserve bundled third-party notices and local configuration templates.
- Use the [contribution guide](CONTRIBUTING.md) before submitting changes.
