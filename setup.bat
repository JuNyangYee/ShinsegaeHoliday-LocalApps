@echo off
cd /d "%~dp0"
where node >nul 2>&1 || (echo Install Node.js 22.9 or newer. & exit /b 1)
if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>&1 && (py -3 -m venv .venv) || (python -m venv .venv)
)
if not exist ".venv\Scripts\python.exe" exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt || exit /b 1
call npm ci || exit /b 1
if not exist ".env" copy /y ".env.example" ".env" >nul
echo Setup complete. Install the BIXOLON driver from installers, then run run.bat.
