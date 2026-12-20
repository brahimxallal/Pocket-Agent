# name: linux.failed-services
# os: linux
# description: Read failed systemd units using systemctl --failed
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os linux
CALL gnome.terminal
TYPELN systemctl --failed --no-pager
WAIT 1000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS failed_services
