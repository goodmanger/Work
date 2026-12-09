"""자체 진단: 설치 상태와 핵심 기능(좌표변환·DXF·사진 EXIF·HEIC)을 이 PC에서 직접 시험한다.
실행: python -m app.selftest  (진단.bat 이 호출)
결과 화면을 캡처해 보내면 원인 파악에 사용한다."""
import platform
import sys
import tempfile
import traceback
from importlib import metadata
from pathlib import Path

PKGS = ["fastapi", "uvicorn", "python-multipart", "sqlalchemy", "ezdxf", "pyproj", "pillow",
        "pillow-heif", "httpx", "pygeomag", "numpy"]
results: list[tuple[str, bool, str]] = []


def check(name):
    def deco(fn):
        try:
            msg = fn() or ""
            results.append((name, True, msg))
        except Exception as e:  # 진단 목적: 모든 오류를 기록하고 계속 진행
            tb = traceback.format_exc().strip().splitlines()
            results.append((name, False, f"{e.__class__.__name__}: {e} | {tb[-3] if len(tb) > 2 else ''}"))
        return fn
    return deco


def main() -> int:
    print("=" * 64)
    print(" 현장조사 GIS 자체 진단")
    print("=" * 64)
    print(f" Python  : {sys.version.split()[0]} ({platform.system()} {platform.release()}, {platform.machine()})")
    print(f" 실행위치 : {Path(__file__).resolve().parents[2]}")
    for p in PKGS:
        try:
            v = metadata.version(p)
        except metadata.PackageNotFoundError:
            v = "설치 안 됨"
        print(f"   {p:18s} {v}")
    print("-" * 64)

    if sys.version_info < (3, 12):
        results.append(("Python 버전", False, "3.12 이상이 필요합니다. python.org 에서 3.12 이상 설치"))

    @check("설정 파일")
    def _():
        from .config import DATA_DIR, FRONTEND_DIST, SETTINGS_FILE, VWORLD_API_KEY
        notes = [f"데이터 {DATA_DIR}"]
        notes.append("settings.env 있음" if SETTINGS_FILE.exists() else "settings.env 없음(설치.bat 실행 필요)")
        notes.append("브이월드 키 설정됨" if VWORLD_API_KEY else "브이월드 키 없음")
        if not (FRONTEND_DIST / "index.html").exists():
            raise RuntimeError("화면 빌드 파일이 없습니다(설치.bat 실행 필요)")
        return ", ".join(notes)

    @check("좌표변환 (중부원점 정의값)")
    def _():
        from . import crs
        x, y = crs.from_wgs84("EPSG:5186", 127.0, 38.0)
        if abs(x - 200000) > 0.001 or abs(y - 600000) > 0.001:
            raise RuntimeError(f"결과 이상: {x}, {y}")
        return f"X={x:.3f} Y={y:.3f}"

    tmp = Path(tempfile.mkdtemp(prefix="fieldgis_diag_"))

    @check("DXF 변환")
    def _():
        import ezdxf
        from . import dxf_service
        doc = ezdxf.new("R2018")
        doc.header["$INSUNITS"] = 6
        msp = doc.modelspace()
        msp.add_lwpolyline([(128200, 505970, 0), (128300, 506000, -0.2), (128400, 506100, 0)],
                           format="xyb", dxfattribs={"layer": "중심선"})
        msp.add_text("진단 문자", dxfattribs={"layer": "문자", "height": 2}).set_placement((128210, 505975))
        doc.saveas(tmp / "진단.dxf")
        r = dxf_service.convert(tmp / "진단.dxf", tmp / "out", "EPSG:5187")
        return f"레이어 {len(r['layers'])}개, 경고 {len(r['warnings'])}건"

    @check("사진 EXIF·HEIC")
    def _():
        from fractions import Fraction
        from PIL import Image
        from . import photo_service
        img = Image.new("RGB", (400, 300), (80, 120, 80))
        ex = Image.Exif()
        ex.get_ifd(0x8769)[0x9003] = "2026:12:03 11:16:07"
        g = ex.get_ifd(0x8825)
        g[1], g[2] = "N", (Fraction(37), Fraction(9), Fraction(17))
        g[3], g[4] = "E", (Fraction(128), Fraction(11), Fraction(30))
        g[16], g[17] = "M", Fraction(2687, 10)
        img.save(tmp / "t.heic", "HEIF", exif=ex.tobytes())
        m = photo_service.process(tmp / "t.heic", tmp / "p.jpg", tmp / "s.jpg")
        if m["lat"] is None:
            raise RuntimeError("HEIC GPS 추출 실패")
        return f"위도 {m['lat']:.5f}, 진북방향 {m['direction_true']:.1f}°"

    @check("서버 모듈 로드")
    def _():
        from . import main as _m  # noqa: F401
        return "정상"

    @check("브이월드 연결")
    def _():
        from .config import VWORLD_API_KEY
        if not VWORLD_API_KEY:
            return "키 미설정 - 건너뜀"
        from .main import vworld_status
        st = vworld_status()
        if not st["ok"]:
            detail = "; ".join(f"{k} {v['status']} {v['detail'][:80]}" for k, v in st["layers"].items())
            raise RuntimeError(f"{st['message']} ({detail})")
        return "정상"

    width = max(len(n) for n, _, _ in results)
    fails = 0
    for name, ok, msg in results:
        fails += not ok
        print(f" {'[정상]' if ok else '[오류]'} {name.ljust(width)}  {msg}")
    print("=" * 64)
    print(" 모든 항목 정상" if not fails else f" 오류 {fails}건 - 이 화면을 캡처해 보내주십시오.")
    print("=" * 64)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
