"""미리보기 PNG (확인용). 실제 도면은 DXF를 사용한다."""
from __future__ import annotations

import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import Arc, Polygon as MplPolygon  # noqa: E402

from .drawing import LAYERS, SWEPT_COLORS, Ent  # noqa: E402

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)

ACI = {1: "#e53935", 2: "#f2c200", 3: "#2e9e44", 4: "#1aa7b8", 5: "#1e5bd6", 6: "#b0279f", 7: "#222222",
       8: "#888888", 30: "#e67e22"}
DASHES = {"INT_DASH": (0, (3, 5)), "INT_DASH_FINE": (0, (1, 1)), "INT_CENTER": (0, (8, 2, 1, 2))}


def _font():
    for name in ("Malgun Gothic", "NanumGothic", "AppleGothic", "WenQuanYi Zen Hei", "Noto Sans CJK KR"):
        if any(f.name == name for f in font_manager.fontManager.ttflist):
            return name
    return None


def _color(e: Ent):
    if e.color is not None:
        return ACI.get(e.color, "#222")
    if e.layer.startswith("INT-SWEPT-"):
        return ACI.get(SWEPT_COLORS.get(e.layer.split("-")[-1], 5), "#1e5bd6")
    return ACI.get(LAYERS.get(e.layer, (7,))[0], "#222")


def render(ents: list[Ent], out: Path, title: str = "", bounds=None, dpi: int = 150, layers_off=()):
    fam = _font()
    if fam:
        plt.rcParams["font.family"] = fam
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(14, 14))
    ax.set_aspect("equal")
    for e in ents:
        if e.layer in layers_off:
            continue
        col = _color(e)
        lt = e.linetype or LAYERS.get(e.layer, (0, "CONTINUOUS"))[1]
        ls = DASHES.get(lt, "solid")
        lw = 0.6 if e.layer.startswith("INT-SWEPT") else 0.8
        if e.kind == "poly":
            pts = e.pts + ([e.pts[0]] if e.closed else [])
            xs, ys = zip(*pts)
            ax.plot(xs, ys, color=col, lw=lw, linestyle=ls)
        elif e.kind == "arc":
            ax.add_patch(Arc(e.center, 2 * e.radius, 2 * e.radius, theta1=e.a0, theta2=e.a1, color=col, lw=lw))
        elif e.kind == "hatch":
            if e.pattern == "SOLID":
                ax.add_patch(MplPolygon(e.pts, closed=True, color=col, lw=0))
            else:
                ax.add_patch(MplPolygon(e.pts, closed=True, fill=False, hatch="////", color=col, lw=0))
        elif e.kind == "text":
            x, y = e.pts[0]
            ax.text(x, y, e.text, rotation=e.rotation, rotation_mode="anchor", fontsize=max(4, e.height * 3.2),
                    color=col, ha="left", va="baseline")
    if bounds:
        ax.set_xlim(bounds[0], bounds[2])
        ax.set_ylim(bounds[1], bounds[3])
    ax.set_title(title)
    ax.grid(False)
    ax.tick_params(labelsize=6)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    return out
