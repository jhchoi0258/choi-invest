@echo off
cd /d "%~dp0"
echo Collecting data every day at 07:30 while this window stays open...
echo.
call "%~dp0run_python.bat" daily_collector.py --daily --hour 7 --minute 30
echo.
pause
