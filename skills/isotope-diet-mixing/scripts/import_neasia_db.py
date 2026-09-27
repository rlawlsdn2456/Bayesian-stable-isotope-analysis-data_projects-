#!/usr/bin/env python3
"""Convert the NE-Asia integrated isotope database into the analysis template.

    python import_neasia_db.py 동북아_통합DB.xlsx -o 동북아_식단분석_입력.xlsx

Source rules (editable afterwards in the 식이원분류 sheet or the browser editor):
* Consumers: human bone collagen (Manchuria only rows 'within range', like the DB's summaries).
* C4 crops: charred millet from the DB; C3 crops: the North-China charred C3 reference (sheet 04).
* Wild game = deer (Cervidae) + wild boar only.  After the TDF shift they sit on the
  C3 crops (δ13C/δ15N cannot tell them apart), so by default both are pooled a priori
  into one source, C3계 육상자원; --split-c3-wild keeps them apart (factor models then
  have multimodal posteriors).
* Marine fish, marine mammals as separate sources; freshwater fish kept as an empty
  literature row (the DB has no usable freshwater fish collagen).
* Domestic animals, other wild taxa and undetermined pig/boar are included as
  source groups but switched off (사용=아니오) so they can be turned on later.
* TDF (Jia et al. 2026, QSR 374:109772): plants Δ13C 5.0±1.0, animals 1.0±0.5, Δ15N 4.0±1.0.
"""

from __future__ import annotations

import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from make_template import make_template  # noqa: E402

DEER = {"사슴", "사슴류", "말사슴", "노루", "사불상", "문착"}
WILD_BOAR = {"멧돼지", "야생멧돼지"}
DOMESTIC_HERB = {"소", "말", "양", "염소", "양·염소"}
DOMESTIC_PIG = {"가축 돼지", "가축 돼지(대형)", "가축 돼지(새끼)", "가축 돼지(중형)"}
WILD_OTHER = {"오록스", "물소", "오보도프말", "늑대", "곰", "오소리", "사불상?"}

GROUPS = [  # (raw source name, analysed group, use, kind, note)
    ("C3작물(북중국 참조)", "C3작물", "예", "식물", "DB 04 시트: 산동·하남·섬서 탄화 C3 작물(벼·밀·보리·콩)"),
    ("C4작물(조·기장)", "C4작물", "예", "식물", "DB 탄화 조·기장"),
    ("사슴류", "야생동물(사슴·멧돼지)", "예", "동물", "사슴·사슴류·말사슴·노루·사불상·문착"),
    ("멧돼지(야생)", "야생동물(사슴·멧돼지)", "예", "동물", "멧돼지·야생멧돼지"),
    ("해양어패류", "해양어패류", "예", "동물", "DB 해양 어류(패류 자료 없음)"),
    ("해양포유류", "해양포유류", "예", "동물", "물범·바다사자·해양 포유류"),
    ("담수어", "담수어", "예", "동물", "DB에 QC 통과 담수어 없음 → 식이원요약에 문헌값 입력"),
    ("가축 초식동물(소·말·양·염소)", "가축 초식동물(소·말·양·염소)", "아니오", "동물", "가축: 필요하면 사용=예"),
    ("가축 돼지", "가축 돼지", "아니오", "동물", "가축"),
    ("개", "개", "아니오", "동물", "가축"),
    ("돼지·멧돼지(미구분)", "돼지·멧돼지(미구분)", "아니오", "동물", "가축·야생 구분 불가"),
    ("기타 야생동물", "기타 야생동물", "아니오", "동물", "오록스·물소·야생말·늑대·곰·오소리 등"),
    ("조류", "조류", "아니오", "동물", ""),
    ("소형 포유류", "소형 포유류", "아니오", "동물", ""),
]
TDF_REF = "Jia et al. 2026, Quat. Sci. Rev. 374:109772"
REGION_CENTRES = {"한반도": (36.5, 127.8), "연해주": (44.0, 133.5)}  # approximate, only when a region has no coordinates


def _source_group(r) -> str:
    eco, tax, dom = str(r["생태군"]), str(r["분류군(한글)"]), str(r["사육상태"])
    domestic = dom in ("가축(분류군 기준)", "Domestic")
    if eco.startswith("C4"):
        return "C4작물(조·기장)"
    if tax in DEER:
        return "사슴류"
    if tax in WILD_BOAR:
        return "멧돼지(야생)"
    if eco == "해양 어류":
        return "해양어패류"
    if eco == "해양 포유류":
        return "해양포유류"
    if eco == "담수 어류":
        return "담수어"
    if tax in DOMESTIC_PIG:
        return "가축 돼지"
    if tax.startswith("개") and "여우" not in tax:
        return "개"
    if domestic or tax in DOMESTIC_HERB:
        return "가축 초식동물(소·말·양·염소)"
    if tax == "돼지·멧돼지":
        return "돼지·멧돼지(미구분)"
    if eco == "조류":
        return "조류"
    if eco == "소형 포유류":
        return "소형 포유류"
    if eco in ("육상 초식동물", "잡식동물(돼지·멧돼지 등)", "육식·잡식(개과 등)") or tax in WILD_OTHER:
        return "기타 야생동물"
    return ""


