@echo off
rem Double-click to start Editroom in Docker. Options: see start.ps1 (e.g. start.bat -Media D:\Footage)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
if errorlevel 1 pause
