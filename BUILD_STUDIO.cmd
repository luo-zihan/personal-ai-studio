@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
set "PIP_CONFIG_FILE=NUL"
if not exist ".tmp" mkdir ".tmp"
set "TMP=%CD%\.tmp"
set "TEMP=%TMP%"
".venv\Scripts\python.exe" -I -B -m pip --isolated --disable-pip-version-check install --no-cache-dir --only-binary=:all: --index-url https://pypi.org/simple -r requirements.lock.txt || exit /b 1
cd frontend || exit /b 1
set "NODE_OPTIONS=--preserve-symlinks --preserve-symlinks-main"
set "npm_config_update_notifier=false"
call npm.cmd ci --ignore-scripts --engine-strict --registry=https://registry.npmjs.org --cache=..\.npm-cache || exit /b 1
call npm.cmd run typecheck || exit /b 1
call npm.cmd run build
