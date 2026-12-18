"""명령줄 실행: python -m intsec 설계조건.yaml [-o 출력폴더]"""
from __future__ import annotations

import argparse
import sys
import traceback

from .config import InputError
from .pipeline import run


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="intsec", description="평면교차로 자동설계(개략) – DXF·검토서 생성")
    ap.add_argument("design", nargs="+", help="설계조건 YAML 파일")
    ap.add_argument("-o", "--out", help="출력 폴더(기본: intersection/output)")
    ap.add_argument("--standards", help="기준값 표 경로(기본: standards/standards.yaml)")
    ap.add_argument("--no-png", action="store_true", help="미리보기 PNG 생략")
    args = ap.parse_args(argv)
    code = 0
    for path in args.design:
        print(f"\n[설계] {path}")
        try:
            res = run(path, args.out, args.standards, png=not args.no_png)
        except InputError as e:
            print(f"  입력 오류: {e}")
            code = 2
            continue
        except Exception as e:  # noqa: BLE001
            print(f"  처리 오류: {e}")
            traceback.print_exc()
            code = 1
            continue
        print("  판정 요약: " + ", ".join(f"{k} {v}" for k, v in res.summary.items()))
        for kind, f in res.files.items():
            print(f"  {kind:10s} {f}")
        fails = [i for i in res.items if i.result.startswith("FAIL")]
        if fails:
            print("  FAIL 항목:")
            for i in fails:
                print(f"   - {i.group} | {i.target} | {i.note}")
    return code


if __name__ == "__main__":
    sys.exit(main())
