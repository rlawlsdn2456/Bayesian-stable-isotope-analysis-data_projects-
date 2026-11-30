# Validation against R MixSIAR

`run_validation.sh` fits the same models with identical inputs in R MixSIAR, the dietmix Python engine and the dietmix browser engine, then compares the posteriors.

| File | What it does |
|---|---|
| `make_cases.py` | Builds the inputs: MixSIAR CSVs and a dietmix workbook per case. It uses MixSIAR's example data (read from the installed package) and model A of `examples/primorye_korea_mix_input.xlsx`. |
| `mixsiar_run.R` | Runs `load_mix_data` → `load_source_data` → `load_discr_data` → `write_JAGS_model` → `run_model`, then writes posterior summaries. Pass the seed as the 4th argument. |
| `py_run.py`, `js_run.js` | Fit the same case with the Python engine and with the browser engine (in Node.js). |
| `compare.py` | Compares each run with MixSIAR (seed 1) and writes `results/summary.csv` (one row per case and comparison) and `results/all_estimates.csv` (every estimate). |
| `plot.py` | Draws `results/dietmix_vs_mixsiar.png`. |
| `results/runs/` | The raw summaries of every run. |

Requirements: R ≥ 4.2 with MixSIAR 3.1.12 and JAGS 4.x, Python 3 (`requirements.txt`) and Node.js ≥ 18. The full run takes a few hours, mostly the MixSIAR `long` runs.

```bash
bash validation/run_validation.sh          # normal + long, as in the README
bash validation/run_validation.sh test     # quick smoke test
```
