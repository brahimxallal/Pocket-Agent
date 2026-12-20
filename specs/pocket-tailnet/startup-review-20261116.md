# Tailnet startup review: static address without DNS (2026-11-16)

The static-DNS review concerns initialization on the real SDK. The [post-flash record](hd-postflash-20261116.md) documents the correction and its hardware outcome. [Startup diagnostics tests](../../tests/test_tailnet_startup_diagnostics.py) preserve the software evidence separately.

Reviewer: Claude Opus 5.5 (diagnosis, design and diff review; no source edits or builds).
Target: `wt/pocket` at `ca4abdd` plus root's uncommitted diff (`settings.h`, `netsetup.cpp`,
`main.cpp`, new `station_dns.h`, `tests/test_station_dns_native.py`). Also read: `tailnet.cpp`,
MicroLink `ml_coord.c`, and local IDF 5.5.3 `esp_netif.h`, `esp_netif_ip_addr.h` and
`esp_netif_lwip.c`. No credentials, private settings, runtime configs, logs or images.

## 1. Diagnosis: confirmed

- The `net` status field exists only when `WK_SETUP_AP=1`. So the code actually running is
  `netsetup.cpp` `configure_ip(0)`: it stops DHCP, calls `set_ip_info` and sets no DNS.
  IDF still posts `GOT_IP` for a static address, so the LAN and frames work.
- MicroLink's `ctrl_host` is empty, so it connects to `ML_CTRL_HOST:80` and resolves it with
  `ml_getaddrinfo` (`ml_coord.c:839`), with no numeric fallback. lwIP has no server
  (root: `DNS_MAX_SERVERS=3`, no fallback; LAN resolver verified). So no `MapResponse`
  arrives. Clock (seeded only from `ControlTime`), policy, connected, enrolled and armed
  all stay false, exactly as observed.
- The current status would look the same if `microlink_init` returned null
  (`tailnet.cpp:208`), if `microlink_start` failed (`:133`, the task deletes itself, which
  is plausible with `heap_internal_min=2863`), or if registration got stuck. See section 3.

## 2. Diff review

### CRITICAL: `station_dns::clear()` always fails on the real SDK

`clear()` writes `0.0.0.0` (`ESP_IPADDR_TYPE_V4`, zero) to MAIN, BACKUP and FALLBACK.
IDF 5.5.3 `esp_netif_set_dns_info` refuses this before doing anything:
`if (ESP_IP_IS_ANY(dns->ip)) return ESP_ERR_ESP_NETIF_INVALID_PARAMS;`
(`esp_netif_lwip.c:2111`; the macro is in `esp_netif_ip_addr.h:90`). On hardware with a
non-empty `WK_DNS`:

- `netsetup.cpp` static path: `set()` returns `INVALID_PARAMS`, `configure_ip(0)` returns
  false, and `attempt()` returns before `esp_wifi_connect`. The compiled network is never
  joined, so the LAN is lost, and OTA only works over the LAN. Only the setup AP remains.
- `netsetup.cpp` DHCP path: `clear()` fails, so every saved DHCP network also stops working.
- `main.cpp` (`!WK_SETUP_AP`): `ESP_ERROR_CHECK` aborts and the device boot-loops.
- With an empty `WK_DNS` there is no call, so old profiles are unaffected. The fault only
  appears in exactly the build being prepared.

The tests miss it because the fake `esp_netif_set_dns_info` accepts a zero address.

**Fix (smallest):** delete `clear()`. `set()` parses and checks for nonzero, then
calls `esp_netif_set_dns_info(station,ESP_NETIF_DNS_MAIN,&dns)` once. Delete the DHCP-branch
line `if(strlen(WK_DNS) && station_dns::clear(...))` so the DHCP path is exactly as before.
This leaves two harmless effects. (a) On the static network, BACKUP can keep a resolver
from an earlier DHCP lease in the same boot; lwIP asks MAIN first. (b) After switching to a
DHCP network whose lease has no DNS option, MAIN keeps `WK_DNS`. Clearing a slot is only
possible with lwIP `dns_setserver(i,NULL)` on the tcpip thread, which is not worth adding
here. Optional alternative if root wants no other resolver on the static profile: write
the parsed `WK_DNS` to all three slots. That is legal through the API. Don't write zero.

**Test change (RED3, then GREEN3):** make the fake enforce the documented SDK
precondition. This mirrors the SDK, not the logic under test:

```cpp
constexpr int ESP_ERR_ESP_NETIF_INVALID_PARAMS=0x5001; // IDF esp_netif_types.h:24
// in esp_netif_set_dns_info, before counting/storing:
if(!dns || (dns->ip.type==ESP_IPADDR_TYPE_V4 && !dns->ip.u_addr.ip4.addr)) return ESP_ERR_ESP_NETIF_INVALID_PARAMS;
```

