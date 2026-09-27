# 동위원소 식단 기여도 베이지안 분석 (isotope-diet-mixing)

고고학 인골·동물유체·식물의 안정동위원소(δ13C, δ15N, 선택 δ34S) 엑셀을 넣으면 **MixSIAR 구조의 베이지안 혼합모형**으로 식이원별 식단 기여도를 추정하고, 성별·연령·신장·병리·종·시기·방사성탄소연대(IntCal20)·지역에 따른 차이를 사후확률·신용구간·PSIS-LOO로 비교해 그림·표·한국어 보고서를 만듭니다. R·JAGS 없이 실행됩니다.

## 쓰는 방법

| 방법 | 시작 |
|:---|:---|
| 브라우저 앱 | `skills/isotope-diet-mixing/browser/diet_mixing_app.html`을 Chrome·Edge로 열고 엑셀을 끌어 놓기 (계산은 브라우저 안에서만) |
| Python 명령 | `pip install -r requirements.txt` 후 `python skills/isotope-diet-mixing/scripts/run_diet_analysis.py 자료.xlsx -o 결과 --run short` |
| Claude 스킬 | Claude Code에서 이 저장소를 열면 `.claude/skills/isotope-diet-mixing`이 인식됩니다. claude.ai에서는 `python skills/isotope-diet-mixing/scripts/package_skill.py`로 만든 `dist/isotope-diet-mixing.zip`을 설정 → 기능 → 스킬에 올립니다. |
| 동북아 통합 DB | `python skills/isotope-diet-mixing/scripts/import_neasia_db.py 통합DB.xlsx -o 입력.xlsx` → 지역별 모형이 구성된 입력 엑셀 |

## 주요 기능

- MixSIAR 모형 구조: Dirichlet 사전분포, ILR 공간의 고정·무작위·연속효과, 식이원 평균·분산 추정, 잔차×과정 오차, 농도의존, 사후 식이원 결합
- 표본추출: 해석적 기울기를 쓰는 NUTS(No-U-Turn sampler); 농도의존 모형은 적응형 블록 Metropolis
- 진단: 분할 R̂, ESS, Geweke, PSIS-LOO, 혼합다각형 모의실험, 다봉 사후분포의 체인별 중앙값 표
- 자료 처리: 콜라겐 품질관리, 탄화·Suess 보정, IntCal20/Marine20 연대 보정, 식이원 묶기·빼기(`식이원분류` 시트), 유적 좌표(`유적좌표` 시트)
- 결과: 사전·사후분포 그림, 쌍 그림, 개체별 식단(개체 무작위효과) 막대·표, 지역·유적 식단 지도(Natural Earth 기본도), 한국어 HTML 보고서·XLSX·JSON

자세한 사용법: [docs/DIET_MIXING.md](docs/DIET_MIXING.md) · 스킬 본문: [skills/isotope-diet-mixing/SKILL.md](skills/isotope-diet-mixing/SKILL.md)

## 검증

```bash
python -m unittest discover -s tests -p 'test_dietmix.py' -v
```

모의 자료 복원, 기울기 유한차분 검사(Python·JavaScript), PSIS-LOO·ESS 이론값, IntCal20 참고값, 엑셀 규칙, Python·JavaScript 엔진 일치를 확인합니다(Node.js가 있으면 엔진 일치 시험도 실행).

## 웹에 공개 (GitHub Pages)

`.github/workflows/pages.yml`이 `main`에 반영될 때 앱을 빌드해 배포합니다. 저장소 Settings → Pages → Source를 **GitHub Actions**로 한 번 설정하세요(비공개 저장소의 Pages는 유료 요금제 필요).

## 라이선스와 출처

GNU GPL v2 (`LICENSE`). MixSIAR(Stock & Semmens)의 모형 구조를 독립 구현했으며 MixSIAR·JAGS 코드는 포함하지 않습니다. 보정곡선·기본도 등의 출처는 `THIRD_PARTY_NOTICES.md`를 보세요.
