# Independent review disposition — 2026-11-15

Treat exclusive acquisition here as a protocol proposal. Compare it with the [current wireless protocol](../../docs/wireless-protocol-v3.md) and [wireless client](../../agent_kit/wireless_client.py) before assuming any proposed ownership guarantee in an operator workflow.

**Not approved for implementation in its original form.** Claude Opus/high found
four design blockers. The design below is retained as the initial proposal;
the following requirements supersede its weaker compatibility suggestions:

1. While an exclusive owner exists, legacy connect must also refuse with 409. Global
   release may remain an explicit safety stop, documented as affecting playback.
2. Updated primary clients must disconnect on close; a reviewed ownership lease
   must ship with acquisition so crashes do not leave ownership stuck until reset.
3. Ownership must survive a Pro Micro link fault independently of `control_ok`.
   Link loss blocks input; only matching disconnect/lease expiry frees ownership.
4. Successful acquisition precedes host `_owned=true`. All contender cleanup is
   session-bound; no cancellation occurs before the session check under the mutex.

Unbound sequence reads must not renew exclusive ownership. A local advisory lock
before any network probe can reduce two-slot TLS eviction but is not authority;
firmware still enforces admission. These changes require new tests and an updated
review before implementation. Standalone offline execution remains refused.

---

## Exclusive control acquisition — PROPOSAL ONLY

Date: 2026-11-15.

**Status: proposed design, not implemented, not yet approved by architecture review,
and not approved for firmware deployment or flashing.** Root will submit this
proposal to Claude for review. This document does not enable offline actuation or
change the existing `exclusive_controller_unavailable` execution gate.

## Problem and observed source behavior

Current firmware `POST /connect {}` cancels existing playback, opens a UART session
and replaces the HTTP control session. It does not refuse a competing controller.
`POST /release {}` cancels playback and requests neutral input, but leaves the
control session active. There is no `/disconnect` endpoint or ownership timeout.

The Pro Micro's 1500 ms watchdog releases held input. The S3's 2500 ms sequence
lease cancels playback when polling stops. Neither establishes controller liveness
or expires ownership. Closing a host process therefore does not prove that a
subsequent exclusive acquisition is available.

Relevant inspected source:

- `firmware/esp32s3_capture/src/main.cpp`: connect/release/status/sequence handlers,
  control mutex, safety task and HTTPS socket limits.
- `wireless_kvm/bridge.py`: connection admission, Device transport retry rules,
  status, sequence polling and cleanup.
- `agent_kit/wireless_client.py`: Resume, local epoch invalidation and owned-client
  cleanup.
- `firmware/promicro_hid/src/main.cpp`: held-input watchdog.

The current `WirelessAgentClient.resume()` marks `_owned=True` before connecting.
Several close/error paths send the unscoped `/release {}`. These paths must not
allow a rejected contender to release or cancel the actual owner's input.

## Proposed minimum protocol

Keep the current default connect behavior for compatibility. Add an optional,
capability-gated exclusive mode:

| Operation | Proposed contract |
| --- | --- |
| `GET /status` | Advertise exact supported `features.exclusive_connect:1` only after the complete contract is implemented and tested. |
| `POST /connect {}` | Preserve existing legacy takeover behavior. |
| `POST /connect {"exclusive":true}` | Atomically refuse an already active owner; never fall back to legacy acquisition. |
| Successful exclusive reply | Include existing session/boot identity and explicit `exclusive:true` acknowledgement with the supported feature revision. |
| Owned requests | Upgraded clients attach `X-KVM-Session` containing their acquired opaque session. |
| `POST /disconnect {}` | Require a matching session header; cancel playback, request neutral release and revoke that ownership atomically. |

The candidate feature revision is part of this proposal, not a shipped contract.
New exclusive hosts must require the exact supported capability revision from
status before sending acquisition. Missing, malformed or unsupported capability
means refusal before POST. Do not accept booleans through integer truthiness or
silently downgrade to legacy behavior.

Connect parsing accepts only the existing empty object or the proposed exclusive
object. Reject unknown/duplicate keys, nonboolean/false exclusive values, hidden
suffixes, malformed JSON and oversized bodies. Absence of the option must remain
distinct from a malformed exclusive request.

## Atomic admission and refusal

Under `control_mutex`, evaluate a pure ownership predicate before any cancellation,
capability reset, UART OPEN, session replacement, sequence invalidation or counter
change. For the minimum version, an active owner means the existing validated
control session is active under its current link epoch/readiness guards. It does
not mean the host process has been proven alive.

If exclusive acquisition finds an active owner, return `409 controller_busy`
without changing ownership, input or playback state. Do not call a mutating helper
on the refusal path merely to inspect ownership. Preserve session, sequence data,
player generation, absolute-pointer evidence and UART-event count.

If admission is allowed, retain the same mutex across the existing bounded UART
initialization and session publication. Publish success only after initialization
and final link/kill/update checks succeed. Concurrent exclusive contenders must
produce one winner and a side-effect-free refusal for the other.

## Session-bound requests and cleanup

Reuse the existing opaque session instead of adding a public ownership generation
counter. Validate `X-KVM-Session` under `control_mutex` for upgraded owned status,
sequence reads and cleanup requests. A mismatch must refuse before cancellation,
state changes or lease renewal. Do not expose session values through status, CLI
output, diagnostics or new logs.

`/disconnect` must reject missing/stale session headers without affecting another
owner. Logical revocation and physical neutral-release confirmation are separate
outcomes: a requested or failed release cannot be reported as physically confirmed.
Headerless legacy `/release {}` retains its global stop behavior for compatibility;
new owned cleanup must always be bound. Normal release remains distinct from
disconnect so that an intentional input release need not surrender ownership.

