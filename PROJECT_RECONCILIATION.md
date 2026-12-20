# Pocket Agent development handoff

Use `main` in the GitHub repository for Windows and Termux development. The integration baseline came from the locally retained `unified-development` history. The tested runtime revision is `76b76b3421ad170041b95179006fad29a236b6c5`. Use `git status --short --branch` and `git log -1 --oneline` to identify your checkout, including later documentation commits.

| What you have | How to interpret it |
| --- | --- |
| Unified source | Merge `ef06b34` has the recovered Termux source `8424b9d` as its first parent and the Windows candidate `a77ee04` as its second. Both live installations lacked Git history. The merge preserved all 622 vetted input paths. |
| Existing PC and phone installations | Both were preserved. The connected Redmi ran the merged source in native Termux Python from RAM. Deployment of the unified application and acceptance of its physical output remain open. |
| Packaged release | The runtime release archive `pocket-agent-unified-76b76b3.tar.gz` contains 205 source payloads plus a manifest. SHA-256 is `10e7f50c5c44da7db282dcb42971071b1dc1b82c2cb78f599deff529dde91083`. Two builds matched byte for byte. This hash identifies that exact archive, including its documentation. |
| Local evidence and rollback | Original installation evidence and historical bundles stay with the operator. The in-tree tests and guides below support a fresh clone. |

## What a successful run establishes

The five default MCP tools are `observe`, `act`, `retrieve`, `status`, and `control`. Enabling the workflow engine at startup adds `run`. Capture, local OCR, input and verification run on the controller that holds the device link. Routine workflows and their tests need neither a Jev nor an OpenAI API key. Jev perception and standalone model drivers have distinct, optional data routes. [Control contract](docs/agentic-mcp.md) · [Provider options](docs/llm-providers.md)

