"""검토서 출력: 엑셀(.xlsx) + 마크다운(.md)."""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .checks import MOVE_KO, Item

FILL = {"PASS": "C8E6C9", "조건부": "FFF59D", "FAIL": "FFCDD2", "기준 미확인": "E0E0E0", "미검토": "F5F5F5"}


def _fill(result: str) -> str | None:
    for k, c in FILL.items():
        if result.startswith(k):
            return c
    return None


def tables(lay, items: list[Item], std, design) -> dict[str, tuple[list[str], list[list]]]:
    spec_rows = []
    for a in lay.apps:
        c = a.cfg
        lt = f"{c.left_turn.lanes}×{c.left_turn.width:.2f} / {c.left_turn.storage:.0f}+{c.left_turn.taper:.0f}" if c.left_turn else "-"
        rt = f"{c.right_turn.lanes}×{c.right_turn.width:.2f} / {c.right_turn.storage:.0f}+{c.right_turn.taper:.0f}" if c.right_turn else "-"
        cr = lay.corner_of(a.idx)
        spec_rows.append([a.name, f"{c.azimuth:.1f}", f"{c.design_speed:.0f}", f"{c.lanes_in}/{c.lanes_out}",
                          f"{c.lane_width:.2f}", f"{c.median:.2f}", f"{c.edge_strip:.2f}", lt, rt,
                          f"{cr.radius:.1f}" if cr.kind == "arc" else cr.kind, f"{a.s_stop:.1f}",
                          f"{a.s_cw[0]:.1f}~{a.s_cw[1]:.1f}" if a.s_cw else "-"])
    lane_rows = []
    for a in lay.apps:
        for l in a.lanes_in:
            kind = {"L": "좌회전 전용", "R": "우회전 전용", "T": "일반"}[l.kind]
            lane_rows.append([a.name, "유입", l.index + 1, kind, f"{float(l.width(a.s_stop)):.2f}",
                              "+".join(MOVE_KO[m] for m in sorted(l.moves, key="LTR".index)) or "없음"])
        for l in a.lanes_out:
            lane_rows.append([a.name, "유출", l.index + 1, "일반", f"{float(l.width(a.s_mark0)):.2f}", "-"])
    move_rows = []
    for a in lay.apps:
        for t, mv in a.moves.items():
            move_rows.append([a.name, lay.apps[t].name, MOVE_KO[mv]])
    return {
        "제원표": (["접근로", "방위각(°)", "설계속도(km/h)", "차로 유입/유출", "차로폭(m)", "분리대(m)", "측대(m)",
                  "좌회전차로 수×폭 / 전폭+테이퍼", "우회전차로 수×폭 / 전폭+테이퍼", "우각부 R(m)", "정지선 측점(m)",
                  "횡단보도 측점(m)"], spec_rows),
        "차로배분": (["접근로", "구분", "차로(중앙선부터)", "종류", "폭(m)", "진행방향"], lane_rows),
        "이동류": (["출발", "도착", "구분"], move_rows),
        "검토결과": (["항목", "대상", "계산·설계값", "기준값", "근거", "기준 확인", "판정", "비고"],
                  [[i.group, i.target, i.value, i.criterion, i.basis, i.basis_status, i.result, i.note] for i in items]),
        "가정·누락": (["구분", "내용"], [["가정", x] for x in design.assumptions + lay.notes]
                   + [["누락자료", x] for x in design.missing]
                   + [["가정", "세미트레일러 연결점 위치·트랙터 뒷내민·트레일러 앞내민은 규칙 표에 없는 프로그램 가정값"],
                      ["가정", "회전궤적: 앞축 중심이 유도선을 따름, 바퀴 위치는 차체 폭 끝으로 근사(안쪽 궤적 보수적)"],
                      ["가정", "좌·우회전차로 테이퍼 구간에서 직진차로도 같은 길이로 이동(단순화)"]]),
        "적용기준": (["항목", "문서·조항", "확인 상태"], [list(r) for r in std.table()]),
    }


def write_xlsx(path: Path, title: str, tbls) -> Path:
    wb = Workbook()
    wb.remove(wb.active)
    for name, (head, rows) in tbls.items():
        ws = wb.create_sheet(name)
        ws.append([title])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append(head)
        for c in ws[2]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="BBDEFB")
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for r in rows:
            ws.append(r)
        if name == "검토결과":
            for row in ws.iter_rows(min_row=3):
                col = _fill(str(row[6].value))
                if col:
                    row[6].fill = PatternFill("solid", fgColor=col)
        for col in ws.columns:
            width = max(len(str(c.value or "")) for c in col[1:]) if len(col) > 1 else 10
            ws.column_dimensions[col[0].column_letter].width = min(60, max(8, width * 1.6))
            for c in col[2:]:
                c.alignment = Alignment(wrap_text=True, vertical="top")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def write_md(path: Path, title: str, tbls, summary: dict) -> Path:
    lines = [f"# {title} – 설계 검토서", "",
             "> 자동 생성 개략설계. 기준값이 원문 대조 전인 항목은 PASS가 아닌 '기준 미확인'으로 표시됨.", "",
             "## 판정 요약", ""]
    for k, v in summary.items():
        lines.append(f"- {k}: {v}건")
    lines.append("")
    for name, (head, rows) in tbls.items():
        lines += [f"## {name}", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for r in rows:
            lines.append("| " + " | ".join(str(x).replace("|", "/").replace("\n", " ") for x in r) + " |")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def summarize(items: list[Item]) -> dict:
    out: dict[str, int] = {}
    for i in items:
        key = next((k for k in ("PASS", "조건부", "FAIL", "기준 미확인", "미검토") if i.result.startswith(k)), i.result)
        out[key] = out.get(key, 0) + 1
    return out
