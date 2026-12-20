# name: gnome.settings
# os: linux
# description: Open a GNOME Settings panel by its operator supplied panel name
# params: panel
# verified: synthetic parse only, not run on a target

REQUIRE os linux
KEY alt+f2
WAIT 500
EXPECT STABLE WITHIN 5000 ELSE STOP
TYPELN gnome-control-center {panel}
EXPECT "Settings|Paramètres" WITHIN 5000 ELSE STOP
