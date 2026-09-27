---
name: isotope-diet-mixing
description: 고고학 인골·동물유체·식물의 안정동위원소(δ13C, δ15N, δ34S) 엑셀 자료로 MixSIAR 구조의 베이지안 혼합모형을 돌려 식단 기여도를 추정하고, 성별·연령·신장·병리·종·시기·방사성탄소연대(IntCal20)에 따른 차이를 사후확률·신용구간·PSIS-LOO로 비교해 그림·표·한국어 보고서를 만든다. 동위원소 엑셀/CSV와 함께 식단 기여도, 식이 복원, MixSIAR, 혼합모형, 성별·시기별 식단 차이를 요청할 때 사용한다.
---

# isotope-diet-mixing (이 저장소용 진입점)

스킬 본체는 `skills/isotope-diet-mixing/`에 있습니다. **먼저 `skills/isotope-diet-mixing/SKILL.md`를 읽고 그 절차를 따르세요.** 그 문서의 모든 상대 경로(`scripts/`, `assets/`, `references/`, `browser/`)는 `skills/isotope-diet-mixing/` 기준입니다.

주 명령:

```bash
python skills/isotope-diet-mixing/scripts/run_diet_analysis.py <입력.xlsx> --check
python skills/isotope-diet-mixing/scripts/run_diet_analysis.py <입력.xlsx> -o <출력폴더> --run short
```
