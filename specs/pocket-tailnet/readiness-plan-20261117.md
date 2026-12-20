# Readiness implementation plan

The [readiness outcome](readiness-20261117.md) records the operator’s scope decision on soak duration and what the run established. When resuming this plan, distinguish the accepted cross-network observation from repeatable [disconnect tests](../../tests/test_wireless_disconnect_recovery.py).

User authorization: priorities1–4, Opus review, no hours-long soak. Local AI is on hold.

Goal: confirm deployed recovery and close idle client detection without weakening existing control or capture safeguards; report actual limits before phone-target work.

Design: a single daemon worker belongs to a real WirelessAgentClient. After explicit Resume, every two seconds it attempts the existing operation lock without waiting. If idle and unpaused, it calls existing status on the existing control TLS connection. Status failure/reboot/capture generation loss uses existing local Pause/epoch invalidation. No input, reconnection, replay or extra TLS socket. Pause suppresses I/O; close signals and joins the worker. This detects loss while the client process is alive; it is not a firmware ownership lease or process-crash detector. The Pro Micro watchdog and sequence lease retain their distinct protections.

Rejected for this scoped change: renewing firmware ownership from unbound GETs (another client on the same phone could renew it); a new negotiated ownership protocol without a separate implementation/review; blindly stop/close/reopen UVC on a stall (pinned driver does not prove transfer retirement). Opus is independently reviewing these choices.

- [x] Read latest records, use isolated clone and overlay only28 known live paths.
- [x] Baseline76 recovery/capture/tailnet tests pass. Existing pytest cleanup permission warning is unrelated; future runs use dedicated basetemp.
- [x] Live phone tailnet neutral-only sequence: cancellation2508ms, neutral confirmed, session revoked, duplicate retained without replay. This is controller silence, not physical network switching.
- [x] Current direct path confirmed3ping replies12–18ms; ten fresh status samples, no UART failures, unauthenticated request401. Account-policy UI is blocked by browser permission.
- [x] Add7 failing synthetic idle-monitor tests to tests/test_wireless_idle.py. Verify failure is absent monitoring behavior.
- [x] Implement only agent_kit/wireless_client.py monitor lifecycle; register synthetic test in phone bundle. Final11idle cases cover transient late frames and unexpected failures as well.
- [x] Run idle/agent/capture/engine/bridge tests and Ruff, then Opus source review.708passed/2skipped regression,11final idle tests; Opus independently11/11, both findings resolved.
- [x] Apply source to live with exact preimage and backup checks; narrow phone update only while no controller exists; verify hashes/native tests and live neutral-only idle failure test.172phone payloads verified,246native tests,37live PC tests. Fault detected1929.23ms, Pause/epoch/session handling and no reconnect confirmed.
- [x] Record policy access outcome, capture limitation, measured performance and readiness. Actual policy is blocked by Brave access; no full unattended recovery, DERP acceptance or hours-long stability claim. Record: live specs/pocket-tailnet/readiness-20261117.md.

Performance: retain the previously measured23%/37% changed-crop OCR improvement and~1s tailnet capture path. No unmeasured rewrite or local-model work is justified by this check.
