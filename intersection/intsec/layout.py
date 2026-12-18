"""평면교차로 기하구조: 접근로 횡단구성, 우각부, 차도 외곽, 차로 배분.

좌표 규칙
- 접근로 방향 u: 교차로 중심에서 바깥쪽. 법선 n: u의 반시계 90°.
- 우측통행: 유입차로(교차로로 들어오는 차로)는 +n 쪽, 유출차로는 −n 쪽.
- 측점 s: 교차로 중심에서 접근로 바깥쪽으로 잰 거리(m). 오프셋은 중앙선(접근로 중심선)에서 잰 거리.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import Polygon
from shapely.validation import make_valid

from . import geom as g
from .config import ApproachIn, Design

STRAIGHT_LIMIT = math.radians(30)   # |편각| ≤ 30° 이면 직진으로 분류 (프로그램 분류 기준)
UTURN_LIMIT = math.radians(150)


class PL:
    """구간선형 함수 w(s). 범위 밖은 끝값 유지."""

    def __init__(self, xs, ys):
        xs = np.asarray(xs, float)
        ys = np.asarray(ys, float)
        order = np.argsort(xs, kind="stable")
        self.xs, self.ys = xs[order], ys[order]

    @classmethod
    def const(cls, c: float) -> "PL":
        return cls([0.0], [c])

    @classmethod
    def ramp_down(cls, full: float, s_full_end: float, taper: float) -> "PL":
        """s ≤ s_full_end 에서 full, 이후 taper 길이 동안 0으로 감소."""
        if full == 0:
            return cls.const(0.0)
        return cls([s_full_end, s_full_end + max(taper, 1e-6)], [full, 0.0])

    def __call__(self, s):
        if len(self.xs) == 1:
            return np.full_like(np.asarray(s, float), self.ys[0]) if np.ndim(s) else float(self.ys[0])
        r = np.interp(s, self.xs, self.ys)
        return float(r) if np.ndim(r) == 0 else r

    def __add__(self, other):
        if not isinstance(other, PL):
            other = PL.const(float(other))
        xs = np.union1d(self.xs, other.xs)
        return PL(xs, np.asarray(self(xs)) + np.asarray(other(xs)))

    __radd__ = __add__

    def breaks(self) -> list[float]:
        return [float(x) for x in self.xs]


@dataclass
class Lane:
    side: str            # "in" / "out"
    kind: str            # "L" 좌회전 / "T" 직진(일반) / "R" 우회전
    index: int           # 중앙선 쪽부터 0
    inner: PL            # 안쪽 경계 오프셋
    outer: PL            # 바깥쪽 경계 오프셋
    s_start: float       # 차로 표시 시작 측점
    s_end: float         # 차로 끝(전폭 0이 되는) 측점
    moves: set = field(default_factory=set)

    def center(self, s):
        return (self.inner(s) + self.outer(s)) / 2

    def width(self, s):
        return self.outer(s) - self.inner(s)


@dataclass
class Corner:
    a: int               # 접근로 i (+n 쪽 외곽)
    b: int               # 접근로 i+1 (−n 쪽 외곽)
    kind: str            # "arc" / "kink" / "straight"
    p1: np.ndarray       # i 외곽선 위 접점
    p2: np.ndarray       # i+1 외곽선 위 접점
    s1: float
    s2: float
    radius: float = 0.0
    center: np.ndarray | None = None
    wedge_deg: float = 0.0


class Approach:
    def __init__(self, cfg: ApproachIn, idx: int, center: np.ndarray):
        self.cfg = cfg
        self.idx = idx
        self.name = cfg.name
        self.C = center
        self.u = g.az_to_unit(cfg.azimuth)
        self.n = g.rot90(self.u)
        self.math_angle = g.ang(self.u)
        self.moves: dict[int, str] = {}      # 목적 접근로 → L/T/R
        self.straight_from: int | None = None  # 직진으로 이 접근로로 나오는 출발 접근로
        self.shift_full = 0.0
        self.shift_taper = 0.0

    # 근접부(교차로 쪽) 폭
    @property
    def m2(self) -> float:
        return self.cfg.median / 2

    @property
    def lt_w(self) -> float:
        return self.cfg.left_turn.total_width if self.cfg.left_turn else 0.0

    @property
    def rt_w(self) -> float:
        return self.cfg.right_turn.total_width if self.cfg.right_turn else 0.0

    def w_in_near(self) -> float:
        c = self.cfg
        return self.m2 + self.lt_w + c.lanes_in * c.lane_width + self.rt_w + c.edge_strip

    def w_out_near(self) -> float:
        c = self.cfg
        return self.m2 + self.shift_full + c.lanes_out * c.lane_width + c.edge_strip

    def pt(self, s, off) -> np.ndarray:
        return self.C + self.u * s + self.n * off

    def build_profiles(self, s_corner: float, s_mark0: float, s_stop: float, s_cw: tuple | None):
        c = self.cfg
        self.s_corner, self.s_mark0, self.s_stop, self.s_cw = s_corner, s_mark0, s_stop, s_cw
        m2 = PL.const(self.m2)
        lt = c.left_turn
        rt = c.right_turn
        self.lt_prof = PL.ramp_down(self.lt_w, s_stop + lt.storage, lt.taper) if lt else PL.const(0)
        self.rt_prof = PL.ramp_down(self.rt_w, s_stop + rt.storage, rt.taper) if rt else PL.const(0)
        self.shift_prof = PL.ramp_down(self.shift_full, s_mark0, self.shift_taper)
        L = c.length

        # 유입측 차로
        lanes_in: list[Lane] = []
        off = m2
        k = 0
        if lt:
            per = PL(self.lt_prof.xs, self.lt_prof.ys / lt.lanes)
            for _ in range(lt.lanes):
                lanes_in.append(Lane("in", "L", k, off, off + per, s_stop, s_stop + lt.storage + lt.taper))
                off = off + per
                k += 1
        for _ in range(c.lanes_in):
            lanes_in.append(Lane("in", "T", k, off, off + c.lane_width, s_stop, L))
            off = off + c.lane_width
            k += 1
        if rt:
            per = PL(self.rt_prof.xs, self.rt_prof.ys / rt.lanes)
            for _ in range(rt.lanes):
                lanes_in.append(Lane("in", "R", k, off, off + per, s_stop, s_stop + rt.storage + rt.taper))
                off = off + per
                k += 1
        self.lanes_in = lanes_in
        self.W_in = off + c.edge_strip

        # 유출측 차로 (오프셋은 −n 방향 양수)
        lanes_out = []
        off = m2 + self.shift_prof
        for k in range(c.lanes_out):
            lanes_out.append(Lane("out", "T", k, off, off + c.lane_width, s_mark0, L))
            off = off + c.lane_width
        self.lanes_out = lanes_out
        self.W_out = off + c.edge_strip

    def stations(self, s0: float, s1: float, *profiles: PL) -> list[float]:
        ss = {s0, s1}
        for p in profiles:
            ss.update(x for x in p.breaks() if s0 < x < s1)
        return sorted(ss)


class Layout:
    def __init__(self, design: Design):
        self.d = design
        self.C = g.v(*design.center)
        apps = [Approach(a, k, self.C) for k, a in enumerate(design.approaches)]
        # 반시계 순서로 정렬
        self.apps: list[Approach] = sorted(apps, key=lambda a: a.math_angle % (2 * math.pi))
        for k, a in enumerate(self.apps):
            a.idx = k
        self.notes: list[str] = []
        self._classify_moves()
        self._set_shift()
        self.corners = self._corners()
        self._set_stations()
        self.road = self._road_polygon()

    # ------------------------------------------------------------ 이동류
    def _classify_moves(self):
        for a in self.apps:
            heading = -a.u
            straight = []
            for b in self.apps:
                if b is a:
                    continue
                d = g.signed_angle(heading, b.u)
                if abs(d) <= STRAIGHT_LIMIT:
                    straight.append((abs(d), b.idx))
                elif abs(d) >= UTURN_LIMIT:
                    continue
                else:
                    a.moves[b.idx] = "L" if d > 0 else "R"
            if straight:
                straight.sort()
                a.moves[straight[0][1]] = "T"
                for _, extra in straight[1:]:
                    d = g.signed_angle(heading, self.apps[extra].u)
                    a.moves[extra] = "L" if d > 0 else "R"

    def _set_shift(self):
        """직진 대향 접근로의 좌회전차로 폭만큼 유출차로를 이동(직진차로 정렬)."""
        for a in self.apps:
            for tgt, mv in a.moves.items():
                if mv == "T":
                    b = self.apps[tgt]
                    b.straight_from = a.idx
                    b.shift_full = a.lt_w
                    b.shift_taper = a.cfg.left_turn.taper if a.cfg.left_turn else 0.0
                    if a.lt_w > 0:
                        self.notes.append(
                            f"{b.name} 유출차로: 대향 {a.name} 좌회전차로 폭 {a.lt_w:.2f} m 만큼 이동 후 "
                            f"테이퍼 {b.shift_taper:.0f} m로 복귀(가정: 좌회전 테이퍼와 같은 길이), 이동 구간은 안전지대 표시")

    # ------------------------------------------------------------ 우각부
    def _corners(self) -> list[Corner]:
        out = []
        N = len(self.apps)
        for k in range(N):
            a, b = self.apps[k], self.apps[(k + 1) % N]
            wedge = g.ccw_angle(a.u, b.u)
            pa = a.pt(0, a.w_in_near())
            pb = b.pt(0, -b.w_out_near())
            wedge_deg = math.degrees(wedge)
            R = a.cfg.corner_radius
            if abs(wedge_deg - 180) < 0.5:
                out.append(Corner(a.idx, b.idx, "straight", pa, pb, 0.0, 0.0, wedge_deg=wedge_deg))
                continue
            hit = g.line_intersection(pa, a.u, pb, b.u)
            X, t1, t2 = hit
            if wedge_deg > 180:
                out.append(Corner(a.idx, b.idx, "kink", X, X, t1, t2, wedge_deg=wedge_deg))
                continue
            T = R / math.tan(wedge / 2)
            p1 = X + a.u * T
            p2 = X + b.u * T
            bis = g.norm(a.u + b.u)
            O = X + bis * R / math.sin(wedge / 2)
            out.append(Corner(a.idx, b.idx, "arc", p1, p2, t1 + T, t2 + T, R, O, wedge_deg))
        return out

    def corner_of(self, idx: int) -> Corner:
        """접근로 idx의 우회전 우각부(+n 쪽)."""
        return next(c for c in self.corners if c.a == idx)

    def corner_prev(self, idx: int) -> Corner:
        return next(c for c in self.corners if c.b == idx)

    # ------------------------------------------------------------ 측점
    def _set_stations(self):
        cw = self.d.crosswalk
        for a in self.apps:
            s_corner = max(0.0, self.corner_of(a.idx).s1, self.corner_prev(a.idx).s2)
            if cw:
                s_cw = (s_corner + cw.setback, s_corner + cw.setback + cw.width)
                s_mark0 = s_cw[1]
            else:
                s_cw = None
                s_mark0 = s_corner
            s_stop = s_mark0 + self.d.stop_line_gap
            a.build_profiles(s_corner, s_mark0, s_stop, s_cw)
            if s_stop + 10 > a.cfg.length:
                raise ValueError(f"{a.name}: 접근로 길이({a.cfg.length} m)가 정지선 위치({s_stop:.1f} m)보다 충분히 길지 않습니다.")
        self._assign_moves()

    def _assign_moves(self):
        """차로별 진행방향 배분(전용차로 우선, 없으면 끝 차로 겸용)."""
        for a in self.apps:
            mv = set(a.moves.values())
            lanes = a.lanes_in
            gen = [l for l in lanes if l.kind == "T"]
            for l in lanes:
                if l.kind == "L":
                    l.moves = {"L"} if "L" in mv else set()
                elif l.kind == "R":
                    l.moves = {"R"} if "R" in mv else set()
            if "T" in mv:
                for l in gen:
                    l.moves.add("T")
            if "L" in mv and not any(l.kind == "L" for l in lanes) and gen:
                gen[0].moves.add("L")
            if "R" in mv and not any(l.kind == "R" for l in lanes) and gen:
                gen[-1].moves.add("R")
            if "T" not in mv and gen:
                # 직진 이동류가 없는 접근로(T형 부도로 등): 안쪽 차로 좌, 바깥 차로 우
                if "L" in mv and not gen[0].moves:
                    gen[0].moves.add("L")
                if "R" in mv and not gen[-1].moves:
                    gen[-1].moves.add("R")
                for l in gen:
                    if not l.moves:
                        l.moves.add("L" if "L" in mv else "R")

    # ------------------------------------------------------------ 외곽선
    def edge_pts_in(self, a: Approach, s0: float, s1: float) -> list[np.ndarray]:
        return [a.pt(s, a.W_in(s)) for s in a.stations(s0, s1, a.W_in)]

    def edge_pts_out(self, a: Approach, s0: float, s1: float) -> list[np.ndarray]:
        return [a.pt(s, -a.W_out(s)) for s in a.stations(s0, s1, a.W_out)]

    def corner_points(self, c: Corner, step=0.5) -> list[np.ndarray]:
        if c.kind != "arc":
            return [c.p1, c.p2] if c.kind == "straight" else [c.p1]
        a0 = g.ang(c.p1 - c.center)
        a1 = g.ang(c.p2 - c.center)
        sweep = a1 - a0
        while sweep > 0:
            sweep -= 2 * math.pi
        while sweep <= -2 * math.pi:
            sweep += 2 * math.pi
        return g.arc_points(c.center, c.radius, a0, a0 + sweep, step)

    def _road_polygon(self) -> Polygon:
        pts: list[np.ndarray] = []
        for a in self.apps:
            cp = self.corner_prev(a.idx)
            cn = self.corner_of(a.idx)
            L = a.cfg.length
            pts += self.edge_pts_out(a, cp.s2, L)
            pts += list(reversed(self.edge_pts_in(a, cn.s1, L)))
            pts += self.corner_points(cn)[1:-1] if cn.kind == "arc" else []
        poly = Polygon([tuple(p) for p in pts])
        self.road_valid = poly.is_valid
        if not poly.is_valid:
            poly = make_valid(poly)
            if poly.geom_type != "Polygon":
                poly = max(getattr(poly, "geoms", [poly]), key=lambda x: x.area)
        return poly

    # ------------------------------------------------------------ 검토용 영역
    def band(self, a: Approach, side: str, s0: float, s1: float, lo: PL, hi: PL) -> Polygon:
        ss = a.stations(s0, s1, lo, hi)
        sign = 1 if side == "in" else -1
        left = [a.pt(s, sign * lo(s)) for s in ss]
        right = [a.pt(s, sign * hi(s)) for s in reversed(ss)]
        return Polygon([tuple(p) for p in left + right])

    def opposing_in(self, a: Approach) -> Polygon:
        """접근로 a의 유입측(대향) 차로 영역."""
        return self.band(a, "in", a.s_mark0, a.cfg.length, PL.const(0), a.W_in + (-a.cfg.edge_strip))

    def opposing_out(self, a: Approach) -> Polygon:
        return self.band(a, "out", a.s_mark0, a.cfg.length, PL.const(0), a.W_out + (-a.cfg.edge_strip))

    def min_cross_angle(self) -> float:
        """인접 접근로 사잇각 중 최솟값(도) – 교차각 검토용."""
        return min(min(c.wedge_deg, 360 - c.wedge_deg) for c in self.corners)
