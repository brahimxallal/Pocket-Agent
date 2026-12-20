#pragma once

#include <stdint.h>

/**
 * Static IPv4 plan for the Wi-Fi station, evaluated at compile time.
 *
 * The address comes from build flags (WIFI_STATIC_IP, WIFI_GATEWAY, WIFI_NETMASK, WIFI_DNS in
 * the local provisioning header or git-ignored PlatformIO overrides). An empty WIFI_STATIC_IP
 * selects DHCP. Anything else must be a complete host configuration on the gateway's subnet:
 * main.cpp static_asserts the result, so a typo fails the build instead of silently falling back
 * to DHCP and leaving the controller pointed at an address nobody answers.
 *
 * Written as C++11 constexpr (single-return recursion) so the same code runs in the host test
 * harness and inside static_assert on the gnu++11 ESP32 toolchain. Addresses are host order:
 * a.b.c.d -> a<<24 | b<<16 | c<<8 | d.
 */
namespace pockethid_net {

enum class StaticIpStatus : uint8_t {
    Dhcp,              // WIFI_STATIC_IP is empty
    Static,            // complete, consistent static configuration
    BadAddress,        // address or gateway missing or not a strict dotted quad
    BadNetmask,        // not contiguous, /0, or fewer than two host bits (/31, /32)
    GatewayOffSubnet,  // gateway outside the address's subnet
    ReservedHost,      // address or gateway is the network/broadcast address, or they are equal
    BadDns,            // DNS given but not a strict dotted quad
};

constexpr int64_t kInvalidIpv4 = -1;

// Strict dotted quad: four decimal octets 0..255, no signs, spaces, suffixes or leading zeros
// ("010" is rejected: inet_aton reads it as octal, IPAddress::fromString as decimal).
constexpr int64_t parse_ipv4_from(const char *s, uint32_t acc, int dots, uint32_t octet, int digits) {
    return (*s >= '0' && *s <= '9')
        ? ((digits == 3 || (digits == 1 && octet == 0) || octet * 10 + uint32_t(*s - '0') > 255)
               ? kInvalidIpv4
               : parse_ipv4_from(s + 1, acc, dots, octet * 10 + uint32_t(*s - '0'), digits + 1))
        : (*s == '.')
            ? ((digits == 0 || dots == 3)
                   ? kInvalidIpv4
                   : parse_ipv4_from(s + 1, (acc << 8) | octet, dots + 1, 0, 0))
            : (*s == '\0' && digits > 0 && dots == 3) ? int64_t((acc << 8) | octet) : kInvalidIpv4;
}

constexpr int64_t parse_ipv4(const char *text) {
    return parse_ipv4_from(text, 0, 0, 0, 0);
}

// Contiguous leading ones, at least one network bit and at least two host bits.
constexpr bool is_host_netmask(uint32_t mask) {
    return mask != 0 && (uint32_t(~mask) & uint32_t(~mask + 1)) == 0 && uint32_t(~mask) >= 3;
}

// Neither the subnet's network address (host bits all 0) nor its broadcast (all 1).
constexpr bool is_usable_host(uint32_t addr, uint32_t mask) {
    return (addr & uint32_t(~mask)) != 0 && (addr & uint32_t(~mask)) != uint32_t(~mask);
}

constexpr StaticIpStatus classify_static_ip(int64_t ip, int64_t gw, int64_t mask, int64_t dns,
                                            bool dns_given) {
    return (ip == kInvalidIpv4 || gw == kInvalidIpv4) ? StaticIpStatus::BadAddress
         : (mask == kInvalidIpv4 || !is_host_netmask(uint32_t(mask))) ? StaticIpStatus::BadNetmask
         : ((uint32_t(ip) & uint32_t(mask)) != (uint32_t(gw) & uint32_t(mask)))
               ? StaticIpStatus::GatewayOffSubnet
         : (!is_usable_host(uint32_t(ip), uint32_t(mask)) ||
            !is_usable_host(uint32_t(gw), uint32_t(mask)) || ip == gw)
               ? StaticIpStatus::ReservedHost
         : (dns_given && dns == kInvalidIpv4) ? StaticIpStatus::BadDns
         : StaticIpStatus::Static;
}

constexpr StaticIpStatus static_ip_status(const char *ip, const char *gateway, const char *netmask,
                                          const char *dns) {
    return *ip == '\0' ? StaticIpStatus::Dhcp
         : classify_static_ip(parse_ipv4(ip), parse_ipv4(gateway), parse_ipv4(netmask),
                              parse_ipv4(dns), *dns != '\0');
}

// DNS server to configure: WIFI_DNS when given, otherwise the gateway.
constexpr uint32_t dns_or_gateway(const char *dns, const char *gateway) {
    return uint32_t(parse_ipv4(*dns != '\0' ? dns : gateway));
}

// Octet `index` (0 = most significant) of a host-order address, for IPAddress(a, b, c, d).
constexpr uint8_t octet(uint32_t addr, int index) {
    return uint8_t(addr >> (24 - 8 * index));
}

}  // namespace pockethid_net
