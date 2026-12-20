@echo off
rem Same as LocalKVM.bat, but keeps a console open with the full log. Use it when something fails.
setlocal
cd /d "%~dp0"
where py >nul 2>nul && ( py -3 "%~dp0LocalKVM.pyw" --log-level DEBUG %* & goto done )
where python >nul 2>nul && ( python "%~dp0LocalKVM.pyw" --log-level DEBUG %* & goto done )
echo LocalKVM needs Python 3.8 or newer: https://www.python.org/downloads/
:done
pause
