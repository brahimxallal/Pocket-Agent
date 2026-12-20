# name: linux.recent-errors
# os: linux
# description: Read the 30 most recent error journal entries from the current boot
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os linux
CALL gnome.terminal
TYPELN journalctl -p err -b -n 30 --no-pager
WAIT 1000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS recent_errors
