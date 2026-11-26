@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto missing
if not exist "node_modules\firebase\package.json" goto missing
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
if errorlevel 1 goto failed
exit /b 0
:missing
echo Run setup.bat first to install LocalApps.
:failed
pause
exit /b 1
