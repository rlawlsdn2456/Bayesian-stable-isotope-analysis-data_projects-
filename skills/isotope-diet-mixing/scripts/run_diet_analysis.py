#!/usr/bin/env python3
"""Excel workbook -> Bayesian diet-contribution report.

    python run_diet_analysis.py input.xlsx -o out_dir [--run short] [--seed 1]
    python run_diet_analysis.py input.xlsx --check        # validate only

Outputs out_dir/report.html, results.xlsx, summary.json and figures/*.png.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dietmix import dataset, pipeline, report  # noqa: E402
from dietmix.model import RUN_PRESETS  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workbook", help="입력 엑셀(.xlsx) 또는 CSV")
    ap.add_argument("-o", "--out", default=None, help="출력 폴더 (기본: <입력파일명>_결과)")
    ap.add_argument("--run", choices=list(RUN_PRESETS), default=None, help="MCMC 길이 (기본: 설정 시트, 없으면 short)")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--only", nargs="*", default=None, help="이 이름을 포함하는 분석만 실행")
    ap.add_argument("--no-auto", action="store_true", help="자동 구성 분석을 끄고 분석설정 시트만 실행")
    ap.add_argument("--jobs", type=int, default=None, help="체인 병렬 프로세스 수")
    ap.add_argument("--check", action="store_true", help="자료 점검과 분석 계획만 출력")
    ap.add_argument("--save-run", action="store_true", help="적합 결과를 run.pkl로 저장(크기가 클 수 있음)")
    ap.add_argument("--report-only", default=None, metavar="run.pkl",
                    help="저장된 실행 결과(run.pkl)로 보고서만 다시 만들기")
    a = ap.parse_args(argv)
    if a.report_only:
        import pickle
        with open(a.report_only, "rb") as fh:
            out = pickle.load(fh)
        paths = report.build(out, a.out or os.path.dirname(os.path.abspath(a.report_only)))
        for k, v in paths.items():
            print(f"  {k}: {v}")
        return 0

    wb = dataset.load(a.workbook)
    if a.no_auto:
        wb.plans = [p for p in wb.plans if not p.auto]
    if a.only:
        wb.plans = [p for p in wb.plans if any(k in p.name for k in a.only)]
    print(f"동위원소: {', '.join(wb.tracers)}")
    print(f"식이원: {', '.join(f'{k}(n={int(v.n)})' for k, v in wb.sources.items())}")
    df = wb.samples
    print(f"소비자(분석 사용): {int(((df['_role'] == 'consumer') & df['_use']).sum())}  보정연대: {len(wb.cal)}")
    for i in wb.issues:
        if i.level != "info":
            print(f"  [{i.level}] {i.sample_id + ': ' if i.sample_id else ''}{i.message}")
    print("분석 계획:")
    for p in wb.plans:
        desc = ", ".join([f"{wb.label(k)}({'무작위' if r else '고정'})" for k, r in p.factors] +
                         ([f"연속:{wb.label(p.continuous)}"] if p.continuous else [])) or "요인 없음"
        print(f"  - {p.name}: {desc}")
    if a.check:
        return 0
    out = pipeline.run_all(wb, run=a.run, seed=a.seed, n_jobs=a.jobs, progress=print)
    out_dir = a.out or os.path.splitext(a.workbook)[0] + "_결과"
    os.makedirs(out_dir, exist_ok=True)
    if a.save_run:  # keep the fitted run so the report can be rebuilt without refitting
        import pickle
        try:
            with open(os.path.join(out_dir, "run.pkl"), "wb") as fh:
                pickle.dump(out, fh)
        except Exception as exc:  # pragma: no cover
            print("run.pkl 저장 실패:", exc)
    paths = report.build(out, out_dir)
    print(f"\n완료 ({out.seconds:.0f}초)")
    for k, v in paths.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
