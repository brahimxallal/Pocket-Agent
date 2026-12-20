#pragma once

// Load local provisioning before filling unset values. Legacy local headers
// have lower precedence than the current provisioning file.
#if __has_include("wifi_config.local.h")
#include "wifi_config.local.h"
#elif __has_include("wifi_config.h")
#include "wifi_config.h"
#endif

#ifndef WIFI_SSID
#define WIFI_SSID ""
#endif
#ifndef WIFI_PASS
#define WIFI_PASS ""
#endif
#ifndef WIFI_STATIC_IP
#define WIFI_STATIC_IP ""
#endif
#ifndef WIFI_GATEWAY
#define WIFI_GATEWAY ""
#endif
#ifndef WIFI_NETMASK
#define WIFI_NETMASK ""
#endif
#ifndef WIFI_DNS
#define WIFI_DNS ""
#endif
#ifndef OTA_HOSTNAME
#define OTA_HOSTNAME "pocket-hid"
#endif
#ifndef OTA_PASSWORD_HASH
#define OTA_PASSWORD_HASH ""
#endif
#ifndef UDP_LISTEN_PORT
#define UDP_LISTEN_PORT 6000
#endif
#ifndef OTA_PORT
#define OTA_PORT 3232
#endif
