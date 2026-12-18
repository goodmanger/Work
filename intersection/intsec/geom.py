"""기본 기하 함수. 좌표는 CAD 평면(X=동, Y=북, m)."""
from __future__ import annotations

import math

import numpy as np

Vec = np.ndarray


def v(x: float, y: float) -> Vec:
    return np.array([float(x), float(y)])


def az_to_unit(az_deg: float) -> Vec:
    """진북 기준 시계방향 방위각 → 단위벡터."""
    a = math.radians(az_deg)
    return v(math.sin(a), math.cos(a))


def rot90(d: Vec) -> Vec:
    """반시계 90° 회전."""
    return v(-d[1], d[0])


def norm(d: Vec) -> Vec:
    n = float(np.hypot(d[0], d[1]))
    if n < 1e-12:
        raise ValueError("길이 0 벡터")
    return d / n


def cross(a: Vec, b: Vec) -> float:
    return float(a[0] * b[1] - a[1] * b[0])


def ang(d: Vec) -> float:
    """수학 각도(라디안, +X 기준 반시계)."""
    return math.atan2(d[1], d[0])


def signed_angle(a: Vec, b: Vec) -> float:
    """a → b 회전각(라디안, 반시계 +, -π~π)."""
    return math.atan2(cross(a, b), float(np.dot(a, b)))


def ccw_angle(a: Vec, b: Vec) -> float:
    """a에서 반시계로 b까지 각(라디안, 0~2π)."""
    t = signed_angle(a, b)
    return t if t >= 0 else t + 2 * math.pi


def line_intersection(p1: Vec, d1: Vec, p2: Vec, d2: Vec) -> tuple[Vec, float, float] | None:
    """p1+t1·d1 = p2+t2·d2 의 교점. 평행이면 None."""
    den = cross(d1, d2)
    if abs(den) < 1e-9:
        return None
    w = p2 - p1
    t1 = cross(w, d2) / den
    t2 = cross(w, d1) / den
    return p1 + t1 * d1, t1, t2


def fillet(p1: Vec, a: Vec, p2: Vec, b: Vec, radius: float):
    """진행방향 a인 직선(p1 통과)에서 진행방향 b인 직선(p2 통과)으로 이어지는 원곡선.

    반환: dict(X 교점, T 접선길이, t1/t2 접점, center, radius, delta 편각(반시계+))
    """
    hit = line_intersection(p1, a, p2, b)
    if hit is None:
        return None
    x, _, _ = hit
    delta = signed_angle(a, b)
    if abs(delta) < 1e-6:
        return None
    tl = radius * math.tan(abs(delta) / 2)
    t1 = x - a * tl
    t2 = x + b * tl
    side = rot90(a) if delta > 0 else -rot90(a)
    center = t1 + side * radius
    return {"X": x, "T": tl, "t1": t1, "t2": t2, "center": center, "radius": radius, "delta": delta}


def arc_points(center: Vec, radius: float, a_start: float, a_end: float, step: float = 0.5) -> list[Vec]:
    """a_start → a_end (라디안, 부호대로 회전) 원호 점열."""
    sweep = a_end - a_start
    n = max(2, int(abs(sweep) * radius / step) + 1)
    return [center + radius * v(math.cos(a_start + sweep * k / (n - 1)), math.sin(a_start + sweep * k / (n - 1)))
            for k in range(n)]


def path_points(segments: list[tuple], step: float) -> list[Vec]:
    """('line', p0, p1) / ('poly', [점...]) / ('arc', center, r, a0, a1) 구간들을 일정 간격 점열로."""
    expanded = []
    for seg in segments:
        if seg[0] == "poly":
            expanded += [("line", p, q) for p, q in zip(seg[1], seg[1][1:])]
        else:
            expanded.append(seg)
    pts: list[Vec] = []
    for seg in expanded:
        if seg[0] == "line":
            _, p0, p1 = seg
            length = float(np.hypot(*(p1 - p0)))
            n = max(1, int(length / step))
            new = [p0 + (p1 - p0) * k / n for k in range(n + 1)]
        else:
            _, c, r, a0, a1 = seg
            n = max(1, int(abs(a1 - a0) * r / step))
            new = [c + r * v(math.cos(a0 + (a1 - a0) * k / n), math.sin(a0 + (a1 - a0) * k / n)) for k in range(n + 1)]
        if pts and new and np.hypot(*(pts[-1] - new[0])) < 1e-9:
            new = new[1:]
        pts.extend(new)
    return pts