Required host behavior:

- Add opt-in `Bridge.connect(exclusive=True)` without changing existing default
  acquisition. Validate the exclusive reply before marking ownership.
- A busy/unsupported acquisition closes its sockets without global release or
  disconnect of another session. Do not mark `_owned` before acquisition succeeds.
- Retain the acquired cleanup identity even after local invalidation, so a late
  cleanup can be rejected harmlessly after takeover. Do not erase ownership
  identity merely because a TCP socket reconnects.
- Classify `/disconnect` correctly in Device transport handling. Preserve the
  current exclusion of `/connect` from transport retries.
- Lost acquisition replies mean uncertain acquisition. Remain paused, report it
  and never automatically repeat the acquisition or input.
- A Pause racing successful acquisition remains latched. Cleanup may disconnect
  only that newly acquired session; a late response must not clear Pause.
- Any legacy takeover cancels the previous firmware playback. The newer host's
  stale session then fails bound status/sequence/input checks; invalidate its local
  epoch/observations, pause and abort without reconnecting, resuming or replaying.
- Preserve existing action audits and uncertain-result reconciliation. Host
  cleanup must not use an unscoped global release after discovering takeover.

Existing command and sequence POST bodies already contain session identity. Their
current session checks must remain. Bound sequence GET is also necessary: an old
host must not renew a newer owner's lease or treat another session's reused
sequence number as its result.

## Ownership lifetime and compatibility limits

The smallest backward-compatible version introduces **no automatic ownership
timeout**. Ownership ends through matching disconnect, existing hardware/link
invalidation, reset, or deliberate legacy takeover. Upgraded clients can explicitly
disconnect on normal shutdown when the capability is available.

An abandoned legacy session is a deliberate safe-denial case. An old client that
exits using only `/release` can leave exclusive acquisition busy until reset or
another separately authorized lifecycle action. Neither 1500 ms of idle input nor
2500 ms of missing sequence polls justifies stealing that ownership. Do not claim
that exiting primary Codex by itself creates an enforced ownership handoff.

If bounded crash recovery is required in the same build, review a separate fixed
exclusive-session ownership lease, for example 30 seconds. This is an extension,
not an accepted default in this proposal. It must:

- Renew only through matching-session requests. Unbound status/frame reads and
  stale/wrong-session sequence polls cannot renew ownership.
- Check expiry at every admission and in the safety task; revoke/cancel the old
  owner before accepting another. Keep neutral-release acknowledgement explicit.
- Leave legacy ownership lifetime unchanged for compatibility, retaining the
  abandoned-legacy limitation.
- Treat a long OCR/model pause that expires ownership as a stop requiring explicit
  recovery, never as permission to Resume or replay automatically.
- Avoid conflating ownership renewal with the existing playback and held-input
  guards. Review timing, lock ordering and poll cadence before choosing constants.

Old firmware remains usable by unchanged legacy clients. New exclusive clients
must refuse it. Old clients may still deliberately take over upgraded firmware;
this proposal guarantees refusal by exclusive contenders, not isolation against
all authenticated legacy operations. An updated default host can use bound cleanup
when advertised without requiring that every connect become exclusive.

## Two TLS slots: independent transport caveat

The S3 currently permits two TLS sockets with LRU eviction. A contender's status
probe can evict an owner's transport connection even when exclusive admission
later refuses. Atomic ownership refusal prevents session takeover but cannot
promise transport noninterference. Do not infer ownership loss solely from TCP
closure or couple ownership lifetime to LRU eviction.

Do not increase the TLS slot count without heap measurements and review. Capture
and control transport behavior need separate live acceptance after an approved
flash. No networking or device operation was performed for this proposal.

## Meaningful test-first scope

1. Pure native C++ admission/lifecycle tests: first acquisition, one-winner
   contention, busy refusal and immutable refusal snapshots. Assert absence of
   UART OPEN/RELEASE, cancellation and sequence/capability invalidation on refusal.
2. Parser tests: exact supported requests, duplicates, unknown fields, false/wrong
   types, malformed JSON, hidden suffixes and size boundaries; reject before input.
3. Bound lifecycle tests: wrong/missing session changes nothing; matching release
   preserves ownership; matching disconnect revokes; failed neutral release never
   claims physical confirmation. Cover a disconnect racing a new legacy takeover.
4. Host fake-device tests: unsupported firmware prevents acquisition POST; busy and
   lost-response paths never issue global cleanup; reply/capability validation is
   strict; no retry or fallback; Pause racing acquisition stays paused; owned
   cleanup runs on every applicable exit without touching a later owner.
5. Takeover tests: legacy connect during playback cancels the old run; takeover
   between observation and input rejects stale input; stale status/sequence reads
   stop the host and cannot renew or adopt another owner's result. Preserve
   uncertain-result records and never send input under a new session automatically.
6. Compatibility tests: existing default legacy acquisition and headerless stop
   behavior remain; old firmware/new exclusive host refuses; new firmware/old host
   still works through its historical route. Document abandoned legacy ownership.
7. If ownership lease is selected: exact expiry boundary, matching renewal,
   unbound/wrong-session nonrenewal, process loss, held input, long playback,
   long local perception, link loss, kill and update-mode interactions.
8. Build default and D7 S3 configurations, inspect route/body/JSON buffer capacities
   and memory use, and run affected Bridge/Device/WirelessAgentClient regressions.
   No AVR protocol change is expected; verify rather than assume compatibility.

Architecture review, implementation, independent checks, concrete firmware artifact
review, operator flashing approval and live two-controller acceptance are separate
pending steps. Unit tests or this proposal cannot satisfy deployment acceptance.
