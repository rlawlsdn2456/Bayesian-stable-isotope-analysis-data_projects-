# Third-party notices

dietmix is an independent implementation. It contains no MixSIAR, JAGS or R code.

- **Model structure.** The mixing model follows the structure documented for MixSIAR (Stock et al. 2018; Stock & Semmens 2016; GPL-3, https://github.com/brianstock/MixSIAR). Only the published model description is used. The model, the NUTS sampler and the diagnostics are a new NumPy / JavaScript implementation.
- **Radiocarbon calibration curves.** IntCal20 (Reimer et al. 2020, *Radiocarbon* 62:725–757) and Marine20 (Heaton et al. 2020, *Radiocarbon* 62:779–820) are bundled as published data files (`scripts/dietmix/data/*.14c`, taken from the IOSACal 0.7.0 distribution) with their citation headers, and are inlined in `index.html`. Please cite them when you calibrate dates.
- **Basemap.** `scripts/dietmix/data/basemap_neasia.json` is derived from Natural Earth 1:50m admin-0 countries (public domain) via the world-atlas 2.0.2 package (ISC licence), clipped to 85–150°E, 24–60°N.
- **SheetJS.** The browser app loads SheetJS Community Edition 0.18.5 (Apache-2.0) from cdnjs to read and write Excel files. It is not bundled.
- **Fonts.** IBM Plex Sans KR and IBM Plex Mono (SIL OFL 1.1) are loaded from Google Fonts.
- **Validation only.** `validation/` runs the R package MixSIAR 3.1.12 (GPL-3) and JAGS 4.3 on MixSIAR's own example data (`killerwhale`, `palmyra`, `lake`, `geese`; shipped with MixSIAR under GPL-3). Those example files are read from the installed MixSIAR package at run time and are not copied into this repository. The result tables in `validation/results/` are summary statistics produced by this comparison.
