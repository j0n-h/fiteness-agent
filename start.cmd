@echo off
rem Start Fitness AI. Uses an NVIDIA GPU when available. "start.cmd cpu" forces CPU. See start.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
exit /b %errorlevel%
