@echo off
cd /d "%~dp0"
call "%~dp0setup.bat" || goto failed
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -RegisterStartup
if errorlevel 1 goto failed
echo LocalApps will start at your next Windows sign-in.
pause
exit /b 0
:failed
echo Startup setup failed. Check the message above.
pause
exit /b 1
