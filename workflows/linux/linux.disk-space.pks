# name: linux.disk-space
# os: linux
# description: Read Linux filesystem disk space using df -h
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os linux
CALL gnome.terminal
TYPELN df -h
WAIT 1000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS disk_space
