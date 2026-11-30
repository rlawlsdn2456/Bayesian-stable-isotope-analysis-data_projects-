# Changelog

## 0.4.0 (2026-11-20)

- **Validated against R MixSIAR 3.1.12 (JAGS 4.3.2).** Five models are fitted with identical inputs in MixSIAR, the dietmix Python engine and the dietmix browser engine: four MixSIAR example datasets (killer whale, Palmyra, lake, geese) and one archaeological model (Primorye coastal humans). Scripts and result tables are in `validation/`.
- **Three model details now match MixSIAR's `write_JAGS_model` exactly.** The comparison found them by reading the JAGS models MixSIAR writes.
  - **Continuous covariate.** The slope prior is now N(0, variance 1000) (`dnorm(0, .001)`); it was N(0, 1).
  - **Residual-only error (`resid`).** The model is now a multivariate normal with a full precision matrix and a Wishart(I, n.iso + 1) prior on the per-mil scale (`dwish(I, n.iso+1)`), so it estimates the correlation between isotopes. It was independent per-isotope precisions with Gamma(0.001, 0.001) priors.
  - **Concentration-dependent models.** The process variance now uses p² (MixSIAR `p2`); it used the concentration-weighted proportions.

  Models with `resid*process` or `process` error and no continuous covariate are unchanged.
- **NUTS for every model.** Concentration-dependent models used an adaptive Metropolis sampler that mixed poorly on the geese example (ESS 16–50 of 3,000). Both engines now have the analytic gradient of the concentration-weighted mean, so these models also use NUTS (R̂ 1.03 at `normal`, where JAGS reaches 1.18). A new test checks that the Python and browser engines give the same log posterior and gradient for every error structure.
- **Prior and posterior densities.** The prior/posterior plots now show a density axis, and the density values themselves are exported: a `사전사후_밀도` sheet in the results workbook (analysis, level, source, x, Dirichlet-marginal Beta prior density, posterior reflected-KDE density on a 121-point grid) and a `density` block per analysis in the JSON summary.
- **Python engine included.** `scripts/dietmix` (NumPy NUTS sampler, the same model as the browser engine) and the command-line runner `scripts/run_diet_analysis.py`, so analyses can be scripted and the browser results reproduced.
- **Public web app.** dietmix is published with GitHub Pages at https://rlawlsdn2456.github.io/dietmix/. It needs no sign-up and runs on phones too.
  - The app now has an "이용 안내와 라이선스" section and a header bar with links to the source, the offline download and the terms of use.
  - The page has description and Open Graph tags, so shared links show a title and summary.
  - `docs/qr-dietmix.png`/`.svg` is a QR code for the site, and `docs/dietmix-share-card.png` is a printable card. `TERMS.md` gives the terms of use in Korean and English.
- `index.html` no longer opens with a preloaded data set. The built-in synthetic example and the input template are still available in the app, and `examples/` holds the Primorye–Korea workbook.
- Tests (`tests/test_dietmix.py`) and a GitHub Actions workflow that runs them and checks that `index.html` matches `browser/src`.

## 0.3.0 (2026-11-19)

- First stand-alone release of the browser app (`index.html`) and engine (`engine/dietmix-engine.js`).
