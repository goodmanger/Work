"""설계조건 → 도면·검토서 일괄 실행."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import checks, dxf_out, preview, report
from .config import Design, load
from .drawing import Drawer, swept_layers
from .layout import Layout
from .standards import Standards
from .swept import Vehicle, build_movements, evaluate


@dataclass
class Result:
    design: Design
    layout: Layout
    items: list
    summary: dict
    files: dict


def run(design_path: str | Path, out_root: str | Path | None = None, standards_path: str | Path | None = None,
        png: bool = True) -> Result:
    design_path = Path(design_path)
    d = load(design_path)
    std = Standards(standards_path) if standards_path else Standards()
    lay = Layout(d)
    vehicles = [Vehicle.from_ref(n, std.vehicle(n)) for n in d.design_vehicles]
    movements = build_movements(lay)
    results = [evaluate(lay, m, v) for m in movements for v in vehicles]
    items = checks.run(lay, std, results)
    summary = report.summarize(items)

    out_dir = Path(out_root) if out_root else Path(__file__).resolve().parent.parent / "output"
    out_dir = out_dir / design_path.stem
    stem = design_path.stem
    drawer = Drawer(lay, std, results, movements)
    ents = drawer.build()
    files = {}
    files["dxf"] = dxf_out.write(ents, out_dir / f"{stem}_교차로.dxf", d.base_dxf, swept_layers(results))
    tbls = report.tables(lay, items, std, d)
    files["xlsx"] = report.write_xlsx(out_dir / f"{stem}_검토서.xlsx", d.project, tbls)
    files["md"] = report.write_md(out_dir / f"{stem}_검토서.md", d.project, tbls, summary)
    if png:
        no_swept = {e.layer for e in ents if e.layer.startswith("INT-SWEPT") or e.layer == "INT-TURN"}
        files["png_plan"] = preview.render(ents, out_dir / f"{stem}_평면도.png", d.project + " – 평면도",
                                           layers_off=no_swept)
        r = max(a.s_stop for a in lay.apps) + 35
        cx, cy = d.center
        base = [e for e in ents if e.layer != "INT-TEXT"]
        all_swept = {e.layer for e in ents if e.layer.startswith("INT-SWEPT")}
        for v in vehicles:
            layer = f"INT-SWEPT-{v.code}"
            files[f"png_{v.code}"] = preview.render(base, out_dir / f"{stem}_회전궤적_{v.name}.png",
                                                    f"{d.project} – 회전궤적 검토: {v.name}",
                                                    bounds=(cx - r, cy - r, cx + r, cy + r),
                                                    layers_off=all_swept - {layer})
    return Result(d, lay, items, summary, files)
