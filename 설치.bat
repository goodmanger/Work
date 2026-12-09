@echo off
cd /d "%~dp0"
echo ============================================
echo  현장조사 GIS - 설치 (최초 1회, 업데이트 후)
echo ============================================
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (where python >nul 2>nul && set "PY=python")
if not defined PY (
  echo [오류] Python을 찾을 수 없습니다. python.org 에서 설치하고 "Add python.exe to PATH"를 체크하십시오.
  pause
  exit /b 1
)
%PY% -c "import sys; sys.exit(0 if sys.version_info>=(3,12) else 1)" || (
  echo [오류] Python 3.12 이상이 필요합니다. python.org 에서 최신 버전을 설치하십시오.
  %PY% --version
  pause
  exit /b 1
)

echo.
echo [1/3] Python 패키지 설치
%PY% -m pip install -r backend\requirements.txt || goto :err
echo.
echo [2/3] 화면 구성요소 설치
cd frontend
call npm install || goto :err
echo.
echo [3/3] 화면 빌드
call npm run build || goto :err
cd ..
if not exist settings.env (
  copy settings.example.env settings.env >nul
  echo settings.env 파일을 만들었습니다. 브이월드 인증키를 입력하십시오.
)
echo.
echo 설치 완료. 실행.bat 을 더블클릭하십시오.
pause
exit /b 0
:err
echo.
echo [오류] 설치 중 문제가 발생했습니다. 이 창을 캡처해 보내주십시오.
pause
exit /b 1
