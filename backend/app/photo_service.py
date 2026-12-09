"""현장사진 EXIF 추출 및 미리보기 생성.

처리 순서(명세서 6-2): EXIF를 원본에서 먼저 추출한 뒤 미리보기를 만든다.
원본 파일(JPG/HEIC)은 변경하지 않는다.
"""
import hashlib
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()

ALLOWED_EXT = {".jpg", ".jpeg", ".heic", ".heif"}
PREVIEW_MAX = 1600
THUMB_MAX = 320

TAG_EXIF_IFD = 0x8769
TAG_GPS_IFD = 0x8825
TAG_MAKE, TAG_MODEL, TAG_DATETIME = 0x010F, 0x0110, 0x0132
TAG_DT_ORIGINAL, TAG_OFFSET_ORIGINAL = 0x9003, 0x9011
GPS_LAT_REF, GPS_LAT, GPS_LON_REF, GPS_LON = 1, 2, 3, 4
GPS_ALT_REF, GPS_ALT = 5, 6
GPS_DIR_REF, GPS_DIR = 16, 17
GPS_H_ERROR = 31  # GPSHPositioningError (m)


class PhotoError(ValueError):
    pass


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _f(v) -> float:
    return float(v)


def _dms(v) -> float:
    d, m, s = (_f(x) for x in v)
    return d + m / 60.0 + s / 3600.0


def _txt(v) -> str:
    if isinstance(v, bytes):
        v = v.decode("ascii", "ignore")
    return str(v).strip("\x00 ").strip()


def extract_exif(img: Image.Image) -> dict:
    exif = img.getexif()
    out: dict = {"lon": None, "lat": None, "altitude": None, "taken_at": None,
                 "direction": None, "direction_ref": None, "camera": "", "gps_error": None}
    if not exif:
        return out
    ex = exif.get_ifd(TAG_EXIF_IFD)
    dt = ex.get(TAG_DT_ORIGINAL) or exif.get(TAG_DATETIME)
    if dt:
        s = _txt(dt)
        # EXIF "YYYY:MM:DD HH:MM:SS" → ISO 형식
        if len(s) >= 19 and s[4] == ":" and s[7] == ":":
            s = s[:4] + "-" + s[5:7] + "-" + s[8:10] + "T" + s[11:19]
        off = ex.get(TAG_OFFSET_ORIGINAL)
        out["taken_at"] = s + (_txt(off) if off else "")
    out["camera"] = " ".join(x for x in (_txt(exif.get(TAG_MAKE, "")), _txt(exif.get(TAG_MODEL, ""))) if x)

    gps = exif.get_ifd(TAG_GPS_IFD)
    try:
        if GPS_LAT in gps and GPS_LON in gps:
            lat = _dms(gps[GPS_LAT])
            lon = _dms(gps[GPS_LON])
            if _txt(gps.get(GPS_LAT_REF, "N")).upper() == "S":
                lat = -lat
            if _txt(gps.get(GPS_LON_REF, "E")).upper() == "W":
                lon = -lon
            # 0,0 또는 범위 밖 값은 GPS 미수신으로 처리
            if not (lat == 0 and lon == 0) and -90 <= lat <= 90 and -180 <= lon <= 180:
                out["lat"], out["lon"] = lat, lon
        if GPS_ALT in gps:
            alt = _f(gps[GPS_ALT])
            ref = gps.get(GPS_ALT_REF, 0)
            if isinstance(ref, bytes):
                ref = ref[0] if ref else 0
            out["altitude"] = -alt if ref == 1 else alt
        if GPS_DIR in gps:
            out["direction"] = _f(gps[GPS_DIR]) % 360
            out["direction_ref"] = (_txt(gps.get(GPS_DIR_REF, "T")) or "T").upper()[:1]
        if GPS_H_ERROR in gps:
            out["gps_error"] = _f(gps[GPS_H_ERROR])
    except (TypeError, ValueError, ZeroDivisionError):
        pass  # 손상된 GPS 태그는 무시하고 GPS 없음으로 분류
    return out


def _decimal_year(taken_at: str | None) -> float:
    from datetime import date, datetime
    d = None
    if taken_at:
        try:
            d = datetime.fromisoformat(taken_at[:19]).date()
        except ValueError:
            d = None
    d = d or date.today()
    start = date(d.year, 1, 1)
    days = (date(d.year + 1, 1, 1) - start).days
    return d.year + (d - start).days / days


@lru_cache(maxsize=1)
def _geomag():
    from pygeomag import GeoMag
    return GeoMag(coefficients_file="wmm/WMM_2025.COF")


def declination(lat: float, lon: float, alt_m: float | None, taken_at: str | None) -> float | None:
    """자기편각(도, 동편 +, 서편 −). 국제 지자기 모델 WMM2025(NOAA/BGS, 유효기간 2025~2030).
    진북 방위 = 자북 방위 + 편각. 모델 유효기간 밖이거나 계산 실패 시 None."""
    try:
        t = _decimal_year(taken_at)
        if not 2025.0 <= t < 2030.0:
            return None
        return float(_geomag().calculate(glat=lat, glon=lon, alt=(alt_m or 0) / 1000.0, time=t).d)
    except Exception:
        return None


def apply_true_north(meta: dict) -> None:
    meta["direction_true"] = None
    meta["declination"] = None
    if meta.get("direction") is None:
        return
    if meta.get("direction_ref") == "M":
        if meta.get("lat") is None:
            return  # 위치 없으면 편각 계산 불가 → 진북 방위 미산출
        d = declination(meta["lat"], meta["lon"], meta.get("altitude"), meta.get("taken_at"))
        if d is None:
            return
        meta["declination"] = d
        meta["direction_true"] = (meta["direction"] + d) % 360
    else:
        meta["direction_true"] = meta["direction"]


def process(original: Path, preview: Path, thumb: Path) -> dict:
    try:
        img = Image.open(original)
    except Exception as e:
        raise PhotoError(f"이미지를 열 수 없습니다: {e}") from e
    with img:
        meta = extract_exif(img)  # 변환 전 추출
        apply_true_north(meta)
        view = ImageOps.exif_transpose(img).convert("RGB")
    meta["width"], meta["height"] = view.size
    p = view.copy()
    p.thumbnail((PREVIEW_MAX, PREVIEW_MAX))
    p.save(preview, "JPEG", quality=85)
    view.thumbnail((THUMB_MAX, THUMB_MAX))
    view.save(thumb, "JPEG", quality=80)
    return meta
