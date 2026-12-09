"""접속 비밀번호 인증(1인 사용 단계).

- settings.env 의 FIELDGIS_PASSWORD 가 설정되어 있으면 /api 전체에 로그인이 필요하다.
  비어 있으면 인증 없이 동작한다(사무실 PC 단독 사용). 외부 서버에서는 반드시 설정한다.
- 로그인 성공 시 서명된 토큰을 HttpOnly 쿠키로 발급한다(기기별 1회 입력, 기본 180일 유지).
- 서명키 = 서버 비밀키 + 비밀번호. 비밀번호를 바꾸면 기존에 로그인된 모든 기기가 로그아웃된다.
- 로그인 실패가 반복되면 해당 IP를 일시 차단한다(무차별 대입 방지).
- 팀 사용 단계에서는 사용자 테이블 기반 인증으로 교체한다(쿠키·미들웨어 구조는 유지).
"""
import base64
import hashlib
import hmac
import os
import secrets
import time

from .config import DATA_DIR

COOKIE = "fieldgis_auth"
MAX_AGE = int(os.environ.get("FIELDGIS_SESSION_DAYS", "180")) * 86400
PASSWORD = os.environ.get("FIELDGIS_PASSWORD", "")

# 공개 경로: 로그인 화면·정적 파일·인증 API
PUBLIC_API = {"/api/auth/login", "/api/auth/status", "/api/auth/logout"}

FAIL_LIMIT = 5          # 연속 실패 허용 횟수
LOCK_SECONDS = 600      # 차단 시간
_fails: dict[str, list[float]] = {}


def enabled() -> bool:
    return bool(PASSWORD)


def _server_secret() -> bytes:
    """서버 비밀키: 환경변수 → data/secret.key(최초 자동 생성, 재시작 후에도 유지)."""
    env = os.environ.get("FIELDGIS_SECRET")
    if env:
        return env.encode()
    path = DATA_DIR / "secret.key"
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="ascii")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return path.read_text(encoding="ascii").strip().encode()


_SECRET = _server_secret()


def _key() -> bytes:
    return hashlib.sha256(_SECRET + b"|" + PASSWORD.encode()).digest()


def issue_token() -> str:
    exp = int(time.time()) + MAX_AGE
    payload = str(exp).encode()
    sig = hmac.new(_key(), payload, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=") + "." + \
        base64.urlsafe_b64encode(sig).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify_token(token: str | None) -> bool:
    if not enabled():
        return True
    if not token or "." not in token:
        return False
    try:
        p, s = token.split(".", 1)
        payload, sig = _b64d(p), _b64d(s)
        good = hmac.new(_key(), payload, hashlib.sha256).digest()
        return hmac.compare_digest(sig, good) and int(payload.decode()) > time.time()
    except (ValueError, UnicodeDecodeError):
        return False


def check_password(pw: str) -> bool:
    return enabled() and hmac.compare_digest(pw.encode(), PASSWORD.encode())


def locked_seconds(ip: str) -> int:
    now = time.time()
    recent = [t for t in _fails.get(ip, []) if now - t < LOCK_SECONDS]
    _fails[ip] = recent
    if len(recent) >= FAIL_LIMIT:
        return int(LOCK_SECONDS - (now - recent[0])) + 1
    return 0


def record_fail(ip: str) -> None:
    _fails.setdefault(ip, []).append(time.time())


def clear_fails(ip: str) -> None:
    _fails.pop(ip, None)
