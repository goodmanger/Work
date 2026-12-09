#!/usr/bin/env bash
# =============================================================================
# 현장조사 GIS - 서버 설치 스크립트 (Ubuntu 22.04 / 24.04, x86_64·ARM64)
#
# 대상: 오라클 클라우드 상시 무료 서버 등 국내 리전 리눅스 서버
# 실행: sudo bash install_server.sh
# 설치 내용
#   - 프로그램: /opt/fieldgis/app (GitHub 저장소, 배포키 읽기 전용)
#   - 데이터  : /opt/fieldgis/data (DB, 원본 사진·DXF) ※ 업데이트해도 유지
#   - 서비스  : fieldgis (systemd, 서버 재부팅 시 자동 실행)
#   - HTTPS   : Caddy + Let's Encrypt 무료 인증서 (DuckDNS 무료 도메인)
# 다시 실행해도 안전합니다(이미 설치된 항목은 건너뛰거나 갱신).
# =============================================================================
set -euo pipefail

REPO_SSH="git@github.com:goodmanger/Work.git"
BRANCH="${FIELDGIS_BRANCH:-claude/tender-heisenberg-m03yxt}"
BASE=/opt/fieldgis
APP=$BASE/app
DATA=$BASE/data
VENV=$BASE/venv
NODE_DIR=$BASE/node
SVC_USER=fieldgis

say()  { printf '\n\033[1;36m[%s]\033[0m %s\n' "$1" "$2"; }
fail() { printf '\n\033[1;31m[오류]\033[0m %s\n' "$1" >&2; exit 1; }

[[ $EUID -eq 0 ]] || fail "sudo bash install_server.sh 로 실행하십시오."
. /etc/os-release
[[ "${ID:-}" == "ubuntu" ]] || fail "Ubuntu 전용 스크립트입니다(현재: ${PRETTY_NAME:-알 수 없음})."
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' \
  || fail "Python 3.12 이상 필요 → Ubuntu 24.04 이미지로 서버를 만드십시오(현재: ${PRETTY_NAME:-})."

# ----------------------------------------------------------------------------- 입력
ask() {  # ask 변수명 "질문" [기본값] [secret]
  local __var=$1 __q=$2 __def=${3:-} __secret=${4:-} __ans
  if [[ -n "${!__var:-}" ]]; then return; fi
  while true; do
    if [[ -n "$__secret" ]]; then read -r -s -p "$__q: " __ans; echo; else read -r -p "$__q${__def:+ [$__def]}: " __ans; fi
    __ans=${__ans:-$__def}
    [[ -n "$__ans" ]] && break
    echo "  값을 입력하십시오."
  done
  printf -v "$__var" '%s' "$__ans"
}

say "1/9" "설정값 입력 (Enter = 기본값)"
ask DUCK_SUB   "DuckDNS 도메인 이름 (예: jecheongis → jecheongis.duckdns.org)"
DUCK_SUB=${DUCK_SUB%.duckdns.org}
[[ "$DUCK_SUB" =~ ^[a-z0-9-]+$ ]] || fail "도메인 이름은 영문 소문자·숫자·하이픈만 가능합니다."
ask DUCK_TOKEN "DuckDNS 토큰 (duckdns.org 로그인 화면의 token)"
ask VW_KEY     "브이월드 인증키 (없으면 none)" "none"
[[ "$VW_KEY" == "none" ]] && VW_KEY=""
if [[ -z "${APP_PASSWORD:-}" ]]; then
  while true; do
    read -r -s -p "접속 비밀번호 (8자 이상): " APP_PASSWORD; echo
    read -r -s -p "접속 비밀번호 확인: " P2; echo
    [[ "$APP_PASSWORD" == "$P2" && ${#APP_PASSWORD} -ge 8 ]] && break
    echo "  비밀번호가 일치하지 않거나 8자 미만입니다."
  done
fi
DOMAIN="$DUCK_SUB.duckdns.org"

# ----------------------------------------------------------------------------- 패키지
say "2/9" "기본 패키지 설치"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3 python3-venv python3-pip git curl ca-certificates xz-utils \
  debian-keyring debian-archive-keyring apt-transport-https gnupg iptables-persistent

# ----------------------------------------------------------------------------- DuckDNS
say "3/9" "DuckDNS 도메인을 이 서버 IP로 연결"
DUCK_RES=$(curl -fsS "https://www.duckdns.org/update?domains=${DUCK_SUB}&token=${DUCK_TOKEN}&ip=" || true)
[[ "$DUCK_RES" == "OK" ]] || fail "DuckDNS 갱신 실패(응답: ${DUCK_RES:-없음}). 도메인 이름과 토큰을 확인하십시오."
install -d -m 700 /etc/fieldgis
printf 'DUCK_SUB=%s\nDUCK_TOKEN=%s\n' "$DUCK_SUB" "$DUCK_TOKEN" > /etc/fieldgis/duckdns.env
chmod 600 /etc/fieldgis/duckdns.env
cat > /etc/cron.d/fieldgis-duckdns <<'EOF'
# 5분마다 DuckDNS IP 갱신 (서버 IP가 바뀌어도 주소 유지)
*/5 * * * * root . /etc/fieldgis/duckdns.env && curl -fsS "https://www.duckdns.org/update?domains=$DUCK_SUB&token=$DUCK_TOKEN&ip=" >/dev/null 2>&1
EOF
echo "  $DOMAIN → OK"

# ----------------------------------------------------------------------------- Node.js
say "4/9" "Node.js 22 LTS 설치 (화면 빌드용)"
case "$(uname -m)" in
  x86_64) NARCH=x64 ;; aarch64|arm64) NARCH=arm64 ;; *) fail "지원하지 않는 CPU: $(uname -m)" ;;
