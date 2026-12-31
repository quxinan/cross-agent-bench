@echo off
setlocal
python -B -X utf8 "%~dp0scripts\verify_hermes.py" %*
set "status=%ERRORLEVEL%"
if not defined CI pause
exit /b %status%
