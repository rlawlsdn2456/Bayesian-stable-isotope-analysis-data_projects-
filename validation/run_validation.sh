#!/bin/bash
# Re-run the dietmix vs R MixSIAR comparison.
# Needs: R with MixSIAR (CRAN) and JAGS 4.x, Python 3 with requirements.txt, Node.js 18+.
#   bash validation/run_validation.sh [run]      # run = test | very short | short | normal (default)
set -e
cd "$(dirname "$0")"
RUN="${1:-normal}"
W=work; mkdir -p $W/res $W/logs
python3 make_cases.py $W/cases ../examples/primorye_korea_mix_input.xlsx "$RUN"
for c in primorye_A killerwhale palmyra lake geese; do
  echo "== $c"
  Rscript mixsiar_run.R $W/cases/$c means $W/res/R_means_$c.csv 1 > $W/logs/R_means_$c.log 2>&1
  Rscript mixsiar_run.R $W/cases/$c means $W/res/R2_means_$c.csv 2 > $W/logs/R2_means_$c.log 2>&1
  [ -f $W/cases/$c/src_raw.csv ] && Rscript mixsiar_run.R $W/cases/$c raw $W/res/R_raw_$c.csv 1 > $W/logs/R_raw_$c.log 2>&1
  python3 py_run.py $W/cases/$c $W/res/PY_$c.csv
  node js_run.js $W/cases/$c $W/res/JS_$c.csv
done
# lake (continuous covariate) and geese (concentration dependence) mix slowly in both programs;
# they are also compared at the "long" run length.
if [ "$RUN" = "normal" ]; then
  for c in lake geese; do
    rm -rf $W/cases/${c}_long && cp -r $W/cases/$c $W/cases/${c}_long
    python3 - $W/cases/${c}_long <<'PY'
import json, sys, openpyxl
d = sys.argv[1]
c = json.load(open(d + "/case.json")); c["run"] = "long"; c["id"] += "_long"; json.dump(c, open(d + "/case.json", "w"))
j = json.load(open(d + "/sheets.json"))
for r in j["설정"]:
    if r["항목"] == "실행길이": r["값"] = "long"
json.dump(j, open(d + "/sheets.json", "w"), ensure_ascii=False)
wb = openpyxl.load_workbook(d + "/dietmix_input.xlsx")
for row in wb["설정"].iter_rows(min_row=2):
    if row[0].value == "실행길이": row[1].value = "long"
wb.save(d + "/dietmix_input.xlsx")
PY
    Rscript mixsiar_run.R $W/cases/${c}_long means $W/res/R_means_${c}_long.csv 1 > $W/logs/R_means_${c}_long.log 2>&1
    Rscript mixsiar_run.R $W/cases/${c}_long means $W/res/R2_means_${c}_long.csv 2 > $W/logs/R2_means_${c}_long.log 2>&1
    python3 py_run.py $W/cases/${c}_long $W/res/PY_${c}_long.csv
    node js_run.js $W/cases/${c}_long $W/res/JS_${c}_long.csv
  done
fi
python3 compare.py $W/res results
python3 plot.py results
