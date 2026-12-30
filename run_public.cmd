@echo off
setlocal
cd /d "%~dp0"
python scripts\replay_injectdetx.py --fetch %*
set "status=%ERRORLEVEL%"
if not defined CI pause
exit /b %status%
