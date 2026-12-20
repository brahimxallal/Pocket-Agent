param([Parameter(Mandatory=$true)][string]$DeviceUrl, [string]$Python = 'python')
$root = Split-Path $PSScriptRoot -Parent
& $Python (Join-Path $PSScriptRoot 'mcp.py') --url $DeviceUrl --token-file (Join-Path $root 'wireless.private\device-token') --ca-file (Join-Path $root 'wireless.private\device-cert.pem')
exit $LASTEXITCODE
