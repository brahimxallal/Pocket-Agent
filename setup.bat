@echo off
rem Pocket Agent one-command setup for Windows. Double-click it, or run: setup.bat [--dry-run] [--yes]
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
set "SETUP_EXIT=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %SETUP_EXIT%
