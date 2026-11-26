@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -RegisterPrinter
if not errorlevel 1 exit /b 0
pause
exit /b 1
