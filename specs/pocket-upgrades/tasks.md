# Pocket upgrades execution record

Read the checked software tasks alongside the open hardware and planner acceptance items. The [offline guide](../../docs/pocket-offline.md) describes readiness, the [iPhone guide](../../docs/iphone-target.md) describes target setup, and the [icon record](retired-icons-20261116.md) closes that experiment.

**Current scope update, 2026-11-16:** V's optional icon candidate strategy is
retired and removed from PC source and Redmi after no demonstrated phone benefit.
Its implementation/benchmark rows below are historical, not an enablement backlog.
See [retirement evidence](retired-icons-20261116.md). Offline-model suggestions
remain unchanged pending the operator's scope clarification.

- [x] U01 Recover source/handoff and preserve existing work. Integration baseline
  83df50d; only two owned untracked prior test directories in wt/pocket.
- [x] U02 Dispatch Claude architecture review and independent public offline/mobile
  feasibility research. Existing provider restrictions passed to each helper.
- [x] U03 Inspect phone model/runtime assets and resources: no GGUF/llama binary in
  inspected asset folders, 1819768 kB MemAvailable, 35992707072 free disk bytes.
- [x] U04 Verify official model revision/license/hash and Termux runtime. Cached
  llama-cpp 0.9.0 URL returned 404. Refreshed existing repository metadata; candidate
  1.0.0 is 7827232 bytes, SHA256
  aa6d3a44ffa7d7af9bcb198d5172b8980796e8ab1f47c761b3613be990a32098.
  Simulated installation adds one package, upgrades/removes none. Native runtime
  1.0.0 and pinned model installed; 491400032 bytes and SHA256 verified. Asset
  preparation took 86.86 s; no inference or hardware started by that script.
- [x] R01 Review concrete capture lifecycle design and write implementation assignment.
  Claude architecture report saved in Herdr research; Sol worker t7t implements
  truthful health/epoch invalidation, with no unsafe close/reopen recovery.
- [x] R02 Test-first truthful health; native tests and firmware check builds.
  Capture worker 1ebf8af merged as c6acb4f. Worker affected suite 659 passed;
  root rerun 276 passed. Root/reviewer caught screenshot/frame identity mismatch
  and metadata-only epoch omission; both have red/green regressions. Final metadata
  fix: 326 affected tests passed, Ruff clean. Automatic USB recovery stays off.
  ESP-IDF5.5.3 Check build passed (202.69 s), RAM68148, flash1037617 bytes.
  D7-fast+WK_BUILD_CHECK passed (184.25 s), RAM70284, flash1056441 bytes.
  Verified16MBflash/OPIPSRAM80MHz/CPU240MHz/control-transfer512 config.
  Synthetic D7 artifact SHA256
  6877f16f706db572e0431c08244a318f16493d8bdb116ac5275f807b7bf1f080.
  Saved in Herdr research as capture-d7-check-20261115-DO-NOT-FLASH.bin;
  this is NOT deployable and contains invalid synthetic provisioning.
- [x] R03 Independent review, integrate, prepare rollback and operator flash decision.
  Claude Opus/high review complete: no confirmed high-severity defect. Keep late
  frames fail-closed; D7 partial-restore phase remains a documented hardware risk.
  Review report:Herdr research/pocket-upgrades-final-review-20261115.txt.
  Provisioned D7-fast rollback rebuilt from unchanged83df50d source:259.73s,
  firmware1055232bytes,SHA256d8fe1f5baaf1e83515522ecc9c0ca340ae9f8ea0bfa90c06035761b352a3f31b.
  Local artifact directory firmware-private/rollback-83df50d-20261115.
  It is a source-based rollback candidate, not a verified readback of active flash.
  Reviewed provisioned4edacba D7-fast build passed238.30s,1058096bytes,
  SHA256e919fec27bc6397ed76c18e4bed830efd1bfaabd1723048dc08fa49999c4437a.
  Both OTA dry-run validations passed without device contact. Release/rollback
  procedure in firmware-release.md. the operator approved Wi-Fi flashing2026-11-15.
  One OTA attempt returned1 (device non-200); old boot4c7cc3af and old feature set
  remained. Follow-up status:UART status4USB_FAILED,one failure,absolute reason
  uart_usb_unconfirmed. Operator then confirmed USB connection/power cycle;
  new bootbd519cb9,zero failures. A subsequent single OTA at14:17:23UTC succeeded
  in111.25s:HTTP200,updated:true,new boot847b891a,capture_health:1. No blind resend,
  Resume, rollback or target input. See firmware-release.md and research evidence.
