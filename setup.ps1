# Pocket Agent one-command setup for Windows.
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1 [--dry-run] [--yes]
# or double-click setup.bat. The work is done by pocket_setup.py; this script
# only finds a Python that can start it. Works in Windows PowerShell 5.1 and 7.
$ErrorActionPreference = 'Continue'
$setupScript = Join-Path $PSScriptRoot 'pocket_setup.py'
$probe = 'import sys; sys.exit(sys.version_info < (3, 8))'

function Start-Setup {
    $local = Join-Path $env:LOCALAPPDATA 'Programs\Python'
    $candidates = @('py -3.14', 'py', 'python', 'python3',
        (Join-Path $local 'Python314\python.exe'), ((Join-Path $local 'Launcher\py.exe') + ' -3.14'))
    foreach ($candidate in $candidates) {
        $parts = $candidate -split ' (?=-)'
        $exe = $parts[0]
        $prefix = @($parts | Select-Object -Skip 1)
        if (-not (Get-Command $exe -CommandType Application -ErrorAction SilentlyContinue)) { continue }
        # The Microsoft Store "python" alias exits with 9009 here, so it is skipped.
        & $exe @prefix -c $probe 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            & $exe @prefix -B $setupScript @script:setupArgs
            exit $LASTEXITCODE
        }
    }
}

$script:setupArgs = $args
Start-Setup

# No Python at all: offer to install it with winget, then try again.
$winget = Get-Command winget -CommandType Application -ErrorAction SilentlyContinue
if ($winget -and -not ($args -contains '--dry-run')) {
    $yes = ($args -contains '--yes') -or ($args -contains '-y')
    $answer = if ($yes) { 'y' } else { Read-Host 'No Python was found. Install 64-bit Python 3.14 with winget now? [Y/n]' }
    if ($answer -eq '' -or $answer -match '^[Yy]') {
        winget install -e --id Python.Python.3.14
        if ($LASTEXITCODE -ne 0) {
            Write-Host 'Setup stopped: winget could not install Python 3.14 (its message is above). Install it from python.org (64-bit), open a new terminal and run setup again.'
            exit 1
        }
        Start-Setup
        Write-Host 'Python was installed. Open a new terminal so it is on PATH, then run setup again.'
        exit 1
    }
}

Write-Host ("Setup stopped: no Python was found to start it. Install 64-bit Python 3.14 with " +
    "'winget install -e --id Python.Python.3.14' (or from python.org), open a new terminal and run setup again.")
exit 1
