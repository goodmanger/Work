"""환경설정. 외부 API 인증키는 서버 환경변수로만 관리한다(클라이언트에 노출하지 않음)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
SETTINGS_FILE = BASE_DIR / "settings.env"


def _load_settings(path: Path) -> None:
    """settings.env (KEY=VALUE) 를 환경변수로 로드. 이미 설정된 환경변수가 우선한다.
    메모장 저장 형식(UTF-8 BOM, CP949) 모두 허용."""
    if not path.exists():
        return
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_settings(SETTINGS_FILE)
DATA_DIR = Path(os.environ.get("FIELDGIS_DATA_DIR", BASE_DIR / "data")).resolve()
DB_URL = os.environ.get("FIELDGIS_DB_URL", f"sqlite:///{DATA_DIR / 'fieldgis.db'}")

VWORLD_API_KEY = os.environ.get("VWORLD_API_KEY", "").strip()
# 브이월드 인증키 발급 시 등록한 서비스 URL(도메인). 서버 프록시 호출 시 Referer로 사용.
VWORLD_DOMAIN = os.environ.get("VWORLD_DOMAIN", "").strip()

FRONTEND_DIST = BASE_DIR / "frontend" / "dist"

# 지원 좌표계: 명세서 5-4 우선 지원 + 서부/동해 원점(국내 실무 사용분)
SUPPORTED_CRS = {
    "EPSG:5186": "GRS80 중부원점 (KGD2002 Central Belt 2010)",
    "EPSG:5187": "GRS80 동부원점 (KGD2002 East Belt 2010)",
    "EPSG:5185": "GRS80 서부원점 (KGD2002 West Belt 2010)",
    "EPSG:5188": "GRS80 동해원점 (KGD2002 East Sea Belt 2010)",
    "EPSG:5179": "UTM-K (KGD2002 Unified CS)",
    "EPSG:4326": "WGS84 경위도",
    "EPSG:3857": "Web Mercator",
}

# 국내 영역 판정(좌표계 오지정 검출용). 경도 124~132, 위도 33~39 부근
KOREA_BBOX = (124.0, 32.8, 132.0, 39.0)

DATA_DIR.mkdir(parents=True, exist_ok=True)