- [ ] R04 Real fresh/static/stall/recovery and long idle acceptance after approved flash.
  Basic postflash health PASSED:7samples/15.625s,1920x1080 fresh,IDs414–511,
  matching capture epoch2,frame ages24–153ms,zero UART failures. Full long-idle,
  static/black/unplug/stall recovery and real-input acceptance remain unverified.
  Four-hour status-only idle measurement started2026-11-15T14:44:41UTC, due about
  18:44:41UTC. Owned HC terminal t7y/pocket-idle-health, PID2108;30s sampling.
  Source:Herdr research/monitor_capture_idle_20261115.py; report:
  research/pocket-idle-health-20261115.json. First two samples fresh1920x1080,
  bootfc456079,epoch2,published1034→1105,zero UART failures;USB errors baseline1.
  No JPEG, input, Resume, reset or recovery; closes sockets after every status.
  Stops on active controller,reboot,epoch change,sampling gap or repeated failure.
  PC must remain awake and Pocket unused. Six synthetic harness checks passed.
  This run stopped_on_repeated_failure after3465.047s (57.75minutes),114samples.
  Last three status requests timed out; power/network/device causes were not
  distinguished. Four-hour acceptance did not complete. Full fault recovery remains open.
- [x] V01 Finalize candidate selection contract and isolated implementation assignment.
  Sol worker t7v completed 38e08ae; merged as76b2175. Worker closed/removed.
- [x] V02 Test extraction, mapping, abstention and unchanged text semantics.
  Worker683passed,1real-loopback test deselected; root full suite includes it.
- [x] V03 Frozen-frame benchmark, independent review, integration and evidence-based enablement.
  Local oracle-window recall22/24. PC box and candidate strategies both0/24
  verified accepts,0wrong accepts,0/4absent accepts. Instrumented pair wallp50
  329/328ms,p95625/766.7ms;35/34requests. No gain: keep strategy OFF.
  Details in vision-work.md and Herdr research/pocket-icons-20261115.
  Post-review outline fix:PC candidates1/24,box0/24;Redmi both0/24,allzero wrong
  or absent accepts. Redmi wallp50box616.32ms/candidates642.43ms,p951329.27/1463.44ms.
  No phone gain:feature remainsOFF. Provider tile permutations deferred after failed gate.
- [x] A01 Verify companion APK and prepare Android readiness flow.
  Official PhoneUse 1.3.0 APK downloaded to Herdr research, 23755316 bytes,
  SHA256 a01a28e9d2c3f28f5391214e6b920033efdc5f5a203b681ddd6965e9fcde8f1e.
  Assumed the connected Redmi after the optional target question remained unanswered.
  Authorized install preparation attempted; Android returned
  INSTALL_FAILED_USER_RESTRICTED (install canceled by user). No retry, protected
  grant or alternate installation route. App remains uninstalled; operator action
  and pairing are pending.
- [ ] A02 Target choice, operator permission/pairing and harmless real-device acceptance.
  Superseded direction2026-11-15:operator requires NO app on the target phone.
  PhoneUse was manually installed, but pairing was cancelled without accepting a
  credential; app, pending registration and APK copies subsequently removed at
  operator request. Do not continue that companion setup. Hardware display/HID
  compatibility for an actual target model remains unverified.
