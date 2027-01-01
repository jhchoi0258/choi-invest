@echo off
cd /d "%~dp0"

set "BUNDLED_PY=C:\Users\choij\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"

if exist "%BUNDLED_PY%" goto use_bundled

where py >nul 2>nul
if not errorlevel 1 goto use_py

where python >nul 2>nul
if not errorlevel 1 goto use_python

echo Python was not found.
exit /b 1

:use_bundled
"%BUNDLED_PY%" %*
exit /b %errorlevel%

:use_py
py %*
exit /b %errorlevel%

:use_python
python %*
exit /b %errorlevel%
