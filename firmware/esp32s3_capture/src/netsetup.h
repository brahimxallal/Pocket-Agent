#pragma once
#include "settings.h"
#if WK_SETUP_AP
#include "esp_netif.h"
#include <stddef.h>
// Called after NVS, esp_netif, the event loop and Wi-Fi driver initialization.
void netsetup_start(esp_netif_t *station);
// JSON object only; bounded atomically published metadata, never credentials.
void netsetup_status(char *out,size_t capacity);
#endif
