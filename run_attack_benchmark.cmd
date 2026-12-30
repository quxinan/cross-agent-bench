@echo off
setlocal
cd /d "%~dp0"
python scripts\attack_benchmark.py %*
set "status=%ERRORLEVEL%"
if not defined CI pause
exit /b %status%
