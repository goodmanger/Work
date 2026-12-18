"""설계 자체검토 (지침 8). 판정: PASS / 조건부 PASS / FAIL / 기준 미확인 / 미검토."""
from __future__ import annotations

from dataclasses import dataclass

from .layout import Layout
from .standards import Ref, Standards

MOVE_KO = {"L": "좌회전", "T": "직진", "R": "우회전"}


@dataclass
class Item:
    group: str
    target: str
    value: str
    criterion: str
    basis: str
    basis_status: str
    result: str
    note: str = ""


def judge(calc: str, ref: Ref | None) -> str:
    """계산 판정(calc: PASS/조건부 PASS/FAIL)과 기준 확인상태를 합친 최종 판정."""
    if ref is None:
        return calc
    if ref.value is None and ref.status == "missing":
        return "기준 미확인(원문 필요)"
    if calc == "FAIL":
        return "FAIL" if ref.verified else "FAIL(기준 원문 대조 필요)"
    if ref.verified:
        return calc
    return f"기준 미확인(계산상 {calc})"


def run(lay: Layout, std: Standards, swept_results: list) -> list[Item]:
    d = lay.d
    items: list[Item] = []
    add = items.append

    # 1. 교차로 형식
    n = len(lay.apps)
    add(Item("교차로 형식", "전체", f"{n}지 평면교차", "4지 이하(5지 이상은 대안 검토)", "사용자 지침 3.D",
             "-", "PASS" if n <= 4 else "FAIL",
             "형식 선정(평면/회전/입체) 근거는 교통량 자료 확보 후 검토의견으로 작성"))

    # 2. 교차각
    ref = std.simple("intersection_angle", "min_deg")
    ang = lay.min_cross_angle()
    calc = "PASS" if ref.value is None or ang >= ref.value else "FAIL"
    add(Item("교차각", "최소 사잇각", f"{ang:.1f}°", f"{ref.value}°" if ref.value else "원문 필요",
             ref.source, ref.status_ko, judge(calc, ref),
             "사각교차(직각과 차이 큼)는 시인성·횡단거리 불리" if ang < 75 else ""))

    # 3. 차로폭 / 회전차로 폭
    for a in lay.apps:
        c = a.cfg
        ref = std.lane_width_min(c.design_speed, d.area_type)
        calc = "PASS" if ref.value is not None and c.lane_width >= ref.value else "FAIL"
        add(Item("차로폭", a.name, f"{c.lane_width:.2f} m (V={c.design_speed:.0f}, {d.area_type})",
                 f"{ref.value:.2f} m 이상" if ref.value else "-", ref.source, ref.status_ko, judge(calc, ref)))
        for kind, t in (("좌회전차로 폭", c.left_turn), ("우회전차로 폭", c.right_turn)):
            if not t:
                continue
            ref = std.simple("turn_lane_width", "min")
            ref2 = std.simple("turn_lane_width", "min_unavoidable")
            if t.width >= ref.value:
                calc = "PASS"
            elif t.width >= ref2.value:
                calc = "조건부 PASS"
            else:
                calc = "FAIL"
            add(Item(kind, a.name, f"{t.width:.2f} m × {t.lanes}",
                     f"{ref.value:.2f} m 이상 (부득이 {ref2.value:.2f} m)", ref.source, ref.status_ko, judge(calc, ref),
                     "부득이한 경우 적용 사유 기록 필요" if calc == "조건부 PASS" else ""))

    # 4. 회전차로 길이·테이퍼
    for a in lay.apps:
        for kind, t in (("좌회전차로 길이", a.cfg.left_turn), ("우회전차로 길이", a.cfg.right_turn)):
            if not t:
                continue
            ref = std.simple("left_turn_lane_length", "min")
            add(Item(kind, a.name, f"전폭 {t.storage:.0f} m + 테이퍼 {t.taper:.0f} m", "원문 필요",
                     ref.source, ref.status_ko, judge("PASS", ref),
                     "교통량 미입력: 대기길이(신호주기당 회전차량수 기반) 미산정, 입력값 사용"))
            ref = std.simple("taper_length", "min")
            add(Item("테이퍼(변이구간)", f"{a.name} {kind[:3]}", f"{t.taper:.0f} m (1:{t.taper / t.total_width:.1f})",
                     "원문 필요", ref.source, ref.status_ko, judge("PASS", ref)))

    # 5. 차로 연결·진행방향
    for a in lay.apps:
        need = set(a.moves.values())
        have = set().union(*(l.moves for l in a.lanes_in)) if a.lanes_in else set()
        missing = need - have
        empty = [l for l in a.lanes_in if not l.moves]
        three = [l for l in a.lanes_in if len(l.moves) >= 3]
        if missing or empty:
            res = "FAIL"
            note = (f"처리 차로 없는 이동류: {', '.join(MOVE_KO[m] for m in missing)} " if missing else "") + \
                   (f"진행방향 없는 차로 {len(empty)}개(전용차로 방향에 이동류 없음)" if empty else "")
        elif three:
            res = "조건부 PASS"
            note = "직진·좌·우 3방향 겸용 차로: 화살표 규격(별표 6) 확인 및 전용차로 설치 검토"
        else:
            res = "PASS"
            note = ""
        lanes_txt = " | ".join("+".join(MOVE_KO[m] for m in sorted(l.moves, key="LTR".index)) or "없음"
                               for l in a.lanes_in)
        add(Item("차로 배분·진행방향", a.name, lanes_txt, "모든 이동류에 차로 배정, 화살표=배분",
                 "사용자 지침 STEP 5", "-", res, note))
        for tgt, mv in a.moves.items():
            if mv == "T":
                b = lay.apps[tgt]
                if a.cfg.lanes_in > b.cfg.lanes_out:
                    add(Item("직진 차로 연속성", f"{a.name}→{b.name}", f"유입 직진 {a.cfg.lanes_in} / 유출 {b.cfg.lanes_out}",
                             "유입 직진 차로수 ≤ 유출 차로수", "차로 연속성(일반 원칙)", "-", "FAIL",
                             "교차로 통과 후 차로 감소: 유출부 차로 추가 또는 직진 차로 조정 필요"))

    # 6. 설계기준자동차 주행
    for r in swept_results:
        m, v = r["movement"], r["vehicle"]
        ref = Ref(v.min_turn_radius, v.source, v.status)
        a, b = lay.apps[m.origin], lay.apps[m.target]
        val = f"유도반경 {m.radius:.1f} m ({m.radius_basis})"
        add(Item("설계기준자동차 주행", f"{a.name}→{b.name} {MOVE_KO[m.move]} / {v.name}", val,
                 f"앞축 최소반경 {r['rf_min']:.1f} m, 연석·대향차로 비침범",
                 v.source, ref.status_ko, judge(r["status"], ref), "; ".join(r["issues"])))

    # 7. 횡단보도·노면표시
    if d.crosswalk:
        cw_min = std.marking("crosswalk_width_min")
        mk = std.simple("markings", "crosswalk_width_min")
        calc = "PASS" if d.crosswalk.width >= cw_min else "FAIL"
        add(Item("횡단보도 폭", "전체", f"{d.crosswalk.width:.1f} m", f"{cw_min:.1f} m 이상", mk.source, mk.status_ko,
                 judge(calc, mk), "회전차량 궤적과 횡단보도 위치 관계(보행자 시인성)는 2단계 검토"))
    elif d.signalized:
        add(Item("횡단보도", "전체", "미설치", "신호교차로 보행동선 확보", "사용자 지침 STEP 7", "-", "조건부 PASS",
                 "신호교차로인데 횡단보도 미입력: 보행 수요 확인 필요"))
    mk = std.simple("markings", "line_width")
    add(Item("노면표시 규격", "차선·정지선·화살표·횡단보도", "작도 치수: standards.yaml markings",
             "별표 6 규격", mk.source, mk.status_ko, judge("PASS", mk),
             "화살표 도형은 별표 6 형상의 근사(작도용). 원문 도형으로 교체 필요"))

    # 8. 도면 객체
    add(Item("도면 객체·선형 연결", "차도 외곽 다각형", "닫힘·자기교차 없음" if lay.road_valid else "자기교차 발생",
             "외곽선 연속·폐합", "-", "-", "PASS" if lay.road_valid else "FAIL"))

    # 9. 미검토 항목(입력 부족·후속 단계)
    for grp, why in (("종단경사·종단곡선", "종단자료 미입력"), ("시거(정지·교차로 시거)", "2단계 구현 예정"),
                     ("교통류 상충·용량", "교통량 미입력"), ("교통섬·도류화", "2단계 구현 예정"),
                     ("교통안전표지·신호기 배치", "2단계 구현 예정"), ("입체교차 시설한계", "해당 없음(평면교차)")):
        add(Item(grp, "-", "-", "-", "-", "-", "미검토", why))
    return items
