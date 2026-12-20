# name: windows.elevated-powershell
# os: windows
# description: Open elevated PowerShell with a UAC checkpoint; stop if consent is unavailable, never type credentials
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
CALL windows.run-dialog
TYPE powershell -NoLogo -NoProfile
KEY ctrl+shift+enter
EXPECT "User Account Control|Contrôle de compte d'utilisateur" WITHIN 5000 ELSE STOP
CLICK "Yes|Oui"
EXPECT "Administrator|Administrateur" WITHIN 5000 ELSE STOP
