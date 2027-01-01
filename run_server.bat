@echo off
setlocal
cd /d "%~dp0"

set "BUNDLED_PY=C:\Users\choij\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"

if not defined INVESTMENT_DASHBOARD_PORT set "INVESTMENT_DASHBOARD_PORT=8765"
echo Investment dashboard: http://127.0.0.1:%INVESTMENT_DASHBOARD_PORT%/
echo Keep this server window open while using the dashboard.
echo.

if exist "%BUNDLED_PY%" goto use_bundled

where py >nul 2>nul
if not errorlevel 1 goto use_py

where python >nul 2>nul
if not errorlevel 1 goto use_python

echo Python was not found. Please share this window with Codex.
pause
exit /b 1

:use_bundled
"%BUNDLED_PY%" app.py
goto server_ended

:use_py
py app.py
goto server_ended

:use_python
python app.py
goto server_ended

:server_ended
echo.
echo The dashboard server has stopped.
echo If an error appears above, please share this window with Codex.
pause
