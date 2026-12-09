"""좌표변환. 모든 변환은 pyproj(EPSG 정의)로만 수행하며 임의 보정은 하지 않는다."""
from functools import lru_cache

from pyproj import Transformer

from .config import KOREA_BBOX, SUPPORTED_CRS


class CRSError(ValueError):
    pass


def check_crs(code: str) -> str:
    code = (code or "").upper().strip()
    if code not in SUPPORTED_CRS:
        raise CRSError(f"지원하지 않는 좌표계: {code}. 지원: {', '.join(SUPPORTED_CRS)}")
    return code


@lru_cache(maxsize=64)
def transformer(src: str, dst: str) -> Transformer:
    # always_xy=True : 입출력 순서를 (경도,위도) / (동향 X, 북향 Y)로 고정
    return Transformer.from_crs(src, dst, always_xy=True)


def to_wgs84(src: str, x: float, y: float) -> tuple[float, float]:
    if src == "EPSG:4326":
        return x, y
    return transformer(src, "EPSG:4326").transform(x, y)


def from_wgs84(dst: str, lon: float, lat: float) -> tuple[float, float]:
    if dst == "EPSG:4326":
        return lon, lat
    return transformer("EPSG:4326", dst).transform(lon, lat)


@lru_cache(maxsize=16)
def area_of_use(code: str) -> tuple[float, float, float, float] | None:
    from pyproj import CRS
    a = CRS.from_user_input(code).area_of_use
    return a.bounds if a else None


def in_area_of_use(code: str, lon: float, lat: float, margin: float = 1.0) -> bool:
    """좌표계 적용범위(EPSG area of use) ± margin(도) 내부 여부.
    TM 원점 도면은 경계 밖 1° 정도까지 실무 사용되므로 여유를 둔다."""
    b = area_of_use(code)
    if b is None:
        return True
    return b[0] - margin <= lon <= b[2] + margin and b[1] - margin <= lat <= b[3] + margin


def in_korea(lon: float, lat: float) -> bool:
    x0, y0, x1, y1 = KOREA_BBOX
    return x0 <= lon <= x1 and y0 <= lat <= y1
