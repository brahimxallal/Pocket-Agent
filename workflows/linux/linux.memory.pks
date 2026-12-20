# name: linux.memory
# os: linux
# description: Read Linux memory use using free -h
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os linux
CALL gnome.terminal
TYPELN free -h
WAIT 1000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS memory
