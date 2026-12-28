@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0backend" || exit /b 1
set PYTHONUTF8=1
set PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
"..\.venv\Scripts\python.exe" -B -m pytest -p no:cacheprovider -v || exit /b 1
cd ..\frontend || exit /b 1
set "NODE_OPTIONS=--preserve-symlinks --preserve-symlinks-main"
set "npm_config_cache=%~dp0.npm-cache"
set "npm_config_update_notifier=false"
call npm.cmd run typecheck || exit /b 1
call npm.cmd run build || exit /b 1
"..\.venv\Scripts\python.exe" -B ..\scripts\e2e_smoke.py
