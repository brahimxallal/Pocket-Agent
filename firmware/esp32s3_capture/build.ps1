param([switch]$Provisioned, [switch]$Check, [switch]$D7Trial, [switch]$FastUsb)
if ($FastUsb -and -not $D7Trial) { throw 'Fast USB experiment requires -D7Trial.' }
if ($D7Trial -and ($Check -or -not $Provisioned)) { throw 'D7 trial requires -Provisioned and cannot use -Check.' }
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$pioRoot = Join-Path $env:USERPROFILE '.platformio'
$oldCore = $env:PLATFORMIO_CORE_DIR
$oldTelemetry = $env:PLATFORMIO_SETTING_ENABLE_TELEMETRY
$oldEncoding = $env:PYTHONIOENCODING
$oldUtf8 = $env:PYTHONUTF8
$mappedProject = $false
$mappedCore = $false
if ((Test-Path 'W:\') -or (Test-Path 'P:\')) { throw 'Build needs unused temporary drive letters W: and P:.' }
if ((Test-Path (Join-Path $PSScriptRoot 'src\settings.local.h')) -and -not $Provisioned) {
    throw 'Private provisioning exists. Use -Provisioned to intentionally build a private firmware image.'
}
try {
    # ESP-IDF/PlatformIO rejects whitespace in project paths on Windows.
    subst.exe W: $projectRoot
    if ($LASTEXITCODE -ne 0) { throw 'Cannot map project build drive' }
    $mappedProject = $true
    subst.exe P: $pioRoot
    if ($LASTEXITCODE -ne 0) { throw 'Cannot map PlatformIO build drive' }
    $mappedCore = $true
    $env:PLATFORMIO_CORE_DIR = 'P:\'
    $env:PLATFORMIO_SETTING_ENABLE_TELEMETRY = 'no'
    $env:PYTHONIOENCODING = 'utf-8'
    $env:PYTHONUTF8 = '1'
    $buildEnv = if ($FastUsb) { 'esp32s3_capture_d7_fast' } elseif ($D7Trial) { 'esp32s3_capture_d7_trial' } elseif ($Check) { 'esp32s3_capture_check' } else { 'esp32s3_capture' }
    pio run -d W:\firmware\esp32s3_capture -e $buildEnv
    if ($LASTEXITCODE -ne 0) { throw 'Firmware build failed; no upload was attempted.' }
} finally {
    if ($mappedProject) { subst.exe W: /D }
    if ($mappedCore) { subst.exe P: /D }
    $env:PLATFORMIO_CORE_DIR = $oldCore
    $env:PLATFORMIO_SETTING_ENABLE_TELEMETRY = $oldTelemetry
    $env:PYTHONIOENCODING = $oldEncoding
    $env:PYTHONUTF8 = $oldUtf8
}
