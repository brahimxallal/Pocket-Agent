param(
    [Parameter(Mandatory=$true)][string]$DeviceUrl,
    [Parameter(Mandatory=$true)][ValidateSet('us', 'fr')][string]$KeyboardLayout,
    [string]$Python,
    [Parameter(ValueFromRemainingArguments=$true)][string[]]$AgentArguments
)
$projectRoot = Split-Path $PSScriptRoot -Parent
if (-not $Python) { $Python = Join-Path $projectRoot '.venv-agentic/Scripts/python.exe' }
$launchArgs = @(
    (Join-Path $projectRoot 'agent_kit/mcp_server.py'),
    '--backend', 'wireless', '--url', $DeviceUrl,
    '--token-file', (Join-Path $projectRoot 'wireless.private/device-token'),
    '--ca-file', (Join-Path $projectRoot 'wireless.private/device-cert.pem'),
    '--keyboard-layout', $KeyboardLayout
)
& $Python @launchArgs @AgentArguments
exit $LASTEXITCODE
