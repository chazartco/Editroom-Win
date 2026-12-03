@echo off
rem Editroom without Docker (after scripts\install.ps1): starts the server and opens an app window.
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe (
  echo First run scripts\install.ps1
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m server %*
if errorlevel 1 pause
