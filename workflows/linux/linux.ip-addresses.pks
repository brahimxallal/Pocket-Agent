# name: linux.ip-addresses
# os: linux
# description: Read Linux network interfaces and IP addresses using ip addr
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os linux
CALL gnome.terminal
TYPELN ip addr
WAIT 1000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS ip_addresses
