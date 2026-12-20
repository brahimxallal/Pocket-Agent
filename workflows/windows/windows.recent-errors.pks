# name: windows.recent-errors
# os: windows
# description: Read the 20 most recent Windows System error events
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
CALL windows.terminal
TYPELN Get-WinEvent -FilterHashtable @{{LogName='System'; Level=2}} -MaxEvents 20 | Format-Table TimeCreated,Id,Message -Wrap
WAIT 2000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS recent_errors
