# name: linux.dns-status
# os: linux
# description: Read Linux DNS resolver configuration using resolvectl status
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os linux
CALL gnome.terminal
TYPELN resolvectl status --no-pager
WAIT 1000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS dns_status