esac
if ! "$NODE_DIR/bin/node" --version 2>/dev/null | grep -q '^v22\.'; then
  TMP=$(mktemp -d)
  curl -fsSL https://nodejs.org/dist/latest-v22.x/SHASUMS256.txt -o "$TMP/SHASUMS256.txt"
  NFILE=$(grep -o "node-v22\.[0-9.]*-linux-${NARCH}\.tar\.xz" "$TMP/SHASUMS256.txt" | head -1)
  [[ -n "$NFILE" ]] || fail "Node.js 파일 목록을 확인할 수 없습니다."
  curl -fsSL "https://nodejs.org/dist/latest-v22.x/$NFILE" -o "$TMP/$NFILE"
  (cd "$TMP" && grep " $NFILE\$" SHASUMS256.txt | sha256sum -c -) || fail "Node.js 파일 검증(SHA256) 실패"
  rm -rf "$NODE_DIR" && mkdir -p "$NODE_DIR"
  tar -xJf "$TMP/$NFILE" -C "$NODE_DIR" --strip-components=1
  rm -rf "$TMP"
fi
echo "  $("$NODE_DIR/bin/node" --version)"

# ----------------------------------------------------------------------------- 사용자·배포키
say "5/9" "서비스 계정과 GitHub 배포키(읽기 전용) 준비"
id "$SVC_USER" &>/dev/null || useradd --system --create-home --home-dir /home/$SVC_USER --shell /usr/sbin/nologin "$SVC_USER"
install -d -o "$SVC_USER" -g "$SVC_USER" -m 755 "$BASE"
install -d -o "$SVC_USER" -g "$SVC_USER" -m 750 "$DATA"
SSH_DIR=/home/$SVC_USER/.ssh
install -d -o "$SVC_USER" -g "$SVC_USER" -m 700 "$SSH_DIR"
if [[ ! -f "$SSH_DIR/id_ed25519" ]]; then
  sudo -u "$SVC_USER" ssh-keygen -t ed25519 -N "" -C "fieldgis-server-$DUCK_SUB" -f "$SSH_DIR/id_ed25519" >/dev/null
fi
# GitHub 호스트키: 공식 API(HTTPS)에서 받아 고정(중간자 공격 방지)
curl -fsSL https://api.github.com/meta | python3 -c \
  'import json,sys; [print("github.com", k) for k in json.load(sys.stdin)["ssh_keys"]]' > "$SSH_DIR/known_hosts"
chown "$SVC_USER:$SVC_USER" "$SSH_DIR/known_hosts"

