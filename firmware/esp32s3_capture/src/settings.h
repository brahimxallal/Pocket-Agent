#pragma once
// Pro Micro TX passes through the 1k/2k divider into S3 GPIO1.
// S3 GPIO2 transmits to Pro Micro RX.
constexpr int WK_UART_TX_GPIO = 2;
constexpr int WK_UART_RX_GPIO = 1;
#ifdef WK_BUILD_CHECK
// Non-deployable link check: exercise TLS, OTA and UART even with no private settings.
#if __has_include("settings.local.h")
#error Build check requires private provisioning to be absent
#endif
#define WK_SSID "SYNTHETIC-DO-NOT-FLASH"
#define WK_PASSWORD "SYNTHETIC-DO-NOT-FLASH"
#define WK_TOKEN "0000000000000000000000000000000000000000000000000000000000000000"
#define WK_CERT "INVALID-BUILD-CHECK-CERTIFICATE"
#define WK_KEY "INVALID-BUILD-CHECK-KEY"
// Tailnet profile only; synthetic, never a usable key or a real node.
#define WK_TAILNET_AUTH_KEY "tskey-auth-SYNTHETIC-DO-NOT-FLASH"
#define WK_TAILNET_CONTROLLER_IP "100.64.0.2"
#define WK_TAILNET_HOSTNAME "pocket-agent-build-check"
#endif
#if __has_include("settings.local.h")
#include "settings.local.h"
#endif
#ifndef WK_SSID
#define WK_SSID ""
#endif
#ifndef WK_PASSWORD
#define WK_PASSWORD ""
#endif
#ifndef WK_TOKEN
#define WK_TOKEN ""
#endif
#ifndef WK_CERT
#define WK_CERT ""
#endif
#ifndef WK_KEY
#define WK_KEY ""
#endif
#ifndef WK_WIDTH
#define WK_WIDTH 640
#endif
#ifndef WK_HEIGHT
#define WK_HEIGHT 480
#endif
#ifndef WK_FPS
#define WK_FPS 10
#endif
// Optional static IPv4 configuration; blank selects DHCP.
#ifndef WK_IP
#define WK_IP ""
#define WK_GATEWAY ""
#define WK_NETMASK ""
#endif
#ifndef WK_DNS
#define WK_DNS "" // Optional explicit resolver for a compiled static IPv4 profile.
#endif

#ifndef WK_UART_FAST_BAUD
#define WK_UART_FAST_BAUD 250000
#endif

#ifndef WK_SETUP_AP
#define WK_SETUP_AP 1
#endif

// Optional Tailscale endpoint: only the esp32s3_capture_tailnet* profiles define
// WK_TAILNET=1 (CMake). Off unless WK_TAILNET_CONTROLLER_IP is a 100.64.0.0/10
// address. The auth key is optional once enrolled; prefer the transient NVS
// key pk_tailnet/auth_key, which is erased after enrollment.
#ifndef WK_TAILNET
#define WK_TAILNET 0
#endif
#ifndef WK_TAILNET_AUTH_KEY
#define WK_TAILNET_AUTH_KEY ""
#endif
#ifndef WK_TAILNET_CONTROLLER_IP
#define WK_TAILNET_CONTROLLER_IP ""
#endif
#ifndef WK_TAILNET_HOSTNAME
#define WK_TAILNET_HOSTNAME "pocket-agent"
#endif