With the current `clear()`, `explicit` fails on both routes and `dhcp/setup` fails.
That is the RED that proves the hardware fault. After the fix, update the expectations:

- `explicit`: `ok && configured.ip.addr==9 && addresses[0]==53 && addresses[1]==72 && addresses[2]==73 && dns_calls==1`
- `dhcp` (setup): `ok && configured.ip.addr==0 && dhcp_starts==1 && dns_calls==0 && addresses[0]==71 && addresses[1]==72 && addresses[2]==73`
- Keep `blank`, `invalid` and `dns_error`. Optionally add `resolver="0.0.0.0"`, which needs
  a fake parse entry: expect `!ok && dns_calls==0`.

### Accepted as written

- `settings.h` `WK_DNS ""` default: old profiles compile and run unchanged. `blank` proves
  the call sequence is unchanged, with no DNS call.
- An invalid `WK_DNS` makes startup fail closed: in netsetup the compiled network is not
  attempted, and in `main.cpp` boot aborts. That matches the existing invalid-`WK_IP`
  behaviour. It is a provisioning error, and root verifies before building. This replaces
  my earlier suggestion to keep the LAN when DNS fails.
- No gateway inference and no public resolver. I'm dropping my on-subnet guard as
  optional, because the value is explicit and verified.
- The test compiles the production `configure_ip` body and the `main.cpp` static block, cut
  from source by brace matching, against a fake `esp_netif.h`. That tests the actual paths,
  not a copy. The brace matcher ignores strings and comments, which is fine for these
  bodies. If either signature line changes, `index()` fails loudly.
- Authority, epoch, frame, OTA and NVS code is untouched.

## 3. Decision: add three numeric diagnostics in the same flash

They're needed. With no logs, the current status can't separate the remaining failures:
DNS still absent, init null, start failure, stuck at CONNECTING (TCP/Noise), stuck at
REGISTERING (auth/enrollment), or connected but not armed. Each guess costs a
physical flash cycle. Add booleans and numbers only, with no addresses, names or keys,
and change no authority. All of it goes in `tailnet.cpp`:

- `std::atomic<uint8_t> stage(0)`: set to 1 if `microlink_init` returns null (before
  `return` at `:208`), 2 after the monitor task is created, 3 if `microlink_start` fails
  (before `vTaskDelete` at `:133`), 4 after a successful start.
- `std::atomic<int8_t> ml_state(-1)`: store `int8_t(state)` in `on_state` before `disarm`.
  2=CONNECTING, 3=REGISTERING, 4=CONNECTED, 5=RECONNECTING, 6=ERROR.
- `dns`, read live in `tailnet_status`: `esp_netif_dns_info_t d={}; esp_netif_t *s=
  esp_netif_get_handle_from_ifkey("WIFI_STA_DEF"); bool dns=s && esp_netif_get_dns_info(s,
  ESP_NETIF_DNS_MAIN,&d)==ESP_OK && d.ip.u_addr.ip4.addr;`
- Append `,"stage":%u,"state":%d,"dns":%s`. The worst case grows from 182 to 215 characters,
  which still fits `tunnel[224]`; the `remote[384]` worst case is 289. No buffer change is
  needed. Raise it to 256 only if more is added later. Skip `start_error`, because
  `microlink_start` only returns INVALID_ARG or INVALID_STATE, which `stage=3` already says.
- Check: the `_check` builds and `json.loads` of the first device `/status`. Truncation
  would show up as a parse error.

How to read it: `dns=false` means provisioning was not applied. `stage` 1 or 3 means
heap or start failure. A `state` stuck at 2 means DNS, TCP or Noise; stuck at 3 means
auth or enrollment. `state` at 4 with `armed=false` means policy or the controller probe.

## 4. Final review, round 3 (LAN-preserving diff with diagnostics)

Supersedes the "fails closed" point in section 2: root now keeps the LAN when DNS fails.

### Still CRITICAL: `clear()` is unchanged, so the DNS fix does nothing on hardware

`station_dns.h:8-16` still writes `0.0.0.0` through `esp_netif_set_dns_info`. IDF 5.5.3
refuses that in the public function before any lwIP call (`esp_netif_lwip.c:2111`,
`ESP_IP_IS_ANY`, returns `0x5001`). The fake at `test_station_dns_native.py:74-77` still
accepts it. On the device:

- With a static address and `WK_DNS` set, `set()` calls `clear()`, which fails on its first
  write (MAIN). `set()` then returns before writing MAIN. The LAN is kept, but no DNS is
  ever configured: `dns=false`, `dns_error=20481`, and the tailnet still never connects.
  The OTA would be wasted.
