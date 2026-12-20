# name: windows.settings
# os: windows
# description: Open a Settings page; uri must be the operator supplied ms-settings URI
# params: uri
# verified: synthetic parse only, not run on a target

REQUIRE os windows
CALL windows.run-dialog
TYPELN {uri}
EXPECT "Settings|Paramètres" WITHIN 5000 ELSE STOP
