"""Build identical MixSIAR (csv) and dietmix (xlsx + sheets json) inputs for each benchmark case."""
import sys, os, json, subprocess
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
from dietmix import dataset

EXT = subprocess.run(["Rscript", "-e", 'cat(system.file("extdata", package="MixSIAR"))'], capture_output=True, text=True).stdout.strip()
assert EXT, "R package MixSIAR is not installed"
OUT = sys.argv[1]; EXAMPLE = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "..", "examples", "primorye_korea_mix_input.xlsx")
RUN = sys.argv[3] if len(sys.argv) > 3 else "normal"

def rd(name):
    return pd.read_csv(os.path.join(EXT, name), sep=None, engine="python", lineterminator=None)

def read_cr(name):  # some MixSIAR files use CR line endings
    txt = open(os.path.join(EXT, name), newline="").read().replace("\r\n", "\n").replace("\r", "\n")
    from io import StringIO
    return pd.read_csv(StringIO(txt))

def write_case(cid, cons, factor, fac_random, cont, sources_summary, sources_raw, tdf, error, conc_dep=False, iso=("d13C", "d15N")):
    d = os.path.join(OUT, cid); os.makedirs(d, exist_ok=True)
    # ---------------- MixSIAR inputs
    cons.to_csv(os.path.join(d, "mix.csv"), index=False)
    if sources_raw is not None:
        sources_raw.rename(columns={"source": "Source"}).to_csv(os.path.join(d, "src_raw.csv"), index=False)
    ss = sources_summary.copy()
    cols = {"source": ""}
    for t in iso:
        cols[f"mean_{t}"] = f"Mean{t}"; cols[f"sd_{t}"] = f"SD{t}"
        if conc_dep: cols[f"conc_{t}"] = f"Conc{t}"
    cols["n"] = "n"
    ss[list(cols)].rename(columns=cols).to_csv(os.path.join(d, "src_means.csv"), index=False)
    tc = {"source": ""}
    for t in iso: tc[f"mean_{t}"] = f"Mean{t}"; tc[f"sd_{t}"] = f"SD{t}"
    tdf[list(tc)].rename(columns=tc).to_csv(os.path.join(d, "discr.csv"), index=False)
    cfg = dict(id=cid, iso=list(iso), factor=factor, fac_random=fac_random, cont=cont, conc_dep=conc_dep,
               resid=error in ("resid*process", "resid"), process=error in ("resid*process", "process"),
               raw=sources_raw is not None, run=RUN)
    json.dump(cfg, open(os.path.join(d, "case.json"), "w"), ensure_ascii=False, indent=1)
    # ---------------- dietmix workbook (source summaries = the same numbers MixSIAR gets as "means")
    rows = []
    for i, r in cons.reset_index(drop=True).iterrows():
        row = {"시료ID": f"C{i+1:03d}", "역할": "소비자", "시료유형": "동물"}
        for t in iso: row[t] = r[t]
        if factor: row[factor] = str(r[factor])
        if cont: row[cont] = r[cont]
        rows.append(row)
    samp = pd.DataFrame(rows)
    src = pd.DataFrame({"식이원": ss["source"], "유형": "동물", "n": ss["n"]})
    for t in iso:
        src[f"Mean_{t}"] = ss[f"mean_{t}"]; src[f"SD_{t}"] = ss[f"sd_{t}"]
        if conc_dep: src[f"Conc_{t}"] = ss[f"conc_{t}"]
    td = pd.DataFrame({"식이원": tdf["source"]})
    for t in iso: td[f"Mean_{t}"] = tdf[f"mean_{t}"]; td[f"SD_{t}"] = tdf[f"sd_{t}"]
    plan = pd.DataFrame([{"분석명": cid, "소비자조건": "", "식이원": ", ".join(ss["source"]), "동위원소": ", ".join(iso),
                          "요인1": factor or "", "요인1유형": ("무작위" if fac_random else "고정") if factor else "",
                          "연속변수": cont or "", "오차구조": error, "사전분포": ""}])
    sett = pd.DataFrame({"항목": ["실행길이", "난수seed", "동위원소", "자동분석", "최소집단크기", "TDF민감도"],
                         "값": [RUN, 1, ", ".join(iso), "아니오", 1, "아니오"]})
    sheets = {"시료": samp, "식이원요약": src, "TDF": td, "분석설정": plan, "설정": sett}
    with pd.ExcelWriter(os.path.join(d, "dietmix_input.xlsx")) as xw:
        for k, v in sheets.items(): v.to_excel(xw, sheet_name=k, index=False)
    js = {k: json.loads(v.astype(object).where(v.notna(), "").to_json(orient="records", force_ascii=False)) for k, v in sheets.items()}
    json.dump(js, open(os.path.join(d, "sheets.json"), "w"), ensure_ascii=False)

