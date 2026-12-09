#!/usr/bin/env bash
# 서버 프로그램 업데이트: 최신 코드 받기 → 빌드 → 재시작. 데이터(/opt/fieldgis/data)는 그대로 유지.
# 실행: sudo bash /opt/fieldgis/app/deploy/update_server.sh
set -euo pipefail
APP=/opt/fieldgis/app
SVC_USER=fieldgis
[[ $EUID -eq 0 ]] || { echo "sudo 로 실행하십시오." >&2; exit 1; }

echo "[1/3] 최신 코드 받기"
sudo -u "$SVC_USER" git -C "$APP" pull --ff-only
echo "[2/3] 빌드"
bash "$APP/deploy/build_server.sh"
echo "[3/3] 재시작"
systemctl restart fieldgis
sleep 3
if curl -fsS http://127.0.0.1:8000/api/auth/status >/dev/null; then
  echo "업데이트 완료 - 정상 실행 중"
else
  echo "재시작 후 응답 없음. sudo journalctl -u fieldgis -n 50 결과를 보내주십시오." >&2
  exit 1
fi
