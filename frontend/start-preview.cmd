@echo off
setlocal
cd /d "%~dp0"
where npm.cmd >nul 2>nul || (echo Node.js with npm is required. & pause & exit /b 1)
if not exist "node_modules\.bin\vite.cmd" (
  call npm.cmd ci || (pause & exit /b 1)
)
call npm.cmd run build || (pause & exit /b 1)
node scripts\local-preview.mjs %*
if errorlevel 1 pause
