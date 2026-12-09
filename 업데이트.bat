@echo off
cd /d "%~dp0"
echo 최신 버전 내려받기...
git pull || (
  echo [오류] git pull 실패. 이 창을 캡처해 보내주십시오.
  pause
  exit /b 1
)
call "%~dp0설치.bat"
