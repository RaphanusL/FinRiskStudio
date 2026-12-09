@echo off
setlocal EnableExtensions
chcp 65001 >nul
title FinRisk Studio - 隔离试用环境 (data-trial)
cd /d "%~dp0"

for %%I in ("%~dp0..\data-trial") do set "TRIAL_DIR=%%~fI"
for %%I in ("%~dp0..\data\.env.local") do set "PROD_ENV=%%~fI"
set "FINRISK_DATA_DIR=%TRIAL_DIR%"

echo [FinRisk Studio] 正在准备隔离试用环境，正式数据库不会被读写...
echo [隔离目录] %TRIAL_DIR%

if exist ".venv\Scripts\python.exe" goto :check_frontend
echo [1/4] 未检测到虚拟环境，正在查找系统 Python...
set "SYS_PY="
where python >nul 2>nul && set "SYS_PY=python"
if not defined SYS_PY (
  where py >nul 2>nul && set "SYS_PY=py -3"
)
if not defined SYS_PY (
  echo [错误] 未检测到可用的 Python 环境。请先安装 Python 3.11 或以上版本并勾选添加到系统 PATH，然后重新双击本脚本。
  pause
  exit /b 1
)
echo [1/4] 正在创建本地虚拟环境并安装依赖，首次初始化可能需要数分钟...
%SYS_PY% -m venv .venv
if errorlevel 1 (
  echo [错误] 创建 Python 虚拟环境失败，请确认已安装 Python 3.11 或以上版本。
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install -e .
if errorlevel 1 (
  echo [错误] 后端依赖安装失败，请检查网络连接或 Python 环境后重试。
  pause
  exit /b 1
)

:check_frontend
if exist "frontend\dist\index.html" (
  echo [2/4] 已检测到前端静态资源，跳过构建。
  goto :prepare_trial
)
echo [2/4] 未检测到前端静态资源，尝试调用 npm 构建...
where npm.cmd >nul 2>nul
if errorlevel 1 (
  echo [错误] 缺少 frontend\dist\index.html 且未检测到 npm.cmd。请先安装 Node.js 20+ 并在 frontend 目录执行构建。
  pause
  exit /b 1
)
if not exist "frontend\node_modules" (
  call npm.cmd --prefix frontend ci
  if errorlevel 1 (
    echo [错误] 前端依赖安装失败。
    pause
    exit /b 1
  )
)
call npm.cmd --prefix frontend run build
if errorlevel 1 (
  echo [错误] 前端静态资源构建失败。
  pause
  exit /b 1
)

:prepare_trial
if not exist "%TRIAL_DIR%" mkdir "%TRIAL_DIR%"
if exist "%PROD_ENV%" (
  if not exist "%TRIAL_DIR%\.env.local" (
    copy /y "%PROD_ENV%" "%TRIAL_DIR%\.env.local" >nul
    if not errorlevel 1 (
      echo [3/4] 已只读复用模型连接参数 .env.local 至隔离试用目录，未接触正式数据库。
    )
  )
)
if exist "%TRIAL_DIR%\finrisk.db" (
  echo [3/4] 已检测到隔离试用数据库，跳过初始化。
  goto :launch_trial
)
echo [3/4] 正在初始化隔离试用数据库与只读法规知识包...
".venv\Scripts\python.exe" -X utf8 scripts\init_workspace.py
if errorlevel 1 (
  echo [错误] 隔离试用数据库初始化失败，请检查目录权限。
  pause
  exit /b 1
)

:launch_trial
echo [4/4] 正在端口 18765 启动隔离试用服务并自动打开浏览器...
".venv\Scripts\python.exe" -X utf8 -m backend.app.launcher --port 18765 %*
if errorlevel 1 (
  echo.
  echo [FinRisk Studio] 隔离试用服务异常退出，请查看上方日志信息。
  pause
  exit /b 1
)
endlocal
