"""Compare dietmix (Python, JS) with R MixSIAR 3.1.12 on identical inputs."""
import sys, os, glob
import numpy as np, pandas as pd
RES = sys.argv[1]; OUT = sys.argv[2]; os.makedirs(OUT, exist_ok=True)
CASES = {"primorye_A": "고고학: 연해주 연안 인골 (논문 모형 A, 고정요인 4수준, 식이원 5)",
         "killerwhale": "MixSIAR 예제 killer whale (요인 없음, 식이원 5 > 동위원소+1)",
         "palmyra": "MixSIAR 예제 Palmyra (고정요인 Taxa, 식이원 3)",
         "lake": "MixSIAR 예제 lake (연속공변량, 잔차오차만)",
         "lake_long": "lake, long 실행길이 (300,000회)",
         "geese": "MixSIAR 예제 geese (고정요인 8수준, 농도의존, 잔차오차만)",
         "geese_long": "geese, long 실행길이 (300,000회)"}
def load(tag, case):
    p = os.path.join(RES, f"{tag}_{case}.csv")
    if not os.path.exists(p): return None
    d = pd.read_csv(p); d["level"] = d["level"].astype(str).map(norm_level); return d
def norm_level(v):
    """MixSIAR labels numeric factor levels as '<factor> 1'; workbooks may store them as 1.0."""
    t = v.split(" ", 1)[1] if " " in v and v.split(" ", 1)[1].replace(".", "", 1).isdigit() else v
    try:
        f = float(t); return str(int(f)) if f.is_integer() else t
    except ValueError:
        return v
rows, long = [], []
for case, desc in CASES.items():
    ref = load("R_means", case)
    if ref is None: continue
    key = "mean"
    comps = {"MixSIAR(seed 2)": load("R2_means", case), "dietmix Python": load("PY", case), "dietmix 브라우저(JS)": load("JS", case)}
    if os.path.exists(os.path.join(RES, f"R_raw_{case}.csv")): comps["MixSIAR raw 식이원"] = load("R_raw", case)
    for name, d in comps.items():
        if d is None: continue
        m = ref.merge(d, on=["quantity", "level", "source"], suffixes=("_R", "_X"))
        if len(m) != len(ref): print("WARN mismatch", case, name, len(m), len(ref))
        diff = (m[f"{key}_X"] - m[f"{key}_R"]) * 100
        wR = m["q975_R"] - m["q025_R"]; wX = m["q975_X"] - m["q025_X"]
        rows.append({"사례": case, "설명": desc, "비교": name, "비교 수": len(m), "기준값": "사후평균" if key == "mean" else "사후중앙값",
                     "평균 |차이| (%p)": abs(diff).mean(), "최대 |차이| (%p)": abs(diff).max(),
                     "95% 구간폭 비(X/R) 중앙값": float(np.median(wX / wR)),
                     "2.5% 한계 평균|차이|(%p)": abs(m["q025_X"] - m["q025_R"]).mean() * 100,
                     "97.5% 한계 평균|차이|(%p)": abs(m["q975_X"] - m["q975_R"]).mean() * 100,
                     "R 최대 R̂": ref["max_rhat_p"].iloc[0], "X 최대 R̂": d["max_rhat_p"].iloc[0],
                     "R 초": ref["seconds"].iloc[0], "X 초": d["seconds"].iloc[0]})
        mm = m.assign(사례=case, 비교=name, 기준=key)
        long.append(mm[["사례", "비교", "quantity", "level", "source", f"{key}_R", f"{key}_X", "q025_R", "q025_X", "q975_R", "q975_X"]]
                    .rename(columns={f"{key}_R": "R_중심", f"{key}_X": "X_중심"}).assign(기준=key))
S = pd.DataFrame(rows); L = pd.concat(long, ignore_index=True)
S.to_csv(os.path.join(OUT, "summary.csv"), index=False, encoding="utf-8-sig"); L.to_csv(os.path.join(OUT, "all_estimates.csv"), index=False, encoding="utf-8-sig")
pd.set_option("display.width", 250); print(S.round(3).drop(columns=["설명"]).to_string())
