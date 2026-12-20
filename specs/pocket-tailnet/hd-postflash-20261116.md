# HD tailnet hardware flash and startup investigation

The startup failure and later enrollment below refer to different images. Use the [startup review](startup-review-20261116.md) for the DNS correction and the [phone-side capture record](phone-setup-20261116.md) for evidence of end-to-end HD observation.

2026-11-16: the operator explicitly requested flashing. The MCP reported offline, but
a direct authenticated status request succeeded. ADB was still empty; the phone
was not required for the local Wi-Fi OTA route. Both candidate/rollback hashes
were rechecked before any upload. Browser and controller Pause were preserved.

## Confirmed application update

One OTA attempt of image `4f2788afdb87b92018fdcfc3d72360dce7c3b9de3a9dfa752d5f69689d74646b`
returned success; boot changed from `c5bff2fd` to `191c1d6f` in36.782s. The new
tailnet status/HD availability fields are present. HD became available at
1920x1080; controller inactive, kill false, UART failures0. No input/Resume.
Operator-only one-shot wrapper records before calling upload and refuses reruns:
`research/flash_hd_tailnet_once_20261116.py`; metrics in
`research/hd-tailnet-flash-20261116.json`. Never rerun an uncertain upload.

Three JPEGs decoded locally at1920x1080 and each contained16200 encoded MCUs,
confirming full-resolution content, not only SOF dimensions. IDs181/185/190,
capture epoch2,158262bytes each. Fetch times766/297/297ms; header ages197/133/69ms.
Images were never saved/exported. This small diagnostic is not an FPS benchmark.
Over the following60s, boot/epoch stayed stable, HD stayed available and frame
counts advanced. UART failures remained0. Record:
`research/hd-tailnet-postflash-20261116.json` (allowlisted metadata only).

## Remaining failure: tailnet startup

Configured=true but connected/enrolled/policy/clock/armed stayedfalse. Free
internal heap was about77687bytes; per-region minimum sum fell to2863 during
the two HTTPS sessions. This is a memory-headroom warning, not proof that
memory caused startup failure. No remote operation is claimed.

Root confirmed using a local program that the compiled static IP is nonempty,
active network index0, setup APfalse. No private macro value was emitted.
Both static-IP code paths stop DHCP and set IP/gateway/mask without configuring
DNS; the project has no `esp_netif_set_dns_info` call. ESP-IDF5.5.3 documents
that DNS must be configured explicitly when DHCP is disabled. A bounded DNS
query to the already configured LAN gateway resolved controlplane.tailscale.com
(rcode0,8answers,16ms); no new public resolver was contacted.

Hypothesis: missing static DNS blocks initial control-server lookup. Need a
test-first correction plus safe startup diagnostics if required to distinguish
it from task/memory failure. Preserve existing static address, credentials,
DHCP behavior, packet admission, freshness and input safety. Opus5.5 xhigh
helper t86 is reviewing the narrow design (session16%, weekly81%, credits off).
H01-H06/HD acceptance remain incomplete; do not mark Tailscale operational yet.

## Static DNS correction and review

The narrow correction adds optional `WK_DNS`, default empty, to both compiled
static-IP paths. The existing address setup is preserved. A DNS-only error is
recorded but never aborts boot or removes the LAN recovery route. DHCP setup is
unchanged. MAIN/BACKUP/FALLBACK receive the same explicitly provisioned resolver;
there is no new public resolver or firmware gateway inference. A later DHCP
lease without DNS can retain this resolver; one-server leases can retain it in
the backup/fallback slots (lwIP global DNS table).

Numeric startup state, error and DNS diagnostics distinguish initialization,
start, resolution and enrollment stages without exposing private values. The
status buffers increased to accommodate bounded JSON. Admission, policy hooks,
control ownership, epochs, capture and input behavior are unchanged.

