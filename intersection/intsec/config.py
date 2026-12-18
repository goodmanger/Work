"""설계조건 입력(YAML) 읽기·검증."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


class InputError(ValueError):
    """입력 조건 오류(사용자에게 그대로 보여줄 메시지)."""


@dataclass
class TurnLane:
    lanes: int
    width: float
    storage: float   # 정지선부터 전폭 구간 길이(대기+감속)
    taper: float     # 테이퍼(변이구간) 길이

    @property
    def total_width(self) -> float:
        return self.lanes * self.width


@dataclass
class ApproachIn:
    name: str
    azimuth: float
    length: float
    design_speed: float
    lane_width: float
    lanes_in: int
    lanes_out: int
    median: float
    edge_strip: float
    corner_radius: float
    left_turn: TurnLane | None
    right_turn: TurnLane | None
    left_turn_path_radius: float | None = None


@dataclass
class Crosswalk:
    width: float
    setback: float


@dataclass
class Design:
    project: str
    center: tuple[float, float]
    area_type: str
    signalized: bool
    base_dxf: Path | None
    design_vehicles: list[str]
    crosswalk: Crosswalk | None
    stop_line_gap: float
    approaches: list[ApproachIn]
    source_path: Path | None = None
    assumptions: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def _num(d: dict, key: str, where: str, default=None, positive=True, allow_zero=False):
    if key not in d or d[key] is None:
        if default is None:
            raise InputError(f"{where}: '{key}' 값이 없습니다.")
        return default
    try:
        val = float(d[key])
    except (TypeError, ValueError):
        raise InputError(f"{where}: '{key}' 값({d[key]!r})이 숫자가 아닙니다.") from None
    if positive and (val < 0 or (val == 0 and not allow_zero)):
        raise InputError(f"{where}: '{key}' 값({val})은 0보다 커야 합니다.")
    return val


def _turn(d, where: str) -> TurnLane | None:
    if not d:
        return None
    if not isinstance(d, dict):
        raise InputError(f"{where}: 회전차로는 {{lanes, width, storage, taper}} 형식이어야 합니다.")
    lanes = int(_num(d, "lanes", where, default=1))
    return TurnLane(lanes=lanes, width=_num(d, "width", where), storage=_num(d, "storage", where),
                    taper=_num(d, "taper", where))


def load(path: str | Path) -> Design:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        raw = yaml.safe_load(path.read_text(encoding="cp949"))
    if not isinstance(raw, dict):
        raise InputError("설계조건 파일 형식이 올바르지 않습니다.")
    d = parse(raw)
    d.source_path = path
    if d.base_dxf is not None and not d.base_dxf.is_absolute():
        d.base_dxf = (path.parent / d.base_dxf).resolve()
    return d


def parse(raw: dict) -> Design:
    assumptions: list[str] = []
    missing: list[str] = []

    center = raw.get("center")
    if not (isinstance(center, (list, tuple)) and len(center) == 2):
        raise InputError("center: [X, Y] 형식으로 교차로 중심점을 입력하세요.")
    area = str(raw.get("area_type", "") or "")
    if area not in ("도시", "지방"):
        raise InputError("area_type 은 '도시' 또는 '지방' 이어야 합니다.")

    cw_raw = raw.get("crosswalk")
    crosswalk = None
    if cw_raw:
        crosswalk = Crosswalk(width=_num(cw_raw, "width", "crosswalk"),
                              setback=_num(cw_raw, "setback", "crosswalk", default=1.0, allow_zero=True))

    vehicles = raw.get("design_vehicles") or []
    if not vehicles:
        vehicles = ["승용자동차", "대형자동차"]
        assumptions.append("설계기준자동차 미입력 → 승용자동차·대형자동차로 검토")

    apps_raw = raw.get("approaches") or []
    if len(apps_raw) < 3:
        raise InputError("접근로는 3개 이상이어야 합니다.")
    if len(apps_raw) >= 5:
        raise InputError(
            "5지 이상 평면교차로는 자동 작성하지 않습니다(지침 3.D). 다음 대안을 먼저 검토하십시오: "
            "① 접속도로 위치 변경으로 4지 이하 구성 ② 교차로 분할 ③ 기존도로 일부 이설·우회 접속 ④ 입체교차.")

    approaches = []
    names = set()
    for k, a in enumerate(apps_raw):
        where = f"approaches[{k}]"
        name = str(a.get("name") or f"접근로{k + 1}")
        if name in names:
            raise InputError(f"{where}: 접근로 이름 '{name}' 이 중복됩니다.")
        names.add(name)
        where = f"접근로 '{name}'"
        if a.get("lane_width") is None:
            raise InputError(f"{where}: lane_width(차로폭)가 없습니다.")
        if a.get("median") is None:
            assumptions.append(f"{name}: 중앙분리대 폭 미입력 → 0 (복선 중앙선)")
        if a.get("edge_strip") is None:
            assumptions.append(f"{name}: 측대·길어깨 폭 미입력 → 0.5 m")
        if a.get("corner_radius") is None:
            missing.append(f"{name}: 우각부 곡선반경 미입력 → 15 m 가정(회전궤적 검토로 확인)")
        app = ApproachIn(
            name=name,
            azimuth=_num(a, "azimuth", where, positive=False) % 360.0,
            length=_num(a, "length", where, default=100.0),
            design_speed=_num(a, "design_speed", where),
            lane_width=_num(a, "lane_width", where),
            lanes_in=int(_num(a, "lanes_in", where)),
            lanes_out=int(_num(a, "lanes_out", where)),
            median=_num(a, "median", where, default=0.0, allow_zero=True),
            edge_strip=_num(a, "edge_strip", where, default=0.5, allow_zero=True),
            corner_radius=_num(a, "corner_radius", where, default=15.0),
            left_turn=_turn(a.get("left_turn"), where + " left_turn"),
            right_turn=_turn(a.get("right_turn"), where + " right_turn"),
            left_turn_path_radius=(None if a.get("left_turn_path_radius") is None
                                   else _num(a, "left_turn_path_radius", where)),
        )
        approaches.append(app)

    # 같은 방향 접근로 금지
    azs = sorted(a.azimuth for a in approaches)
    for x, y in zip(azs, azs[1:] + [azs[0] + 360]):
        if y - x < 15:
            raise InputError(f"방위각 {x % 360:.1f}°, {y % 360:.1f}° 접근로가 너무 가깝습니다(15° 미만).")

    base = raw.get("base_dxf")
    missing.append("교통량(방향별·회전별·차종별) 미입력 → 좌회전차로 대기길이·용량 미산정, 입력값 그대로 사용")
    missing.append("종단경사·종단곡선 미입력 → 평면만 검토")

    return Design(
        project=str(raw.get("project") or "교차로 설계"),
        center=(float(center[0]), float(center[1])),
        area_type=area,
        signalized=bool(raw.get("signalized", True)),
        base_dxf=Path(base) if base else None,
        design_vehicles=[str(x) for x in vehicles],
        crosswalk=crosswalk,
        stop_line_gap=_num(raw, "stop_line_gap", "stop_line_gap", default=2.0, allow_zero=True),
        approaches=approaches,
        assumptions=assumptions,
        missing=missing,
    )
