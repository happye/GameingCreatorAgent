@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0cloud-vision.ps1" -Configure
pause
