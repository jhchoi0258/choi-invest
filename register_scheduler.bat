@echo off
cd /d "%~dp0"
echo Registering Windows Task Scheduler job. Default time: 07:30
echo.
call "%~dp0run_python.bat" -c "from scheduler_manager import register_daily_task; print(register_daily_task('07:30'))"
echo.
pause
