@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-sakamichimsg.ps1"
if errorlevel 1 pause
exit /b %errorlevel%
