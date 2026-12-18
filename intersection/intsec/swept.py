"""설계기준자동차 회전궤적 계산.

원리
- 앞축 중심이 주행 유도선(진입차로 중심 → 원곡선 → 진출차로 중심)을 따라간다.
- 뒷축 중심은 앞축과의 거리(축간거리 L)를 유지하며 앞축 쪽으로 끌려간다(추종곡선, tractrix).
  작은 간격 ds로 앞축을 옮길 때 뒷축 = 앞축 − L·(앞축 − 이전 뒷축)/|앞축 − 이전 뒷축|.
- 세미트레일러는 트랙터 뒷축 부근 연결점(킹핀)을 트레일러 앞점으로 보고 같은 방식을 한 번 더 적용한다.
- 차체 직사각형을 경로를 따라 겹쳐(합집합) 차체 점유 범위(포락선)를 구한다.

최소회전반지름(바깥쪽 앞바퀴 기준) Rmin 에서 앞축 중심이 낼 수 있는 최소 반경
  뒷축 중심 반경 Rr = √(Rmin² − L²) − W/2,  앞축 중심 반경 Rf = √(Rr² + L²)
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from . import geom as g
from .layout import Layout, Lane

LAYER_CODE = {"승용자동차": "PC", "소형자동차": "SU", "대형자동차": "LV", "세미트레일러": "WB"}


@dataclass
class Vehicle:
    name: str
    width: float
    length: float
    wheelbase: float
    front_overhang: float
    rear_overhang: float
    min_turn_radius: float
    trailer_wheelbase: float | None = None
    kingpin_offset: float = 0.0
    tractor_rear_overhang: float = 0.0
    trailer_front_overhang: float = 0.0
    source: str = ""
    status: str = ""

    @classmethod
    def from_ref(cls, name: str, ref) -> "Vehicle":
        p = ref.value
        return cls(name=name, width=p["width"], length=p["length"], wheelbase=p["wheelbase"],
                   front_overhang=p["front_overhang"], rear_overhang=p["rear_overhang"],
                   min_turn_radius=p["min_turn_radius"], trailer_wheelbase=p.get("trailer_wheelbase"),
                   kingpin_offset=p.get("kingpin_offset", 0.0),
                   tractor_rear_overhang=p.get("tractor_rear_overhang", 0.0),
                   trailer_front_overhang=p.get("trailer_front_overhang", 0.0),
                   source=ref.source, status=ref.status)

    @property
    def is_semi(self) -> bool:
        return self.trailer_wheelbase is not None

    @property
    def code(self) -> str:
        return LAYER_CODE.get(self.name, "V")

    def min_front_axle_radius(self) -> float:
        L, W, R = self.wheelbase, self.width, self.min_turn_radius
        rr = math.sqrt(max(R * R - L * L, 0.0)) - W / 2
        return math.sqrt(rr * rr + L * L)


def _rect(front_c, rear_c, h, half_w) -> Polygon:
    p = g.rot90(h) * half_w
    return Polygon([tuple(front_c + p), tuple(front_c - p), tuple(rear_c - p), tuple(rear_c + p)])


def simulate(veh: Vehicle, path: list[np.ndarray], turn_sign: int, body_step: float = 0.2) -> dict:
    """앞축 경로(path, 간격 ≤ 0.05 m 권장)를 따라 차량 궤적 계산.

    turn_sign: 좌회전(반시계) +1, 우회전 −1. 안쪽은 진행방향 기준 turn_sign 쪽.
    """
    F = path
    h0 = g.norm(F[1] - F[0])
    R = F[0] - h0 * veh.wheelbase
    T = None
    if veh.is_semi:
        K = R + h0 * veh.kingpin_offset
        T = K - h0 * veh.trailer_wheelbase
    bodies = []
    rear_track, front_outer, rear_inner = [], [], []
    dist = 0.0
    next_body = 0.0
    hw = veh.width / 2
    for k, f in enumerate(F):
        if k > 0:
            dist += float(np.hypot(*(f - F[k - 1])))
            R = f - veh.wheelbase * g.norm(f - R)
        h = g.norm(f - R)
        p = g.rot90(h)
        if veh.is_semi:
            K = R + h * veh.kingpin_offset
            T = K - veh.trailer_wheelbase * g.norm(K - T)
            h2 = g.norm(K - T)
            p2 = g.rot90(h2)
            inner_rear = T + p2 * hw * turn_sign
        else:
            inner_rear = R + p * hw * turn_sign
        front_outer.append(f + h * veh.front_overhang - p * hw * turn_sign)
        rear_inner.append(inner_rear)
        rear_track.append(T if veh.is_semi else R)
        if dist >= next_body or k == len(F) - 1:
            next_body += body_step
            if veh.is_semi:
                bodies.append(_rect(f + h * veh.front_overhang, R - h * veh.tractor_rear_overhang, h, hw))
                bodies.append(_rect(K + h2 * veh.trailer_front_overhang, T - h2 * veh.rear_overhang, h2, hw))
            else:
                bodies.append(_rect(f + h * veh.front_overhang, R - h * veh.rear_overhang, h, hw))
    env = unary_union(bodies).buffer(0)
    return {"envelope": env, "front_path": F, "front_outer": front_outer, "rear_inner": rear_inner,
            "rear_track": rear_track, "final_body": bodies[-1]}


@dataclass
class Movement:
    origin: int
    target: int
    move: str                 # L / R
    lane_in: Lane
    lane_out: Lane
    fillet: dict
    radius: float
    radius_basis: str
    segments: list
    path: list
    sT1: float                # 원곡선 시점의 진입 접근로 측점
    sT2: float                # 원곡선 종점의 진출 접근로 측점
    ok: bool = True
    problem: str = ""


def build_movements(lay: Layout, step: float = 0.05) -> list[Movement]:
    res = []
    for a in lay.apps:
        for tgt, mv in a.moves.items():
            if mv not in ("L", "R"):
                continue
            b = lay.apps[tgt]
            cand = [l for l in a.lanes_in if mv in l.moves]
            if not cand or not b.lanes_out:
                continue
            lane_in = min(cand, key=lambda l: l.index) if mv == "L" else max(cand, key=lambda l: l.index)
            lane_out = b.lanes_out[0] if mv == "L" else b.lanes_out[-1]
            off1 = float(lane_in.center(a.s_stop))
            off2 = float(lane_out.center(b.s_mark0))
            p1 = a.pt(a.s_stop, off1)
            p2 = b.pt(b.s_mark0, -off2)
            hd_in, hd_out = -a.u, b.u
            hit = g.line_intersection(p1, hd_in, p2, hd_out)
            delta = abs(g.signed_angle(hd_in, hd_out))
            if hit is None:
                continue
            X = hit[0]
            sXa = float(np.dot(X - a.C, a.u))
            sXb = float(np.dot(X - b.C, b.u))
            t_max = min(a.s_stop - sXa, b.s_mark0 - sXb)
            if mv == "R":
                c = lay.corner_of(a.idx)
                d1 = a.w_in_near() - off1
                d2 = b.w_out_near() - off2
                radius = c.radius + (d1 + d2) / 2 if c.kind == "arc" else max(t_max, 1.0) / math.tan(delta / 2)
                basis = f"우각부 R{c.radius:.1f} 동심(차로중심까지 평균 {((d1 + d2) / 2):.2f} m 가산)"
            elif a.cfg.left_turn_path_radius:
                radius = a.cfg.left_turn_path_radius
                basis = "입력값(left_turn_path_radius)"
            else:
                radius = t_max / math.tan(delta / 2) if t_max > 0 else 0.0
                basis = "정지선~진출 횡단보도 사이 최대 반경(가정)"
            if radius <= 0.5:
                res.append(Movement(a.idx, tgt, mv, lane_in, lane_out, {}, radius, basis, [], [], 0, 0,
                                    ok=False, problem="정지선과 진출부 사이에 회전 원곡선을 둘 공간이 없음"))
                continue
            f = g.fillet(p1, hd_in, p2, hd_out, radius)
            sT1 = float(np.dot(f["t1"] - a.C, a.u))
            sT2 = float(np.dot(f["t2"] - b.C, b.u))
            # 직선부는 차로 중심선 형상(테이퍼 포함)을 따라간다
            s_lead = max(sT1 + 5.0, min(sT1 + 45.0, a.cfg.length - 1))
            s_tail = max(sT2 + 5.0, min(sT2 + 45.0, b.cfg.length - 1))
            lead = [a.pt(s, float(lane_in.center(s)))
                    for s in reversed(a.stations(sT1, s_lead, lane_in.inner, lane_in.outer))]
            tail = [b.pt(s, -float(lane_out.center(s)))
                    for s in b.stations(sT2, s_tail, lane_out.inner, lane_out.outer)]
            lead[-1] = f["t1"]
            tail[0] = f["t2"]
            a0 = g.ang(f["t1"] - f["center"])
            segs = [("poly", lead),
                    ("arc", f["center"], radius, a0, a0 + f["delta"]),
                    ("poly", tail)]
            res.append(Movement(a.idx, tgt, mv, lane_in, lane_out, f, radius, basis, segs,
                                g.path_points(segs, step), sT1, sT2))
    return res


def evaluate(lay: Layout, mvt: Movement, veh: Vehicle) -> dict:
    """한 이동류·한 차량의 궤적과 판정."""
    a, b = lay.apps[mvt.origin], lay.apps[mvt.target]
    out = {"movement": mvt, "vehicle": veh, "sim": None, "status": "FAIL", "issues": [],
           "rf_min": veh.min_front_axle_radius()}
    if not mvt.ok:
        out["issues"].append(mvt.problem)
        return out
    sign = 1 if mvt.move == "L" else -1
    sim = simulate(veh, mvt.path, sign)
    out["sim"] = sim
    env = sim["envelope"]
    issues = []
    status = "PASS"
    if mvt.radius + 1e-6 < out["rf_min"]:
        issues.append(f"주행 유도 반경 {mvt.radius:.1f} m < 앞축 최소 회전반경 {out['rf_min']:.1f} m (주행 불가)")
        status = "FAIL"
    outside = env.difference(lay.road)
    depth = 0.0
    if outside.area > 0.01:
        bnd = lay.road.boundary
        for geom in getattr(outside, "geoms", [outside]):
            for xy in geom.exterior.coords:
                depth = max(depth, bnd.distance(Point(xy)))
    out["offroad_area"] = outside.area
    out["offroad_depth"] = depth
    if depth > 0.02:
        issues.append(f"차도 외곽(연석) 침범 최대 {depth:.2f} m, 면적 {outside.area:.1f} m²")
        status = "FAIL"

    # 대향차로 침범: 진출 접근로 유입측, 진입 접근로 유출측
    enc = 0.0
    for poly, app, sgn in ((lay.opposing_in(b), b, 1), (lay.opposing_out(a), a, -1)):
        inter = env.intersection(poly)
        if inter.area > 0.01:
            for geom in getattr(inter, "geoms", [inter]):
                if hasattr(geom, "exterior"):
                    for xy in geom.exterior.coords:
                        enc = max(enc, sgn * float(np.dot(np.array(xy) - app.C, app.n)) - app.m2)
    out["opposing_depth"] = enc
    if enc > 0.05:
        issues.append(f"대향차로 침범 최대 {enc:.2f} m")
        if status == "PASS":
            status = "조건부 PASS"

    # 진출 시 인접 동방향 차로 사용
    others = [l for l in b.lanes_out if l is not mvt.lane_out]
    adj = 0.0
    for l in others:
        inter = env.intersection(lay.band(b, "out", b.s_mark0, b.cfg.length, l.inner, l.outer))
        adj += inter.area
    out["adjacent_area"] = adj
    if adj > 0.5:
        issues.append(f"진출 시 인접 동방향 차로 사용(면적 {adj:.1f} m²)")
        if status == "PASS":
            status = "조건부 PASS"
    out["issues"] = issues
    out["status"] = status
    return out
