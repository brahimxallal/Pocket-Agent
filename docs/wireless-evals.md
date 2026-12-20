# Wireless MCP acceptance scenarios

These are reproducible synthetic protocol/firmware scenarios, not claims that a
cloud model or the physical KVM passed an evaluation. Use only synthetic target
content until the particular client/data route is authorized.

| Scenario | Calls/decision | Automated evidence |
| --- | --- | --- |
| Discover current protocol | Discover → tools/list → screenshot without initialize | `test_current_mcp_per_request_discovery_and_tools_without_initialize` |
| Older client compatibility | Initialize → connect → screenshot → input | `test_real_stdio_subprocess_and_unknown_delivery` |
| Verify freshness | Screenshot → wait for newer frame; reject stale response | `test_repeated_frame_not_claimed_fresh`, `test_tls_authentication_and_stale_frames` |
| French text | Connect → type AZERTY text; prevalidate unsupported characters | `test_french_typing_reuses_existing_mapping`, `test_text_prevalidates_entire_string_and_requires_layout` |
| Legacy relative dragging | Connect → button/move/release or drag; reject absolute coordinates | `test_every_action_shape_and_cleanup`, `test_relative_validation` |
| Lost acknowledgement | Connect → input loses ACK → repeat same request ID returns unknown without re-actuation | `test_lost_ack_not_retried_and_requires_explicit_reconnect`, real stdio/TLS subprocess test |
| Reboot recovery | Status detects lost session → explicit reconnect → new boot/frame generation | `test_reboot_requires_new_session_and_frame_generation` |
| Input ownership | Two combos share Ctrl → release one → other retains modifier | `test_keyboard_overlapping_modifiers` |
| Cancellation/release | Cancel compound typing → no further typed reports → independent neutral release | `test_cancel_stops_compound_input_without_replaying_and_closes_neutrally` |
| Final application effect | Match a new receipt and its expected context on the same post-input frame | `test_receipt_and_context_must_match_on_the_same_post_action_frame`, `test_receipt_already_visible_prevents_the_associated_input` in [the engine tests](../tests/test_engine.py) |
| Hardware-side recovery logic | Submit report → simulate lost USB/timeout/failure → only neutral recovery | `test_promicro_logic` (five cases against actual firmware loop) |

Physical acceptance and a real MCP host UI/Inspector session remain separate:
capture mode negotiation, cable/power integrity, real key layout, target pointer
behavior, wire latency, unplug/replug timing, OTA rollback and old-PC resources.
No additional hosted reviewer or model was invoked for these scenarios.
