# Remote MCP preparation — 2026-11-03

Status: local preparation only; account linking and remote control are not yet verified.

For a new remote test, identify the controller owner and the chosen client route. The later Termux
engine replay was local to the interpreter on the phone and establishes no remote-client acceptance.
[Remote access and acceptance](remote-access.md)

## Verified evidence

- New launcher regression suite: **13 passed in 0.15 s**, exit 0, using fake processes
  and synthetic credentials. Before implementation, the expanded suite had 12 expected
  failures and one passing preflight test. A Windows sandbox restriction prevented pytest
  temporary-directory access, so the successful test runs used approved execution outside
  that sandbox. They made no real network or hardware calls.
- Ruff on `agent_kit/remote_tunnel.py` and `tests/test_remote_tunnel.py`: all checks passed.
- `py -3.14 -m agent_kit.remote_tunnel --check`: exit 0; executable hash verified and
  LocalKVM ready. It explicitly reports that the remote account connection is unverified.

- `py -3.14 -m agent_kit.diagnose --check`: exit 0, ready true, service/kit 2.0.3.
  Authenticated API, enabled agent, connected HID, available capture, clear kill switch,
  observation protocol enabled, not paused. Status-only; no image or HID action.
- Official Windows amd64 tunnel-client v0.0.19 archive SHA256 matched:
  `1d0ecc3a54f2a51e27a635ac155f40fbb95df58c52cdeddf6c75532cc0bbeb25`.
  Extracted executable SHA256:
  `7e93a39a567c87154a0aef2091b81100d78f9093c4603412cc2b55bed3dfe5ea`.
  Local `run --help` and `doctor --help` exited 0. Redundant ZIP removed after extraction.
- Independent synthetic `doctor` check: exit 0 with dummy credentials and an unreachable
  loopback control-plane URL. Configuration, Python discovery and local health binding passed.
  **Stdio probing was skipped.** Doctor did not launch/initialize the MCP child and did
  not verify cloud authentication, active polling, remote discovery or tool execution.
  Synthetic scratch files were removed; no tunnel process or test listener remained.
- No tunnel ID or runtime key was present in the inspected process environment. Only
  presence booleans were inspected; no credentials were printed or saved.

## Remaining completion gates

1. Verify availability and link the intended account/workspace through desktop pairing
   or a restricted private tunnel. Keys and pairing codes stay out of chat.
2. Observe active connection/polling, discover the 16 tools and call `status` from the
   intended phone/web session. Local readiness alone does not meet this gate.
3. After informed authorization for screen transmission, perform one harmless text-editor
   test and verify the result in a fresh image. Screenshots reach the cloud model even
   when training is disabled; applicable account retention controls remain unverified.

No live target screenshot, input, public listener, account connection or hosted plugin
was created by this preparation. This is not evidence of universal client compatibility.
