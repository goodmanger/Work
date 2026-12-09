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

cd backend
%PY% -m app.selftest
echo.
echo 결과 화면을 캡처해 보내주시면 됩니다.
pause
