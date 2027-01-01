@echo off
cd /d "%~dp0"
echo Removing Windows Task Scheduler job...
echo.
call "%~dp0run_python.bat" -c "from scheduler_manager import unregister_daily_task; print(unregister_daily_task())"
echo.
pause