- On the DHCP path with `WK_DNS` set, `clear()` fails the same way. That's harmless, but
  nothing is cleared and `dns_error` is misleading.
- So it cannot be confirmed that the stale resolver is cleared when switching to DHCP.
  esp_netif has no legal "clear" call. The only route is lwIP `dns_setserver(i,NULL)` on
  the tcpip thread (`tcpip_callback`), which isn't worth adding in this scope.

**Fix:** delete `clear()`. Have `set()` write the parsed nonzero `WK_DNS` to MAIN, then
BACKUP, then FALLBACK. That is API-legal and replaces stale lease entries on the static
network. Call `remember()` with the first error, or `ESP_OK`. Delete
`if(strlen(WK_DNS)) (void)station_dns::clear(station);` in `netsetup.cpp`. Accept, and
document, that a DHCP lease without a DNS option can keep `WK_DNS`.
**RED:** the fake `esp_netif_set_dns_info` returns `0x5001` when `!dns ||
!dns->ip.u_addr.ip4.addr` (after `++dns_calls`). `explicit` and `dhcp/setup` then fail with the current code.
**GREEN:** `explicit` expects `ok && addresses {53,53,53} && dns_calls==3 &&
last_error()==ESP_OK`. `dhcp/setup` expects `ok && dhcp_starts==1 && dns_calls==0 &&
addresses {71,72,73}`. `blank`, `invalid` and `dns_error` are unchanged.

### Confirmed

- **No authority change.** The `tailnet.cpp` diff only adds atomics, stores and status
  fields. The `on_state` store comes before the unchanged `disarm`. Gate, admit, probe,
  policy wraps, the IPv4/IPv6 hooks, `tailnet_lost`/cleanup, epoch, OTA and frames are
  all untouched.
- **A DNS-only failure keeps the LAN.** In `netsetup.cpp:77-79` and `main.cpp:642`, the
  `set()` result is ignored once `set_ip_info` has succeeded. Address and DHCP failures
  return exactly as before.
- **Diagnostics.** Formats match their types (`%u` unsigned, `%ld` with long casts, `%d`
  int). Worst case is 265 characters, under `tunnel[352]`; `remote` is 339, under 512. The
  buffers are on the 16 KB httpd stack. The `last_error()` function-local atomic is
  constant-initialised, and there is one instance across TUs. `dns_ready()` reads lwIP's
  actual MAIN. The test compiles the real `monitor` prefix, `on_state` and
  `tailnet_status`. Gap (optional): no case for `stage=1`.

## 5. Final recheck, round 4 (frozen diff): APPROVED

- The section 4 blocker is resolved. `clear()` is gone. `station_dns::set()` parses the
  address, rejects zero with `ESP_ERR_INVALID_ARG`, writes the nonzero `WK_DNS` to MAIN,
  BACKUP and FALLBACK, and remembers the first error or `ESP_OK`. No zero address reaches
  `esp_netif_set_dns_info`.
- The fake now enforces the IDF 5.5.3 null/ANY precondition (`0x5001`). Root reports
  7 RED before the fix. The cases cover explicit, blank, invalid, zero, setter error,
  static-off DHCP, saved network (`configure_ip(1)` with `WK_DNS` set), DHCP with a setter
  error, and blank DHCP, on both routes where they apply.
- The `netsetup.cpp` DHCP branch is byte-for-byte the original. `main.cpp:642` and
  `netsetup.cpp:77-79` ignore the DNS result only after the address has been applied, so a
  DNS-only failure keeps the LAN and OTA over it.
- The `tailnet.cpp` diagnostics are unchanged since round 3, and there is still no
  authority, gate, policy, hook, epoch, OTA or frame change.
- **Accepted residual (document it):** lwIP keeps one DNS table for the whole device.
  After the compiled static profile runs, a saved DHCP network whose lease has no DNS
  option keeps `WK_DNS` in all three slots, and a lease with one server keeps it in
  BACKUP and FALLBACK. Clearing it would need lwIP `dns_setserver(i,NULL)` on the tcpip
  thread, which is out of scope.
- Optional, non-blocking: there are no tests for a partial write (MAIN succeeds, then
  BACKUP fails, giving `dns=true` with `dns_error` nonzero) or for `stage=1`.

## 6. Before the build

1. Apply the CRITICAL fix and the fake precondition (RED3, GREEN3). Run the
   `test_station_dns_native.py` cases and the existing affected suites.
2. Add the section 3 diagnostics, then build `esp32s3_capture_check`,
   `esp32s3_capture_tailnet_check` and `esp32s3_capture_tailnet_hd_check`.
3. Flashing, OTA and live acceptance remain the operator's decision.
