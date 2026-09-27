#!/usr/bin/env python3
"""Create the blank Excel input template and a synthetic worked example.

    python make_template.py --out ../assets

Writes ``diet_mixing_template.xlsx`` (headers, guidance, default settings) and
``diet_mixing_example.xlsx`` (a fictional site; every value is simulated).
"""

from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402
from openpyxl.worksheet.datavalidation import DataValidation  # noqa: E402

from dietmix.radiocarbon import load_curve  # noqa: E402

SAMPLE_COLUMNS = [
    ("시료ID", "필수. 시료마다 고유한 번호"),
    ("역할", "소비자 / 식이원 / 제외. 비우면 '식이원' 열이 있으면 식이원, 없으면 소비자"),
    ("식이원", "역할=식이원일 때 식이원 그룹명(예: C3식물, 육상동물). 같은 이름끼리 평균·SD·n 계산"),
    ("시료유형", "인골 / 동물 / 식물 / 어류 등. 자동분석은 소비자를 시료유형별로 나눔. '식물'이면 식물 TDF 기본값"),
    ("종", "동물·식물 종명 또는 분류군. 동물 소비자 비교에 사용"),
    ("유적", "유적명. 여러 유적이면 무작위효과로 사용"),
    ("유구", "무덤·주거지 번호"),
    ("시기", "고고학적 편년(예: 청동기 전기)"),
    ("d13C", "δ13C (‰, VPDB)"),
    ("d15N", "δ15N (‰, AIR)"),
    ("d34S", "선택. δ34S (‰, VCDT)"),
    ("C:N", "콜라겐 원자비. 2.9–3.6 밖이면 품질관리 대상(DeNiro 1985)"),
    ("콜라겐수율", "% (1% 미만이면 품질관리 대상, van Klinken 1999)"),
    ("성별", "남 / 여 / 미상"),
    ("연령단계", "예: 유소년 / 청년 / 장년 / 노년"),
    ("연령", "추정 연령(세). 연속변수로 사용 가능"),
    ("신장", "추정 신장(cm). 연속변수로 사용 가능"),
    ("병리", "예: 안와천공 유 / 무, 법랑질 저형성 유 / 무"),
    ("매장유형", "예: 석관묘 / 토광묘"),
    ("14C BP", "방사성탄소연대(BP, 보정 전)"),
    ("14C 오차", "1σ 오차(년)"),
    ("측정번호", "측정기관 시료번호"),
    ("해양식이비율", "선택. 0–1 또는 %. 입력 시 IntCal20+Marine20 혼합곡선으로 보정"),
    ("ΔR", "선택. 지역 해양저장고 편차(14C yr)"),
    ("ΔR 오차", "선택"),
    ("담수저장고효과", "선택. 담수 저장고 효과(14C yr)"),
    ("담수식이비율", "선택. 0–1 또는 %. 저장고효과 × 비율을 빼고 보정"),
    ("현생시료", "Y이면 δ13C에 Suess 효과 보정값(설정)을 더함"),
    ("탄화", "Y이면 탄화곡물 보정(Fraser et al. 2013)을 뺌"),
    ("비고", "자유 기재"),
]

SETTINGS = [
    ("실행길이", "short", "test / very short / short / normal / long (MixSIAR run_model 기본값과 같은 길이)"),
    ("난수seed", 1, "같은 seed이면 같은 결과를 재현"),
    ("보정곡선", "intcal20", "intcal20 (북반구 대기)"),
    ("동위원소", "d13C, d15N", "모형에 쓸 동위원소 (1–3개)"),
    ("오차구조", "resid*process", "resid*process(기본) / process(MixSIR) / resid"),
    ("C:N최소", 2.9, "콜라겐 품질기준"),
    ("C:N최대", 3.6, ""),
    ("수율최소", 1.0, "%"),
    ("QC처리", "제외", "제외 / 표시 (표시는 경고만 남기고 분석에 포함)"),
    ("Suess보정값", 1.5, "현생 식물·동물 δ13C에 더할 값(‰). 채집 연도에 맞게 수정"),
    ("탄화보정_d13C", 0.11, "탄화곡물 δ13C 보정(‰)"),
    ("탄화보정_d15N", 0.31, "탄화곡물 δ15N 보정(‰)"),
    ("TDF_동물_d13C", "1.0 ± 0.5", "콜라겐→콜라겐 (예: Bocherens & Drucker 2003)"),
    ("TDF_동물_d15N", "4.0 ± 1.0", "콜라겐→콜라겐 (3–5‰ 범위; 인간은 5.5–6‰도 사용)"),
    ("TDF_식물_d13C", "4.8 ± 0.5", "식물(식단)→콜라겐 (예: Fernandes et al. 2014 FRUITS)"),
    ("TDF_식물_d15N", "5.5 ± 0.5", "식물(식단)→콜라겐"),
    ("TDF_d34S", "0.0 ± 1.0", "황 동위원소 분별값(연구에 맞게 수정)"),
    ("자동분석", "예", "예: 열 구성을 보고 성별·연령단계·시기·병리·연대 등 분석을 자동 구성"),
    ("최소집단크기", 3, "고정효과 수준·소비자 집단의 최소 개체 수"),
    ("연속변수최소n", 8, "연속효과 분석의 최소 개체 수"),
    ("TDF민감도", "아니오", "예: 기본모형을 δ15N TDF ±1‰로 다시 적합"),
]

