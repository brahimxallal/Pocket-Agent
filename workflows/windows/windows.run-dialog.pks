# name: windows.run-dialog
# os: windows
# description: Open the Windows Run dialog using the keyboard
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
KEY gui+r
EXPECT "Run|Exécuter" WITHIN 3000 ELSE STOP
