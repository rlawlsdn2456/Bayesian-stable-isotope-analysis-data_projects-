# 이용 조건 · Terms of use

## 한국어

1. **이용 허락.** dietmix는 [MIT 라이선스](LICENSE)로 공개된 오픈소스 소프트웨어입니다. 누구나 회원가입·신청·승인 없이 무료로 다음을 할 수 있습니다.
   - 웹 버전(https://rlawlsdn2456.github.io/dietmix/)을 쓰거나 저장소를 내려받아 쓰기
   - 연구·교육·업무(상업적 이용 포함)에 쓰기
   - 복사·수정·재배포하기

   재배포하거나 수정본을 공개할 때는 `LICENSE`의 저작권 고지와 허락 문구를 함께 포함해야 합니다.
2. **자료와 개인정보.** 웹 버전은 정적 웹페이지입니다. 올린 엑셀 자료는 이용자 기기의 브라우저 안에서만 계산되며, 운영자 서버로 전송되거나 저장되지 않습니다. 운영자는 회원 정보나 분석 자료를 수집하지 않습니다.

   페이지를 여는 과정에서 다음 서비스에 일반적인 접속 기록(IP 주소 등)이 남을 수 있으며, 각 서비스의 개인정보처리방침을 따릅니다.
   - GitHub Pages(호스팅)
   - cdnjs(엑셀 읽기용 SheetJS)
   - Google Fonts(글꼴)

   이것이 걱정되면 저장소를 내려받아 오프라인으로 쓰세요. 글꼴이 없어도 동작하고, 엑셀 읽기에는 SheetJS가 필요합니다.
3. **보증의 부인.** 소프트웨어는 "있는 그대로" 제공되며 어떤 보증도 하지 않습니다. 분석 결과의 해석, 입력 자료·TDF·식이원 선택의 적절성, 논문·보고서에의 사용에 대한 책임은 이용자에게 있습니다. 수렴 진단(R̂, ESS)과 혼합다각형 경고를 확인하세요.
4. **인용.** 학술 출판물에 사용했다면 다음을 함께 인용해 주세요(의무는 아니지만 권장).
   - dietmix: Kim, J. (2026). *dietmix: browser-based Bayesian isotope mixing model* (Version 0.4.0). https://github.com/rlawlsdn2456/dietmix (`CITATION.cff` 참고)
   - MixSIAR: Stock et al. (2018, *PeerJ* 6:e5096)
   - 방사성탄소연대 보정을 썼다면 IntCal20·Marine20
5. **제3자 자료.** 보정곡선(IntCal20, Marine20), 기본 지도(Natural Earth), SheetJS, 글꼴의 권리와 조건은 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)를 따릅니다. 예제 자료(`examples/`)는 공개 문헌 값을 모은 것으로, 출처는 해당 논문과 보충표에 있습니다.
6. **문의·오류 제보.** https://github.com/rlawlsdn2456/dietmix/issues

## English

1. **Permission.** dietmix is open-source software under the [MIT License](LICENSE). Anyone may do the following free of charge, with no registration, application or approval:
   - use the web version or a downloaded copy;
   - use it for research, teaching or commercial work;
   - copy, modify and redistribute it.

   Redistributed or modified copies must keep the copyright and permission notice in `LICENSE`.
2. **Data and privacy.** The web version is a static page. Uploaded workbooks are processed only in the user's browser; they are never sent to or stored by the maintainer, and no accounts or analysis data are collected.

   Loading the page contacts the following services, which may keep ordinary access logs under their own privacy policies:
   - GitHub Pages (hosting);
   - cdnjs (SheetJS, for reading Excel files);
   - Google Fonts.

   For fully offline use, download the repository and open `index.html`. It works without the fonts, but reading Excel files needs SheetJS.
3. **No warranty.** The software is provided "as is", without warranty of any kind. Users are responsible for their inputs (sources, TDFs), for interpreting the results, and for checking convergence (R̂, ESS) and the mixing-polygon warnings.
4. **Citation.** If you publish results obtained with dietmix, please cite it (see `CITATION.cff`) together with Stock et al. (2018, *PeerJ* 6:e5096). If you calibrated radiocarbon dates, also cite IntCal20 and Marine20.
5. **Third-party material.** The rights and terms for the calibration curves, basemap, SheetJS and fonts are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
6. **Contact and bug reports.** https://github.com/rlawlsdn2456/dietmix/issues
