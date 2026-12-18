"""기준값 표(standards/standards.yaml) 읽기. 모든 기준 수치는 이 표에서만 가져온다."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "standards" / "standards.yaml"

STATUS_KO = {"verified": "확인", "unverified": "미확인(원문 대조 전)", "missing": "미확인(원문 필요)"}


@dataclass
class Ref:
    value: object
    source: str
    status: str

    @property
    def verified(self) -> bool:
        return self.status == "verified"

    @property
    def status_ko(self) -> str:
        return STATUS_KO.get(self.status, self.status)


class Standards:
    def __init__(self, path: str | Path = DEFAULT_PATH):
        self.path = Path(path)
        self.raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))

    def _sec(self, key: str) -> dict:
        if key not in self.raw:
            raise KeyError(f"standards.yaml 에 '{key}' 항목이 없습니다.")
        return self.raw[key]

    def vehicle(self, name: str) -> Ref:
        sec = self._sec("design_vehicles")
        veh = sec["vehicles"].get(name)
        if veh is None:
            raise KeyError(f"설계기준자동차 '{name}' 이 기준표에 없습니다. 가능: {', '.join(sec['vehicles'])}")
        return Ref(dict(veh), sec["source"], sec["status"])

    def vehicle_names(self) -> list[str]:
        return list(self._sec("design_vehicles")["vehicles"])

    def lane_width_min(self, speed: float, area: str) -> Ref:
        sec = self._sec("lane_width")
        col = 1 if area == "지방" else 2
        for row in sec["table"]:
            if speed >= row[0]:
                return Ref(row[col], sec["source"], sec["status"])
        return Ref(None, sec["source"], "missing")

    def simple(self, key: str, field: str) -> Ref:
        sec = self._sec(key)
        return Ref(sec.get(field), sec["source"], sec["status"])

    def marking(self, field: str):
        return self._sec("markings")[field]

    def table(self) -> list[tuple[str, str, str]]:
        """검토서 '적용기준' 목록: (항목, 출처, 상태)."""
        rows = []
        for key, sec in self.raw.items():
            if isinstance(sec, dict) and "source" in sec:
                rows.append((key, sec["source"], STATUS_KO.get(sec["status"], sec["status"])))
        return rows