- [x] O01 Verify runtime/model installation and measure the phone baseline.
  See offline-benchmark-20261115.json: 8/20 correct, all schema-valid; 2.083 s
  load, 1.349 s median, 2.835 s nearest-rank p95, cold first request 7.217 s.
  Model process peak 570864 KiB RSS, minimum available RAM 1749076 KiB.
  Temporary inference server stopped. Accuracy gate FAILED; no automatic dispatch.
  Actual packaged client:0.5B8/20,1.825sload,1.298smedian. Larger official1.5BQ4
  trial:12/20,2.871sload,3.146smedian,3.835sp95,1202596KiBpeakRSS. Both stopped.
  Larger asset is1117320736bytes, revision91cad51170dc346986eccefdc2dd33a9da36ead9,
  SHA2566a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e,
  verified against official Qwen metadata,188.47sdownload. Not selected as default.
- [ ] O02 Implement/test bounded local workflow planner and one-owner execution integration.
  Planner, fixed catalog and manual handoff implemented. Suggestions cannot execute.
  Standalone --execute refuses before controller/configuration imports because
  firmware /connect can replace the current owner. Exclusive acquisition needs a
  separate reviewed protocol change, not a racy status check or host-only lock.
  Claude identified four design blockers; exclusive-control-proposal.md now states
  the superseding requirements. No protocol implementation or offline actuation.
- [ ] O03 Run accuracy, memory, latency and local-only acceptance; install with backups.
  Improved prompt experiment:original11/20,new holdout7/16,only3/16 correct
  abstentions. Warmmedian1.194s,p951.946s,coldfirst13.717s,peak571448KiB.
  Both owned inference processes stopped; production prompt unchanged. Report:
  Herdr research/offline-prompt-tuning-20261115-worker1.md and JSON evidence.
- [ ] I01 Confirm actual iPhone model/ports and hardware availability.
- [x] I02 Prepare supported target declaration and synthetic verification.
  Added ios to script/MCP/launcher allowlists without changing current Windows
  settings. docs/iphone-target.md documents the S3-hosted capture route. No pointer
  mappings are invented; they require I01/I03. Worker: 376 regression tests passed.
- [ ] I03 Hardware-only iPhone acceptance without the development PC, or report exact blocker.
- [x] U05 Full affected integration checks, live/phone backup installation, source equality,
  updated HANDOFF-CODEX and per-track status. Do not close unfulfilled device gates as done.
  Reviewed source4edacba installed on PC with backup-before-apply-pocket-upgrades-2026-11-15;
  normalized tracked diff empty. Final full suite5281passed11skipped260subtests,
  184.77s; Ruff clean. Live affected396passed4skipped,37.43s.
  Phone release3b787b353d447a18b903e3734b49bf989301663dd4561de9720f6b3cadc34ca5,
  167members/166payloads/562499compressed bytes; every payload hash verified.
  Native staged402passed35.46s; installed251passed9.00s. Exact offline planning and
  refused execution CLI smoke checks passed, no input. Source backup
  ~/.local/state/pocket-agent/backup-before-upgrades-source-20261115T012520Z;
  profile backup backup-before-direct-profile-20261115T012520Z-fb0228f6.
 40source files updated, two offline wrappers installed,12guides. Terra6.1medium
  preserved; existing session not restarted. No firmware flash or protected grant.

Foundation verification before capture/vision integration: full suite 5186 passed,
11 skipped, 260 subtests (186.65 s); Ruff clean. Independent review then found
argparse and missing-directory shell diagnostics could echo arguments/paths.
Added failing tests, fixed both, reran affected offline tests: 79 passed, 1 skipped.
Packaging/profile tests: 110 passed, 3 skipped; new guide discovery: 26 passed,
1 skipped. Neither test success nor source packaging establishes device acceptance.

