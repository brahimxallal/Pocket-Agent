// The hands: HID steps to the Pro Micro over UART, one acknowledgement per report.
// One mutex owns the UART; a stop never waits more than one step for it.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include "pv2_settings.h"
#include "pv2_wire.h"

typedef bool (*pv2_still_wanted_fn)(void *ctx);

void pv2_promicro_start(const pv2_settings_t *s);
bool pv2_promicro_absolute(void);
// Send steps in order. Stops at the first step without an ACK, at a stop request,
// or when `still_wanted` says the host is gone; then releases everything.
// Returns how many were acknowledged; *error names why it stopped.
// `stop_gen` is pv2_promicro_stop_gen() read when the batch was accepted, so a stop
// that lands between accepting the batch and running it still cancels it.
size_t pv2_promicro_run(const pv2_step_t *steps, size_t n, unsigned stop_gen, pv2_still_wanted_fn still_wanted,
                        void *ctx, const char **error);
unsigned pv2_promicro_stop_gen(void);
// Cut any running batch and let go of every key and button. True once the Pro Micro acknowledged.
bool pv2_promicro_stop(void);
// The host still means what it holds: postpones the hold watchdog.
void pv2_promicro_alive(void);
