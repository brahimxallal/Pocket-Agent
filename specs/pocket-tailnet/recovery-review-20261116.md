# Recovery review record

Pair this review with the [recovery implementation record](recovery-20261116.md) and [fixture tests](../../tests/test_wireless_disconnect_recovery.py). For device acceptance, consult the separate [flash record](recovery-flash-20261116.md) and its open conditions.

2026-11-16. Codex implemented the fix; Claude Opus 5.5 reviewed the design at
xhigh and the source/test changes at high through the approved local Herdr
Claude Code route. Own-project source only; no credentials, runtime data,
screenshots or live input were sent to the reviewer. No additional provider,
agent or hardware service was introduced. The previous xhigh effort setting was
restored after review, and usage credits stayed off.

**Verdict:** approved, no blockers in the scoped patch. This is a source review,
not hardware acceptance or a guarantee about all failure interleavings.

The reviewer checked immediate revocation under the control mutex; the pending
lease signal's current-owner recheck; simultaneous gate/lease loss; retained
cancelled results; failed release; and unchanged LAN behavior. It confirmed the
new harness executes real firmware function bodies while faking RTOS, time,
authentication, sockets and UART. It does not prove physical delivery or timing.

Two non-blocking follow-ups were addressed after that review:

1. Use `handled_epoch=++link_epoch` so a concurrent network-event increment is
   not accidentally included by a separate load of the epoch.
2. Exercise simultaneous gate/lease loss, a replacement LAN owner, and a new
   sequence arriving at expiry. Run several iterations of the same safety task
   invocation so its local handled-epoch state persists across cleanup checks.

The first added LAN expectation incorrectly assumed a new POST accepted a body
that arrived while a sequence was running. Existing firmware deliberately does
not copy such a body and returns `busy`. The test was corrected to require that
existing behavior, while the tailnet case requires the revoked-session error.
All 26 recovery cases then passed. Both final firmware check profiles rebuilt
successfully. Final whole-suite/integration evidence is in
[the recovery report](recovery-20261116.md).

The review did not approve flashing, target input, an active account-policy
change, or an hours-long stability claim. Gate-observable loss and silence during
a sequence are covered by this fix; idle peer reachability remains outside it.
