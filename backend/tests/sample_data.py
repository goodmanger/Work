"""검증용 샘플 생성: EPSG:5186 좌표 DXF, GPS 포함 JPG/HEIC, GPS 없는 JPG.
실행: python -m tests.sample_data <출력폴더>"""
import sys
from fractions import Fraction
from pathlib import Path

import ezdxf
from PIL import Image
from pillow_heif import register_heif_opener

from app import crs as crsmod

register_heif_opener()

# 기준: 중부원점(경도 127°, 위도 38°) = EPSG:5186 (X=200000, Y=600000)
ORIGIN = (200000.0, 600000.0)


def make_dxf(path: Path, swap_xy: bool = False) -> dict:
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()
    for name, color in (("C-ALIGN", 1), ("C-ROAD-EDGE", 3), ("C-STRUC", 5), ("C-TEXT", 2)):
        doc.layers.add(name, color=color)
    x0, y0 = ORIGIN

    def P(x, y):
        return (y0 + y, x0 + x) if swap_xy else (x0 + x, y0 + y)

    # 중심선: 직선 200 m + R=100 우측 90° 곡선(벌지) + 직선 100 m
    # LWPOLYLINE 벌지 = tan(θ/4), 시계방향(우회전)은 음수
    bulge = -0.41421356237  # tan(22.5°)
    pts = [(*P(0, 0), 0), (*P(200, 0), bulge), (*P(300, -100), 0), (*P(300, -200), 0)]
    if swap_xy:  # 축 교환 시 회전방향이 반대
        pts = [(p[0], p[1], -p[2]) for p in pts]
    cl = msp.add_lwpolyline(pts, format="xyb", dxfattribs={"layer": "C-ALIGN"})
    msp.add_line(P(0, 10), P(200, 10), dxfattribs={"layer": "C-ROAD-EDGE"})
    msp.add_text("계획도로 중심선", dxfattribs={"layer": "C-TEXT", "height": 3}).set_placement(P(10, 3))
    blk = doc.blocks.new("BOX-CULVERT")
    blk.add_lwpolyline([(-2, -1), (2, -1), (2, 1), (-2, 1)], close=True)  # 레이어 0 → INSERT 레이어 상속
    msp.add_blockref("BOX-CULVERT", P(100, 0), dxfattribs={"layer": "C-STRUC", "rotation": 90})
    msp.add_point(P(0, 0), dxfattribs={"layer": "C-ALIGN"})
    doc.saveas(path)
    return {"centerline_handle": cl.dxf.handle}


def _dms(v: float):
    d = int(v)
    m = int((v - d) * 60)
    s = (v - d - m / 60) * 3600
    return (Fraction(d), Fraction(m), Fraction(round(s * 10000), 10000))


def make_photo(path: Path, lon: float | None, lat: float | None, fmt: str = "JPEG",
               taken="2026:11:20 10:30:00", direction: float | None = 45.0, dir_ref: str = "T",
               h_error: float | None = None):
    img = Image.new("RGB", (800, 600), (90, 140, 90))
    exif = Image.Exif()
    exif[0x010F] = "TestCam"
    exif[0x0110] = "Field-1"
    exif.get_ifd(0x8769)[0x9003] = taken
    exif.get_ifd(0x8769)[0x9011] = "+09:00"
    if lon is not None:
        g = exif.get_ifd(0x8825)
        g[1], g[2] = ("N" if lat >= 0 else "S"), _dms(abs(lat))
        g[3], g[4] = ("E" if lon >= 0 else "W"), _dms(abs(lon))
        if direction is not None:
            g[16], g[17] = dir_ref, Fraction(direction).limit_denominator(100)
        if h_error is not None:
            g[31] = Fraction(h_error).limit_denominator(1000)
    img.save(path, fmt, exif=exif.tobytes())


def point_5186(x: float, y: float):
    """중심선 국부좌표(x,y, m) → 경위도"""
    return crsmod.to_wgs84("EPSG:5186", ORIGIN[0] + x, ORIGIN[1] + y)


def make_all(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    info = make_dxf(out / "sample_centerline_5186.dxf")
    make_dxf(out / "sample_swapxy_5186.dxf", swap_xy=True)
    lon, lat = point_5186(50, 5)  # STA 0+050, 좌 5 m
    make_photo(out / "photo_sta050_L5.jpg", lon, lat)
    lon, lat = point_5186(150, -3)  # STA 0+150, 우 3 m
    make_photo(out / "photo_sta150_R3.heic", lon, lat, fmt="HEIF", direction=180)
    make_photo(out / "photo_nogps.jpg", None, None)
    # iPhone 실측 형식 재현: 제천 용두동, 자북 기준 방향, 수평 위치오차
    make_photo(out / "photo_jecheon_mag.jpg", 128.19178888888888, 37.15004722222222,
               taken="2026:12:03 11:16:07", direction=268.7127686472819, dir_ref="M", h_error=3.1391)
    return info


if __name__ == "__main__":
    print(make_all(Path(sys.argv[1] if len(sys.argv) > 1 else "samples")))