def _sex(v) -> str:
    v = "" if pd.isna(v) else str(v).strip()
    return {"남?": "남", "여?": "여"}.get(v, v)


C3_TERRESTRIAL = "C3계 육상자원"


def convert(db_path: str, out_path: str, split_c3_wild: bool = False) -> dict:
    x = pd.read_excel(db_path, sheet_name=None)
    d = x["01_통합DB"]
    rows = []
    stats = {"consumer": 0, "source": 0, "excluded": 0}
    for _, r in d.iterrows():
        kind = r["자료구분"]
        if r["분석물질"] == "법랑질 탄산염" or pd.isna(r["d13C"]) or pd.isna(r["d15N"]):
            continue
        base = {
            "시료ID": r["통합ID"], "지역": r["지역"], "유적": r["유적(한글)"], "유구": r["유구·맥락"],
            "시기": r["통합 시기대"], "d13C": r["d13C"], "d15N": r["d15N"], "C:N": r["C:N"],
            "콜라겐수율": r["콜라겐수율"], "위도": r["위도"], "경도": r["경도"], "연대 중앙값(CE)": r["연대 중앙값(CE)"],
            "측정번호": r["측정번호"], "종": r["분류군(한글)"], "참고문헌": r["참고문헌"],
        }
        note = []
        if r["지역"] == "만주" and r["권역 범위"] != "범위 내":
            note.append(f"권역: {r['권역 범위']}")
        if kind == "인골":
            base.update({"역할": "소비자" if not note else "제외", "시료유형": "인골", "성별": _sex(r["성별"]),
                         "연령단계": "" if pd.isna(r["연령"]) else str(r["연령"])})
            stats["consumer" if not note else "excluded"] += 1
        else:
            grp = _source_group(r)
            if not grp:
                base.update({"역할": "제외", "시료유형": kind})
                note.append("식이원 분류 없음(미동정 등)")
                stats["excluded"] += 1
            else:
                base.update({"역할": "식이원" if not note else "제외", "식이원": grp, "시료유형": kind,
                             "탄화": "Y" if r["분석물질"] == "탄화 곡물(전체 유기물)" else ""})
                stats["source" if not note else "excluded"] += 1
        if not pd.isna(r.get("비고", np.nan)):
            note.append(str(r["비고"]))
        base["비고"] = " · ".join(note)
        rows.append(base)
    # C3 reference crops (sheet 04; charred, outside the four regions).
    c3 = pd.read_excel(db_path, sheet_name="04_참조_식이원(지역외)", header=2)
    for i, r in c3.iterrows():
        if pd.isna(r["d13C"]) or pd.isna(r["d15N"]):
            continue
        rows.append({"시료ID": f"C3REF-{i + 1:03d}", "역할": "식이원", "식이원": "C3작물(북중국 참조)", "시료유형": "식물",
                     "지역": "북중국(참조)", "유적": r["유적"], "종": r["분류군(한글)"], "시기": r["문화·왕조"],
                     "d13C": r["d13C"], "d15N": r["d15N"], "탄화": "Y", "참고문헌": r["참고문헌"],
                     "비고": "지역 외 C3 대리값(DB 04 시트)"})
        stats["source"] += 1

    make_template(out_path)
    from openpyxl import load_workbook
    wb = load_workbook(out_path)
    ws = wb["시료"]
    headers = [c.value for c in ws[1]]
    for extra in ("참고문헌", "위도", "경도", "연대 중앙값(CE)", "지역"):
        if extra not in headers:
            ws.cell(row=1, column=len(headers) + 1, value=extra)
            headers.append(extra)
    for r in rows:
        ws.append([None if (isinstance(r.get(h), float) and np.isnan(r.get(h))) else r.get(h, None) for h in headers])
    g = wb["식이원분류"]
    g.cell(row=1, column=5, value="비고")
    groups = GROUPS if split_c3_wild else [
        (raw, C3_TERRESTRIAL if grp in ("C3작물", "야생동물(사슴·멧돼지)") else grp, use, kind,
         (note + " — " if note else "") + f"C3작물과 동위원소로 구별되지 않아 '{C3_TERRESTRIAL}'로 묶음(분류를 '{grp}'로 바꾸면 분리)"
         if grp in ("C3작물", "야생동물(사슴·멧돼지)") else note)
        for raw, grp, use, kind, note in GROUPS]
    for raw, grp, use, kind, note in groups:
        g.append([raw, grp, use, kind, note])
    s = wb["식이원요약"]
    s.append(["담수어", "동물", None, None, None, None, None, None, None,
              "값 입력 필요: 통합 DB에 QC 통과 담수어 콜라겐 없음(문헌값 n·평균·SD를 넣으세요)"])
    t = wb["TDF"]
    written = set()
    # TDF for every raw source and every group; pooled groups use the n-weighted TDF of their members.
    for raw, grp, use, kind, note in GROUPS:
        for name in (raw, grp):
            if name in written:
                continue
            written.add(name)
            t.append([name, 5.0, 1.0, 4.0, 1.0, TDF_REF] if kind == "식물" else [name, 1.0, 0.5, 4.0, 1.0, TDF_REF])
    # Site coordinates: sites without coordinates are listed for the user to fill in.
    sc = wb.create_sheet("유적좌표")
    sc.append(["유적", "지역", "위도", "경도", "비고"])
    hum = pd.DataFrame([r for r in rows if r.get("시료유형") == "인골" and r.get("역할") == "소비자"])
    for (site, region), g_ in hum.groupby(["유적", "지역"]):
        lat = pd.to_numeric(g_["위도"], errors="coerce").dropna()
        lon = pd.to_numeric(g_["경도"], errors="coerce").dropna()
        if len(lat) and len(lon):
            sc.append([site, region, float(lat.mean()), float(lon.mean()), "DB 좌표"])
        else:
            sc.append([site, region, None, None, "좌표 입력 필요"])
    sc.append([])
    sc.append(["지역 중심(대략)", "", "", "", "좌표가 없는 지역은 지도에서 아래 대략적 중심에 표시합니다"])
    for region, (la, lo) in REGION_CENTRES.items():
        sc.append([f"[지역중심] {region}", region, la, lo, "대략적 지역 중심(유적 좌표 아님)"])
    for col, w in zip("ABCDE", (22, 10, 10, 10, 40)):
        sc.column_dimensions[col].width = w
    # Settings and analysis plans.
    st = wb["설정"]
    for row in st.iter_rows(min_row=2):
        key = row[0].value
        if key == "실행길이":
            row[1].value = "short"
        elif key == "자동분석":
            row[1].value = "아니오"
        elif key == "TDF_동물_d13C":
            row[1].value, row[2].value = "1.0 ± 0.5", TDF_REF
        elif key == "TDF_동물_d15N":
            row[1].value, row[2].value = "4.0 ± 1.0", TDF_REF
        elif key == "TDF_식물_d13C":
            row[1].value, row[2].value = "5.0 ± 1.0", TDF_REF
        elif key == "TDF_식물_d15N":
            row[1].value, row[2].value = "4.0 ± 1.0", TDF_REF
    pa = wb["분석설정"]
    hum_f = "시료유형=인골"
    # Regions differ in the food sources that were available (no marine foods inland in
    # Mongolia), so every model is fitted within one region with that region's sources.
    # A single model across regions forces one source set on all of them and produced
    # multimodal, implausible posteriors (e.g. marine fish for inland Mongolia).
    inland = ("C3작물, C4작물, 야생동물(사슴·멧돼지)" if split_c3_wild
              else f"{C3_TERRESTRIAL}, C4작물")  # no marine sources for inland Mongolia
    plans = []
    for region in ("만주", "몽골", "연해주", "한반도"):
        f = f"{hum_f}; 지역={region}"
        src = inland if region == "몽골" else ""
        plans += [
            [f"{region} 기본모형", f, src, "", "", "", "", "", "", "", "", "", ""],
            [f"{region} 시기별", f, src, "", "시기", "고정", "", "", "", "", "", "", ""],
            [f"{region} 성별", f, src, "", "성별", "고정", "", "", "", "", "", "", ""],
            [f"{region} 개체별 식단(개체 무작위효과)", f, src, "", "시료ID", "무작위", "", "", "", "", "", "", ""],
        ]
    # C3 crops and deer/boar overlap after TDF, as do the two marine groups in places:
    # report their sums as well (a posteriori combination, MixSIAR combine_sources).
    comb_all = ("C3계 육상자원=C3작물+야생동물(사슴·멧돼지); " if split_c3_wild else "") + "해양자원=해양어패류+해양포유류"
    comb_inland = "C3계 육상자원=C3작물+야생동물(사슴·멧돼지)" if split_c3_wild else ""
    for p in plans:
        p[12] = comb_inland if p[2] == inland else comb_all
        pa.append(p)
    info = wb["안내"]
    info["A2"] = ("※ 동북아 4개 지역 통합 DB에서 변환한 입력 파일입니다. 식이원 구성은 '식이원분류' 시트에서, "
                  "유적 좌표는 '유적좌표' 시트에서 고칠 수 있습니다.")
    wb.save(out_path)
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("db")
    ap.add_argument("-o", "--out", default="동북아_식단분석_입력.xlsx")
    ap.add_argument("--split-c3-wild", action="store_true",
                    help="C3작물과 야생동물(사슴·멧돼지)을 따로 둠(동위원소로 구별되지 않아 요인 모형이 다봉이 됨)")
    a = ap.parse_args(argv)
    stats = convert(a.db, a.out, split_c3_wild=a.split_c3_wild)
    print(a.out, stats)


if __name__ == "__main__":
    main()
