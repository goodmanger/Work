"""DXF 분석 및 GIS 변환.

- 원본 DXF는 수정하지 않는다. 변환 결과는 레이어별 GeoJSON(EPSG:4326)으로 별도 저장한다.
- 곡선(ARC/CIRCLE/SPLINE/벌지 포함 폴리선)은 현-호 최대편차 FLATTEN_TOL(도면단위) 이하로 분할한다.
- INSERT(블록)는 블록 변환(축척·회전·위치)을 적용한 가상 엔티티로 전개한다.
  블록 내부 '0' 레이어 엔티티는 CAD 규칙대로 INSERT의 레이어를 따른다.
"""
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import ezdxf
from ezdxf import colors as ezcolors
from ezdxf.math import Vec3, bulge_center
from ezdxf import recover

from . import crs as crsmod

FLATTEN_TOL = 0.01   # 표시용 현-호 최대편차 (도면단위)
ALIGN_TOL = 0.001    # STA 계산용. 누적 길이 상대오차 ≈ s/(3R): R=100 → 3.3e-6
MAX_BLOCK_DEPTH = 6
SUPPORTED = {"LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "POINT",
             "SPLINE", "TEXT", "MTEXT", "INSERT"}


class DxfError(ValueError):
    pass


def read_doc(path: str | Path):
    try:
        doc, auditor = recover.readfile(str(path))
    except IOError as e:
        raise DxfError(f"DXF 파일을 읽을 수 없습니다: {e}") from e
    except ezdxf.DXFStructureError as e:
        raise DxfError(f"DXF 구조 오류(손상 또는 DXF 아님): {e}") from e
    return doc, auditor


def _layer_color(doc, name: str) -> str:
    try:
        layer = doc.layers.get(name)
        if layer.rgb:
            return "#%02x%02x%02x" % layer.rgb
        aci = abs(layer.color)
        if aci in (7, 0, 256, 255):
            return "#ff00ff"  # 흰/검정(ACI 7)은 위성지도에서 구분되도록 마젠타로 표시
        return "#%02x%02x%02x" % ezcolors.aci2rgb(aci)
    except Exception:
        return "#ff00ff"


def _entity_color(e) -> str | None:
    try:
        if e.dxf.hasattr("true_color"):
            return "#%02x%02x%02x" % ezcolors.int2rgb(e.dxf.true_color)
        aci = e.dxf.get("color", 256)
        if aci in (0, 256, 7):  # BYBLOCK/BYLAYER/흰색 → 레이어색 사용
            return None
        return "#%02x%02x%02x" % ezcolors.aci2rgb(aci)
    except Exception:
        return None


def _iter_entities(entities, parent_layer=None, depth=0, stats=None):
    """(entity, effective_layer, top_handle) 생성."""
    for e in entities:
        t = e.dxftype()
        layer = e.dxf.get("layer", "0")
        if parent_layer is not None and layer == "0":
            layer = parent_layer
        if t == "INSERT":
            stats["INSERT"] += 1
            if depth >= MAX_BLOCK_DEPTH:
                stats["_block_depth_exceeded"] += 1
                continue
            try:
                yield from _iter_entities(e.virtual_entities(), layer, depth + 1, stats)
            except Exception:
                stats["_insert_failed"] += 1
            continue
        yield e, layer, (e.dxf.handle if depth == 0 else None)


def _arc_points(cx, cy, r, a0, sweep, tol=FLATTEN_TOL):
    """원호 분할점(시작점 제외). 현-호 최대편차(sagitta) ≤ FLATTEN_TOL 이 되도록 분할 수 결정.
    sagitta s = r(1−cos(θ/2)) → θ = 2·acos(1 − s/r)"""
    if r <= tol:
        n = 1
    else:
        theta = 2 * math.acos(1 - tol / r)
        n = max(1, math.ceil(abs(sweep) / theta))
    return [(cx + r * math.cos(a0 + sweep * i / n), cy + r * math.sin(a0 + sweep * i / n))
            for i in range(1, n + 1)]


