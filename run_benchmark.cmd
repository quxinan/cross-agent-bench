@echo off
setlocal
cd /d "%~dp0"
python scripts\benchmark.py %*
set "status=%ERRORLEVEL%"
if not defined CI pause
exit /b %status%
