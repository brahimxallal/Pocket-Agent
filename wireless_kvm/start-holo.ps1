#requires -Version 7.4
param(
    [ValidateRange(1024, 65535)][int]$Port = 8080,
    [ValidateSet(256, 512, 768, 1024)][int]$ImageTokens = 1024,
    [string]$Python,
    [string]$ModelRoot = (Join-Path $env:USERPROFILE 'herdr-work/localkvm/models/holo2-4b'),
    [string]$RuntimeRoot = (Join-Path $env:USERPROFILE 'herdr-work/localkvm/models/llama.cpp-b12202/bin')
)
$ErrorActionPreference = 'Stop'
if (-not $Python) { $Python = Join-Path (Split-Path $PSScriptRoot -Parent) '.venv-agentic/Scripts/python.exe' }
$modelRoot = [IO.Path]::GetFullPath($ModelRoot)
$runtimeRoot = [IO.Path]::GetFullPath($RuntimeRoot)
$server = Join-Path $runtimeRoot 'llama-server.exe'
$model = Join-Path $modelRoot 'Holo2-4B.IQ4_XS.gguf'
$projector = Join-Path $modelRoot 'Holo2-4B.mmproj-Q8_0.gguf'
foreach ($required in @($server, $model, $projector)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Missing local Holo component: $required"
    }
}

$endpoint = "http://127.0.0.1:$Port"
$arguments = @(
    '-m', $model, '--mmproj', $projector,
    '--alias', 'holo2-4b-local', '--host', '127.0.0.1', '--port', "$Port",
    '-ngl', '99', '-c', '2048', '-np', '1', '-t', '4', '-fa', 'on', '--jinja',
    '--image-min-tokens', "$ImageTokens", '--image-max-tokens', "$ImageTokens",
    '--offline', '--no-webui', '--no-agent', '--no-ui-mcp-proxy', '--no-slots',
    '--cache-ram', '0', '--cache-reuse', '0', '--log-disable'
)
# Use exactly the same Windows quoting as Popen; reject reordered/extra flags
# as well as different values rather than accepting partial substring matches.
$expectedCommandLine = & $Python -B (Join-Path $PSScriptRoot 'start_model.py') --command-line $server @arguments
if ($LASTEXITCODE -ne 0 -or -not $expectedCommandLine) { throw 'Could not validate the local model profile.' }
function Confirm-HoloProcess([int]$ProcessId) {
    $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId" -ErrorAction Stop
    if ($null -eq $owner) {
        throw 'Holo process exited before verification; leave the port untouched and inspect locally.'
    }
    if ($owner.ExecutablePath -ne $server -or
        $owner.CommandLine -cne $expectedCommandLine) {
        throw 'Unexpected process on Holo port; leave it untouched and inspect locally.'
    }
}
function Confirm-HoloHealth {
    $health = Invoke-RestMethod -Uri "$endpoint/health" -NoProxy -TimeoutSec 2
    if ($health.status -ne 'ok') { throw 'Existing Holo service is not ready.' }
    $models = Invoke-RestMethod -Uri "$endpoint/v1/models" -NoProxy -TimeoutSec 2
    if (@($models.data.id) -notcontains 'holo2-4b-local') { throw 'Unexpected model at local endpoint' }
}

# Reuse only the expected process and weights; never replace an occupied service.
$listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
if ($listeners.Count) {
    if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne '127.0.0.1') {
        throw 'Unexpected listener on Holo port; leave it untouched and inspect locally.'
    }
    $ownerId = $listeners[0].OwningProcess
    Confirm-HoloProcess $ownerId
    Confirm-HoloHealth
    [pscustomobject]@{pid=$ownerId; endpoint=$endpoint; model='holo2-4b-local'; image_tokens=$ImageTokens; ready=$true; reused=$true}
    return
}

$probe = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
try { $probe.Start() } finally { $probe.Stop() }

# The helper discards standard streams and closes inherited handles. A detached
# model must not keep an MCP host's stdio pipe alive after the host shuts down.
$startedPid = & $Python -B (Join-Path $PSScriptRoot 'start_model.py') $server @arguments
if ($LASTEXITCODE -ne 0 -or "$startedPid" -notmatch '^[1-9][0-9]*$') { throw 'Local model startup failed.' }
$process = Get-Process -Id ([int]$startedPid) -ErrorAction Stop
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(50)
    do {
        if ($process.HasExited) { throw "Holo server exited with code $($process.ExitCode)" }
        try {
            $health = Invoke-RestMethod -Uri "$endpoint/health" -NoProxy -TimeoutSec 2
            if ($health.status -eq 'ok') {
                $listener = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
                if ($listener.Count -ne 1 -or $listener[0].LocalAddress -ne '127.0.0.1' -or
                    $listener[0].OwningProcess -ne $process.Id) { throw 'Unexpected Holo listener owner' }
                Confirm-HoloProcess $process.Id
                Confirm-HoloHealth
                [pscustomobject]@{pid=$process.Id; endpoint=$endpoint; model='holo2-4b-local'; image_tokens=$ImageTokens; ready=$true; reused=$false}
                return
            }
        } catch [System.Net.Http.HttpRequestException] { }
          catch [System.Threading.Tasks.TaskCanceledException] { }
        Start-Sleep -Milliseconds 500
    } while ([DateTime]::UtcNow -lt $deadline)
    throw 'Local Holo service did not become ready within 50 seconds'
} catch {
    if (-not $process.HasExited) { $process.Kill() }
    throw
}