def _bulge_polyline(verts, closed, tol=FLATTEN_TOL):
    """[(x, y, bulge)] → 정확한 원호 분할 폴리라인 (OCS 2D).
    벌지 b = tan(θ/4), θ>0 반시계. 중심은 ezdxf.math.bulge_center 로 산출."""
    if closed and len(verts) > 1:
        verts = list(verts) + [verts[0]]
    pts = [(verts[0][0], verts[0][1])]
    for (x0, y0, b), (x1, y1, _) in zip(verts, verts[1:]):
        if abs(b) < 1e-12 or (x0 == x1 and y0 == y1):
            pts.append((x1, y1))
            continue
        c = bulge_center((x0, y0), (x1, y1), b)
        r = math.hypot(x0 - c.x, y0 - c.y)
        a0 = math.atan2(y0 - c.y, x0 - c.x)
        sweep = 4 * math.atan(b)
        arc = _arc_points(c.x, c.y, r, a0, sweep, tol)
        arc[-1] = (x1, y1)  # 끝점은 원 정점 그대로
        pts.extend(arc)
    return pts


def _ocs_to_wcs(e, pts2d, elevation=0.0):
    ocs = e.ocs()
    if ocs.transform:
        return [[v.x, v.y] for v in ocs.points_to_wcs(Vec3(x, y, elevation) for x, y in pts2d)]
    return [[x, y] for x, y in pts2d]


def entity_to_geom(e, tol=FLATTEN_TOL):
    """엔티티 → (geom_type, coords(WCS XY), text). 미지원이면 None."""
    t = e.dxftype()
    if t == "POINT":
        p = e.dxf.location
        return "Point", [p.x, p.y], None
    if t in ("TEXT", "MTEXT"):
        p = e.dxf.insert
        if t == "TEXT":
            txt = e.dxf.text
            p = _ocs_to_wcs(e, [(p.x, p.y)])[0]
            return "Point", p, txt
        return "Point", [p.x, p.y], e.plain_text()
    if t == "LINE":
        a, b = e.dxf.start, e.dxf.end
        return "LineString", [[a.x, a.y], [b.x, b.y]], None
    if t == "LWPOLYLINE":
        verts = [(x, y, b) for x, y, b in e.get_points("xyb")]
        if len(verts) < 2:
            return None
        pts = _bulge_polyline(verts, e.closed, tol)
        return "LineString", _ocs_to_wcs(e, pts, e.dxf.get("elevation", 0.0)), None
    if t == "POLYLINE":
        if e.is_polygon_mesh or e.is_poly_face_mesh:
            return None
        vs = [v for v in e.vertices if not v.is_spline_frame_control_point]
        if len(vs) < 2:
            return None
        if e.is_3d_polyline:
            pts = [[v.dxf.location.x, v.dxf.location.y] for v in vs]
            if e.is_closed:
                pts.append(pts[0])
            return "LineString", pts, None
        verts = [(v.dxf.location.x, v.dxf.location.y, v.dxf.get("bulge", 0.0)) for v in vs]
        pts = _bulge_polyline(verts, e.is_closed, tol)
        return "LineString", _ocs_to_wcs(e, pts, e.dxf.elevation.z), None
    if t in ("ARC", "CIRCLE"):
        c, r = e.dxf.center, e.dxf.radius  # OCS 값, 각도는 OCS 반시계
        if t == "ARC":
            a0 = math.radians(e.dxf.start_angle)
            sweep = math.radians((e.dxf.end_angle - e.dxf.start_angle) % 360 or 360)
        else:
            a0, sweep = 0.0, 2 * math.pi
        pts = [(c.x + r * math.cos(a0), c.y + r * math.sin(a0))] + _arc_points(c.x, c.y, r, a0, sweep, tol)
        return "LineString", _ocs_to_wcs(e, pts, c.z), None
    if t in ("ELLIPSE", "SPLINE"):
        pts = [[v.x, v.y] for v in e.flattening(tol)]
        return ("LineString", pts, None) if len(pts) >= 2 else None
    return None


def flatten_entity_by_handle(doc, handle: str):
    e = doc.entitydb.get(handle)
    if e is None or not e.is_alive:
        raise DxfError(f"핸들 {handle} 엔티티를 찾을 수 없습니다.")
    g = entity_to_geom(e, ALIGN_TOL)
    if g is None or g[0] != "LineString":
        raise DxfError(f"핸들 {handle}({e.dxftype()})은 선형으로 사용할 수 없는 객체입니다.")
    return g[1], e.dxf.get("layer", "0")


