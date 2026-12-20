# iPhone target preparation work

The [iOS tests](../../tests/test_ios_target.py) exercise the declared target OS. For actual pairing, inputs, pointer calibration and device acceptance, use the [iPhone target guide](../../docs/iphone-target.md) and record which checks were observed on hardware.

Scope: accept the explicit `ios` target declaration and document the existing
hardware route. This does not add HID mappings, pointer calibration, workflows,
an iOS companion app or a Windows bridge. Existing runtime settings stay untouched.

Plan:

- [x] Add synthetic tests for script validation, `REQUIRE os ios`, MCP argument
  parsing and the Termux launcher's target declaration. Observe missing-support
  failures before changing production code.
- [x] Add `ios` to the three existing target-OS allowlists only.
- [x] Write `docs/iphone-target.md` with the S3-hosted capture topology, Apple
  prerequisites, Lightning limits and pending hardware acceptance.
- [x] Run focused tests, Python lint and whitespace checks; record exact results.

The actual iPhone model, adapter, image output and every input behavior remain
pending operator hardware acceptance. The root agent owns bundle packaging and
the shared `tasks.md` record.

Verification on 2026-11-15, using the live project's Python 3.12
`.venv-agentic/Scripts/python.exe` against the integration clone:

- Clean RED: `tests/test_ios_target.py` produced 5 expected failures (iOS target,
  two iOS requirement forms, MCP choice and launcher choice) and 2 passing controls.
  The new synthetic shell fixture was corrected for LF data and the launcher's
  required bind-route setting before recording this RED result.
- GREEN: the same new test module passed all 7 tests after the three allowlist
  edits. No production input mapping or driver code changed.
- Regression command: `python -B -m pytest -p no:cacheprovider
  tests/test_ios_target.py tests/test_script.py tests/test_agentic_engine.py
  tests/test_remote_launcher.py -q --tb=short --basetemp` with a fresh directory
  outside the repository: **376 passed in 39.92 seconds**.
- `python -B -m ruff check --no-cache agent_kit/script.py
  agent_kit/mcp_server.py tests/test_ios_target.py`: all checks passed.
- `sh -n wireless_kvm/termux/pocket-agent.sh` and scoped `git diff --check`: exit 0.

The launcher tests execute only synthetic wake-lock and Python stubs. The parser
and CLI checks start no server. No runtime configuration, capture, device input,
firmware, service or credential was accessed. Original production line endings
were preserved. New guide/test bundle packaging remains the root agent's work.

Cleanup limitation: automatic approval review blocked deletion of the five generated
`ios-test-*-20261115-*` scratch directories in the adjacent `herdr-work/localkvm`
directory. They contain synthetic test fixtures only and remain outside the repo.
