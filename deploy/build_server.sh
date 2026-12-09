#!/usr/bin/env bash
# 프로그램 패키지 설치 + 화면 빌드 (install_server.sh / update_server.sh 에서 호출)
set -euo pipefail
BASE=/opt/fieldgis
APP=$BASE/app
VENV=$BASE/venv
NODE_DIR=$BASE/node
SVC_USER=fieldgis

[[ $EUID -eq 0 ]] || { echo "sudo 로 실행하십시오." >&2; exit 1; }

if [[ ! -x "$VENV/bin/python" ]]; then
  python3 -m venv "$VENV"
  chown -R "$SVC_USER:$SVC_USER" "$VENV"
fi
sudo -u "$SVC_USER" "$VENV/bin/pip" install -q --upgrade pip
sudo -u "$SVC_USER" "$VENV/bin/pip" install -q -r "$APP/backend/requirements.txt"

cd "$APP/frontend"
sudo -u "$SVC_USER" env PATH="$NODE_DIR/bin:$PATH" npm ci --no-audit --no-fund
sudo -u "$SVC_USER" env PATH="$NODE_DIR/bin:$PATH" npm run build
echo "빌드 완료"
