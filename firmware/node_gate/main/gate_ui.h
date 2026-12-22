// The screen, the button and the ask logic. A 10 ms frame timer drives one UI task that polls the
// button, applies host messages and draws into a framebuffer; a separate display task pushes the
// changed pages over I2C, so a slow or missing panel never holds up the button or the timing.
#pragma once
#include <stdbool.h>
#include "gate_proto.h"
#include "gate_settings.h"

void gate_ui_start(const gate_settings_t *s, bool can_approve, bool net_ready);
// Hand a message to the UI task. Safe from any task; never blocks.
void gate_ui_post(const gate_msg_t *m);
