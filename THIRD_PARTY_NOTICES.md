# Third-party notices

This repository is distributed under the GNU GPL v2 license (see `LICENSE`).

## Isotope diet-mixing tool (`skills/isotope-diet-mixing`)

- The mixing model follows the model structure documented for MixSIAR (Stock & Semmens; GPL-3, https://github.com/brianstock/MixSIAR). No MixSIAR or JAGS code is included; the model and sampler are an independent NumPy/JavaScript implementation.
- Radiocarbon calibration curves IntCal20 (Reimer et al. 2020, Radiocarbon 62:725–757) and Marine20 (Heaton et al. 2020, Radiocarbon 62:779–820) are bundled as published data files (copied from the IOSACal 0.7.0 distribution) with their citation headers.
- The NE Asia basemap (`scripts/dietmix/data/basemap_neasia.json`) is derived from Natural Earth 1:50m admin-0 countries (public domain) via the world-atlas 2.0.2 package (ISC licence), clipped to 85–150°E, 24–60°N.
- Default TDF values written by `scripts/import_neasia_db.py` follow Jia et al. (2026), Quaternary Science Reviews 374:109772 (plants Δ13C +5.0 ± 1.0‰; animals Δ13C +1.0 ± 0.5‰; Δ15N +4.0 ± 1.0‰). Only the values are used; no text or figures are reproduced.
- The browser app loads SheetJS Community Edition 0.18.5 (Apache-2.0) from cdnjs to read and write Excel files, and IBM Plex Sans KR / IBM Plex Mono (SIL OFL 1.1) from Google Fonts.
