"""Excel/CSV workbook -> cleaned samples, sources, TDF and analysis plans.

The workbook layout is documented in ``references/excel_template.md`` and the
template produced by ``make_template.py``.  Korean and English headers are both
accepted (e.g. ``δ13C``, ``d13C``, ``d13C (‰)``; ``성별`` or ``sex``).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from . import radiocarbon as rc

# ---------------------------------------------------------------------------
# Header aliases
# ---------------------------------------------------------------------------

CANONICAL = {
    "sample_id": ["시료id", "시료번호", "시료", "sampleid", "sample", "id", "labid", "개체번호"],
    "role": ["역할", "role", "구분"],
    "source": ["식이원", "식이원그룹", "source", "sourcegroup", "먹이원"],
    "sample_type": ["시료유형", "유형", "sampletype", "type", "재료", "자료구분"],
    "taxon": ["종", "분류군", "taxon", "species", "종명", "분류군한글"],
    "site": ["유적", "site", "유적명", "유적한글"],
    "region": ["지역", "region", "권역", "지역권"],
    "lat": ["위도", "lat", "latitude"],
    "lon": ["경도", "lon", "lng", "long", "longitude"],
    "date_ce": ["연대중앙값ce", "연대ce", "추정연대ce", "연대중앙값", "datece", "yearce"],
    "context": ["유구", "context", "feature", "무덤", "호수"],
    "period": ["시기", "period", "phase", "문화기", "통합시기대", "시기대"],
    "sex": ["성별", "sex"],
    "age_class": ["연령단계", "연령대", "ageclass", "agegroup", "연령집단"],
    "age_years": ["연령", "추정연령", "age", "ageyears", "나이"],
    "stature": ["신장", "추정신장", "stature", "height", "키"],
    "pathology": ["병리", "병변", "pathology", "병리소견"],
    "burial": ["매장유형", "묘제", "burial", "burialtype"],
    "cn": ["c:n", "cn", "c/n", "atomicc:n", "c:n비", "cn비"],
    "yield": ["콜라겐수율", "수율", "collagenyield", "yield", "수율%"],
    "pc": ["%c", "pc", "탄소함량", "c%"],
    "pn": ["%n", "pn", "질소함량", "n%"],
    "c14_age": ["14cbp", "14c연대", "14c", "c14", "radiocarbonage", "bp", "14cage", "방사성탄소연대"],
    "c14_err": ["14c오차", "14cerror", "오차", "error", "±", "14csd", "c14error"],
    "lab_code": ["측정번호", "labcode", "기관번호", "측정기관번호"],
    "cal_bp": ["보정연대calbp", "calbp", "보정연대"],
    "marine_frac": ["해양식이비율", "marinefraction", "해양비율", "%marine"],
    "delta_r": ["δr", "deltar", "dr", "지역저장고효과"],
    "delta_r_err": ["δr오차", "deltarerror", "dr오차", "drerror"],
    "fw_offset": ["담수저장고효과", "freshwateroffset", "fro", "fre"],
    "fw_frac": ["담수식이비율", "freshwaterfraction", "담수비율"],
    "modern": ["현생시료", "현생", "modern"],
    "charred": ["탄화", "탄화시료", "charred"],
    "note": ["비고", "note", "notes", "메모"],
}

def norm(h) -> str:
    s = str(h).strip().lower()
    s = s.replace("δ", "d").replace("‰", "").replace("permil", "")
    s = re.sub(r"[\s_\-\(\)\[\]]", "", s)
    return s


def tracer_key(h) -> Optional[str]:
    s = norm(h)
    for iso in ("13c", "15n", "34s", "18o", "2h"):
        if s in (f"d{iso}", iso, f"delta{iso}", f"d{iso}coll", f"d{iso}collagen", f"d{iso}vpdb", f"d{iso}air",
                 f"d{iso}vcdt", f"d{iso}vsmow"):
            return "d" + iso[:-1] + iso[-1].upper()
    return None


ROLE_CONSUMER = {"소비자", "consumer", "mix", "mixture", "인골", "대상"}
ROLE_SOURCE = {"식이원", "source", "먹이원", "diet"}
ROLE_EXCLUDE = {"제외", "exclude", "x"}

PLANT_WORDS = ("식물", "plant", "곡물", "cereal", "grain", "종자", "seed", "탄화", "견과", "nut", "c3", "c4")

FIXED_FACTOR_KEYS = ["region", "sex", "age_class", "pathology", "period", "date_bin", "taxon", "burial"]
RANDOM_FACTOR_KEYS = ["site", "context"]
CONT_KEYS = ["cal_bp", "date_ce", "age_years", "stature"]

LABELS_KO = {
    "sex": "성별", "age_class": "연령단계", "pathology": "병리", "period": "시기", "date_bin": "연대구간",
    "taxon": "종", "burial": "매장유형", "site": "유적", "context": "유구", "cal_bp": "보정연대(cal BP)",
    "age_years": "연령(세)", "stature": "신장(cm)", "sample_type": "시료유형", "region": "지역",
    "date_ce": "연대 중앙값(CE)", "sample_id": "개체",
}

DEFAULT_SETTINGS = {
    "run": "short",
    "seed": 1,
    "curve": "intcal20",
    "qc_cn_min": 2.9,
    "qc_cn_max": 3.6,
    "qc_yield_min": 1.0,
    "qc_action": "exclude",  # exclude | flag
    "suess_d13c": 1.5,
    "charring_d13c": 0.11,
    "charring_d15n": 0.31,
    "auto_analyses": True,
    "min_group_n": 3,
    "min_cont_n": 8,
    "individual_max_n": 800,
    "error": "resid*process",
    "tdf_animal_d13C": (1.0, 0.5),
    "tdf_animal_d15N": (4.0, 1.0),
    "tdf_plant_d13C": (4.8, 0.5),
    "tdf_plant_d15N": (5.5, 0.5),
    "tdf_default_d34S": (0.0, 1.0),
    "tracers": None,
    "sensitivity_tdf": False,
    "language": "ko",
}

SETTING_ALIASES = {
    "실행길이": "run", "mcmc": "run", "run": "run", "mcmc길이": "run",
    "난수seed": "seed", "seed": "seed", "시드": "seed",
    "보정곡선": "curve", "curve": "curve",
    "qc_cn_min": "qc_cn_min", "c:n최소": "qc_cn_min", "cn최소": "qc_cn_min",
    "qc_cn_max": "qc_cn_max", "c:n최대": "qc_cn_max", "cn최대": "qc_cn_max",
    "qc_수율_min": "qc_yield_min", "수율최소": "qc_yield_min", "qc_yield_min": "qc_yield_min",
    "qc_적용": "qc_action", "qc처리": "qc_action", "qc_action": "qc_action",
    "suess보정값": "suess_d13c", "suess": "suess_d13c", "suess_d13c": "suess_d13c",
    "탄화보정_d13c": "charring_d13c", "탄화보정_d15n": "charring_d15n",
    "자동분석": "auto_analyses", "auto_analyses": "auto_analyses",
    "최소집단크기": "min_group_n", "min_group_n": "min_group_n",
    "연속변수최소n": "min_cont_n", "min_cont_n": "min_cont_n",
    "개체별최대n": "individual_max_n", "individual_max_n": "individual_max_n",
    "오차구조": "error", "error": "error",
    "동위원소": "tracers", "tracers": "tracers",
    "tdf민감도": "sensitivity_tdf", "sensitivity_tdf": "sensitivity_tdf",
    "tdf_동물_d13c": "tdf_animal_d13C", "tdf_동물_d15n": "tdf_animal_d15N",
    "tdf_식물_d13c": "tdf_plant_d13C", "tdf_식물_d15n": "tdf_plant_d15N",
    "tdf_d34s": "tdf_default_d34S",
}

_SETTING_LOOKUP = {norm(k).replace(":", ""): v for k, v in SETTING_ALIASES.items()}

ERROR_ALIASES = {
    "resid*process": "resid*process", "잔차*과정": "resid*process", "잔차x과정": "resid*process",
    "기본": "resid*process", "process": "process", "과정": "process", "과정만": "process",
    "mixsir": "process", "resid": "resid", "잔차": "resid", "잔차만": "resid",
}


def _truthy(v) -> bool:
    return str(v).strip().lower() in {"y", "yes", "true", "1", "예", "o", "네", "사용", "적용"}


def _num(v):
    try:
        if v is None or (isinstance(v, str) and not v.strip()):
            return float("nan")
        return float(str(v).replace(",", "").replace("%", ""))
    except ValueError:
        return float("nan")


def _pair(v, default):
    if isinstance(v, (tuple, list)):
        return tuple(float(x) for x in v)
    m = re.findall(r"-?\d+(?:\.\d+)?", str(v))
    if len(m) >= 2:
        return float(m[0]), float(m[1])
    if len(m) == 1:
        return float(m[0]), default[1]
    return default


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


@dataclass
class Issue:
    level: str  # info | warning | error
    message: str
    sample_id: str = ""


@dataclass
class SourceRow:
    name: str
    kind: str  # animal | plant
    n: float
    mean: Dict[str, float]
    sd: Dict[str, float]
    conc: Dict[str, float] = field(default_factory=dict)
    origin: str = "raw"


@dataclass
class AnalysisPlan:
    name: str
    consumer_filter: Dict[str, List[str]]
    sources: Optional[List[str]] = None
    tracers: Optional[List[str]] = None
    factors: List[tuple] = field(default_factory=list)  # (key, random: bool)
    nested: bool = False
    continuous: Optional[str] = None
    error: Optional[str] = None
    alpha: Optional[Dict[str, float]] = None
    combine: Optional[Dict[str, List[str]]] = None
    auto: bool = False
    baseline_for: Optional[str] = None
    ids: Optional[List[str]] = None  # restrict to these consumers (same-sample baselines)


@dataclass
class Workbook:
    samples: pd.DataFrame  # canonical columns + tracer columns + derived
    tracers: List[str]
    sources: Dict[str, SourceRow]
    tdf: Dict[str, Dict[str, tuple]]  # source -> tracer -> (mean, sd)
    tdf_origin: Dict[str, str]
    settings: dict
    plans: List[AnalysisPlan]
    issues: List[Issue]
    cal: Dict[str, rc.CalDate]
    date_bins: List[tuple]
    extra_columns: List[str]
    path: str = ""
    raw_sources: Dict[str, SourceRow] = field(default_factory=dict)  # before grouping/exclusion
    source_members: Dict[str, List[str]] = field(default_factory=dict)  # final source -> original sources
    region_centres: Dict[str, tuple] = field(default_factory=dict)  # map fallback for regions without coordinates

    def label(self, key: str) -> str:
        return LABELS_KO.get(key, key)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _find_sheet(sheets: Dict[str, pd.DataFrame], names: Sequence[str]):
    for s in sheets:
        if norm(s) in {norm(n) for n in names}:
            return sheets[s]
    return None


def _canonicalise(df: pd.DataFrame):
    rename = {}
    extra = []
    alias = {norm(a): k for k, lst in CANONICAL.items() for a in lst}
    for c in df.columns:
        t = tracer_key(c)
        n = norm(c)
        if t:
            rename[c] = t
        elif n in alias and alias[n] not in rename.values():
            rename[c] = alias[n]
        else:
            extra.append(str(c))
    return df.rename(columns=rename), extra


def read_workbook(path: str) -> Dict[str, pd.DataFrame]:
    if path.lower().endswith((".csv", ".txt", ".tsv")):
        sep = "\t" if path.lower().endswith(".tsv") else ","
        return {"시료": pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False)}
    return pd.read_excel(path, sheet_name=None, dtype=str, keep_default_na=False)


def _parse_settings(df) -> dict:
    s = dict(DEFAULT_SETTINGS)
    if df is None or df.empty:
        return s
    for _, row in df.iterrows():
        vals = [v for v in row.tolist()]
        if len(vals) < 2:
            continue
        key = _SETTING_LOOKUP.get(norm(vals[0]).replace(":", ""))
        if key is None:
            continue
        v = vals[1]
        if str(v).strip() == "":
            continue
        if key in ("seed", "min_group_n", "min_cont_n", "individual_max_n"):
            s[key] = int(float(v))
        elif key in ("qc_cn_min", "qc_cn_max", "qc_yield_min", "suess_d13c", "charring_d13c", "charring_d15n"):
            s[key] = float(v)
        elif key in ("auto_analyses", "sensitivity_tdf"):
            s[key] = _truthy(v)
        elif key == "qc_action":
            s[key] = "flag" if norm(v) in ("표시", "flag", "표시만", "유지") else "exclude"
        elif key == "error":
            s[key] = ERROR_ALIASES.get(norm(v).replace("×", "*").replace("x", "*"), ERROR_ALIASES.get(norm(v), "resid*process"))
        elif key == "tracers":
            s[key] = [t for t in (tracer_key(x) for x in re.split(r"[,;/\s]+", str(v))) if t]
        elif key.startswith("tdf_"):
            s[key] = _pair(v, DEFAULT_SETTINGS[key])
        elif key == "run":
            s[key] = str(v).strip().lower()
        else:
            s[key] = str(v).strip()
    return s


def _year_to_bp(y: float) -> float:
    return 1950.0 - y if y > 0 else 1950.0 - y - 1.0


def load(path: str) -> Workbook:
    sheets = read_workbook(path)
    issues: List[Issue] = []
    samp = _find_sheet(sheets, ["시료", "samples", "data", "자료", "sheet1"])
    if samp is None:
        samp = next(iter(sheets.values()))
        issues.append(Issue("info", f"'시료' 시트가 없어 첫 시트를 자료로 사용했습니다."))
    settings = _parse_settings(_find_sheet(sheets, ["설정", "settings", "options"]))
    df, extra = _canonicalise(samp.copy())
    df = df.loc[:, ~df.columns.duplicated()]
    df = df[[any(str(v).strip() for v in r) for r in df.itertuples(index=False)]].reset_index(drop=True)
    if "sample_id" not in df:
        df.insert(0, "sample_id", [f"S{i + 1:03d}" for i in range(len(df))])
        issues.append(Issue("warning", "시료ID 열이 없어 S001부터 번호를 붙였습니다."))
    df["sample_id"] = df["sample_id"].astype(str).str.strip()
    dup = df["sample_id"][df["sample_id"].duplicated()].unique()
    for d in dup:
        issues.append(Issue("error", "시료ID가 중복됩니다.", d))

    tracers_all = [c for c in ("d13C", "d15N", "d34S", "d18O", "d2H") if c in df]
    if not tracers_all:
        raise ValueError("동위원소 열(d13C, d15N 등)을 찾을 수 없습니다.")
    tracers = settings["tracers"] or [t for t in tracers_all if t in ("d13C", "d15N", "d34S")]
    tracers = [t for t in tracers if t in df]
    for c in tracers_all + ["cn", "yield", "pc", "pn", "c14_age", "c14_err", "cal_bp", "date_ce", "age_years", "stature", "lat", "lon",
                            "marine_frac", "delta_r", "delta_r_err", "fw_offset", "fw_frac"]:
        if c in df:
            df[c] = df[c].map(_num)

    # Role inference.
    def role_of(r):
        v = norm(r.get("role", ""))
        if v in {norm(x) for x in ROLE_EXCLUDE}:
            return "exclude"
        if v in {norm(x) for x in ROLE_SOURCE}:
            return "source"
        if v in {norm(x) for x in ROLE_CONSUMER}:
            return "consumer"
        if str(r.get("source", "")).strip():
            return "source"
        return "consumer"

    df["_role"] = [role_of(r) for r in df.to_dict("records")]
    for key in ("source", "sample_type", "taxon", "site", "context", "period", "sex", "age_class", "pathology",
                "burial", "region"):
        if key in df:
            df[key] = df[key].astype(str).str.strip().replace({"nan": ""})

    # Corrections for source material (Suess, charring).
    df["_correction"] = ""
    if "modern" in df:
        m = df["modern"].map(_truthy) & df["d13C"].notna() if "d13C" in df else None
        if m is not None and m.any():
            df.loc[m, "d13C"] = df.loc[m, "d13C"] + settings["suess_d13c"]
            df.loc[m, "_correction"] += f"Suess +{settings['suess_d13c']}‰; "
    if "charred" in df:
        m = df["charred"].map(_truthy)
        if m.any():
            if "d13C" in df:
                df.loc[m, "d13C"] = df.loc[m, "d13C"] - settings["charring_d13c"]
            if "d15N" in df:
                df.loc[m, "d15N"] = df.loc[m, "d15N"] - settings["charring_d15n"]
            df.loc[m, "_correction"] += (f"탄화 보정 δ13C −{settings['charring_d13c']}, "
                                         f"δ15N −{settings['charring_d15n']}‰; ")

    # Collagen quality control (DeNiro 1985; van Klinken 1999).
    df["_qc"] = ""
    is_plant = df.apply(_is_plant, axis=1)
    if "cn" in df:
        bad = df["cn"].notna() & ((df["cn"] < settings["qc_cn_min"]) | (df["cn"] > settings["qc_cn_max"])) & ~is_plant
        df.loc[bad, "_qc"] += f"C:N {settings['qc_cn_min']}–{settings['qc_cn_max']} 범위 밖; "
    if "yield" in df:
        bad = df["yield"].notna() & (df["yield"] < settings["qc_yield_min"]) & ~is_plant
        df.loc[bad, "_qc"] += f"콜라겐 수율 < {settings['qc_yield_min']}%; "
    miss = df[tracers].isna().any(axis=1)
    df.loc[miss, "_qc"] += "분석 동위원소 결측; "
    df["_use"] = (df["_role"] != "exclude") & ~miss
    if settings["qc_action"] == "exclude":
        df["_use"] &= ~df["_qc"].str.contains("범위 밖|수율")
    for _, r in df[df["_qc"] != ""].iterrows():
        issues.append(Issue("warning", r["_qc"].strip("; "), r["sample_id"]))

    # Radiocarbon calibration.
    cal = {}
    if "c14_age" in df:
        cal_bp = []
        cal_txt = []
        for _, r in df.iterrows():
            a, e = r.get("c14_age"), r.get("c14_err")
            if a is None or not np.isfinite(a) or e is None or not np.isfinite(e) or e <= 0:
                cal_bp.append(np.nan)
                cal_txt.append("")
                continue
            mf = r.get("marine_frac", np.nan)
            mf = (mf / 100.0 if mf > 1 else mf) if np.isfinite(mf) else 0.0
            ff = r.get("fw_frac", np.nan)
            ff = (ff / 100.0 if ff > 1 else ff) if np.isfinite(ff) else 0.0
            try:
                cd = rc.calibrate(a, e, r["sample_id"], curve=settings["curve"], marine_fraction=mf,
                                  delta_r=_nz(r.get("delta_r")), delta_r_err=_nz(r.get("delta_r_err")),
                                  fw_fraction=ff, fw_offset=_nz(r.get("fw_offset")))
            except ValueError as exc:
                issues.append(Issue("error", str(exc), r["sample_id"]))
                cal_bp.append(np.nan)
                cal_txt.append("")
                continue
            cal[r["sample_id"]] = cd
            cal_bp.append(cd.median)
            cal_txt.append(rc.format_ranges(cd.hpd95))
        if "cal_bp" in df:
            given = df["cal_bp"]
            df["cal_bp"] = [g if np.isfinite(g) else c for g, c in zip(given, cal_bp)]
        else:
            df["cal_bp"] = cal_bp
        df["cal_range95"] = cal_txt

    # Date bins (연대구간 sheet).
    bins = []
    bdf = _find_sheet(sheets, ["연대구간", "datebins", "bins", "시기구분"])
    if bdf is not None and not bdf.empty:
        for _, r in bdf.iterrows():
            vals = r.tolist()
            if len(vals) >= 3 and str(vals[0]).strip() and np.isfinite(_num(vals[1])) and np.isfinite(_num(vals[2])):
                y1, y2 = _num(vals[1]), _num(vals[2])
                bins.append((str(vals[0]).strip(), _year_to_bp(y1), _year_to_bp(y2)))
    if bins and "cal_bp" in df:
        lab, pr = [], []
        for _, r in df.iterrows():
            sid = r["sample_id"]
            if sid in cal:
                probs = [cal[sid].prob_between(b[1], b[2]) for b in bins]
                j = int(np.argmax(probs))
                lab.append(bins[j][0] if probs[j] > 0 else "")
                pr.append(probs[j])
            elif np.isfinite(r["cal_bp"]):
                hit = [b[0] for b in bins if min(b[1], b[2]) <= r["cal_bp"] <= max(b[1], b[2])]
                lab.append(hit[0] if hit else "")
                pr.append(np.nan)
            else:
                lab.append("")
                pr.append(np.nan)
        df["date_bin"] = lab
        df["date_bin_prob"] = pr
        for sid, p in zip(df["sample_id"], pr):
            if np.isfinite(p) and p < 0.8:
                issues.append(Issue("info", f"연대구간 배정 확률 {p:.2f} (< 0.80)", sid))

    # Site coordinates (유적좌표 sheet) fill missing lat/lon; '[지역중심] X' rows give map fallbacks.
    region_centres = {}
    cdf = _find_sheet(sheets, ["유적좌표", "sitecoordinates", "sites", "좌표"])
    if cdf is not None and not cdf.empty:
        cols = {norm(c): c for c in cdf.columns}
        sc, lac, loc = cols.get("유적", cdf.columns[0]), cols.get("위도"), cols.get("경도")
        coords = {}
        if lac and loc:
            for _, r in cdf.iterrows():
                name, la, lo = str(r[sc]).strip(), _num(r[lac]), _num(r[loc])
                if not name or not (np.isfinite(la) and np.isfinite(lo)):
                    continue
                if name.startswith("[지역중심]"):
                    region_centres[name.replace("[지역중심]", "").strip()] = (la, lo)
                else:
                    coords[name] = (la, lo)
        if coords and "site" in df:
            for c in ("lat", "lon"):
                if c not in df:
                    df[c] = np.nan
            miss = ~(np.isfinite(df["lat"]) & np.isfinite(df["lon"])) & df["site"].isin(coords)
            df.loc[miss, "lat"] = [coords[x][0] for x in df.loc[miss, "site"]]
            df.loc[miss, "lon"] = [coords[x][1] for x in df.loc[miss, "site"]]

    # Sources.
    raw_sources = _build_sources(df, tracers, sheets, issues)
    sources, members = _apply_source_groups(raw_sources, tracers, sheets, issues)
    if len(sources) < 2:
        raise ValueError("사용할 수 있는 식이원이 2개 미만입니다. '역할=식이원'과 '식이원' 열, '식이원요약' 시트, "
                         "'식이원분류' 시트의 사용 여부를 확인하세요.")
    tdf, tdf_origin = _build_tdf(sources, members, raw_sources, tracers, sheets, settings, issues)

    wb = Workbook(samples=df, tracers=tracers, sources=sources, tdf=tdf, tdf_origin=tdf_origin, settings=settings,
                  plans=[], issues=issues, cal=cal, date_bins=bins, extra_columns=extra, path=path,
                  raw_sources=raw_sources, source_members=members, region_centres=region_centres)
    plans = _parse_plans(_find_sheet(sheets, ["분석설정", "analyses", "models", "모형"]), wb)
    if settings["auto_analyses"] or not plans:
        plans = plans + auto_plans(wb, existing=plans)
    wb.plans = plans
    if len(sources) > len(tracers) + 1:
        issues.append(Issue("warning",
                            f"식이원 {len(sources)}개 > 동위원소 {len(tracers)}개 + 1: 해가 하나로 정해지지 않는(underdetermined) "
                            "혼합모형입니다. 사후분포가 넓고 식이원끼리 강하게 상관될 수 있으니 생태·고고학적으로 의미 있는 "
                            "식이원을 사전에 묶거나(a priori) 결과를 결합(식이원결합)해 해석하세요."))
    issues.extend(close_source_pairs(wb))
    return wb


def close_source_pairs(wb, limit: float = 1.0) -> list:
    """Warn about sources that overlap after TDF (distance in pooled SD units < limit)."""
    out = []
    names = list(wb.sources)
    for a in range(len(names)):
        for b in range(a + 1, len(names)):
            A, B = wb.sources[names[a]], wb.sources[names[b]]
            d2 = 0.0
            for t in wb.tracers:
                ma = A.mean[t] + wb.tdf[names[a]][t][0]
                mb = B.mean[t] + wb.tdf[names[b]][t][0]
                va = A.sd[t] ** 2 + wb.tdf[names[a]][t][1] ** 2
                vb = B.sd[t] ** 2 + wb.tdf[names[b]][t][1] ** 2
                d2 += (ma - mb) ** 2 / ((va + vb) / 2.0)
            d = math.sqrt(d2)
            if d < limit:
                out.append(Issue("warning", f"식이원 '{names[a]}'·'{names[b]}'는 TDF를 더한 평균이 거의 같습니다"
                                            f"(차이 = 표준편차의 {d:.2f}배). 동위원소만으로는 두 식이원을 구별할 수 없어 "
                                            "비율이 서로 바뀌는 해가 함께 나옵니다. 식이원분류에서 묶거나 결합 결과로 해석하세요."))
    return out


def _nz(v):
    try:
        v = float(v)
        return v if np.isfinite(v) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _is_plant(r) -> bool:
    text = " ".join(str(r.get(k, "")) for k in ("sample_type", "source", "taxon")).lower()
    return any(w in text for w in PLANT_WORDS)


def _build_sources(df, tracers, sheets, issues) -> Dict[str, SourceRow]:
    out: Dict[str, SourceRow] = {}
    raw = df[(df["_role"] == "source") & df["_use"]]
    if "source" in raw:
        for name, g in raw.groupby("source"):
            if not name:
                continue
            n = len(g)
            kind = "plant" if g.apply(_is_plant, axis=1).mean() >= 0.5 else "animal"
            mean = {t: float(g[t].mean()) for t in tracers}
            sd = {t: float(g[t].std(ddof=1)) if n > 1 else float("nan") for t in tracers}
            out[name] = SourceRow(name, kind, n, mean, sd, origin=f"시료 {n}점")
    sdf = _find_sheet(sheets, ["식이원요약", "sources", "sourcesummary", "식이원"])
    if sdf is not None and not sdf.empty:
        cols = {norm(c): c for c in sdf.columns}
        name_col = next((cols[k] for k in ("식이원", "source", "sources", "name", "이름") if k in cols), sdf.columns[0])
        n_col = next((cols[k] for k in ("n", "시료수", "개수") if k in cols), None)
        kind_col = next((cols[k] for k in ("유형", "kind", "식이원유형", "type") if k in cols), None)
        for _, r in sdf.iterrows():
            name = str(r[name_col]).strip()
            if not name:
                continue
            mean, sd, conc = {}, {}, {}
            for t in tracers:
                iso = t[1:].lower()
                m = next((r[c] for c in sdf.columns if norm(c) in (f"meand{iso}", f"d{iso}mean", f"평균d{iso}", f"d{iso}평균")), None)
                s = next((r[c] for c in sdf.columns if norm(c) in (f"sdd{iso}", f"d{iso}sd", f"표준편차d{iso}", f"d{iso}표준편차")), None)
                cc = next((r[c] for c in sdf.columns if norm(c) in (f"concd{iso}", f"conc{iso}", f"농도d{iso}")), None)
                mean[t], sd[t] = _num(m), _num(s)
                if cc is not None and np.isfinite(_num(cc)):
                    conc[t] = _num(cc)
            n = _num(r[n_col]) if n_col else float("nan")
            kind = "plant" if (kind_col and any(w in str(r[kind_col]).lower() for w in PLANT_WORDS)) or \
                any(w in name.lower() for w in PLANT_WORDS) else "animal"
            if name in out:
                issues.append(Issue("info", f"식이원 '{name}': 식이원요약 시트 값이 개별 시료 값보다 우선합니다."))
            out[name] = SourceRow(name, kind, n, mean, sd, conc, origin="요약값")
    for s in list(out.values()):
        if s.origin == "요약값" and not np.isfinite(s.n) and not any(np.isfinite(s.mean.get(t, np.nan)) for t in tracers):
            issues.append(Issue("info", f"식이원 '{s.name}': 식이원요약 값이 비어 있어 건너뜁니다(값을 넣으면 사용됩니다)."))
            del out[s.name]
            continue
        prob = []
        if not (np.isfinite(s.n) and s.n >= 2):
            prob.append("n < 2")
        for t in tracers:
            if not np.isfinite(s.mean.get(t, np.nan)):
                prob.append(f"{t} 평균 없음")
            elif not np.isfinite(s.sd.get(t, np.nan)) or s.sd[t] <= 0:
                prob.append(f"{t} 표준편차 없음/0")
        if prob:
            issues.append(Issue("error", f"식이원 '{s.name}' 제외: " + ", ".join(prob)))
            del out[s.name]
    return dict(sorted(out.items()))  # MixSIAR sorts sources alphabetically


def _group_sheet_rows(sheets):
    """식이원분류 sheet -> {original source: (group name, use, kind or None)}."""
    gdf = _find_sheet(sheets, ["식이원분류", "식이원묶기", "sourcegroups", "sourcemap", "sourcegrouping"])
    out = {}
    if gdf is None or gdf.empty:
        return out
    cols = {norm(c): c for c in gdf.columns}
    pick = lambda *ks: next((cols[k] for k in ks if k in cols), None)  # noqa: E731
    name_col = pick("식이원", "원래식이원", "source", "원식이원") or gdf.columns[0]
    grp_col = pick("분류", "묶음", "그룹", "새식이원", "group", "category", "분류명")
    use_col = pick("사용", "포함", "use", "include")
    kind_col = pick("유형", "kind", "type", "식이원유형")
    for _, r in gdf.iterrows():
        name = str(r[name_col]).strip()
        if not name or name.lower() == "nan":
            continue
        grp = str(r[grp_col]).strip() if grp_col else ""
        grp = grp if grp and grp.lower() != "nan" else name
        use_txt = str(r[use_col]).strip() if use_col else ""
        use = not (norm(use_txt) in ("아니오", "n", "no", "false", "0", "x", "제외", "미사용"))
        kind_txt = str(r[kind_col]).strip().lower() if kind_col else ""
        kind = None
        if kind_txt and kind_txt != "nan":
            kind = "plant" if any(w in kind_txt for w in PLANT_WORDS) else "animal"
        out[name] = (grp, use, kind)
    return out


def pool_stats(parts):
    """[(n, mean, sd)] -> pooled (N, mean, sd) of the combined sample (exact for raw data)."""
    N = sum(n for n, _, _ in parts)
    m = sum(n * mu for n, mu, _ in parts) / N
    ss = sum((n - 1) * sd ** 2 + n * (mu - m) ** 2 for n, mu, sd in parts)
    return N, m, math.sqrt(ss / (N - 1))


def _apply_source_groups(raw, tracers, sheets, issues):
    """Exclude and pool sources following the 식이원분류 sheet. Returns (sources, members)."""
    rules = _group_sheet_rows(sheets)
    for name in rules:
        if name not in raw:
            issues.append(Issue("info", f"식이원분류 시트의 '{name}'은(는) 현재 자료에 값이 없는 식이원입니다."))
    groups: Dict[str, List[str]] = {}
    kinds: Dict[str, str] = {}
    for name in raw:
        grp, use, kind = rules.get(name, (name, True, None))
        if not use:
            issues.append(Issue("info", f"식이원 '{name}'을(를) 식이원분류 시트에 따라 분석에서 뺐습니다."))
            continue
        groups.setdefault(grp, []).append(name)
        if kind:
            kinds[grp] = kind
            raw[name].kind = kind  # member type decides its default TDF inside a mixed group
    out: Dict[str, SourceRow] = {}
    for grp, members in groups.items():
        ss = [raw[m] for m in members]
        if len(ss) == 1:
            s0 = ss[0]
            out[grp] = SourceRow(grp, kinds.get(grp, s0.kind), s0.n, dict(s0.mean), dict(s0.sd), dict(s0.conc),
                                 origin=s0.origin if grp == s0.name else f"{s0.name} → {grp}")
            continue
        mean, sd = {}, {}
        N = None
        for t in tracers:
            N, mean[t], sd[t] = pool_stats([(s.n, s.mean[t], s.sd[t]) for s in ss])
        conc = {}
        for t in tracers:
            if all(t in s.conc for s in ss):
                conc[t] = sum(s.n * s.conc[t] for s in ss) / N
        by_kind = {}
        for s in ss:
            by_kind[s.kind] = by_kind.get(s.kind, 0) + s.n
        kind = kinds.get(grp, max(by_kind, key=by_kind.get))
        out[grp] = SourceRow(grp, kind, N, mean, sd, conc,
                             origin="묶음: " + " + ".join(f"{s.name}(n={s.n:g})" for s in ss))
        issues.append(Issue("info", f"식이원 '{grp}' = " + " + ".join(members) + " (평균·SD는 합친 표본 기준)"))
        wide = [t for t in tracers if sd[t] > 2 * max(x.sd[t] for x in ss)]
        if wide:
            issues.append(Issue("warning", f"식이원 '{grp}': 묶은 식이원들의 {', '.join(wide)} 값 차이가 커서 합친 SD가 "
                                           "구성 식이원 SD의 2배를 넘습니다. 동위원소로 구별되는 식이원을 묶으면 추정이 넓어집니다."))
    return dict(sorted(out.items())), {k: groups[k] for k in sorted(groups)}


def _build_tdf(sources, members, raw, tracers, sheets, settings, issues):
    tdf: Dict[str, Dict[str, tuple]] = {}
    origin: Dict[str, str] = {}
    tdf_sheet = _find_sheet(sheets, ["tdf", "분별값", "영양단계분별", "discrimination"])
    given = {}
    if tdf_sheet is not None and not tdf_sheet.empty:
        cols = list(tdf_sheet.columns)
        for _, r in tdf_sheet.iterrows():
            name = str(r[cols[0]]).strip()
            if not name:
                continue
            vals = {}
            for t in tracers:
                iso = t[1:].lower()
                m = next((r[c] for c in cols if norm(c) in (f"meand{iso}", f"d{iso}mean", f"평균d{iso}", f"δd{iso}", f"deltad{iso}", f"d{iso}")), None)
                s = next((r[c] for c in cols if norm(c) in (f"sdd{iso}", f"d{iso}sd", f"표준편차d{iso}")), None)
                if m is not None and np.isfinite(_num(m)):
                    vals[t] = (_num(m), _num(s) if s is not None and np.isfinite(_num(s)) else 0.0)
            given[name] = vals
    wildcard = given.get("*", given.get("전체", {}))

    def default(kind, t):
        key = f"tdf_{kind}_{t}" if f"tdf_{kind}_{t}" in settings else f"tdf_default_{t}"
        return tuple(settings.get(key, (0.0, 1.0)))

    for name, s in sources.items():
        tdf[name] = {}
        notes = set()
        mem = members.get(name, [name])
        for t in tracers:
            if t in given.get(name, {}):
                tdf[name][t] = given[name][t]
                notes.add("TDF 시트")
                continue
            parts = []
            for m in mem:
                if t in given.get(m, {}):
                    parts.append((raw[m].n, *given[m][t]))
                    notes.add("TDF 시트")
                elif t in wildcard:
                    parts.append((raw[m].n, *wildcard[t]))
                    notes.add("TDF 시트")
                else:
                    mk = raw[m].kind if m in raw else s.kind
                    parts.append((raw[m].n, *default(mk, t)))
                    notes.add(f"기본값({'식물→콜라겐' if mk == 'plant' else '콜라겐→콜라겐'})")
            if len(parts) == 1:
                tdf[name][t] = (float(parts[0][1]), float(parts[0][2]))
            else:  # n-weighted mixture of the members' TDF distributions
                n_tot = sum(p[0] for p in parts)
                mu = sum(p[0] * p[1] for p in parts) / n_tot
                var = sum(p[0] * (p[2] ** 2 + (p[1] - mu) ** 2) for p in parts) / n_tot
                tdf[name][t] = (mu, math.sqrt(var))
                notes.add("구성 식이원 가중")
        origin[name] = ", ".join(sorted(notes))
    if any("기본값" in v for v in origin.values()):
        issues.append(Issue("warning", "일부 식이원에 기본 TDF를 적용했습니다. TDF는 결과를 크게 좌우하므로 연구 맥락에 맞는 값을 "
                                       "'TDF' 시트에 입력하고 근거 문헌을 보고서에 기록하세요."))
    return tdf, origin


def _parse_filter(text) -> Dict[str, List[str]]:
    out = {}
    for part in re.split(r"[;&]", str(text or "")):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = _column_key(k)
        out[key] = [x.strip() for x in re.split(r"[|,]", v) if x.strip()]
    return out


def _column_key(k: str) -> str:
    alias = {norm(a): key for key, lst in CANONICAL.items() for a in lst}
    alias.update({norm(v): k2 for k2, v in LABELS_KO.items()})
    alias.update({"연대구간": "date_bin", "datebin": "date_bin", "보정연대": "cal_bp", "연대": "cal_bp"})
    n = norm(k)
    return alias.get(n, str(k).strip())


def _parse_plans(df, wb: Workbook) -> List[AnalysisPlan]:
    if df is None or df.empty:
        return []
    plans = []
    cols = {norm(c): c for c in df.columns}

    def get(r, *names):
        for n in names:
            if norm(n) in cols:
                v = str(r[cols[norm(n)]]).strip()
                return v if v and v.lower() != "nan" else ""
        return ""

    for _, r in df.iterrows():
        name = get(r, "분석명", "name", "모형명")
        if not name:
            continue
        factors = []
        for i in (1, 2):
            f = get(r, f"요인{i}", f"factor{i}")
            if f:
                t = get(r, f"요인{i}유형", f"factor{i}type")
                factors.append((_column_key(f), norm(t) in ("무작위", "random", "랜덤", "r")))
        src = get(r, "식이원", "sources")
        trc = get(r, "동위원소", "tracers")
        alpha_txt = get(r, "사전분포", "prior", "alpha")
        alpha = None
        if alpha_txt and "=" in alpha_txt:
            alpha = {k.strip(): float(v) for k, v in (p.split("=") for p in re.split(r"[;,]", alpha_txt) if "=" in p)}
        comb_txt = get(r, "식이원결합", "combine")
        combine = None
        if comb_txt:
            combine = {}
            for part in comb_txt.split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    combine[k.strip()] = [x.strip() for x in re.split(r"[+,|]", v) if x.strip()]
        err = get(r, "오차구조", "error")
        plans.append(AnalysisPlan(
            name=name, consumer_filter=_parse_filter(get(r, "소비자조건", "filter", "consumers")),
            sources=[s.strip() for s in re.split(r"[,;|]", src) if s.strip()] or None,
            tracers=[t for t in (tracer_key(x) for x in re.split(r"[,;/\s]+", trc)) if t] or None,
            factors=factors, nested=_truthy(get(r, "중첩", "nested")),
            continuous=_column_key(get(r, "연속변수", "continuous")) if get(r, "연속변수", "continuous") else None,
            error=ERROR_ALIASES.get(norm(err).replace("×", "*"), None) if err else None,
            alpha=alpha, combine=combine))
    return plans


def consumer_groups(wb: Workbook) -> List[str]:
    df = wb.samples
    c = df[(df["_role"] == "consumer") & df["_use"]]
    if "sample_type" not in c or c["sample_type"].eq("").all():
        return [""]
    return [g for g, n in c["sample_type"].value_counts().items() if n >= wb.settings["min_group_n"]]


def auto_plans(wb: Workbook, existing: Sequence[AnalysisPlan] = ()) -> List[AnalysisPlan]:
    df = wb.samples
    plans: List[AnalysisPlan] = []
    names = {p.name for p in existing}
    min_n = wb.settings["min_group_n"]
    for grp in consumer_groups(wb):
        flt = {"sample_type": [grp]} if grp else {}
        prefix = f"{grp} " if grp else ""
        sub = select_consumers(wb, flt)
        if len(sub) < 2:
            continue
        base = f"{prefix}기본모형"
        if base not in names:
            plans.append(AnalysisPlan(name=base, consumer_filter=dict(flt), auto=True))
        ind = f"{prefix}개체별 식단(개체 무작위효과)"
        if len(sub) <= wb.settings["individual_max_n"] and ind not in names:
            plans.append(AnalysisPlan(name=ind, consumer_filter=dict(flt), factors=[("sample_id", True)], auto=True))
        cand = [(k, False) for k in FIXED_FACTOR_KEYS] + [(k, True) for k in RANDOM_FACTOR_KEYS]
        for key, rnd in cand:
            if key not in sub or key == "sample_type":
                continue
            vals = sub[key].astype(str).str.strip()
            counts = vals[vals != ""].value_counts()
            ok = counts[counts >= min_n]
            if len(ok) < 2:
                continue
            name = f"{prefix}{wb.label(key)}별"
            if name not in names:
                plans.append(AnalysisPlan(name=name, consumer_filter=dict(flt), factors=[(key, rnd)], auto=True))
        for key in CONT_KEYS:
            if key not in sub:
                continue
            v = pd.to_numeric(sub[key], errors="coerce").dropna()
            if len(v) >= wb.settings["min_cont_n"] and v.nunique() >= 3:
                name = f"{prefix}{wb.label(key)} 연속효과"
                if name not in names:
                    plans.append(AnalysisPlan(name=name, consumer_filter=dict(flt), continuous=key, auto=True))
    return plans


def select_consumers(wb: Workbook, flt: Dict[str, List[str]]) -> pd.DataFrame:
    df = wb.samples
    m = (df["_role"] == "consumer") & df["_use"]
    for k, vals in flt.items():
        if k not in df:
            raise ValueError(f"소비자조건 열 '{k}'이(가) 자료에 없습니다.")
        m &= df[k].astype(str).str.strip().isin(vals)
    return df[m].copy()