if [[ ! -d "$APP/.git" ]]; then
  echo
  echo "=================== 아래 한 줄을 GitHub에 등록하십시오 ==================="
  cat "$SSH_DIR/id_ed25519.pub"
  echo "=========================================================================="
  echo " GitHub → goodmanger/Work 저장소 → Settings → Deploy keys → Add deploy key"
  echo " Title: fieldgis-server / Key: 위 한 줄 붙여넣기 / Allow write access: 체크하지 않음"
  echo
  until sudo -u "$SVC_USER" git ls-remote "$REPO_SSH" &>/dev/null; do
    read -r -p "등록을 마쳤으면 Enter (저장소 접근을 다시 확인합니다)..." _
  done
  sudo -u "$SVC_USER" git clone -b "$BRANCH" "$REPO_SSH" "$APP"
fi

# ----------------------------------------------------------------------------- 설정 파일
say "6/9" "설정 파일 작성 (settings.env, 관리자만 읽기)"
{
  echo "# 서버 설정 - install_server.sh 가 작성. 변경 후: sudo systemctl restart fieldgis"
  printf 'VWORLD_API_KEY=%s\n' "$VW_KEY"
  printf 'VWORLD_DOMAIN=https://%s\n' "$DOMAIN"
  printf 'FIELDGIS_PASSWORD=%s\n' "$APP_PASSWORD"
} > "$APP/settings.env"
chown "$SVC_USER:$SVC_USER" "$APP/settings.env"
chmod 600 "$APP/settings.env"

# ----------------------------------------------------------------------------- 빌드
say "7/9" "프로그램 설치·빌드 (수 분 소요)"
bash "$APP/deploy/build_server.sh"

# ----------------------------------------------------------------------------- systemd
say "8/9" "자동 실행 서비스 등록"
cat > /etc/systemd/system/fieldgis.service <<EOF
[Unit]
Description=FieldGIS (현장조사 GIS)
After=network-online.target
Wants=network-online.target

[Service]
User=$SVC_USER
Group=$SVC_USER
WorkingDirectory=$APP/backend
Environment=FIELDGIS_DATA_DIR=$DATA
ExecStart=$VENV/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1
Restart=always
RestartSec=3
NoNewPrivileges=true
ProtectSystem=full
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable fieldgis >/dev/null
systemctl restart fieldgis

# ----------------------------------------------------------------------------- HTTPS·방화벽
say "9/9" "HTTPS(Caddy) 및 방화벽 설정"
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -y && apt-get install -y caddy
fi
cat > /etc/caddy/Caddyfile <<EOF
$DOMAIN {
	encode gzip
	reverse_proxy 127.0.0.1:8000
	header {
		Strict-Transport-Security "max-age=31536000"
		X-Content-Type-Options nosniff
	}
}
EOF
systemctl enable caddy >/dev/null
systemctl reload caddy 2>/dev/null || systemctl restart caddy

# 오라클 Ubuntu 이미지는 iptables 에 REJECT 규칙이 있어 80/443 허용을 그 앞에 넣어야 함
for PORT in 80 443; do
  if ! iptables -C INPUT -p tcp -m state --state NEW --dport "$PORT" -j ACCEPT 2>/dev/null; then
    POS=$(iptables -L INPUT --line-numbers -n | awk '$2=="REJECT"{print $1; exit}')
    if [[ -n "$POS" ]]; then
      iptables -I INPUT "$POS" -p tcp -m state --state NEW --dport "$PORT" -j ACCEPT
    else
      iptables -A INPUT -p tcp -m state --state NEW --dport "$PORT" -j ACCEPT
    fi
  fi
done
netfilter-persistent save >/dev/null 2>&1 || true

# ----------------------------------------------------------------------------- 확인
sleep 3
if curl -fsS http://127.0.0.1:8000/api/auth/status >/dev/null; then
  APP_OK="정상"
else
  APP_OK="오류 - sudo journalctl -u fieldgis -n 50 결과를 보내주십시오"
fi
cat <<EOF

=============================================================================
 설치 완료
   접속 주소 : https://$DOMAIN
   프로그램  : $APP_OK
   데이터    : $DATA

 ※ 처음 접속 시 인증서 발급에 1~2분 걸릴 수 있습니다.
 ※ 접속이 안 되면 오라클 콘솔에서 80, 443 포트 허용(보안 목록)을 확인하십시오.
 ※ 업데이트: sudo bash $APP/deploy/update_server.sh
=============================================================================
EOF
