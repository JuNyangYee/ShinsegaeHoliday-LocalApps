@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto setup
if not exist "node_modules\firebase\package.json" goto setup
goto start
:setup
call "%~dp0setup.bat" || goto failed
:start
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
if errorlevel 1 goto failed
exit /b 0
:failed
pause
exit /b 1
