// Wi-Fi station plus one WebSocket client to the host. Both reconnect on their own with backoff.
// Each time the link to the host comes up or goes down the "epoch" moves on; anything queued on
// an older epoch is never sent, so an approval can't go out late on a new connection.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "gate_proto.h"
#include "gate_settings.h"

void gate_net_start(const gate_settings_t *s, gate_msg_sink_t sink);
// Queue a JSON text frame for the host. Dropped if the link's epoch has moved on by send time.
bool gate_net_send(const char *json, uint32_t epoch);
bool gate_net_wifi_up(void);
bool gate_net_link_up(void);
// The last TLS handshake failed on the pinned certificate (cleared by the next good connection).
bool gate_net_pin_failed(void);
