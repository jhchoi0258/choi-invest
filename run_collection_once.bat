@echo off
cd /d "%~dp0"
echo Collecting today's news and disclosures once...
echo.
call "%~dp0run_python.bat" daily_collector.py --once
echo.
pause
