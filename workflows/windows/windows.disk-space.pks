# name: windows.disk-space
# os: windows
# description: Read Windows filesystem drive space with Get-PSDrive
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
CALL windows.terminal
TYPELN Get-PSDrive -PSProvider FileSystem | Format-Table Name,Used,Free -AutoSize
WAIT 1000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS disk_space
