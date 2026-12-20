#requires -Version 7.4
param(
    [Parameter(Mandatory=$true)][string]$DeviceUrl,
    [Parameter(Mandatory=$true)][ValidateSet('us', 'fr')][string]$KeyboardLayout,
    [string]$Python,
    [ValidateSet('off', 'full')][string]$Autonomy = 'off',
    [ValidateRange(1, 1000)][int]$MaxActions = 30,
    [ValidateRange(1, 3600)][int]$MaxSeconds = 600,
    [ValidateRange(1024, 65535)][int]$HoloPort = 8080,
    [ValidateSet(256, 512, 768, 1024)][int]$ImageTokens = 1024,
    [switch]$Engine,
    [ValidateSet('robotic', 'normal', 'human')][string]$SpeedProfile = 'normal',
    [ValidateSet('windows', 'linux', 'macos', 'android', 'unknown')][string]$TargetOs = 'unknown',
    [switch]$PinCertificate
)
$ErrorActionPreference = 'Stop'
$holo = & (Join-Path $PSScriptRoot 'start-holo.ps1') -Port $HoloPort -Python $Python -ImageTokens $ImageTokens
if (-not $holo.ready) { throw 'Local Holo is not ready; MCP was not started.' }
[Console]::Error.WriteLine("Holo ready at $($holo.endpoint); autonomy=$Autonomy")
$agentOptions = @(
    '--protocol-compatibility', '--autonomy', $Autonomy,
    '--grounding-endpoint', "$($holo.endpoint)/v1/chat/completions",
    '--grounding-model', 'holo2-4b-local', '--grounding-family', 'holo2',
    '--grounding-timeout', '20'
)
if ($Autonomy -eq 'full') {
    $agentOptions += @('--autonomy-stop-on-loop', '--autonomy-max-actions', "$MaxActions",
                      '--autonomy-max-seconds', "$MaxSeconds")
}
# Engine mode stays an explicit operator choice; without -Engine nothing is added.
if ($Engine) { $agentOptions += @('--engine', '--profile', $SpeedProfile, '--target-os', $TargetOs) }
elseif ($PSBoundParameters.ContainsKey('SpeedProfile') -or $PSBoundParameters.ContainsKey('TargetOs')) {
    throw '-SpeedProfile and -TargetOs require -Engine.'
}
if ($PinCertificate) { $agentOptions += '--pin-certificate' }
& (Join-Path $PSScriptRoot 'start-agent.ps1') -DeviceUrl $DeviceUrl `
    -KeyboardLayout $KeyboardLayout -Python $Python @agentOptions
exit $LASTEXITCODE
