@echo off
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (where python >nul 2>nul && set "PY=python")
if not defined PY (
  echo [오류] Python을 찾을 수 없습니다. python.org 에서 설치하고 "Add python.exe to PATH"를 체크하십시오.
  pause
  exit /b 1
)

if not exist frontend\dist\index.html (
  echo [안내] 아직 설치되지 않았습니다. 설치.bat 을 먼저 실행하십시오.
  pause
  exit /b 1
)
echo ============================================
echo  현장조사 GIS 실행 중
echo  브라우저 주소: http://localhost:8000
echo  종료하려면 이 창을 닫으십시오.
echo ============================================
start "" cmd /c "timeout /t 4 >nul & start http://localhost:8000"
cd backend
%PY% -m uvicorn app.main:app --host 127.0.0.1 --port 8000
echo.
echo [안내] 서버가 종료되었습니다. 오류 메시지가 있으면 캡처해 보내주십시오.
pause