ANALYSIS_COLUMNS = ["분석명", "소비자조건", "식이원", "동위원소", "요인1", "요인1유형", "요인2", "요인2유형", "중첩",
                    "연속변수", "오차구조", "사전분포", "식이원결합"]

HEADER_FILL = PatternFill("solid", fgColor="DCE8F7")
BOLD = Font(bold=True)


def _style_header(ws, widths=None):
    for c in ws[1]:
        c.font = BOLD
        c.fill = HEADER_FILL
        c.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"
    for i, c in enumerate(ws[1]):
        ws.column_dimensions[c.column_letter].width = (widths or {}).get(c.value, max(10, len(str(c.value)) * 2 + 2))


def _guide_sheet(wb):
    ws = wb.create_sheet("안내", 0)
    lines = [
        ("동위원소 식단 기여도 분석 입력 템플릿", ""),
        ("", ""),
        ("시트", "내용"),
        ("시료", "필수. 인골·동물·식물 시료 한 행씩. 소비자(식단을 추정할 대상)와 식이원(먹이원) 시료를 함께 입력"),
        ("식이원요약", "선택. 문헌값처럼 평균·SD·n만 있는 식이원. 같은 이름이면 '시료' 시트 값보다 우선"),
        ("식이원분류", "선택. 식이원을 묶거나(분류에 같은 이름) 빼기(사용=아니오), 유형(식물/동물) 지정. 예: 잉어·붕어 → 담수어"),
        ("TDF", "선택. 식이원별 영양단계 분별값(평균·SD). 묶은 식이원은 묶은 이름으로 입력. 비우면 '설정'의 동물/식물 기본값 사용"),
        ("연대구간", "선택. 구간명, 시작연도, 끝연도(BCE는 음수: -1000 = BCE 1000). 보정연대로 시기를 배정"),
        ("분석설정", "선택. 직접 정의하는 모형. 비우거나 '자동분석=예'면 자동 구성 모형도 함께 실행"),
        ("설정", "실행길이, 품질관리 기준, TDF 기본값 등"),
        ("", ""),
        ("시료 시트 열", "설명"),
    ] + SAMPLE_COLUMNS + [
        ("", ""),
        ("분석설정 열", "설명"),
        ("분석명", "결과표·그림 제목"),
        ("소비자조건", "예: 시료유형=인골; 유적=A유적|B유적  (; = 그리고, | = 또는)"),
        ("식이원", "쉼표로 구분. 비우면 전체 식이원"),
        ("요인1/요인2", "열 이름(성별, 연령단계, 병리, 시기, 연대구간, 종, 유적 등). MixSIAR와 같이 최대 2개"),
        ("요인유형", "고정 / 무작위. 비교하려는 소수 범주(성별 등)는 고정, 표본으로 뽑힌 다수 집단(유구 등)은 무작위"),
        ("중첩", "예: 요인2가 요인1 안에 중첩(예: 유구 within 유적)"),
        ("연속변수", "보정연대 / 연령 / 신장 중 하나(최대 1개)"),
        ("사전분포", "비우면 무정보(α=1). 예: C3식물=2; C4식물=1; 육상동물=1; 어패류=1"),
        ("식이원결합", "사후 결합. 예: 식물성=C3식물+C4식물; 동물성=육상동물+어패류"),
    ]
    for r in lines:
        ws.append(list(r))
    ws["A1"].font = Font(bold=True, size=14)
    for row in (3, 12, 14 + len(SAMPLE_COLUMNS)):
        for c in ws[row]:
            c.font = BOLD
            c.fill = HEADER_FILL
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 110


def _settings_sheet(wb):
    ws = wb.create_sheet("설정")
    ws.append(["항목", "값", "설명"])
    for r in SETTINGS:
        ws.append(list(r))
    _style_header(ws, {"항목": 18, "값": 16, "설명": 80})