Automatic approval review refused worker cleanup of bounded synthetic test folders;
no alternate deletion route was attempted. No credentials, captures, input or flash
occurred in this foundation slice.

Integrated capture+vision+offline+iOS full suite:5280passed,11skipped,
260subtests in195.47s; Ruff clean. Phone bundle icon-test allowlist regression
failed first, then15passed2skipped after fix (06e9e4c). Claude Opus/high independent
review t7w completed, report saved and helper closed. Candidate context ambiguity
fixed test-first in5b9abff:242passed2skipped,Ruff clean; final full suite underway.

### Phone control repair and remote-access clarification — 2026-11-15

Operator authorized fixes after the latest phone session showed misleading startup
status, desktop-only hints, concurrent read rejection and an uninformative failed
Enter action. See phone-control-repair.md for the design, test-first evidence,
read-only frame timings and independent Claude reviews.

Implemented truthful reachable/idle startup status, backend-neutral capture hints,
allowlisted pre-dispatch error reasons, sequential-call guidance and the verified
old-frame discard fix. Actual screenshot age/epoch/input safeguards unchanged.
Final full suite:5302 passed,11 skipped,260 subtests in193.24s; Ruff clean.
Affected1192 passed in43.02s; native staged474 passed in10.83s,166 payload hashes
verified. Staged archive SHA256:
6a1024f29425c4e89a6407c86a2db6ced3d90279dbe43c4043126092fa36453f.
Final Claude static review t80 found no blockers. No target input or Resume sent.

One patched real phone capture succeeded where old code would reject the discard:
first frame age+transfer798.54ms, next673.14ms; full1920x1080 capture3388.45ms.
Other probes timed out and used a separate diagnostic reader, so networking and
sole-controller end-to-end acceptance remain open. Original Enter was not replayed.
Repair committed60a69bb and pushed to local shadow.git; live installed with backup
backup-before-phone-control-repair-2026-11-15 and normalized tracked diff empty.
Live affected1077 passed in25.11s. Phone installed9 changed files (including
instructions and manifest),166 payload hashes verified; installed474 passed
in10.65s. Phone backup:~/.local/state/pocket-agent/
backup-before-phone-control-repair-20261115T171522Z. Existing Codex/MCP process
was preserved and must be restarted to load the new modules. Both reviewers and
the ended ESP measurement terminal were closed/removed; unrelated terminals kept.

Final instruction follow-up: preserve the operator's no-app-on-target-phone rule
in installed guidance so future sessions do not repeat the PhoneUse detour.

Remote operation is a separate open deployment task. Asked whether the Redmi
travels or stays beside Pocket; no answer yet. No public port, new relay/provider,
VPN setting, controller switch or firmware flash enabled. docs/remote-access.md
records the two architectures and the userspace-networking limitation.

### Direct ESP internet connection: research — 2026-11-15

The operator clarified that no additional physical gateway should be required. He asks
for primary-source research, Opus5.5 xhigh orchestration, and an honest privacy
assessment before completion. Current-source audit confirms validated device
HTTPS; cloud inference providers can process submitted contents; local storage
and ESP physical-extraction protections are not established. No blanket claim
that everything is encrypted/private is justified.

See docs/research/pocket-direct-internet-20261115.md for pinned source findings,
repository ranking/scope, alternatives and the unchanged frame-freshness gate.
Original embedded MicroLink disables DERP server certificate verification; the
newer fork improves this but retains an insecure test override. No implementation
is approved for deployment based on README claims. Opus5.5 xhigh design/security
review completed as Herdr t81. Root independently checked its decisive source
findings and corrected unproven flash-extraction and latency claims. Proposed next
candidate: an outbound WSS relay retaining inner phone-to-ESP HTTPS. Hosting
choice/route approval and actual latency/memory acceptance remain open. Local
synthetic prototype work may proceed without activating a provider. Documentation
checks passed; no runtime suite rerun. No runtime, firmware, provider or external
route changed. Full research and review reports retained beside the handoff.