def summarise_raw(raw, name_col, iso):
    g = raw.groupby(name_col, sort=False)
    out = pd.DataFrame({"source": list(g.groups)})
    for t in iso:
        out[f"mean_{t}"] = g[t].mean().values; out[f"sd_{t}"] = g[t].std(ddof=1).values
    out["n"] = g.size().values
    return out

def tdf_frame(df, iso):
    df = df.rename(columns={df.columns[0]: "source"})
    out = pd.DataFrame({"source": df["source"]})
    for t in iso: out[f"mean_{t}"] = df[f"Mean{t}"]; out[f"sd_{t}"] = df[f"SD{t}"]
    return out

ISO = ("d13C", "d15N")
# 1 killer whale: 5 sources (> tracers + 1), no factor, resid*process, source means
c = read_cr("killerwhale_consumer.csv"); s = read_cr("killerwhale_sources.csv").rename(columns={"Unnamed: 0": "source"})
ss = pd.DataFrame({"source": s["source"]}); 
for t in ISO: ss[f"mean_{t}"] = s[f"Mean{t}"]; ss[f"sd_{t}"] = s[f"SD{t}"]
ss["n"] = s["n"]
write_case("killerwhale", c, None, False, None, ss, None, tdf_frame(read_cr("killerwhale_discrimination.csv"), ISO), "resid*process")
# 2 palmyra: fixed factor Taxa, raw sources, resid*process
c = read_cr("palmyra_consumer.csv"); raw = read_cr("palmyra_sources.csv").rename(columns={"Unnamed: 0": "source"})
write_case("palmyra", c, "Taxa", False, None, summarise_raw(raw, "source", ISO), raw, tdf_frame(read_cr("palmyra_discrimination.csv"), ISO), "resid*process")
# 3 lake: continuous covariate, raw sources, residual only
c = read_cr("lake_consumer.csv").rename(columns={"Secchi:Mixed": "Secchi.Mixed"}); raw = read_cr("lake_sources.csv").rename(columns={"Source": "source"})
write_case("lake", c, None, False, "Secchi.Mixed", summarise_raw(raw, "source", ISO), raw, tdf_frame(read_cr("lake_discrimination.csv"), ISO), "resid")
# 4 geese: fixed factor Group, concentration dependence, residual only
c = read_cr("geese_consumer.csv")[["Group", "d13C", "d15N"]]; s = read_cr("geese_sources.csv").rename(columns={"Sources": "source"})
ss = pd.DataFrame({"source": s["source"]})
for t in ISO: ss[f"mean_{t}"] = s[f"Mean{t}"]; ss[f"sd_{t}"] = s[f"SD{t}"]; ss[f"conc_{t}"] = s[f"Conc{t}"]
ss["n"] = s["n"]
write_case("geese", c, "Group", False, None, ss, None, tdf_frame(read_cr("geese_discrimination.csv").rename(columns={"Sources": "x"}), ISO), "resid", conc_dep=True)
# 5 archaeology: paper model A (Primorye coastal humans), fixed factor 집단, 5 sources as means
wb = dataset.load(EXAMPLE)
plan = next(p for p in wb.plans if p.name.startswith("A "))
srcs = plan.sources
S = wb.samples
m = S[(S["_role"] == "consumer") & S["_use"] & (S["모형"].astype(str) == "A")]
cons = pd.DataFrame({"d13C": m["d13C"].astype(float).values, "d15N": m["d15N"].astype(float).values, "group": m["집단"].astype(str).values})
ss = pd.DataFrame({"source": srcs})
for t in ISO:
    ss[f"mean_{t}"] = [wb.sources[k].mean[t] for k in srcs]; ss[f"sd_{t}"] = [wb.sources[k].sd[t] for k in srcs]
ss["n"] = [int(wb.sources[k].n) for k in srcs]
td = pd.DataFrame({"source": srcs})
for t in ISO:
    td[f"mean_{t}"] = [wb.tdf[k][t][0] for k in srcs]; td[f"sd_{t}"] = [wb.tdf[k][t][1] for k in srcs]
write_case("primorye_A", cons, "group", False, None, ss, None, td, "resid*process")
print(ss.round(2).to_string()); print(cons.group.value_counts())
