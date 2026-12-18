@echo off
cd /d "%~dp0"
echo ============================================
echo  교차로 자동설계 - 설치 (최초 1회, 업데이트 후)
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
  echo [오류] Python 3.12 이상이 필요합니다.
  %PY% --version
  pause
  exit /b 1
)
%PY% -m pip install -r requirements.txt || goto :err
echo.
echo [확인] 자체 시험 실행
%PY% -m pytest -q || goto :err
echo.
echo 설치 완료. 설계조건 YAML 파일을 "교차로_설계.bat" 위에 끌어다 놓으면 실행됩니다.
pause
exit /b 0
:err
echo.
echo [오류] 설치 중 문제가 발생했습니다. 이 창을 캡처해 보내주십시오.
pause
exit /b 1
