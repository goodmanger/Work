import math

import pytest

from app import alignment as al


def test_straight_line_left_right():
    # 동쪽으로 진행하는 100 m 직선, 시점 STA 1+000
    line = [[0, 0], [100, 0]]
    r = al.station_of(line, 30, 5, start_sta=1000)
    assert r.sta == pytest.approx(1030)
    assert r.offset == pytest.approx(5)
    assert r.side == "L"  # 진행방향(동) 기준 북쪽 = 좌측
    r = al.station_of(line, 30, -7.5, start_sta=1000)
    assert r.side == "R" and r.offset == pytest.approx(7.5)


def test_polyline_cumulative():
    line = [[0, 0], [100, 0], [100, 100]]  # 동→북 꺾임
    r = al.station_of(line, 103, 40)
    assert r.chainage == pytest.approx(140)
    assert r.side == "R" and r.offset == pytest.approx(3)


def test_out_of_range():
    line = [[0, 0], [100, 0]]
    r = al.station_of(line, -10, 2)
    assert r.status == "before_start" and r.chainage == pytest.approx(-10) and r.offset == pytest.approx(2)
    r = al.station_of(line, 120, -2)
    assert r.status == "after_end" and r.chainage == pytest.approx(120) and r.side == "R"


def test_arc_flattened_matches_true_arc():
    # R=100 원곡선 90° (호장 = πR/2 = 157.0796) 를 0.01 m 편차로 분할 → 길이 오차 검산
    import ezdxf
    from app.dxf_service import entity_to_geom
    doc = ezdxf.new()
    msp = doc.modelspace()
    arc = msp.add_arc((0, 0), 100, 0, 90)
    # 표시용(s=0.01): 이론 오차 s/(3R)·L = 5.2 mm
    L = al.polyline_length(entity_to_geom(arc)[1])
    assert math.pi * 50 - L == pytest.approx(0.01 / 300 * math.pi * 50, rel=0.05)
    # STA용(s=0.001): 0.5 mm
    pts = entity_to_geom(arc, 0.001)[1]
    L = al.polyline_length(pts)
    assert 0 < math.pi * 50 - L < 0.0006
    # 벌지 폴리선(반시계 90°, tan(22.5°))도 동일해야 함
    pl = msp.add_lwpolyline([(100, 0, math.tan(math.pi / 8)), (0, 100, 0)], format="xyb")
    pts2 = entity_to_geom(pl, 0.001)[1]
    assert al.polyline_length(pts2) == pytest.approx(math.pi * 50, abs=0.0006)
    assert max(abs(math.hypot(*p) - 100) for p in pts2) < 1e-9  # 분할점은 원 위
    # 호 중간점 바깥 2 m 지점: STA = 호장/2, 진행(반시계) 기준 우측
    q = (102 * math.cos(math.pi / 4), 102 * math.sin(math.pi / 4))
    r = al.station_of(pts, *q)
    assert r.chainage == pytest.approx(math.pi * 25, abs=0.001)
    assert r.offset == pytest.approx(2, abs=0.001) and r.side == "R"


def test_format_sta():
    assert al.format_sta(1234.567) == "1+234.57"
    assert al.format_sta(0) == "0+000.00"
    assert al.format_sta(999.999) == "1+000.00"
    assert al.format_sta(-12.3) == "-0+012.30"


def test_duplicate_points():
    r = al.station_of([[0, 0], [0, 0], [50, 0]], 25, 1)
    assert r.chainage == pytest.approx(25)
    with pytest.raises(ValueError):
        al.station_of([[1, 1], [1, 1]], 0, 0)
