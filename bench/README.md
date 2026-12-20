# Synthetic engine baseline

The November 23 run at `76b76b3` used 30 synthetic cases and seven repetitions per case. Read the case oracle and timing definition before comparing two runs. The separate screen-receipt checks exercise final-action verification on Windows and Termux. Hardware release time, physical typing and application success on a live target each require their own evidence. [Reconciliation and results](../PROJECT_RECONCILIATION.md) · [Receipt contract](../docs/pocket-engine.md#verify-the-final-action-with-a-screen-receipt)

Run from the checkout with the existing project Python environment. The runner uses
Pillow, pytest helpers, and fixture code already shipped with this tree.

```powershell
python -B -m bench.baseline --repeats 7 --output C:/path/to/new-results.json
python -B -m pytest bench/test_baseline.py -q -p no:cacheprovider
```

The report contains one row per case and retains every sample, including failed
checks. It records the median, nearest-rank p95 and sample count, plus the success rate
against a case-specific oracle. Seven samples make p95 the maximum observed sample.
The command exits nonzero if an oracle fails and requires a new output path.

The benchmark executes prepared scripts through the production parser, engine, wireless
client and bridge. The peer supplies generated 320×180 JPEGs and records HID reports.
A fixed seed controls Human profile pacing. The typing oracle decodes the reports with
the repository’s US and FR-AZERTY fixture maps, and the pointer oracle checks the final
encoded point against the synthetic text box center. The read and text checkpoint cases
use known-text detector fixtures. One separate case verifies a JPEG change after input.
The exact-retry case runs the production transport over fake connections, then checks
identical request bytes and the decoded report stream.

- `wall_ms` measures script parsing through the engine result in one warmed Python process.
  It excludes setup, teardown, JSON writing, and checking the result. CPU contention can
  affect it.
- `simulated_ms` is virtual elapsed time, including seeded profile delays, an assumed
  4 ms per HID report in paced cases, and modeled verification waits. The report failure,
  cancel and exact-retry fixtures progress by injected events, so their virtual elapsed
  values do not estimate interruption or recovery latency. Mock Jev calls advance the
  same virtual clock by 25 ms per attempt plus any retry backoff.
- Device requests count in-process protocol calls. The reasoning-model call count is
  zero because the task starts from a prepared script. Mock Jev attempts are separate
  from reasoning calls. Metered spend is USD 0.
- Network connects and name resolution are blocked during the benchmark. No external
  detector, real device, browser, phone service, or model is needed. Host-side outcomes
  are synthetic. Physical input delivery, capture latency, OCR accuracy, network and
  model latency, real-device availability and physical E-stop timing need independent
  measurements.

Remove the benchmark commit from an integration branch to roll back this harness. It
does not modify production modules, device state, fixtures, or dependencies.
