# name: windows.dns-test
# os: windows
# description: Read a DNS lookup result for the operator supplied host using Resolve-DnsName
# params: host
# verified: synthetic parse only, not run on a target

REQUIRE os windows
CALL windows.terminal
TYPELN Resolve-DnsName -Name '{host}'
WAIT 2000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS dns_test