Test-first evidence: initial missing resolver RED 2, then GREEN; LAN-preservation
RED 4, then GREEN; startup status RED 2, then GREEN. Opus caught the SDK's
rejection of zero DNS addresses during review; reproducing the real SDK
precondition gave RED 7 / PASS 8. Replacing the invalid clearing operation with
nonzero explicit writes passed all 65 affected tests in 15.95 s. Ruff clean.
Opus round-4 review approved the frozen diff; see
[startup review](startup-review-20261116.md). The operator builder verifies that
the existing local gateway resolves the public control hostname, then provisions
it only in the staged private header, leaving the original unchanged.

Final full suite: **5429 passed, 11 skipped, 260 subtests in 252.89 s** using
the project interpreter, `-B -m pytest tests -q -p no:cacheprovider`, fresh
external `.pt-hd-dns-full-20261116` and Git bin first on PATH. Ruff on
`agent_kit wireless_kvm kvm tests examples` and authored diff whitespace checks
are clean. All three synthetic profiles compile and pass 14 artifact checks
each; all 103 staged source hashes match. The two tailnet profiles have only
the two existing vendored unused-function warnings; the original HD profile
has no warnings and retains exactly its prior static RAM/flash sizes.

| Synthetic profile | Static RAM | Flash | Build seconds |
| --- | ---: | ---: | ---: |
| tailnet_hd_check | 74188 | 1286353 | 307.72 |
| tailnet_check | 72044 | 1279417 | 265.66 |
| d7_fast_check | 70284 | 1057477 | 245.36 |

Source commit `c87d3f82ef320dc116817dbde108a37a39cca892` was pushed to the
local shadow repository and applied with `backup-before-hd-tailnet-dns-20261116`
(12 files). Tracked live diff is empty. Live affected tests: **65 passed in
19.07 s**; full five-tree Ruff clean. Opus t86 was closed and removed after its
review was committed. The real DNS-corrected image was built from this commit;
first local preparation exited before compilation with a RuntimeError, then
fresh preparation passed (no upload occurred in either preparation).

## Corrected image flashed; enrollment confirmed

Private image `firmware-private/tailnet-hd-dns-20261116T010317Z/firmware.bin`:
1288624 bytes, SHA-256
`d95ebad1864a87d4f6df04e06a2884c8dff4519262cf20a688e3ef948d24c668`.
Build succeeded in 282.67 s, static RAM 74180, flash 1288213. All **21 artifact
checks** pass, including explicit existing-router DNS, startup diagnostics and
103 committed source files. Offline OTA dry run passed. The original private
settings/key remain unchanged; the application retains the compiled one-use key
as documented. The known-good HD rollback hash and partition table are unchanged.

First upload preflight timed out on status before the attempt marker existed;
no upload was sent. A separate fresh status succeeded. The one recorded upload
then returned success in **36.282 s**, boot `191c1d6f` -> `1ba72b38`, HD available
at 1920x1080. Marker `research/hd-tailnet-dns-flash-20261116.json` prevents replay.
The image manifest now records that it was flashed. Never rerun this wrapper.

Read-only verification then confirmed three consecutive samples with all of
configured/enrolled/connected/policy/clock/armed true. `stage=4`, `state=4`,
`start_error=0`, `dns=true`, `dns_error=0`. This hardware result supports the
missing static-DNS diagnosis. No credential or resolver value was exposed.

Three locally decoded JPEGs were 1920x1080 with 16200 encoded MCUs each, 158256
bytes each, IDs65/68/70, epoch2. Fetch times **828/312/328 ms**, header ages
80/55/142 ms. The first cold fetch exceeded 750 ms; this is not an engine
freshness acceptance or a throughput benchmark. Images were kept in memory and
not saved/exported. Boot/epoch stayed stable during this short check; UART
failures0, controller inactive, no Resume or target input. Final internal heap
free51731 bytes, minimum7563; this does not establish hours-long stability.
Metrics: `research/hd-tailnet-dns-postflash-20261116.json`.

The ESP is now on Tailscale, but the phone still needs its controller URL/proxy
switched from LAN to the tailnet route. ADB inventory is empty; current wireless
debugging IP:port requested. Off-LAN/DERP, denied-peer, ownership loss, identity
persistence across another restart and long coexistence remain unverified.
The last-observed allow-all account policy still needs narrowing before remote
acceptance. Browser automation remains stopped; no account policy was changed.
