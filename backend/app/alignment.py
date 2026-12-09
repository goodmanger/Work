"""중심선 기준 측점(STA) 및 좌우 이격거리 계산.

원리
- 중심선 폴리라인 P0..Pn (평면직각좌표, 단위 m) 각 세그먼트 AB에 대해 점 Q를 정사영한다.
  t = (AQ·AB)/|AB|²  (0~1로 제한) → 최근접점 H = A + t·AB
- 수평거리 |QH| 가 최소인 세그먼트를 채택한다.
- STA = 시작 STA + (A까지 누적거리) + t·|AB|
- 좌우 판정: 진행방향 AB와 AQ의 외적 z = ABx·AQy − ABy·AQx
  z > 0 이면 진행방향 기준 좌측, z < 0 이면 우측 (X=동향, Y=북향 우수좌표계 기준)

적용 조건
- 좌표는 평면직각좌표계(TM, UTM-K)여야 한다. 경위도(도 단위)에서는 거리가 성립하지 않는다.
- 곡선부는 DXF 호(ARC, 벌지)를 현-호 최대편차 s=0.001 m 이하로 정확히 분할한 폴리라인으로 계산한다.
  분할현 합의 호장 대비 상대오차 ≈ s/(3R) (R=100 m → 3.3e-6, 곡선 157 m당 약 0.5 mm 짧음).
  SPLINE은 ezdxf 근사 분할을 사용한다.
- 측점방정식(Station Equation), 종단·편경사는 미반영(후속: LandXML Alignment).
- 결과는 일반 GPS(수 m 오차) 현장 참고용이며 측량 성과가 아니다.
"""
import math
from dataclasses import dataclass


@dataclass
class StationResult:
    sta: float               # 측점 (m)
    offset: float            # 중심선 수평 이격거리 (m, 항상 양수)
    side: str                # "L" | "R" | "C"
    chainage: float          # 시점부터 누적거리 (m)
    nearest: tuple[float, float]
    segment: int
    status: str              # "within" | "before_start" | "after_end"

    def as_dict(self) -> dict:
        return {
            "sta": round(self.sta, 3),
            "sta_text": format_sta(self.sta),
            "offset": round(self.offset, 3),
            "side": self.side,
            "side_text": {"L": "좌측", "R": "우측", "C": "중심"}[self.side],
            "chainage": round(self.chainage, 3),
            "nearest": [self.nearest[0], self.nearest[1]],
            "segment": self.segment,
            "status": self.status,
        }


def clean_coords(coords: list) -> list[tuple[float, float]]:
    """연속 중복점 제거(길이 0 세그먼트 방지)."""
    out: list[tuple[float, float]] = []
    for c in coords:
        p = (float(c[0]), float(c[1]))
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 1e-9:
            out.append(p)
    if len(out) < 2:
        raise ValueError("중심선은 서로 다른 2개 이상의 점이 필요합니다.")
    return out


def polyline_length(coords) -> float:
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(coords, coords[1:]))


def station_of(coords, x: float, y: float, start_sta: float = 0.0) -> StationResult:
    pts = clean_coords(coords)
    best = None  # (dist2, i, t_clamped, t_raw, cum_at_A, seglen)
    cum = 0.0
    for i in range(len(pts) - 1):
        ax, ay = pts[i]
        bx, by = pts[i + 1]
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        seglen = math.sqrt(seg2)
        t_raw = ((x - ax) * dx + (y - ay) * dy) / seg2
        t = min(1.0, max(0.0, t_raw))
        hx, hy = ax + t * dx, ay + t * dy
        d2 = (x - hx) ** 2 + (y - hy) ** 2
        if best is None or d2 < best[0] - 1e-12:
            best = (d2, i, t, t_raw, cum, seglen)
        cum += seglen

    d2, i, t, t_raw, cum_a, seglen = best
    ax, ay = pts[i]
    bx, by = pts[i + 1]
    dx, dy = bx - ax, by - ay
    nx, ny = ax + t * dx, ay + t * dy

    status = "within"
    if i == 0 and t_raw < 0:
        status = "before_start"
    elif i == len(pts) - 2 and t_raw > 1:
        status = "after_end"

    if status == "within":
        cross = dx * (y - ay) - dy * (x - ax)
        offset = math.sqrt(d2)
    else:
        # 구간 밖: 단부 세그먼트 연장선 기준 수직거리/좌우를 산출(STA는 연장선상 값)
        cross = dx * (y - ay) - dy * (x - ax)
        offset = abs(cross) / seglen
    side = "C" if offset < 0.0005 else ("L" if cross > 0 else "R")

    if status == "before_start":
        chainage = t_raw * seglen  # 음수
    elif status == "after_end":
        chainage = cum_a + t_raw * seglen
    else:
        chainage = cum_a + t * seglen

    return StationResult(
        sta=start_sta + chainage, offset=offset, side=side, chainage=chainage,
        nearest=(nx, ny), segment=i, status=status,
    )


def format_sta(sta: float, decimals: int = 2) -> str:
    """STA 표기: km + m (예: 1+234.56). 음수는 '-0+012.30'."""
    sign = "-" if sta < 0 else ""
    v = round(abs(sta), decimals)
    km = int(v // 1000)
    m = v - km * 1000
    width = 4 + decimals if decimals else 3
    return f"{sign}{km}+{m:0{width}.{decimals}f}"
