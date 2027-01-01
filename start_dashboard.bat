@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_dashboard.ps1"
if errorlevel 1 (
  echo.
  echo Dashboard startup failed. Please share this window with Codex.
  pause
  exit /b 1
)
exit /b 0
