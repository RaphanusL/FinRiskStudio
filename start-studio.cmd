@echo off
setlocal EnableExtensions
chcp 65001 >nul
title FinRisk Studio
cd /d "%~dp0"

echo [FinRisk Studio] 正在执行本地运行环境自检...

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
  goto :check_db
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

:check_db
set "DATA_DIR=%FINRISK_DATA_DIR%"
if not defined DATA_DIR (
  for %%I in ("%~dp0..\data") do set "DATA_DIR=%%~fI"
)
if exist "%DATA_DIR%\finrisk.db" (
  echo [3/4] 已检测到本地私有数据库，跳过初始化。
  goto :launch
)
echo [3/4] 正在初始化仓库外私有数据目录与只读法规知识包...
".venv\Scripts\python.exe" -X utf8 scripts\init_workspace.py
if errorlevel 1 (
  echo [错误] 本地私有数据库初始化失败，请检查数据目录权限与路径配置。
  pause
  exit /b 1
)

:launch
echo [4/4] 正在启动 FinRisk Studio 本地服务并自动打开浏览器...
".venv\Scripts\python.exe" -X utf8 -m backend.app.launcher %*
if errorlevel 1 (
  echo.
  echo [FinRisk Studio] 服务异常退出，请查看上方日志信息。
  pause
  exit /b 1
)
endlocal
