"""비밀번호 설정 시 인증 동작 검증(별도 프로세스 환경)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

CODE = r'''
import os
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app)
assert c.get("/api/auth/status").json() == {"required": True, "authenticated": False}
assert c.get("/api/projects").status_code == 401
assert c.get("/api/tiles/vworld/Satellite/1/1/1").status_code == 401   # 인증키 무단 사용 차단
assert c.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
r = c.post("/api/auth/login", json={"password": "현장2026!"})
assert r.status_code == 200 and "fieldgis_auth" in r.cookies
assert c.get("/api/projects").status_code == 200
assert c.get("/api/auth/status").json()["authenticated"] is True
# 위조 토큰 거부
c2 = TestClient(app); c2.cookies.set("fieldgis_auth", "MTk5OTk5OTk5OQ.AAAA")
assert c2.get("/api/projects").status_code == 401
# 로그아웃
c.post("/api/auth/logout"); c.cookies.clear()
assert c.get("/api/projects").status_code == 401
# 연속 실패 차단
c3 = TestClient(app)
for _ in range(5):
    c3.post("/api/auth/login", json={"password": "x"})
assert c3.post("/api/auth/login", json={"password": "현장2026!"}).status_code == 429
print("OK")
'''


def test_auth_flow():
    tmp = tempfile.mkdtemp()
    env = {**os.environ, "FIELDGIS_DATA_DIR": tmp, "FIELDGIS_PASSWORD": "현장2026!", "VWORLD_API_KEY": "x"}
    r = subprocess.run([sys.executable, "-c", CODE], cwd=Path(__file__).parents[1], env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0 and "OK" in r.stdout, r.stderr[-2000:]
