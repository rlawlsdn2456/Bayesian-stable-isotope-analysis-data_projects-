# 모형: MixSIAR 구조와 이 구현

## 모형 (MixSIAR `write_JAGS_model`과 같은 구조)

소비자 i, 동위원소 j, 식이원 k(K개).

- 전체 식단비율: `p.global ~ Dirichlet(α)` (기본 α=1, 무정보).
- ILR 공간의 선형 예측: `ilr_i = ilr(p.global) + ilr.fac1[f1_i] + ilr.fac2[f2_i] + ilr.cont · x_i`, `p_i = ilr⁻¹(ilr_i)`.
  - 고정효과: 첫 수준(가나다·숫자 순) = 0, 나머지 수준 ~ N(0, 1) (ILR 좌표마다).
  - 무작위효과: 수준 ~ N(0, σ²), σ ~ U(0, 20) (ILR 좌표마다). 비중심 모수화로 표본추출.
  - 연속효과: 기울기 ~ N(0, 분산 1000)(JAGS `dnorm(0, .001)`, MixSIAR와 같음), x는 평균 0·SD 1로 표준화(`load_mix_data`의 CE_center/CE_scale).
- 식이원: `src_mu ~ N(평균, SD²/n)`, `src_tau = χ²(n) / (SD²(n−1))` ("means" 자료 방식). 원시 식이원 시료는 평균·SD·n으로 요약해 같은 방식으로 씁니다.
- TDF: 평균·분산 고정. 식이원 평균에 더하고 분산을 더함.
- 농도의존(선택): 평균은 `w_ik = p_ik c_kj / Σ p c`로 가중하고, 과정분산은 MixSIAR처럼 `p_ik²`를 씁니다.
- 소비자 평균 `μ_ij = Σ_k w_ik (src_mu_kj + TDF_kj)`, 과정 분산 `Σ_k w_ik² (1/src_tau_kj + TDF_SD_kj²)`.
- 오차 구조
  - `resid*process`(기본, Stock & Semmens 2016): 분산 = 과정분산 × ε_j, ε_j ~ U(0, 20).
  - `process`(MixSIR): 분산 = 과정분산.
  - `resid`: 소비자 자료 ~ 다변량정규(mix.mu, Λ), Λ ~ Wishart(I, 동위원소 수+1)(‰ 척도, JAGS `dwish(I, n.iso+1)`). 동위원소 사이 상관을 추정하며, 과정분산은 쓰지 않습니다.
- 정규화: 계산은 동위원소마다 소비자+식이원 평균의 합동 평균·SD로 표준화한 척도에서 합니다. 모든 사전분포는 원래 ‰ 척도의 MixSIAR 사전분포와 같도록 변환했으므로(예: Wishart 척도행렬 = 표준화 SD⁻²) 결과에 영향이 없습니다.
- 모형당 요인 최대 2개, 연속변수 최대 1개(MixSIAR 제한과 같음). 두 요인 + 연속변수는 가능.

## R MixSIAR와의 검증

같은 입력으로 R MixSIAR 3.1.12(JAGS 4.3.2)와 비교했습니다(MixSIAR 예제 killer whale·Palmyra·lake·geese와 연해주 인골 모형, `normal`·`long`). 비교 스크립트와 결과는 `validation/`에 있습니다. 이 비교에서 MixSIAR `write_JAGS_model`과 달랐던 세 곳(연속효과 기울기 사전분포, 잔차만 오차의 Wishart 공분산, 농도의존 과정분산)을 MixSIAR와 같게 고쳤습니다.

## 표본추출기 (JAGS 대신)

기본은 **NUTS**(No-U-Turn sampler; Hoffman & Gelman 2014, `scripts/dietmix/hmc.py`, 브라우저 `engine.js`의 `runNuts`)입니다.
- 로그 사후밀도의 해석적 기울기(모든 오차구조·고정/무작위/연속효과)를 쓰며, 시험에서 유한차분과 비교합니다.
- 다항(multinomial) 궤적 표본추출, 일반화 U-turn 기준, 이중평균(dual averaging) 보폭 적응, Stan식 창(window) 질량행렬 적응. 모수 250개 이하는 밀집(dense), 그보다 많으면(개체 무작위효과) 대각 질량행렬.
- 실행길이: 체인마다 표본 수 = MixSIAR 프리셋의 (chainLength − burn)/thin, 적응 = burn/thin(150–2,000), 최대 트리 깊이 7(`test`) 또는 10.
- 왜 바꿨나: 식이원 수가 동위원소 수+1보다 많고 소비자가 많으면 비율의 사후분포가 얇고 휜 능선이 되어, 무작위보행 Metropolis는 `short`에서도 R̂가 2–10, ESS가 한 자리에 머뭅니다(동북아 DB 1,389명·5식이원에서 확인). NUTS는 같은 모형에서 R̂ 1.01, ESS 600 이상입니다.
- 한계: 식이원 두 개가 TDF 보정 후 거의 겹치면(예: C3작물과 사슴·멧돼지) 사후분포가 여러 봉우리를 가져 체인마다 다른 해에 머물 수 있습니다. 이때 보고서는 **체인별 중앙값 표**를 보여 주고 식이원 묶기·결합을 권합니다. 이는 표본추출기가 아니라 자료의 식별 문제입니다.

