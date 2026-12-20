# name: gnome.system-info
# os: linux
# description: Open the GNOME system information and About panel
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os linux
CALL gnome.settings panel=info-overview
EXPECT "About|À propos" WITHIN 3000 ELSE STOP
READ AS system_info