def convert(dxf_path: Path, out_dir: Path, source_crs: str, swap_xy: bool = False) -> dict:
    """DXF → 레이어별 GeoJSON. 반환: {layers:[...], stats, bbox_wgs84, bbox_source, warnings}"""
    source_crs = crsmod.check_crs(source_crs)
    doc, auditor = read_doc(dxf_path)
    msp = doc.modelspace()
    out_dir.mkdir(parents=True, exist_ok=True)

    stats: Counter = Counter()
    unsupported: Counter = Counter()
    features: dict[str, list] = defaultdict(list)
    sx0 = sy0 = float("inf")
    sx1 = sy1 = float("-inf")
    to84 = None if source_crs == "EPSG:4326" else crsmod.transformer(source_crs, "EPSG:4326")

    for e, layer, handle in _iter_entities(msp, stats=stats):
        t = e.dxftype()
        if t not in SUPPORTED:
            unsupported[t] += 1
            continue
        try:
            g = entity_to_geom(e)
        except Exception:
            stats["_convert_failed"] += 1
            continue
        if g is None:
            unsupported[t] += 1
            continue
        gtype, coords, text = g
        stats[t] += 1
        pts = [coords] if gtype == "Point" else coords
        if swap_xy:
            pts = [[p[1], p[0]] for p in pts]
        for x, y in pts:
            sx0, sy0, sx1, sy1 = min(sx0, x), min(sy0, y), max(sx1, x), max(sy1, y)
        if to84:
            xs, ys = to84.transform([p[0] for p in pts], [p[1] for p in pts])
            pts84 = [[round(a, 9), round(b, 9)] for a, b in zip(xs, ys)]
        else:
            pts84 = [[p[0], p[1]] for p in pts]
        props = {"type": t, "layer": layer}
        if handle:
            props["handle"] = handle
        if text:
            props["text"] = text
            try:
                props["height"] = float(e.dxf.get("height", 0) or e.dxf.get("char_height", 0) or 0)
                props["rotation"] = float(e.dxf.get("rotation", 0) or 0)
            except Exception:
                pass
        c = _entity_color(e)
        if c:
            props["color"] = c
        features[layer].append({
            "type": "Feature",
            "geometry": {"type": gtype, "coordinates": pts84[0] if gtype == "Point" else pts84},
            "properties": props,
        })

    warnings: list[str] = []
    if not features:
        raise DxfError("모델공간에서 표시 가능한 객체를 찾지 못했습니다.")

    bbox_source = [sx0, sy0, sx1, sy1]
    corners = [crsmod.to_wgs84(source_crs, x, y) for x, y in ((sx0, sy0), (sx1, sy1))]
    bbox84 = [corners[0][0], corners[0][1], corners[1][0], corners[1][1]]
    if not all(crsmod.in_korea(lon, lat) and crsmod.in_area_of_use(source_crs, lon, lat)
               for lon, lat in corners):
        warnings.append(
            f"변환 결과가 국내 범위 또는 {source_crs} 적용범위를 벗어납니다(경위도 {bbox84[0]:.4f},{bbox84[1]:.4f} ~ "
            f"{bbox84[2]:.4f},{bbox84[3]:.4f}). 좌표계 지정 또는 X/Y 교환 여부를 확인하십시오. "
            "임의좌표 도면이면 기준점 보정이 필요합니다.")
    if unsupported:
        warnings.append("미지원/미변환 엔티티: " + ", ".join(f"{k} {v}개" for k, v in unsupported.most_common()))
    if stats["_insert_failed"]:
        warnings.append(f"블록(INSERT) 전개 실패 {stats['_insert_failed']}개")
    if stats["_convert_failed"]:
        warnings.append(f"엔티티 변환 실패 {stats['_convert_failed']}개")
    if auditor.has_errors:
        warnings.append(f"DXF 복구 중 오류 {len(auditor.errors)}건 수정(원본 파일은 변경하지 않음)")
    units = doc.header.get("$INSUNITS", 0)
    if units not in (0, 6):
        warnings.append(f"도면 단위($INSUNITS={units})가 미터(6)가 아닙니다. 좌표 단위를 확인하십시오.")

    layers = []
    for idx, (name, feats) in enumerate(sorted(features.items())):
        p = out_dir / f"layer_{idx:04d}.geojson"
        p.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False),
                     encoding="utf-8")
        layers.append({"name": name, "color": _layer_color(doc, name), "feature_count": len(feats),
                       "geojson_path": str(p)})

    clean_stats = {k: v for k, v in stats.items() if not k.startswith("_")}
    clean_stats["unsupported"] = dict(unsupported)
    clean_stats["dxf_version"] = doc.dxfversion
    clean_stats["insunits"] = units
    return {"layers": layers, "stats": clean_stats, "bbox_wgs84": bbox84,
            "bbox_source": bbox_source, "warnings": warnings}
