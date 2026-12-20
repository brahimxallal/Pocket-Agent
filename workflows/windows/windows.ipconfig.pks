# name: windows.ipconfig
# os: windows
# description: Read full Windows network configuration using ipconfig /all
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
CALL windows.terminal
TYPELN ipconfig /all
EXPECT "Windows IP Configuration|Configuration IP de Windows" WITHIN 5000 ELSE STOP
EXPECT STABLE WITHIN 5000 ELSE STOP
READ AS ipconfig
