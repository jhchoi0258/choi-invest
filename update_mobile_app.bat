@echo off
cd /d "%~dp0"
call run_python.bat mobile_exporter.py
echo.
echo 스마트폰용 웹앱 파일이 생성되었습니다:
echo   - 단일 파일: exports\mobile_dashboard.html
echo   - 클라우드 배포 폴더: docs\index.html
pause
