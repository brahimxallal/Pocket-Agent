# name: windows.failed-services
# os: windows
# description: Read Windows services reporting a nonzero exit code; never start or stop services
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
CALL windows.terminal
TYPELN Get-CimInstance Win32_Service | Where-Object {{ $_.ExitCode -ne 0 }} | Format-Table Name,State,ExitCode -AutoSize
WAIT 2000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS failed_services
