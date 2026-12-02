@echo off
setlocal
rem Let Windows PowerShell locate its own system modules, including Get-FileHash.
set "PSModulePath="
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dpn0.ps1" -Launch
exit /b %ERRORLEVEL%
