# dietmix — browser-based Bayesian stable isotope mixing model

**dietmix** estimates the proportional contribution of food sources to consumer diets from stable isotope data (δ¹³C, δ¹⁵N, optionally δ³⁴S). It follows the model structure of MixSIAR (Stock et al. 2018) and is validated against the R package MixSIAR 3.1.12 (see [Validation](#validation)). It runs in a web browser, and nothing is uploaded to a server. A Python engine with the same model is included for scripted analyses.

## Use it — no sign-up, free for everyone

| | |
|---|---|
| **Online** | **https://rlawlsdn2456.github.io/dietmix/** — open it in any recent browser on a computer, tablet or phone. There is no account or sign-up, and your data never leave your browser. |
| **QR code** | <img src="docs/qr-dietmix.png" width="160" alt="QR code for https://rlawlsdn2456.github.io/dietmix/"> A printable card for posters, slides and handouts is in [`docs/dietmix-share-card.png`](docs/dietmix-share-card.png). |
| **Download (offline)** | [Download ZIP](https://github.com/rlawlsdn2456/dietmix/archive/refs/heads/main.zip), unzip it and open `index.html`. |
| **Licence** | [MIT](LICENSE): free use, copying, modification and redistribution, including commercial use, as long as the copyright notice is kept. Terms of use: [`TERMS.md`](TERMS.md) (Korean / English). |

- **Version:** 0.4.0 · **Author:** Jinwoo Kim (National Research Institute of Gaya Cultural Heritage, Korea)

> **한국어 안내.** 탄소·질소(선택적으로 황) 안정동위원소 자료로 식자원 기여도를 추정하는 베이지안 혼합모형입니다. MixSIAR(Stock et al. 2018)의 모형 구조를 JavaScript와 Python으로 구현했고, R MixSIAR 3.1.12와 같은 입력으로 비교 검증했습니다(아래 Validation). 웹 브라우저 안에서만 계산하므로 자료가 외부로 전송되지 않습니다.
>
> **바로 쓰기:** 회원가입 없이 https://rlawlsdn2456.github.io/dietmix/ 에 접속하거나 위 QR 코드를 휴대폰으로 찍습니다. 인터넷 없이 쓰려면 저장소를 내려받아(Download ZIP) 압축을 풀고 `index.html`을 크롬·엣지·파이어폭스로 엽니다. 누구나 무료로 쓰고 고치고 재배포할 수 있습니다(MIT 라이선스, 이용 조건은 [`TERMS.md`](TERMS.md)). 엑셀 입력 양식은 [`docs/input_format.md`](docs/input_format.md)와 [`docs/excel_template.md`](docs/excel_template.md), 모형 설명은 [`docs/model.md`](docs/model.md), 결과 해석은 [`docs/interpretation.md`](docs/interpretation.md)에 있습니다. 앱의 「예제 엑셀 받기」로 빈 양식과 예제를 받을 수 있습니다.

## What it does

- **Model.** A Dirichlet prior on source proportions, up to two fixed or random factors (nested or not) and one continuous covariate in ILR space. Source means and precisions are estimated from their summaries, and trophic discrimination factors (TDF) are set per source. Concentration dependence is optional. The error structure is `resid*process` (MixSIAR default), `process` (MixSIR) or `resid`.
- **Sampling.** Every model, concentration-dependent ones included, uses a No-U-Turn Sampler (NUTS) with analytic gradients and an adapted mass matrix, 3 chains. Run lengths match MixSIAR's presets:

  | Preset | Iterations | Burn-in | Thin |
  |---|---|---|---|
  | test | 1,000 | 500 | 1 |
  | very short | 10,000 | 5,000 | 5 |
  | short | 50,000 | 25,000 | 25 |
  | normal | 100,000 | 50,000 | 50 |
  | long | 300,000 | 200,000 | 100 |

- **Checks before fitting.** Collagen quality (C:N), the mixing-polygon simulation (Smith et al. 2013), underdetermined models (more sources than isotopes + 1), and pairs of sources that cannot be told apart once TDF is added.
- **Results.** For each source and group the report gives the posterior mean, SD, 50% and 95% credible intervals, and pairwise differences with P(A>B). It also includes:
  - prior vs posterior density plots, with the density values exported;
  - pairs plots and individual diets;
  - *a posteriori* combination of sources, with the effective prior this implies;
  - convergence diagnostics (split R̂, effective sample size, Geweke);
  - model comparison by PSIS-LOO;
  - radiocarbon calibration (IntCal20, Marine20, mixed curves) and dates as a covariate;
  - maps of site means and diets.
- **Outputs.** A self-contained HTML report, an Excel workbook and a JSON summary.

## How to use

### In the browser

1. Open `index.html` (or the GitHub Pages link) in a recent desktop browser.
2. Upload an Excel workbook. The format is in [`docs/input_format.md`](docs/input_format.md). The app also offers a blank template and a built-in synthetic example, and `examples/primorye_korea_mix_input.xlsx` is a complete real example.
3. Check the data report and the analysis plan. Choose a run length (`normal` or `long` for publication) and a random seed, then run.
4. Download the report, the results workbook and the JSON summary.

The page loads SheetJS (`xlsx` 0.18.5) from cdnjs to read and write Excel files. Everything else is inside `index.html`.

### From Python (scripted or batch runs)

```bash
pip install -r requirements.txt
python scripts/run_diet_analysis.py examples/primorye_korea_mix_input.xlsx -o out --run normal --seed 1
python scripts/run_diet_analysis.py my_data.xlsx --check     # validate the workbook and print the plan only
```

This writes `out/report.html`, `out/results.xlsx`, `out/summary.json` and the figures. `scripts/make_template.py` writes the blank template, and `scripts/export_mixsiar.py` converts a workbook into MixSIAR's CSV inputs so the same model can be run in R.

### From Node.js

`engine/dietmix-engine.js` is the browser engine as a stand-alone file with no dependencies:

```js
const DietMix = require("./engine/dietmix-engine.js");
console.log(DietMix.VERSION); // 0.4.0
```

`validation/js_run.js` shows a complete fit: load a workbook, build the model, run the chains and summarise.

## Validation

Five models were fitted with **identical inputs** in R MixSIAR 3.1.12 (JAGS 4.3.2), the dietmix Python engine and the dietmix browser engine. All were run at the `normal` run length (100,000 iterations, 3 chains), and the two slow-mixing ones (*lake*, *geese*) also at `long`. Four use MixSIAR's own example data and one is an archaeological model. MixSIAR was also run a second time with a different seed, to show how much two runs of the same R program differ.

| Model | Estimates | MixSIAR vs MixSIAR (seed 1 vs 2) | dietmix Python vs MixSIAR | dietmix browser vs MixSIAR | 95% CrI width, dietmix / MixSIAR | max R̂: MixSIAR / Python / browser | time (s): MixSIAR / Python / browser |
|---|---|---|---|---|---|---|---|
| Primorye coastal humans (paper model A): fixed factor, 4 levels, 5 sources, n = 28 | 20 | 1.33 (max 5.3) | 0.24 (max 0.8) | 0.40 (max 1.6) | 1.00 / 0.99 | 1.10 / 1.00 / 1.01 | 652 / 85 / 20 |
| MixSIAR *killer whale*: no factor, 5 sources (more than isotopes + 1) | 5 | 0.20 (max 0.5) | 0.46 (max 1.1) | 0.31 (max 0.6) | 1.02 / 0.96 | 1.02 / 1.00 / 1.01 | 180 / 36 / 5 |
| MixSIAR *Palmyra*: fixed factor, 3 sources | 9 | 0.13 (max 0.4) | 0.27 (max 0.8) | 0.10 (max 0.2) | 1.00 / 0.99 | 1.04 / 1.00 / 1.00 | 1323 / 17 / 4 |
| MixSIAR *lake*: continuous covariate, residual error only | 63 | 3.90 (max 9.4) | 2.40 (max 6.3) | 4.75 (max 12.4) | 0.95 / 1.02 | 1.02 / 1.09 / 1.34 | 79 / 89 / 12 |
| *lake* at `long` (300,000 iterations) | 63 | 1.50 (max 3.4) | 1.60 (max 5.5) | 2.83 (max 7.5) | 1.00 / 0.98 | 1.05 / 1.03 / 1.10 | 619 / 424 / 42 |
| MixSIAR *geese*: fixed factor, 8 levels, concentration dependence, residual error only | 32 | 0.53 (max 1.9) | 1.36 (max 4.7) | 1.47 (max 4.9) | 0.92 / 0.91 | 1.19 / 1.03 / 1.03 | 1479 / 162 / 67 |
| *geese* at `long` (300,000 iterations) | 32 | 0.26 (max 1.4) | 0.89 (max 4.3) | 0.49 (max 4.6) | 0.93 / 0.96 | 1.07 / 1.08 / 1.03 | 4323 / 145 / 84 |

![dietmix vs MixSIAR](validation/results/dietmix_vs_mixsiar.png)

Differences are absolute differences in posterior means, in percentage points (pp); the numbers in brackets are the largest single difference. The CrI width column is the median ratio of 95% credible-interval widths (Python / browser). Timings are wall-clock seconds for 3 chains on one CPU core each (MixSIAR runs its chains in sequence).

How to read the table:

- **Default models.** On the models archaeologists use most (`resid*process` error, fixed or random factors), dietmix differs from MixSIAR by 0.1–0.5 pp on average. That is the same order as MixSIAR differs from itself when only the random seed changes (0.1–1.3 pp). The credible intervals have the same width (ratio 0.96–1.02), and dietmix is 5–330 times faster.
- **Hard posteriors.** On the Primorye model and on *geese* at `normal`, MixSIAR had not converged (R̂ 1.10–1.19) while dietmix had (R̂ ≤ 1.03). On the Primorye model the two MixSIAR runs disagree with each other (1.3 pp) more than dietmix disagrees with MixSIAR (0.2–0.4 pp). On *geese*, dietmix differs from MixSIAR by about 1.4 pp, and its intervals are about 8% narrower. The differences sit on the Enteromorpha–*U. lactuca* ridge, where JAGS mixes slowly. At `long` the gap shrinks to 0.5–0.9 pp.
  - The *lake* (continuous covariate) and *geese* (concentration dependence) posteriors have long ridges or two modes. Both programs need the `long` run length there.
  - At `long`, dietmix's mean differences (0.5–2.8 pp) are close to MixSIAR's own seed-to-seed differences (0.3–1.5 pp).
  - For such models, use `long` and check that R̂ < 1.1. The report also shows a per-chain table whenever R̂ > 1.1.
- **Raw source data.** MixSIAR's `raw` source mode fits the full covariance of individual source samples. dietmix, like MixSIAR's `means` mode, uses the source mean, SD and n. This choice alone moves *Palmyra* by 9.3 pp and *lake* by 0.7 pp. That is a modelling choice, not an error, but report which one you used.
- **Bugs this comparison found.** It found three places where dietmix's model differed from MixSIAR's JAGS code: the prior on continuous-covariate slopes, the residual-only error structure, and the process variance under concentration dependence. All three were fixed before the runs above (see `CHANGELOG.md`).

To reproduce, run `bash validation/run_validation.sh`. It needs R with MixSIAR and JAGS, Python and Node.js. The full tables are in `validation/results/`.

**Differences from MixSIAR**

- **Raw source samples.** When sources are given as individual samples, dietmix summarises them to mean, SD and n (MixSIAR's `"means"` source model). MixSIAR's `"raw"` mode estimates the full source covariance instead (the `MixSIAR raw` rows in `validation/results/summary.csv`).
- **Source factors.** Sources whose values differ by a factor level (MixSIAR `source_factors`, e.g. the wolves example) are not supported. Fit separate models per level instead.
- **Sampler.** dietmix uses NUTS instead of JAGS's Gibbs sampler. It is the same posterior, explored more efficiently. R̂ and ESS are always reported.

The Python and browser engines are also checked against each other on the Primorye–Korea data set ([`docs/cross_validation_js_vs_python.csv`](docs/cross_validation_js_vs_python.csv)). `tests/` holds unit tests:

- recovery of known diet proportions from simulated data;
- analytic gradients checked against finite differences;
- R̂, ESS and PSIS-LOO against reference values;
- radiocarbon calibration;
- agreement between the Python and JavaScript engines.

## Repository layout

| Path | Contents |
|---|---|
| `index.html` | the app (built from `browser/src` by `scripts/build_browser.py`) |
| `engine/dietmix-engine.js` | browser engine, stand-alone (same file as `browser/src/engine.js`) |
| `browser/src/` | app sources: engine, charts, UI, styles, page template |
| `scripts/dietmix/` | Python engine (model, NUTS, diagnostics, radiocarbon, figures, report) |
| `scripts/*.py` | command-line runner, app builder, template writer, MixSIAR exporter |
| `assets/` | blank template and synthetic example workbook |
| `examples/` | Primorye–Korea input workbook and result summary |
| `docs/` | input format, model, interpretation (Korean); QR code and printable share card |
| `validation/` | comparison with R MixSIAR: scripts and results |
| `tests/` | unit tests (`python -m unittest discover -s tests`) |
| `TERMS.md` | terms of use (Korean / English) |

After editing anything in `browser/src`, rebuild the app with `python scripts/build_browser.py`. The test workflow checks that `index.html` is up to date.

## Publishing on GitHub Pages

The public web address comes from GitHub Pages, which is free for public repositories and needs no server or sign-up.

1. Open the repository on GitHub, then go to **Settings → Pages**.
2. Under "Build and deployment", set **Source** = *Deploy from a branch*, **Branch** = `main`, folder = `/ (root)`, and save.
3. Wait a minute or two. The app is then live at **https://rlawlsdn2456.github.io/dietmix/**, the address the QR code points to.

The repository must be public: Pages for a private repository needs a paid GitHub plan. In **Settings → General → Features** you can also turn on Issues for bug reports. Under **About** (the gear icon on the repository page) you can set the website to the Pages address and add topics such as `stable-isotopes`, `mixsiar`, `bayesian` and `archaeology`, so others can find the tool.

## Example data

`examples/` contains the input workbook and result summary used in:

> 김진우·최경철, 「연해주 지역의 시대별 생업양상의 변화와 특성 연구 ―동위원소 기반 고식단 자료를 중심으로―」 (submitted to 『한국고고학보』).

The consumer and source values in this example are compiled from published studies. The paper and its supplementary table list the full sources.

## How to cite

If you use dietmix, please cite the software (see `CITATION.cff`) and the original MixSIAR paper:

- Kim, J. (2026). *dietmix: browser-based Bayesian isotope mixing model* (Version 0.4.0) [Computer software]. https://github.com/rlawlsdn2456/dietmix
- Stock, B. C., Jackson, A. L., Ward, E. J., Parnell, A. C., Phillips, D. L., & Semmens, B. X. (2018). Analyzing mixing systems using a new generation of Bayesian tracer mixing models. *PeerJ*, 6, e5096.

Calibration curves:

- Reimer, P. J. et al. (2020). The IntCal20 Northern Hemisphere radiocarbon age calibration curve (0–55 cal kBP). *Radiocarbon*, 62(4), 725–757.
- Heaton, T. J. et al. (2020). Marine20 — the marine radiocarbon age calibration curve (0–55,000 cal BP). *Radiocarbon*, 62(4), 779–820.

## Licence and terms of use

MIT (see `LICENSE`): anyone may use, copy, modify and redistribute dietmix, including commercially, as long as the copyright and permission notice are kept. The plain-language terms of use, covering data privacy, the absence of warranty and citation, are in [`TERMS.md`](TERMS.md). The IntCal20 and Marine20 curve data and the other third-party material listed in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) remain the work of their authors.
