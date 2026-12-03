@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [FinRisk Studio] Missing .venv\Scripts\python.exe
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -m backend.app.launcher %*
if errorlevel 1 pause
