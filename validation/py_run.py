import os, sys, time, json
import numpy as np, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
from dietmix import dataset, pipeline
d, out = sys.argv[1], sys.argv[2]
cfg = json.load(open(d + "/case.json"))
wb = dataset.load(d + "/dietmix_input.xlsx"); plan = wb.plans[0]
t0 = time.time(); r = pipeline.analyse(wb, plan, cfg["run"], 1, n_jobs=1); secs = time.time() - t0
assert r.ok, r.error
P = r.posterior; src = r.spec.sources.names
def rows(q, lev, M):
    return [dict(quantity=q, level=lev, source=s, mean=M[:, k].mean(), sd=M[:, k].std(ddof=1), q025=np.quantile(M[:, k], .025),
                 q50=np.quantile(M[:, k], .5), q975=np.quantile(M[:, k], .975)) for k, s in enumerate(src)]
R = []
if r.spec.factors:
    for lab, M in P.level_p(0).items(): R += rows("level", lab, M)
elif r.spec.continuous is not None:
    I = P.individual_p()
    for i in range(I.shape[1]): R += rows("individual", str(i + 1), I[:, i, :])
else:
    R += rows("global", "global", P.global_p())
df = pd.DataFrame(R); dg = r.tables["diagnostics"]; pk = dg.iloc[:, 0].astype(str).str.startswith("p.")
df["max_rhat_p"] = dg.loc[pk, "rhat"].max(); df["min_ess_p"] = dg.loc[pk, "ess"].min(); df["seconds"] = secs
df["draws"] = len(P.global_p()); df["sampler"] = getattr(P, "sampler", "")
df.to_csv(out, index=False); print("done", d, round(secs), "s maxRhat", round(df.max_rhat_p[0], 3))
