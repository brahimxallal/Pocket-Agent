#pragma once
/* Tailnet profile only: lwIP includes this file through
 * ESP_IDF_LWIP_HOOK_FILENAME (src/CMakeLists.txt). Implemented in tailnet.cpp;
 * runs on the TCP/IP thread for every IPv4 packet before address acceptance. */
struct pbuf;
struct netif;
#ifdef __cplusplus
extern "C" {
#endif
int pocket_tailnet_ip4_input(struct pbuf *p, struct netif *inp);
#ifdef __cplusplus
}
#endif
#define LWIP_HOOK_IP4_INPUT(p, inp) pocket_tailnet_ip4_input((p), (inp))
