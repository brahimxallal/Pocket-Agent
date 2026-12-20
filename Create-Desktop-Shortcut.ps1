# Puts a "LocalKVM Agent" shortcut with its icon on your desktop (separate from the original
# LocalKVM shortcut, which is left untouched).
# Run: right-click this file > Run with PowerShell.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath('Desktop')
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path $desktop 'LocalKVM Agent.lnk'))
$link.TargetPath = Join-Path $here 'LocalKVM.bat'
$link.WorkingDirectory = $here
$link.IconLocation = (Join-Path $here 'ui\LocalKVM.ico') + ',0'
$link.WindowStyle = 7  # start minimized, so the launcher's console never flashes up
$link.Description = 'LocalKVM for AI agents: view and control the other PC (agent console at http://127.0.0.1:8766/agent)'
$link.Save()
Write-Host "Shortcut created on the desktop: LocalKVM Agent"
