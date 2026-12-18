"""도면 요소 생성(레이어별 선·호·다각형·문자). DXF와 미리보기가 같은 목록을 쓴다."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from . import geom as g
from .layout import PL, Approach, Layout

# 레이어: (색상 ACI, 선종류, 설명)
LAYERS = {
    "INT-ALIGN": (1, "INT_CENTER", "교차로 중심선"),
    "INT-EDGE": (7, "CONTINUOUS", "차도 외곽선"),
    "INT-LANE": (7, "CONTINUOUS", "차로 경계·중앙선"),
    "INT-TURN": (30, "CONTINUOUS", "회전차로 주행 유도선(앞축 중심, 검토용)"),
    "INT-ISLAND": (3, "CONTINUOUS", "교통섬"),
    "INT-MARK": (7, "CONTINUOUS", "노면표시(정지선 등)"),
    "INT-ARROW": (7, "CONTINUOUS", "방향 화살표"),
    "INT-CROSS": (7, "CONTINUOUS", "횡단보도"),
    "INT-SAFETY": (2, "CONTINUOUS", "안전지대"),
    "INT-SIGN": (5, "CONTINUOUS", "교통표지"),
    "INT-SIGNAL": (5, "CONTINUOUS", "신호기"),
    "INT-DIM": (8, "CONTINUOUS", "치수"),
    "INT-TEXT": (7, "CONTINUOUS", "주석 및 문자"),
    "INT-RAMP": (4, "CONTINUOUS", "입체교차 연결로"),
    "INT-STRUCT": (8, "CONTINUOUS", "구조물"),
}
SWEPT_COLORS = {"PC": 3, "SU": 4, "LV": 6, "WB": 1, "V": 5}
YELLOW = 2


@dataclass
class Ent:
    layer: str
    kind: str                     # poly / arc / text / hatch
    pts: list = field(default_factory=list)
    closed: bool = False
    linetype: str | None = None   # None = 레이어 따름
    color: int | None = None      # None = 레이어 따름
    # arc
    center: tuple | None = None
    radius: float = 0.0
    a0: float = 0.0               # 도(반시계)
    a1: float = 0.0
    # text
    text: str = ""
    height: float = 1.5
    rotation: float = 0.0
    # hatch
    pattern: str = "SOLID"


def _P(pts) -> list[tuple[float, float]]:
    return [(float(p[0]), float(p[1])) for p in pts]


def _readable(deg: float) -> float:
    deg = deg % 360
    return deg - 180 if 90 < deg <= 270 else deg


class Drawer:
    def __init__(self, lay: Layout, std, results=None, movements=None):
        self.lay = lay
        self.std = std
        self.results = results or []
        self.movements = movements or []
        self.ents: list[Ent] = []
        m = std.marking
        self.lw = m("line_width")
        self.cl_gap = m("centerline_gap")
        self.dash = m("lane_dash")
        self.stop_w = m("stop_line_width")
        self.cw_stripe = m("crosswalk_stripe")
        self.cw_gap = m("crosswalk_gap")
        self.arrow_len = m("arrow_length")
        self.nlc_len = m("no_lane_change_length")

    def add(self, *a, **k):
        self.ents.append(Ent(*a, **k))

    # ------------------------------------------------------------------
    def build(self) -> list[Ent]:
        for a in self.lay.apps:
            self._align(a)
            self._edges(a)
            self._lanes(a)
            self._safety(a)
            self._stop_line(a)
            self._crosswalk(a)
            self._arrows(a)
            self._labels(a)
        self._corners()
        self._swept()
        self._title()
        return self.ents

    # ------------------------------------------------------------------
    def _line_along(self, a: Approach, side: int, s0: float, s1: float, off: PL, extra: float = 0.0):
        ss = a.stations(s0, s1, off)
        return [a.pt(s, side * (float(off(s)) + extra)) for s in ss]

    def _align(self, a: Approach):
        self.add("INT-ALIGN", "poly", _P([a.C, a.pt(a.cfg.length, 0)]))

    def _edges(self, a: Approach):
        lay = self.lay
        cn, cp = lay.corner_of(a.idx), lay.corner_prev(a.idx)
        L = a.cfg.length
        self.add("INT-EDGE", "poly", _P(lay.edge_pts_in(a, cn.s1, L)))
        self.add("INT-EDGE", "poly", _P(lay.edge_pts_out(a, cp.s2, L)))
        if a.cfg.median > 0:
            for side in (1, -1):
                self.add("INT-EDGE", "poly", _P([a.pt(a.s_stop, side * a.m2), a.pt(L, side * a.m2)]))
            self.add("INT-EDGE", "poly", _P([a.pt(a.s_stop, a.m2), a.pt(a.s_stop, -a.m2)]))

    def _corners(self):
        for c in self.lay.corners:
            if c.kind == "arc":
                a_p1 = math.degrees(g.ang(c.p1 - c.center))
                a_p2 = math.degrees(g.ang(c.p2 - c.center))
                # 외곽선은 p1→p2 시계방향. DXF ARC는 반시계이므로 p2→p1
                self.add("INT-EDGE", "arc", center=(float(c.center[0]), float(c.center[1])), radius=c.radius,
                         a0=a_p2, a1=a_p1)
                mid = math.radians((a_p2 + ((a_p1 - a_p2) % 360) / 2))
                pos = c.center + (c.radius - 2.0) * g.v(math.cos(mid), math.sin(mid))
                self.add("INT-DIM", "text", [tuple(pos)], text=f"R={c.radius:.1f}", height=1.2)
            elif c.kind == "straight" and np.hypot(*(c.p1 - c.p2)) > 1e-6:
                self.add("INT-EDGE", "poly", _P([c.p1, c.p2]))

    def _lanes(self, a: Approach):
        L = a.cfg.length
        lt, rt = a.cfg.left_turn, a.cfg.right_turn
        # 중앙선(분리대 없을 때 황색 복선)
        if a.cfg.median == 0:
            h = (self.cl_gap + self.lw) / 2
            for side in (1, -1):
                self.add("INT-LANE", "poly", _P([a.pt(a.s_mark0, side * h), a.pt(L, side * h)]), color=YELLOW)
        # 유입측 차로 경계
        lanes = a.lanes_in
        for k in range(len(lanes) - 1):
            l0, l1 = lanes[k], lanes[k + 1]
            s_end = min(l0.s_end, l1.s_end)
            off = l0.outer
            if l0.kind == "L" and l1.kind != "L":
                s_solid = a.s_stop + lt.storage
            elif l1.kind == "R" and l0.kind != "R":
                s_solid = a.s_stop + rt.storage
            else:
                s_solid = a.s_stop + self.nlc_len
            s_solid = min(s_solid, s_end)
            self.add("INT-LANE", "poly", _P(self._line_along(a, 1, a.s_stop, s_solid, off)))
            if s_end > s_solid + 0.1:
                self.add("INT-LANE", "poly", _P(self._line_along(a, 1, s_solid, s_end, off)), linetype="INT_DASH")
        # 유출측 차로 경계
        for l in a.lanes_out[:-1]:
            self.add("INT-LANE", "poly", _P(self._line_along(a, -1, a.s_mark0, L, l.outer)), linetype="INT_DASH")
        # 차도 외측선
        if a.cfg.edge_strip > 0:
            self.add("INT-LANE", "poly", _P(self._line_along(a, 1, a.s_stop, L, a.W_in + (-a.cfg.edge_strip))))
            self.add("INT-LANE", "poly", _P(self._line_along(a, -1, a.s_mark0, L, a.W_out + (-a.cfg.edge_strip))))

    def _safety(self, a: Approach):
        if a.shift_full <= 0:
            return
        s0, s1 = a.s_mark0, a.s_mark0 + max(a.shift_taper, 1.0)
        outer = a.lanes_out[0].inner
        h = (self.cl_gap + self.lw) / 2 if a.cfg.median == 0 else a.m2
        ss = a.stations(s0, s1, outer)
        pts = [a.pt(s, -h) for s in ss] + [a.pt(s, -float(outer(s))) for s in reversed(ss)]
        pts = _P(pts)
        self.add("INT-SAFETY", "poly", pts, closed=True)
        self.add("INT-SAFETY", "hatch", pts, pattern="ANSI31")

    def _stop_line(self, a: Approach):
        s0, s1 = a.s_stop, a.s_stop + self.stop_w
        o0 = (self.cl_gap + self.lw) / 2 + self.lw / 2 if a.cfg.median == 0 else a.m2
        o1 = float(a.W_in(s0)) - a.cfg.edge_strip
        pts = _P([a.pt(s0, o0), a.pt(s0, o1), a.pt(s1, o1), a.pt(s1, o0)])
        self.add("INT-MARK", "poly", pts, closed=True)
        self.add("INT-MARK", "hatch", pts)

    def _crosswalk(self, a: Approach):
        if not a.s_cw:
            return
        s0, s1 = a.s_cw
        lo = -float(a.W_out(s0)) + a.cfg.edge_strip
        hi = float(a.W_in(s0)) - a.cfg.edge_strip
        pitch = self.cw_stripe + self.cw_gap
        n = int((hi - lo + self.cw_gap) // pitch)
        start = lo + ((hi - lo) - (n * pitch - self.cw_gap)) / 2
        for k in range(n):
            o0 = start + k * pitch
            o1 = o0 + self.cw_stripe
            pts = _P([a.pt(s0, o0), a.pt(s0, o1), a.pt(s1, o1), a.pt(s1, o0)])
            self.add("INT-CROSS", "poly", pts, closed=True)
            self.add("INT-CROSS", "hatch", pts)

    # ------------------------------------------------------------------ 화살표
    def arrow_shape(self, moves: set) -> Polygon:
        """국지좌표(x 전방, y 좌측) 화살표 도형. 꼬리 (0,0), 머리 x≈길이. 별표 6 형상의 근사(작도용)."""
        k = self.arrow_len / 5.0
        sw = 0.2 * k
        parts = []

        def shaft(pts):
            parts.append(LineString([(x * k, y * k) for x, y in pts]).buffer(sw / 2, cap_style="flat", join_style="round"))

        def head(base, d, length=0.9, width=0.6):
            bx, by = base[0] * k, base[1] * k
            dx, dy = d
            px, py = -dy, dx
            parts.append(Polygon([(bx + px * width * k / 2, by + py * width * k / 2),
                                  (bx + dx * length * k, by + dy * length * k),
                                  (bx - px * width * k / 2, by - py * width * k / 2)]))

        has_t = "T" in moves
        stem_end = 4.1 if has_t else 2.8
        shaft([(0, 0), (stem_end, 0)])
        if has_t:
            head((stem_end, 0), (1, 0), 0.9, 0.6)
        branch_x = 1.9 if has_t else 2.6
        for mv, sgn in (("L", 1), ("R", -1)):
            if mv in moves:
                shaft([(branch_x, 0), (branch_x + 0.8, 0.15 * sgn), (branch_x + 1.0, 0.45 * sgn)])
                head((branch_x + 1.0, 0.45 * sgn), (0, sgn), 0.75, 0.55)
        return unary_union(parts)

    def _arrows(self, a: Approach):
        fwd = -a.u
        left = g.rot90(fwd)
        Lr = self.arrow_len
        for lane in a.lanes_in:
            if not lane.moves:
                continue
            shape = self.arrow_shape(lane.moves)
            full_end = a.s_stop + (a.cfg.left_turn.storage if lane.kind == "L" else
                                   a.cfg.right_turn.storage if lane.kind == "R" else a.cfg.length - a.s_stop - 5)
            positions = [a.s_stop + 3.0]
            second = a.s_stop + 3.0 + Lr + 20.0
            if second + Lr <= full_end:
                positions.append(second)
            for s_tip in positions:
                s_tail = s_tip + Lr
                base = a.pt(s_tail, float(lane.center(s_tail)))
                pts = []
                for x, y in shape.exterior.coords:
                    p = base + fwd * x + left * y
                    pts.append((float(p[0]), float(p[1])))
                self.add("INT-ARROW", "poly", pts, closed=True)
                self.add("INT-ARROW", "hatch", pts)

    # ------------------------------------------------------------------ 문자
    def _labels(self, a: Approach):
        c = a.cfg
        rot = _readable(math.degrees(g.ang(a.u)))
        pos = a.pt(c.length + 4.0, 0)
        lines = [f"{a.name}", f"V={c.design_speed:.0f}km/h  유입{c.lanes_in}+회전 / 유출{c.lanes_out}  차로폭 {c.lane_width:.2f}m"]
        if c.left_turn:
            lines.append(f"좌회전차로 {c.left_turn.lanes}×{c.left_turn.width:.2f}m L={c.left_turn.storage:.0f}+테이퍼{c.left_turn.taper:.0f}m")
        if c.right_turn:
            lines.append(f"우회전차로 {c.right_turn.lanes}×{c.right_turn.width:.2f}m L={c.right_turn.storage:.0f}+테이퍼{c.right_turn.taper:.0f}m")
        up = g.v(math.cos(math.radians(rot + 90)), math.sin(math.radians(rot + 90)))
        for k, t in enumerate(lines):
            p = pos - up * (k * 2.6)
            self.add("INT-TEXT", "text", [tuple(p)], text=t, height=1.8 if k == 0 else 1.2, rotation=rot)
        # 정지선 측점 표기
        self.add("INT-DIM", "text", [tuple(a.pt(a.s_stop + 1.0, float(a.W_in(a.s_stop)) + 1.0))],
                 text=f"정지선 s={a.s_stop:.1f}", height=1.0, rotation=rot)

    def _title(self):
        C = self.lay.C
        self.add("INT-TEXT", "text", [(float(C[0]) + 3, float(C[1]) + 3)], text=self.lay.d.project, height=2.5)

    # ------------------------------------------------------------------ 궤적
    def _swept(self):
        for m in self.movements:
            if m.path:
                self.add("INT-TURN", "poly", _P(m.path[::10] + [m.path[-1]]))
        for r in self.results:
            sim = r["sim"]
            if sim is None:
                continue
            code = r["vehicle"].code
            layer = f"INT-SWEPT-{code}"
            env = sim["envelope"]
            for geom_ in getattr(env, "geoms", [env]):
                self.add(layer, "poly", _P(geom_.exterior.coords), closed=True)
            self.add(layer, "poly", _P(sim["front_outer"][::10]), linetype="INT_DASH_FINE")
            self.add(layer, "poly", _P(sim["rear_inner"][::10]), linetype="INT_DASH_FINE")


def swept_layers(results) -> dict[str, tuple]:
    out = {}
    for r in results:
        v = r["vehicle"]
        out[f"INT-SWEPT-{v.code}"] = (SWEPT_COLORS.get(v.code, 5), "CONTINUOUS", f"회전궤적 {v.name}")
    return out
