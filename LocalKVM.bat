@echo off
rem Starts LocalKVM without a console window. Extra options pass through, e.g.:  LocalKVM.bat --port 8766
setlocal
cd /d "%~dp0"
where pyw >nul 2>nul && ( start "" pyw -3 "%~dp0LocalKVM.pyw" %* & exit /b 0 )
where pythonw >nul 2>nul && ( start "" pythonw "%~dp0LocalKVM.pyw" %* & exit /b 0 )
where py >nul 2>nul && ( py -3 "%~dp0LocalKVM.pyw" %* & exit /b %errorlevel% )
echo LocalKVM needs Python 3.8 or newer: https://www.python.org/downloads/
echo Tick "Add python.exe to PATH" during setup, then start LocalKVM again.
pause
exit /b 1
