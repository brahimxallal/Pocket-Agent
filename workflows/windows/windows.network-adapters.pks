# name: windows.network-adapters
# os: windows
# description: Read Windows network adapter names and status with Get-NetAdapter
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
CALL windows.terminal
TYPELN Get-NetAdapter | Format-Table -AutoSize
WAIT 1000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS network_adapters
