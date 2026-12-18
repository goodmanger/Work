import hashlib
import math
from pathlib import Path

import ezdxf
import numpy as np
import pytest

from intsec import geom as g
from intsec.checks import judge, run as run_checks
from intsec.config import InputError, parse
from intsec.layout import Layout
from intsec.pipeline import run
from intsec.standards import Ref, Standards
from intsec.swept import Vehicle, build_movements, evaluate, simulate

ROOT = Path(__file__).resolve().parent.parent
STD = Standards()


def base_raw(**over):
    raw = {
        "project": "시험", "center": [1000.0, 2000.0], "area_type": "도시", "signalized": True,
        "design_vehicles": ["승용자동차", "대형자동차"],
        "crosswalk": {"width": 4.0, "setback": 1.0}, "stop_line_gap": 2.0,
        "approaches": [
            {"name": n, "azimuth": az, "length": 100, "design_speed": 50, "lane_width": 3.0,
             "lanes_in": 1, "lanes_out": 1, "median": 0.0, "edge_strip": 0.5, "corner_radius": 15}
            for n, az in (("북", 0), ("동", 90), ("남", 180), ("서", 270))
        ],
    }
    raw.update(over)
    return raw


# ---------------------------------------------------------------- 회전궤적 원리
def test_tractrix_steady_state_rear_radius():
    """원 위를 계속 도는 차량의 뒷축 반경 → √(Rf² − L²) 로 수렴."""
    Rf, L = 20.0, 6.5
    ts = np.linspace(0, 6 * math.pi, 40000)
    path = [g.v(Rf * math.cos(t), Rf * math.sin(t)) for t in ts]
    veh = Vehicle("시험", 2.5, 13.0, L, 2.5, 4.0, 12.0)
    sim = simulate(veh, path, turn_sign=1, body_step=5.0)
    r_rear = np.hypot(*sim["rear_track"][-1])
    assert r_rear == pytest.approx(math.sqrt(Rf ** 2 - L ** 2), abs=0.02)


def test_min_front_axle_radius_formula():
    v = Vehicle.from_ref("대형자동차", STD.vehicle("대형자동차"))
    rr = math.sqrt(12.0 ** 2 - 6.5 ** 2) - 1.25
    assert v.min_front_axle_radius() == pytest.approx(math.hypot(rr, 6.5))
    # 바깥 앞바퀴 반경으로 되돌리면 Rmin
    assert math.hypot(rr + 1.25, 6.5) == pytest.approx(12.0)


def test_semitrailer_offtracks_more_than_single_unit():
    """같은 경로에서 세미트레일러의 안쪽 궤적이 대형자동차보다 더 안쪽."""
    path = g.path_points([("line", g.v(0, -40), g.v(0, 0)), ("arc", g.v(-20, 0), 20, 0, math.pi / 2),
                          ("line", g.v(-20, 20), g.v(-60, 20))], 0.05)
    c = g.v(-20, 0)
    res = {}
    for n in ("대형자동차", "세미트레일러"):
        sim = simulate(Vehicle.from_ref(n, STD.vehicle(n)), path, 1)
        res[n] = min(np.hypot(*(p - c)) for p in sim["rear_inner"])
    assert res["세미트레일러"] < res["대형자동차"] < 20


# ---------------------------------------------------------------- 기하구조
def test_corner_arcs_tangent_to_edges():
    lay = Layout(parse(base_raw()))
    for c in lay.corners:
        assert c.kind == "arc"
        a, b = lay.apps[c.a], lay.apps[c.b]
        # 원 중심에서 두 외곽선까지 거리 = R
        d1 = abs(float(np.dot(c.center - a.C, a.n)) - a.w_in_near())
        d2 = abs(float(np.dot(c.center - b.C, -b.n)) - b.w_out_near())
        assert d1 == pytest.approx(c.radius, abs=1e-6)
        assert d2 == pytest.approx(c.radius, abs=1e-6)
    assert lay.road_valid


def test_moves_classification_4leg():
    lay = Layout(parse(base_raw()))
    for a in lay.apps:
        assert sorted(a.moves.values()) == ["L", "R", "T"]
    north = next(a for a in lay.apps if a.name == "북")
    east = next(a for a in lay.apps if a.name == "동")
    # 북측 유입(남행) 차량이 동측으로 가면 좌회전(우측통행)
    assert north.moves[east.idx] == "L"


