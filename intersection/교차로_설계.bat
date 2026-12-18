@echo off
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (where python >nul 2>nul && set "PY=python")
if not defined PY (
  echo [오류] Python을 찾을 수 없습니다. 교차로_설치.bat 을 먼저 실행하십시오.
  pause
  exit /b 1
)
if "%~1"=="" (
  echo 설계조건 YAML 파일을 이 파일 위에 끌어다 놓으십시오. 지금은 예제 2개를 실행합니다.
  %PY% -m intsec examples\4지_도시부.yaml examples\3지_사각_지방부.yaml
) else (
  %PY% -m intsec %*
)
echo.
echo 결과는 output 폴더에 있습니다. DXF는 AutoCAD에서, 검토서는 엑셀에서 여십시오.
start "" "%~dp0output"
pause
