@echo off
cd /d "%~dp0"
echo Creating weekly investment direction report...
echo.
call "%~dp0run_python.bat" weekly_report.py
echo.
pause
