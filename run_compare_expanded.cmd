@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  python -B -X utf8 scripts\compare_expanded.py --example
) else (
  python -B -X utf8 scripts\compare_expanded.py %*
)
set "status=%ERRORLEVEL%"
if not defined CI pause
exit /b %status%