def test_inbound_on_right_hand_side():
    """우측통행: 북측 접근로 유입차로(남행)는 중심선 서쪽."""
    lay = Layout(parse(base_raw()))
    north = next(a for a in lay.apps if a.name == "북")
    p = north.pt(50, float(north.lanes_in[0].center(50)))
    assert p[0] < north.C[0]


def test_left_turn_lane_shift_aligns_through_lanes():
    raw = base_raw()
    raw["approaches"][0]["left_turn"] = {"lanes": 1, "width": 3.0, "storage": 30, "taper": 20}
    lay = Layout(parse(raw))
    north = next(a for a in lay.apps if a.name == "북")
    south = next(a for a in lay.apps if a.name == "남")
    thru = [l for l in north.lanes_in if l.kind == "T"][0]
    # 북측 직진차로 중심(서쪽 x) == 남측 유출차로 중심(서쪽 x) – 교차로 통과 직선 정렬
    x_in = north.pt(north.s_stop, float(thru.center(north.s_stop)))[0]
    x_out = south.pt(south.s_mark0, -float(south.lanes_out[0].center(south.s_mark0)))[0]
    assert x_in == pytest.approx(x_out)
    assert south.shift_full == pytest.approx(3.0)


def test_shared_lane_arrows():
    lay = Layout(parse(base_raw()))
    for a in lay.apps:
        assert a.lanes_in[0].moves == {"L", "T", "R"}


# ---------------------------------------------------------------- 입력 검증
def test_five_legs_refused():
    raw = base_raw()
    raw["approaches"].append(dict(raw["approaches"][0], name="북동", azimuth=45))
    with pytest.raises(InputError, match="5지 이상"):
        parse(raw)


def test_bad_area_type():
    with pytest.raises(InputError):
        parse(base_raw(area_type="시골"))


# ---------------------------------------------------------------- 판정 규칙
def test_unverified_standard_never_pass():
    assert judge("PASS", Ref(3.0, "x", "unverified")).startswith("기준 미확인")
    assert judge("PASS", Ref(None, "x", "missing")).startswith("기준 미확인")
    assert judge("FAIL", Ref(3.0, "x", "unverified")).startswith("FAIL")
    assert judge("PASS", Ref(3.0, "x", "verified")) == "PASS"


def test_checks_no_plain_pass_on_unverified():
    lay = Layout(parse(base_raw()))
    mv = build_movements(lay)
    veh = Vehicle.from_ref("승용자동차", STD.vehicle("승용자동차"))
    items = run_checks(lay, STD, [evaluate(lay, m, veh) for m in mv])
    for i in items:
        if i.basis_status.startswith("미확인"):
            assert not i.result.startswith("PASS"), i


def test_passenger_car_passes_r15():
    lay = Layout(parse(base_raw()))
    veh = Vehicle.from_ref("승용자동차", STD.vehicle("승용자동차"))
    for m in build_movements(lay):
        r = evaluate(lay, m, veh)
        assert r["status"] in ("PASS", "조건부 PASS"), (m.move, r["issues"])


# ---------------------------------------------------------------- 출력
def test_pipeline_outputs(tmp_path):
    res = run(ROOT / "examples" / "4지_도시부.yaml", tmp_path, png=False)
    doc = ezdxf.readfile(res.files["dxf"])
    for lyr in ("INT-ALIGN", "INT-EDGE", "INT-LANE", "INT-ARROW", "INT-CROSS", "INT-MARK", "INT-SWEPT-WB"):
        assert lyr in doc.layers
    msp = doc.modelspace()
    assert len(msp.query("ARC[layer=='INT-EDGE']")) == 4
    assert len(msp.query("LWPOLYLINE[layer=='INT-ARROW']")) > 0
    assert res.files["xlsx"].exists() and res.files["md"].exists()


def test_base_dxf_preserved(tmp_path):
    base = tmp_path / "기존도면.dxf"
    doc = ezdxf.new("R2018")
    doc.layers.add("기존-도로")
    doc.modelspace().add_line((1000, 1900), (1000, 2100), dxfattribs={"layer": "기존-도로"})
    doc.saveas(base)
    before = hashlib.md5(base.read_bytes()).hexdigest()
    yml = tmp_path / "조건.yaml"
    import yaml
    yml.write_text(yaml.safe_dump(base_raw(base_dxf=str(base)), allow_unicode=True), encoding="utf-8")
    res = run(yml, tmp_path / "out", png=False)
    assert hashlib.md5(base.read_bytes()).hexdigest() == before
    out = ezdxf.readfile(res.files["dxf"])
    assert len(out.modelspace().query("LINE[layer=='기존-도로']")) == 1
    assert "INT-EDGE" in out.layers