농도의존 모형(`Conc_*`)도 NUTS를 씁니다(농도 가중 평균의 해석적 기울기 포함). 예전에는 아래의 적응형 블록 Metropolis-within-Gibbs를 썼는데, geese 예제에서 ESS가 16–50에 머물러(JAGS도 R̂ 1.18) 바꿨습니다. `DIETMIX_SAMPLER=rwm` 환경변수(Python)로 모든 모형에 이 Metropolis를 강제할 수 있습니다:
- 블록: (ILR 전체+고정효과+기울기), 무작위효과 수준별(해당 개체만 다시 계산), 무작위효과 σ, 식이원별(평균·정밀도), ε, 그리고 모든 모집단 수준 모수의 결합 블록(비율과 식이원 평균 사이 강한 상관을 따라 이동).
- 번인 동안 각 블록의 제안 공분산(Haario 적응형 Metropolis)과 척도(Robbins–Monro, 목표 수락률 0.234/0.44)를 적응시키고 번인 후 고정 → 번인 후 체인은 유효한 MCMC.
- 사후분포는 같은 모형이지만 JAGS와 효율이 다르므로 R̂·ESS·Geweke를 항상 보고합니다.

실행길이는 MixSIAR 이름·반복 수를 그대로 씁니다.

| 이름 | chainLength | burn | thin | chains |
|---|---|---|---|---|
| test | 1,000 | 500 | 1 | 3 |
| very short | 10,000 | 5,000 | 5 | 3 |
| short | 50,000 | 25,000 | 25 | 3 |
| normal | 100,000 | 50,000 | 50 | 3 |
| long | 300,000 | 200,000 | 100 | 3 |

## 요약량

- `p.global`: 요인이 없으면 전체 식단, 고정효과가 있으면 **기준수준**, 무작위효과만 있으면 무작위효과 평균, 연속변수만 있으면 공변량 평균값에서의 식단.
- 수준별: `ilr.global + ilr.fac[l]`(중첩 요인2는 상위 요인1 수준 효과를 더함). 2요인 모형은 관측된 조합별 값도 계산(MixSIAR `p.both`에 해당).
- 대비: 사후 표본마다 `p_A − p_B` → 중앙값, 95% 신용구간, `P(A>B)`.
- 연속효과: 격자 60점의 비율 곡선(중앙값·95% 구간), 최솟값·중앙값·최댓값에서의 비율과 그 차이. 보정연대는 이른 시기 → 늦은 시기 방향.
- 사후 결합(`combine_sources`): 표본마다 합산. 유효 사전 α도 함께 보고(결합 개수가 다르면 사전분포가 정보적이 됨).
- 개체별 기대 식단: 개체의 요인·공변량에 따른 모형 기대값(개체 고유 편차는 없음; 개체별 추정이 필요하면 `개체ID`를 무작위효과로 둔 분석을 추가).

## 진단·비교

- 분할 Gelman–Rubin R̂(< 1.1), 다중체인 ESS(Geyer 초기 단조열), Geweke z(처음 10% vs 마지막 50%, ESS 기반 분산; 우연히 약 5%가 |z|>1.96).
- PSIS-LOO(Vehtari et al. 2017; `loo` 패키지와 같은 Zhang–Stephens GPD 적합, Pareto k > 0.7 경고). LOOic, SE, ΔLOOic, SE(Δ), Akaike형 가중치 — MixSIAR `compare_models` 표와 같음. **같은 개체**에 적합한 모형끼리만 비교합니다(공변량 결측으로 표본이 줄면 같은 표본의 기본모형을 자동 적합).
- 사후예측: 관측값이 95% 사후예측구간에 드는 비율.
- 혼합다각형(Smith et al. 2013): 식이원+TDF를 1,500회 뽑아 볼록껍질 안에 드는 비율. < 5%면 모형 밖 소비자.

## MixSIAR와의 차이 (보고서에 밝힐 것)

1. JAGS 대신 자체 MCMC(NUTS, 위 설명). 같은 사후분포를 목표로 하지만 수치는 몬테카를로 오차 범위에서 다릅니다.
2. 원시(raw) 식이원 자료도 평균·SD·n으로 요약해 "means" 방식으로 적합합니다(MixSIAR raw 방식의 동위원소 간 공분산(Wishart)은 쓰지 않음).
3. 식이원을 요인별로 나누는 기능(`source_factors`)은 없습니다. 유적별로 식이원이 다르면 분석설정에서 유적별 분석을 따로 만드세요.
4. 교차검증이 필요하면 `scripts/export_mixsiar.py`로 R 입력을 만들어 MixSIAR로 같은 모형을 돌릴 수 있습니다.
