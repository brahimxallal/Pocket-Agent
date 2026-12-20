#pragma once
// Optional Tailscale endpoint adapter (tailnet.cpp), esp32s3_capture_tailnet* only.
// Bindings come from tailnet_guard.h: 0 is a LAN session.
#include <cstddef>
#include <cstdint>
#include "tailnet_guard.h"

void tailnet_start();                          // after Wi-Fi start; no-op unless configured
bool tailnet_admit(int sockfd,uint32_t &binding); // false: refuse before bearer checks
bool tailnet_maintenance_allowed(int sockfd);  // OTA and other maintenance: LAN only
bool tailnet_lost(uint32_t binding);           // lock-free
bool tailnet_cleanup_needed(uint32_t binding,bool cleaned);
uint32_t tailnet_epoch();
void tailnet_status(char *out,size_t size);    // no addresses, keys or names
