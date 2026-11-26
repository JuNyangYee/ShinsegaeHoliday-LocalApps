@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
if not errorlevel 1 exit /b 0
echo Setup failed. Check the message above, then run setup.bat again.
pause
exit /b 1
