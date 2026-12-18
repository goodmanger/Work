"""DXF 출력. 기존 도면을 주면 원본은 그대로 두고 사본에 INT-* 레이어로 추가한다."""
from __future__ import annotations

from pathlib import Path

import ezdxf

from .drawing import LAYERS, Ent

LINETYPES = {
    "INT_CENTER": ([16.0, 10.0, -2.5, 1.0, -2.5], "INT 중심선 __ . __"),
    "INT_DASH": ([8.0, 3.0, -5.0], "INT 차로경계 점선 3m/5m"),
    "INT_DASH_FINE": ([1.5, 0.75, -0.75], "INT 궤적 보조선"),
}
TEXT_STYLE = "INT_KOR"


def _prepare(doc, layers: dict):
    for name, (pattern, desc) in LINETYPES.items():
        if name not in doc.linetypes:
            doc.linetypes.add(name, pattern=pattern, description=desc)
    if TEXT_STYLE not in doc.styles:
        doc.styles.add(TEXT_STYLE, font="malgun.ttf")
    for name, (color, lt, desc) in layers.items():
        if name in doc.layers:
            continue
        lyr = doc.layers.add(name, color=color, linetype=lt)
        lyr.description = desc


def write(ents: list[Ent], out_path: Path, base_dxf: Path | None = None, extra_layers: dict | None = None) -> Path:
    if base_dxf:
        if not base_dxf.exists():
            raise FileNotFoundError(f"기존 도면을 찾을 수 없습니다: {base_dxf}")
        doc = ezdxf.readfile(base_dxf)
        clash = [n for n in list(LAYERS) + list(extra_layers or {}) if n in doc.layers]
        if clash:
            raise ValueError(f"기존 도면에 이미 {', '.join(clash)} 레이어가 있습니다. 이전 설계 결과가 들어 있는 도면인지 확인하세요.")
    else:
        doc = ezdxf.new("R2018", setup=True)
        doc.header["$INSUNITS"] = 6  # m
        doc.header["$LTSCALE"] = 1.0
    doc.header["$PSLTSCALE"] = 0
    layers = dict(LAYERS)
    layers.update(extra_layers or {})
    _prepare(doc, layers)
    msp = doc.modelspace()
    for e in ents:
        att = {"layer": e.layer}
        if e.linetype:
            att["linetype"] = e.linetype
        if e.color is not None:
            att["color"] = e.color
        if e.kind == "poly":
            if len(e.pts) < 2:
                continue
            msp.add_lwpolyline(e.pts, close=e.closed, dxfattribs=att)
        elif e.kind == "arc":
            msp.add_arc(e.center, e.radius, e.a0, e.a1, dxfattribs=att)
        elif e.kind == "text":
            att["style"] = TEXT_STYLE
            att["height"] = e.height
            att["rotation"] = e.rotation
            msp.add_text(e.text, dxfattribs=att).set_placement(e.pts[0])
        elif e.kind == "hatch":
            h = msp.add_hatch(dxfattribs=att)
            if e.pattern == "SOLID":
                h.set_solid_fill(color=256)
            else:
                h.set_pattern_fill(e.pattern, scale=0.5, color=256)
            h.paths.add_polyline_path(e.pts, is_closed=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(out_path)
    return out_path
