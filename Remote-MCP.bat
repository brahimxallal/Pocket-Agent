@echo off
setlocal
cd /d "%~dp0"
py -3.14 -m agent_kit.remote_tunnel --run
set "remote_exit=%errorlevel%"
echo.
pause
exit /b %remote_exit%