def make_template(path):
    wb = Workbook()
    wb.remove(wb.active)
    _guide_sheet(wb)
    ws = wb.create_sheet("시료")
    ws.append([c for c, _ in SAMPLE_COLUMNS])
    _style_header(ws)
    dv = DataValidation(type="list", formula1='"소비자,식이원,제외"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add("B2:B5000")
    ws2 = wb.create_sheet("식이원요약")
    ws2.append(["식이원", "유형", "n", "Mean_d13C", "SD_d13C", "Mean_d15N", "SD_d15N", "Conc_d13C", "Conc_d15N", "출처"])
    _style_header(ws2)
    wsg = wb.create_sheet("식이원분류")
    wsg.append(["식이원", "분류", "사용", "유형"])
    _style_header(wsg, {"식이원": 16, "분류": 16, "사용": 8, "유형": 8})
    dvu = DataValidation(type="list", formula1='"예,아니오"', allow_blank=True)
    wsg.add_data_validation(dvu)
    dvu.add("C2:C500")
    ws3 = wb.create_sheet("TDF")
    ws3.append(["식이원", "Mean_d13C", "SD_d13C", "Mean_d15N", "SD_d15N", "근거"])
    _style_header(ws3)
    ws4 = wb.create_sheet("연대구간")
    ws4.append(["구간명", "시작연도", "끝연도", "비고"])
    _style_header(ws4)
    ws5 = wb.create_sheet("분석설정")
    ws5.append(ANALYSIS_COLUMNS)
    _style_header(ws5)
    _settings_sheet(wb)
    wb.save(path)


# ---------------------------------------------------------------------------
# Synthetic example
# ---------------------------------------------------------------------------

SOURCES = {  # name: (type, n, mean d13C, sd, mean d15N, sd)
    "C3식물": ("식물", 12, -25.3, 1.0, 3.0, 1.2),
    "C4식물": ("식물", 10, -10.6, 0.6, 4.8, 1.2),
    "육상동물": ("동물", 14, -21.4, 0.7, 6.6, 1.0),
    "어패류": ("어류", 10, -13.5, 1.4, 11.5, 1.5),
}
TDF = {"C3식물": (4.8, 0.5, 5.5, 0.5), "C4식물": (4.8, 0.5, 5.5, 0.5),
       "육상동물": (1.0, 0.5, 4.0, 1.0), "어패류": (1.0, 0.5, 4.0, 1.0)}
TAXA = {"C3식물": ["벼", "보리", "밀"], "C4식물": ["조", "기장"], "육상동물": ["사슴", "멧돼지", "노루"],
        "어패류": ["숭어", "잉어", "굴"]}


def _softmax(x):
    e = np.exp(x - x.max())
    return e / e.sum()


def make_example(path, seed=20260924):
    rng = np.random.default_rng(seed)
    grid, mu, sig = load_curve("intcal20")
    names = list(SOURCES)
    rows = []
    sid = 0
    for s, (typ, n, m13, s13, m15, s15) in SOURCES.items():
        for _ in range(n):
            sid += 1
            charred = typ == "식물" and rng.random() < 0.7
            d13 = rng.normal(m13, s13) + (0.11 if charred else 0)
            d15 = rng.normal(m15, s15) + (0.31 if charred else 0)
            cn = "" if typ == "식물" else round(float(rng.uniform(3.1, 3.4)), 2)
            rows.append({"시료ID": f"F{sid:03d}", "역할": "식이원", "식이원": s, "시료유형": typ,
                         "종": rng.choice(TAXA[s]), "유적": "가상유적", "d13C": round(d13, 2), "d15N": round(d15, 2),
                         "C:N": cn, "콜라겐수율": "" if typ == "식물" else round(float(rng.uniform(2, 9)), 1),
                         "탄화": "Y" if charred else "", "비고": "모의자료"})
    src_mu = np.array([[SOURCES[s][2] + TDF[s][0], SOURCES[s][4] + TDF[s][2]] for s in names])
    src_var = np.array([[SOURCES[s][3] ** 2 + TDF[s][1] ** 2, SOURCES[s][5] ** 2 + TDF[s][3] ** 2] for s in names])
    # Humans: diet shifts to millet (C4) over time; males eat more animal protein.
    n_h = 46
    for i in range(n_h):
        cal_bp = rng.uniform(2350, 3150)
        sex = rng.choice(["남", "여"])
        age = float(np.clip(rng.normal(34, 11), 16, 70))
        age_cls = "청년" if age < 30 else ("장년" if age < 45 else "노년")
        path_ = rng.choice(["유", "무"], p=[0.35, 0.65])
        t = (3150 - cal_bp) / 800  # 0 (old) -> 1 (young)
        logit = np.array([1.2 - 1.3 * t, -0.8 + 1.9 * t, 0.2 + (0.45 if sex == "남" else 0) - (0.3 if path_ == "유" else 0), -0.6])
        logit += rng.normal(0, 0.25, 4)
        p = _softmax(logit)
        m = (p[:, None] * src_mu).sum(0)
        v = (p[:, None] ** 2 * src_var).sum(0) * 1.6
        d13, d15 = rng.normal(m, np.sqrt(v))
        stature = (163 if sex == "남" else 151) + rng.normal(0, 4.5)
        c14 = np.interp(cal_bp, grid, mu) + rng.normal(0, 25)
        has_date = rng.random() < 0.85
        qc_bad = i in (7, 31)
        rows.append({
            "시료ID": f"H{i + 1:03d}", "역할": "소비자", "시료유형": "인골", "유적": "가상유적",
            "유구": f"{rng.choice(['석관묘', '토광묘'])} {i + 1}호", "d13C": round(float(d13), 2), "d15N": round(float(d15), 2),
            "C:N": round(float(rng.uniform(3.8, 4.1) if qc_bad else rng.uniform(3.1, 3.4)), 2),
            "콜라겐수율": round(float(rng.uniform(1.5, 8)), 1), "성별": sex if rng.random() > 0.08 else "미상",
            "연령단계": age_cls, "연령": round(age), "신장": round(float(stature), 1), "병리": f"안와천공 {path_}",
            "매장유형": "석관묘" if rng.random() < 0.5 else "토광묘",
            "14C BP": int(round(c14 / 5) * 5) if has_date else "", "14C 오차": int(rng.choice([25, 30, 35])) if has_date else "",
            "측정번호": f"SIM-{1000 + i}" if has_date else "", "비고": "모의자료",
        })
    # Domestic animals as consumers (pigs, dogs).
    for j in range(14):
        taxon = "돼지" if j < 7 else "개"
        logit = np.array([0.8, 0.9, 0.0, -1.2]) if taxon == "돼지" else np.array([0.2, 0.4, 0.9, 0.1])
        p = _softmax(logit + rng.normal(0, 0.3, 4))
        m = (p[:, None] * src_mu).sum(0)
        v = (p[:, None] ** 2 * src_var).sum(0) * 1.6
        d13, d15 = rng.normal(m, np.sqrt(v))
        rows.append({"시료ID": f"A{j + 1:03d}", "역할": "소비자", "시료유형": "동물", "종": taxon, "유적": "가상유적",
                     "d13C": round(float(d13), 2), "d15N": round(float(d15), 2),
                     "C:N": round(float(rng.uniform(3.1, 3.4)), 2), "콜라겐수율": round(float(rng.uniform(2, 8)), 1),
                     "비고": "모의자료"})

    make_template(path)
    from openpyxl import load_workbook
    wb = load_workbook(path)
    ws = wb["시료"]
    headers = [c.value for c in ws[1]]
    for r in rows:
        ws.append([r.get(h, "") for h in headers])
    ws2 = wb["TDF"]
    for s, (a, b, c, d) in TDF.items():
        ws2.append([s, a, b, c, d, "식물→콜라겐(FRUITS 기본값)" if "식물" in s else "콜라겐→콜라겐"])
    ws4 = wb["연대구간"]
    ws4.append(["전기", -1200, -851, "모의 구간"])
    ws4.append(["후기", -850, -400, "모의 구간"])
    ws5 = wb["분석설정"]
    ws5.append(["인골 성별×연대구간", "시료유형=인골", "", "", "성별", "고정", "연대구간", "고정", "", "", "", "",
                "식물성=C3식물+C4식물; 동물성=육상동물+어패류"])
    ws5.append(["동물 종별", "시료유형=동물", "C3식물, C4식물, 육상동물, 어패류", "", "종", "고정", "", "", "", "", "",
                "", ""])
    wb["안내"]["A2"] = "※ 이 예제의 모든 값은 설명용 모의자료입니다. 실제 유적 자료가 아닙니다."
    wb["안내"]["A2"].font = Font(bold=True, color="C00000")
    wb.save(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    make_template(os.path.join(a.out, "diet_mixing_template.xlsx"))
    make_example(os.path.join(a.out, "diet_mixing_example.xlsx"))
    print("written:", os.path.abspath(a.out))


if __name__ == "__main__":
    main()
