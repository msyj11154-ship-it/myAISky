@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PY=py"
where py >nul 2>nul || set "PY=python"

echo myAISky 서버를 시작합니다. 종료하려면 Ctrl+C 를 누르세요.
echo 브라우저: http://127.0.0.1:8000/   날씨 API: http://127.0.0.1:8000/api/weather

%PY% -m uvicorn backend.main:app --reload
if errorlevel 1 pause
