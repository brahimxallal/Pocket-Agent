# name: windows.pending-reboot
# os: windows
# description: Read pending reboot registry indicators; never write the registry or reboot
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
CALL windows.terminal
TYPELN @('HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending','HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired') | ForEach-Object {{ [pscustomobject]@{{Path=$_; Pending=(Test-Path $_)}} }}; Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager' -Name PendingFileRenameOperations -ErrorAction SilentlyContinue
WAIT 1000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS pending_reboot