An action script can finish with `ok: true` while its application effect stays `unverified`. For a visible final effect, declare `EXPECT RECEIPT` with an operation-specific receipt and the expected destination. The engine checks that the receipt was absent before the input and that both unique labels appear on one newer frame. A later input invalidates the observation. A UI can still report success after a failed write. Where durable state matters, use an independently authorized application read-back. Inspect an uncertain write before another attempt. [Receipt syntax and examples](docs/pocket-engine.md#verify-the-final-action-with-a-screen-receipt)

### Evidence for 76b76b3

| Measurement | Result and scope |
| --- | --- |
| Complete Windows suite | 5,827 tests and 260 subtests passed, 12 skipped. The simulator passed 210/210 expected outcomes across 30 cases and three profiles. |
| Matched Save trials | Windows and native Termux produced identical logical results in 200 synthetic trials per host. All 100 legacy trials preserved their input and capture counts. Among 95 explicit receipt trials with truthful screens, 10/15 successful saves were confirmed and 0/80 negative controls falsely confirmed. Five genuine saves lacked a receipt and stayed unverified. |
| Deliberately misleading UI | In five additional trials per host a receipt appeared despite an unsuccessful storage write. The result described the screen correctly. Independent storage state exposed the discrepancy. |
| Native phone OCR | The Redmi passed 20 checks on generated panels using installed OCR models. Five successful receipt cases took 617 ms median, with the first cold sample at 4,583 ms. Physical HID latency was outside the fixture. |
| MCP discovery | On three synthetic workflow lookups, metadata-only discovery reduced MCP result text from 210, 434, and 2,002 tokens to 144 each. The production design retains the local interpreter. Provider billing was unmeasured. [Decision and raw benchmark](docs/adr/metadata-only-workflow-discovery.md) |

### Where to resume

- **Desktop and phone engineering.** Run the offline checks below. Use the [engine tests](tests/test_engine.py) and [MCP integration tests](tests/test_agentic_engine.py) when changing verification. The [phone handoff](docs/phone-controller.md) travels inside the mobile package.
- **Deployment and physical validation.** Identify the installed version, transport and target before a separately authorized run. The November 12 board results belong to an earlier build. Wired stop-to-all-keys-released latency and 24-hour service availability are open for this release. The last status check observed Pause and an idle wireless link. Obtain fresh status for a live task and honor Pause. [Hardware acceptance](docs/hardware-acceptance.md)
- **Provider experiments.** Local workflows are the measured baseline. Live Jev routing quality, false automatic decisions, provider latency and billed savings on matched tasks remain open. Experimental browser, routing and general code execution work stays on local lab branches. [Jev specification](specs/jev-router/spec.md) · [Documentation map](docs/documentation-map.md)

## What was combined

The live comparison rechecked 197 Termux application files, four supplemental tests and 598 previously snapshotted Windows files. The independent Termux skill installation was inspected separately from the bundled skills. The source comparison found 92 substantive shared-file differences. In 61, the phone matched an earlier Windows worktree. For the other 31, the integration reconciled divergent edits or selected the implementation with the stronger tested behavior. All 22 phone-only paths are retained. The Windows desktop application, test suite, tools, memory store and packaging sources are available in the same checkout.

| Subsystem | Development contract |
| --- | --- |
| Capture and delivery | Windows rejects stale observations and keeps ticket and cleanup guarantees. A truncated read-only frame request can retry once with the same freshness barriers. An uncertain input is never replayed. |
| Pocket Script | Phone exact-line OCR and region-scoped change/stability checks work alongside Windows frame identity checks. Two copies of the same identified frame cannot satisfy stability. An explicitly requested final image is bound to the approval. |
| OCR | A slow local OCR pass with actionable marks can bind to a fresh capture only when its bytes and source still match. Grounding keeps its original deadline. Recognition-only line OCR is explicit because earlier padded-crop holdouts favored region OCR. |
| Workflows | Discovery can filter by target OS independently of the configured controller. Saving requires the declared OS to match the execution target. A failed checkpoint prevents saving. Browser Find uses the OS shortcut and waits for an English or French Find prompt; other layouts or browsers may return a timeout after opening Find. Inspect focus before typing. |
| Skills | The phone's bundled skills and standalone performance guidance are represented in the combined distribution. User-installed private rules stay operator-owned. |
| Platform-specific delivery | The same source produces the Windows entry points and Termux package. |
| MCP | The default catalog has five tools. Engine mode adds `run`. A caller needing parameters, OS or verification metadata uses `run` with `describe` and `summary: true`. Full describe still returns the body. [Cloudflare decision](docs/adr/metadata-only-workflow-discovery.md) |

## Verification and use

During consolidation at `ef06b34`, the Windows suite initially passed 5,776 tests and 260 subtests, with 15 skips. The simulator reproduced all 210 expected outcomes across 30 cases, seven repeats and all three execution profiles. The native Termux interpreter passed six skill/profile checks and five engine, perception and MCP check groups. These checks used synthetic inputs.

For a quick first check on Windows, run `python -B examples/fake_agent_demo.py`
from the repository root. The synthetic loopback run should report one click,
an image change, and a paused end state with `synthetic_only` true.
For a focused engine check on either host with the test dependencies available,
run `python -B -m pytest -q -p no:cacheprovider tests/test_engine.py::test_only_a_new_receipt_in_the_expected_destination_can_confirm_input` from the source root.

Run the Windows offline suite from the checkout with the project Python environment.
The measured run used Git for Windows' Bash for shell fixtures. Record skips and the interpreter when comparing results.

```powershell
$env:PYTHONUTF8 = '1'
python -B -m pytest -q -p no:cacheprovider tests bench
```

Build a source-only phone package at a new destination outside the checkout:

```powershell
python -B -m wireless_kvm.phone_bundle --with-tests --output '..\pocket-agent-unified.tar.gz'
```

The integration used synthetic frames, fake devices, held-out fixtures and the real Termux Python interpreter with the merged modules in RAM. It did not install a phone service, flash firmware, use external models on case data, or measure physical HID or live application success. The archive excludes local runtime state, credentials and separately installed private skills.

In the original local Git history, reproduce either earlier source by selecting `ef06b34^1` (Termux) or `ef06b34^2` (Windows) in a separate clone. Local `lab/*` branches preserve the independent routing benchmark, Code Mode, Jev, browser and harness experiments for future evaluation.
