@echo off
cd /d "%~dp0"
echo Refreshing news, disclosures, market data, and score history...
echo.
call "%~dp0run_python.bat" refresh_all.py
echo.
pause
