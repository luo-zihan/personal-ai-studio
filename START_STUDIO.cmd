@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0backend" || exit /b 1
set PYTHONUTF8=1
"..\.venv\Scripts\python.exe" -B -m app
if errorlevel 1 pause
