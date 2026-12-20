# name: windows.terminal
# os: windows
# description: Open a PowerShell terminal through the Run dialog
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
CALL windows.run-dialog
TYPELN powershell -NoLogo -NoProfile
EXPECT "Windows PowerShell|PowerShell Windows" WITHIN 5000 ELSE STOP
EXPECT STABLE WITHIN 5000 ELSE STOP
