@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"
set "UEBENCH_DATA_DIR=%LOCALAPPDATA%\ECQuota-Enterprise-Preview"
set "PREVIEW_PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PREVIEW_PY%" set "PREVIEW_PY=%CD%\..\.venv\Scripts\python.exe"
"%PREVIEW_PY%" -m uebench.main %*
if errorlevel 1 pause
