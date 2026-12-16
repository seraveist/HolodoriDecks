# Changelog

Holodori DeckSim의 공개 릴리스 변경 이력을 기록합니다.

형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/)의 구성을 참고하고, 버전 번호는 Semantic Versioning을 따릅니다.

## [Unreleased]

- Add select-all/deselect-all controls for the four board categories, with route-aware confirmation and Connect placement cleanup.
- Add shortest-route board selection, confirmed disconnection cascades, node hover details, and Connect picker/transfer dialogs.

### Added

- 4·5성 전체 합법 편성의 점수 상한 검증과 최적성 완료 상태를 추가하고, 자동 120초 종료를 수동 중단으로 변경
- 계산 중단 시 마지막 TOP5 유지, 동점·잠재 점수 하한·알 수 없는 효과·악곡 상한 회귀 검증 추가

- 보드 목록에 멤버 전용 얼굴 아이콘 54개 적용 및 하루 두 번 이미지 자동 동기화 연결
- 멤버별 보드의 노드·커넥트·메모리 입력을 유닛 점수, 악곡 기대/최대 점수, 후보 탐색과 배치 최적화에 연결
- 커넥트 범위와 현재 개화 단계에 따른 강화 수치를 노드 설명에 표시

### Fixed

- 추천 탐색의 내부 제한시간·중간 결과 반환을 보완하고 조합 생성과 120순서 비교에 중단 처리를 연결
- 보유 80장 경계의 구형 탐색 중복 실행을 공통 후보 생성·평가로 통합하고 리더별 유망 후보 보존
- 패시브 대상이 같은 순서의 덱 점수 중복 평가, 긴 조합 캐시 키, 후보 단계의 채보 상세 내역 계산 축소
- 최종 편성의 다른 순서 재검사를 남은 시간까지 수행하고 49개 전수 비교를 두 탐색 경로와 CI에 연결
- 신규 데이터 동기화 검증에서 동일 멤버의 서로 다른 카드를 함께 편성하던 전수 비교 테스트 수정
- 보드 수정 및 다른 탭의 저장값 변경 시 이전 추천 결과를 지우고 재계산에 최신 값을 적용
- 보드 메뉴의 패널·글꼴·입력창·버튼·카드 목록을 기존 메뉴와 통일하고 보드가 없는 멤버를 목록에서 제외

## [1.3.4] - 2026-12-17

### Fixed

- 상위 manifest/report 버전 불일치를 명시적인 동기화 보류 상태로 분리하고, 일치하는 기존 데이터가 있을 때만 수집을 건너뜀.
- 보류 중에도 현재 main의 Pages·릴리스 복구 점검을 계속 수행하고 경고·요약·진단 artifact에 보류 사실 기록.
- 네트워크·스키마·해시 오류는 실패를 유지하며, 상위 게시가 수정되면 다음 검사에서 자동 수집 재개. 화면·점수 공식·승인 데이터 유지.

## [1.3.3] - 2026-12-16

### Fixed

- Master 동기화가 완료된 릴리스의 태그 커밋을 선택하고 manifest/report 및 SQLite 업로드 상태·크기·SHA-256을 대조.
- 사전 검사와 수집 사이의 태그 이동을 차단하고 로컬 실행에도 동일한 게시 검증 적용.
- 실패 시 기존 데이터를 유지하며 Actions 요약과 진단 artifact에 차단 사유 기록.

### Changed

- 중복된 main 조회·HTTP 코드를 제거하고 게시물 검증 경로를 공통화.
- 상위 저장소의 재생성·검증·재게시 절차와 접근 권한에 따른 작업 범위를 문서화. 기존 화면과 점수 공식 유지.

## [1.3.2] - 2026-12-16

### Fixed

- Master 게시 계약, protobuf 자료형·복합 키·참조를 검증하고 누락된 리더 조건을 차단.
- 효과 대상 Master 정의를 수집하고 계산·지원 검사에서 공통 해석기를 사용.
- 카드·멤버·채보 원본의 MD5·크기 검사를 통합하고 네트워크 오류와 게시 대기를 구분.
- 이미지 후보에도 공통 CI를 적용하고 검증 성공 상태 기록을 CI로 이동.
- 배포 후 스모크·릴리스 실패 및 누락된 릴리스 트리거의 복구 경로 추가.

### Changed

- 이미지 사전 검사·CI·병합은 Ubuntu에서 실행하고, 누락된 공식 자산 수집에 macOS Intel을 사용.
- 채보 진단이 현재 운영 검증 함수로 전체 채보 원본을 읽기 전용 검사.
- 3성 제외 정책에 맞춰 계산 지원 감사는 4·5성만 검사. 기존 화면과 정상 데이터 점수 유지.

## [1.3.1] - 2026-09-15

### Added

- 언어 드롭다운 위에 같은 너비의 일반 `LANGUAGE` 헤더 텍스트 추가
- `/ko/`, `/en/`, `/ja/`의 번역된 정적 HTML과 언어별 제목·설명, canonical, hreflang, 사이트맵 및 robots.txt 생성
- 언어 URL을 우선 적용하고 언어 전환 시 같은 도메인의 보유 카드 저장값 유지
- 사이트 하단에 언어 링크, 비공식 도구 표시와 브라우저 저장 안내 추가

### Security

- 캐릭터명이 멤버 버튼의 HTML 속성으로 삽입되지 않도록 이스케이프 처리
- 인라인 테마 스크립트를 외부 파일로 옮기고 스크립트 출처를 제한하는 CSP 및 referrer 정책 적용
- Pages 배포를 main으로 제한하고 외부 GitHub Actions를 확인된 커밋 SHA로 고정
- 자동 동기화에서 검증을 통과한 정확한 커밋에 `validate` 상태를 기록해 main 필수 검증과 연동
- 다국어 HTML, 배포 결과와 HTML 속성 주입 방지를 검사하는 회귀 검증 추가

### Fixed

- 과거 유닛 스코어 검증의 입력 데이터와 의존 모듈을 당시 스냅샷으로 고정해 신규 Master 데이터 동기화 시 발생하던 검증 실패를 수정
- 브라우저 검증에서 Chrome 시작 실패만 새 프로필로 재시도하고, 디버깅 포트 파일 확인과 오류 기록을 보완
- Master 동기화 후보를 별도 브랜치에서 전체 검증한 후에만 PR 브랜치를 갱신하도록 변경하고, 실제 병합 완료 여부로 배포 조건을 판정

## [1.3.0] - 2026-09-14

### Changed

- 계산 설정을 유닛 스코어·악곡 기대 스코어·악곡 최대 스코어의 세 가지 목표로 통합하고, 악곡 목표에서만 악곡·난이도·플레이 조건을 선택하도록 정리
- 플레이 조건을 AUTO 플레이·수동 ALL PERFECT로 표시하고 리더 옵션을 '리더를 편성에 제외'로 변경
- 목표 전환 시 악곡 선택을 보존하고 기존 저장 설정을 이전하며, 작은 화면에서도 육성 기준과 리더 제외 옵션을 한 행에 배치
- 화면과 계산 모듈의 캐시 버전을 릴리스 버전으로 통일

### Fixed

- 악곡 점수를 스킬 제외 종합력에서 계산하고 AUTO 기준 환산을 고정해, 수동 ALL PERFECT의 노트·콤보 보너스가 상쇄되는 문제를 수정
- 최대 스코어에 발동 확률이 간접 반영되거나 발동 불가능한 스킬이 성공 처리되는 문제를 수정
- 근사 계산에서도 액티브의 실제 주기·중첩·종료 구간을 적분해 기대·최대 스코어 역전과 탐색·최종 표시 불일치를 수정
- 마지막 노트에서 아직 지속 중인 액티브·SP 효과가 조기 종료되는 문제를 수정
- Local Exact의 노트·SP 슬롯과 채보 식별 정보를 검증하고 불완전한 데이터는 Runtime Exact·Master 순으로 대체

### Validation

- 199곡·796개 난이도의 Master·Estimated 경로와 고정 snapshot의 Runtime Exact 699개에서 기대·최대 점수, AUTO·수동, SP 반영 및 단일 목표·최종 결과 일치 검사 통과
- 실제 채보와 Master 추천 사례의 TOP 5를 전체 조합·120순서 전수 계산과 비교하고 기존 보유 카드 5개 조건의 추천 회귀 검사 통과
- 기존 유닛스코어 실측 회귀값을 유지하며, 브라우저의 세 목표·설정 이전·리더 제외·다국어 모바일·Exact 대체 경로 검사 통과

## [1.2.3] - 2026-09-13

### Changed

- 카드 상세 팝업의 스킬을 한 열 목록으로 정리하고, 종류별 색상과 발동률 배지로 정보를 구분
- 제목·설명·레벨·능력치의 글꼴 크기와 굵기를 메인 화면의 공통 규격에 맞춤
- 모바일의 카드 이미지·능력치 배치를 압축하고, 중복되는 카드 표시와 동일한 MAX 수치를 생략

## [1.2.2] - 2026-09-13

### Fixed

- 초기 순위가 낮은 리더에도 멤버 교체 탐색을 적용하고, 다른 리더에서 발견한 우수한 멤버 조합을 교차 비교해 상위 편성 누락을 보완
- 범용 추천에서 순서별 패시브 대상 차이로 점수가 오를 수 있는 조합을 최종 120개 순서 비교까지 유지
- 보유 카드 선택·가져오기 순서가 같지 않아도 동일한 추천 결과가 나오도록 탐색 입력 순서를 통일
- 전체 요청의 전수 탐색량을 제한해 중간 규모 보유 조건에서 계산량이 급증하는 문제를 수정
- Worker 시간 초과·오류 시 메인 화면에서 계산을 다시 시작하던 동작을 제거하고, 작업 취소 및 실패 처리를 보완

### Validation

- 고정된 5개 보유 조건의 기대·잠재 TOP5 회귀 검사 추가. 26장·14장 조건은 독립 전수 검사 결과와 일치하며, 나머지 조건은 기존 독립 탐색에서 확인한 TOP5 점수 기준을 충족
- 150개 편성의 순서별 점수 범위를 전체 120개 순서와 비교하는 검사 및 Worker 실패·취소 검사 추가
- 실제 브라우저의 5개 보유 조건과 기존 악곡·프리셋·스코어 검사를 통과하고 배포 전 자동 검사에 반영

## [1.2.1] - 2026-09-13

### Removed

- 추천 결과의 추정값·계정 효과 미반영 안내를 한국어·영어·일본어에서 삭제
- 악곡 미선택 결과의 공통 채보 잠재 스코어·추천 배치 설명·SP 배치 박스를 삭제. 조합별 최적 순서 선택 계산은 유지

## [1.2.0] - 2026-09-10

### Changed

- 인게임 상세 실측을 바탕으로 범용 유닛 계산의 액티브·SP와 패시브/홀로멤 보드 배분식을 반영. 200초 정규화 시간창, 발동 확률·효과량의 중간 올림 및 기여 비례 배분을 사용
- 멤버별 발동률·발동빈도와 리더 보드 서포트를 선택 입력으로 처리. 입력하지 않은 계정 효과는 0이며 개인 검증 계정의 수치를 기본값으로 사용하지 않음
- 악곡 미선택 결과는 조합마다 120개 순서를 비교해 공통 110초·800노트·SP 5개 기준의 잠재 점수가 가장 높은 대표 순서 하나만 표시. 선택 악곡은 해당 채보와 선택한 목표로 대표 순서를 결정
- 앱·HTML·Python 패키지 버전을 1.2.0으로 통일하고 자동 버전 일치 검사 추가

### Fixed

- 같은 멤버·능력치의 패시브 배율을 합산한 뒤 올림해 중첩 과대 계산 방지
- 인원 제한 패시브의 대상을 기본 종합력이 높은 적격 멤버부터 선정하고 동일 종합력은 편성 순서로 결정
- 의상·패시브·SP 서포트를 멤버별로 합산하여 중복 곱셈 방지. 서포트 의상 편성의 액티브·SP도 리더를 바꿔도 유지되는 실측값에 맞춤
- 잠재 계산에서 발동 불가 액티브를 성공 처리하거나 SP 확률 증가를 중복 가산하지 않도록 보장

### Validation

- BJ까지 적용 대상 53건 중 패시브/보드 두 항목 동시 일치 52건. 같은 범위에서 액티브와 SP는 제공된 각 49건 모두 일치. 27개 멤버 조합이며 반복·부분 관측을 독립 정확도 표본으로 확대하지 않음
- AX의 보드 계산 10.8% / 실측 10.9% 및 BC·BI 재확인을 알려진 0.1%p 차이로 유지. 카드별 보정 상수는 추가하지 않음
- 스코어 서포트 의상의 의상/패시브 배분은 기존 추정식을 유지. 실제 게임 내부 채보, 최종 유닛스코어와 곡 플레이 점수를 완전히 검증했다는 의미는 아님
- 서비스 엔진 실측 회귀와 해시가 고정된 과거 연구 재현을 분리. 최신 범위·수식·재현 방법은 SCORING_VALIDATION.md와 HANDOFF_CURRENT.md 참조

## [1.1.3] - 2026-08-23

### Added

- ★4/★5 신규 카드 portrait 자동 동기화와 provenance 기록, landscape illustration 검증/repair 경로 추가
- `holosims.net` 실제 배포 SHA·manifest·JSON 경로·카드 WebP를 검증하는 Production smoke 추가

### Changed

- 공식 라이브 서비스 주소를 `https://holosims.net/`으로 전환
- GitHub Pages 배포 SHA를 JS/카드 이미지 revision으로 사용하여 동일 파일명 교체 시 browser/CDN stale cache를 우회
- 현재 Master 문서 기준을 174카드 / 188악곡 / 752채보 / Runtime Exact 699개로 갱신

### Fixed

- GitHub-hosted runner에서 Octo catalog가 HTTP 403을 반환할 때 공개 card-art snapshot을 우선 사용하고 Octo를 fallback으로 유지
- 신규 portrait가 300×300 카드 icon으로 들어오던 asset-class 오류를 가로형 illustration으로 교정하고 기존 잘못된 자동 import도 repair 가능하게 수정
- Pages revision rewrite가 `manifest.json`을 `manifest.js`로 오인해 production 404를 만들던 회귀를 전용 rewrite script와 JSON 보존 테스트로 차단

## [1.1.2] - 2026-08-14

### Fixed

- 계산 A가 취소된 뒤 새 계산 B가 완료한 경우, 늦게 끝난 A가 B의 결과·상태·계산 버튼을 다시 덮어쓸 수 있던 stale completion race 제거
- 계산 입력 변경 시 현재 요청을 session guard에서 즉시 무효화하고 AbortSignal로 Worker와 채보 fetch를 함께 취소
- 취소된 Runtime/Local Exact 요청이 Master fallback으로 계속 진행하지 않고 즉시 종료되도록 chart loader 보강

### Validation

- `A 시작 → 설정 변경 → B 시작/완료 → A 지연 완료` 순서에서 B만 최종 상태를 commit하는 reverse-completion 회귀 추가
- Runtime Exact chart fetch에 계산 AbortSignal이 실제 전달되고 abort 시 stale chart 결과를 반환하지 않는 회귀 추가
- v1.1.1의 카드 준비, 목표 분리, 액티브 충돌, Exact pruning, Beam, Worker watchdog, 브라우저 smoke 회귀를 그대로 재실행

## [1.1.1] - 2026-08-14

### Changed

- 카드 준비 로직이 `CardPotential`과 `master_refs`의 구조화된 Master 효과/트리거를 우선 사용하도록 분리
- ★4/★5 5개화의 스킬트리 연계 효과를 현재 점수 범위 밖으로 명시적으로 분류
- 최고 유닛 스코어 / 최고 잠재 스코어를 결과 렌더러가 직접 처리하도록 레거시 P/T/S target adapter 제거
- 계산 중 설정이 바뀐 경우 이전 Worker 결과를 폐기하도록 stale-result 방지 추가
- Worker 무응답 시 동기 계산으로 복귀하는 watchdog 추가

### Validation

- ★4/★5 전체 카드의 0~5개화 Master/기존 계산 parity 회귀
- 기대값 최적 편성과 잠재값 최적 편성이 실제로 분리되는 목표 회귀
- 동일 액티브 주기를 hard-ban하지 않고 최종 점수로 판단하는 soft-constraint 회귀
- 252개 조합에서 실제 30개 shortlist pruning 후 `모든 조합 × 5!` 전수 결과와 비교
- 강제 Beam Search와 완전탐색의 synthetic parity 회귀
- 브라우저에서 ★4/★5 정책, TOP 5, Runtime Exact Range 206, Master fail-soft fallback까지 자동 smoke 검증

## [1.1.0] - 2026-08-13

### Added

- 현재 Master 728개 채보 중 703개와 호환되는 Runtime Exact range index
- 고정 공개 chart snapshot에서 선택한 채보 객체만 HTTP Range로 lazy-load하는 Exact timeline 경로
- Local Exact → Runtime Exact → Master → Estimated 순서의 fail-soft 채보 정확도 계층
- 대상 지정 Passive Active-Skill-Effect-Up을 해당 멤버별로 적용하는 계산 경로
- Exact 타임라인의 실제 액티브 판정 시각·확률·combo·SP 발동률·대상 support를 결과 진단에 재사용
- 채보 밀도와 보유 카드 수에 따른 동적 Exact shortlist
- 작은 카드 pool에서 `모든 조합 × 5! 순열` 완전탐색과 staged optimizer 결과를 비교하는 global-search regression
- Runtime Exact index의 current-Master coherence regression
- Runtime Exact Content-Range / byte length / SHA-256 fail-closed 검증
- module Web Worker 기반 편성 탐색과 Worker 미지원 환경의 동기 fallback
- 대상 패시브, 글로벌 Exact 탐색, Runtime coherence에 대한 JavaScript regression tests

### Changed

- Exact 2차 후보를 기존 고정 TOP 10에서 상황에 따라 약 12~30개까지 확대
- 작은 보유 카드 pool에서는 가능한 전체 조합을 Exact 2차 평가 대상으로 보존
- 대상 지정 액티브 효과 지원을 `대상 수 / 5` 팀 평균 근사 대신 실제 대상 멤버의 액티브에 적용
- Exact 결과의 발동 횟수·커버율·팀 타임라인이 집계 재계산이 아니라 실제 타임라인 판정 데이터를 사용하도록 변경
- `Manual FC` 표기를 실제 계산 의미에 맞춰 `Manual PERFECT FC`로 명확화
- Runtime Exact index가 Master 데이터 동기화 시 새 chart index에 맞춰 함께 재생성되도록 sync pipeline 확장
- Runtime source가 새 Master와 불일치하면 해당 채보만 자동 제외하고 Master fallback 유지
- 저장소에 703개 변환 timeline JSON을 bulk-publish하지 않고 range metadata만 유지
- 브라우저의 무거운 조합/순열 탐색을 메인 UI 스레드에서 Web Worker로 이동

### Validation

- Unit Score calibration fixture drift 검사
- 프리셋 멤버 포함 조건 및 120순열 회귀
- 대상 지정 Passive Support 회귀
- Exact staged/global exhaustive parity 회귀
- Runtime Exact current-Master coherence 및 무결성 검사
- PR / Pages 단계에서 신규 계산 regression 재실행

## [1.0.0] - 2026-08-13

### Added

- 보유 카드·레벨·개화 상태 기반 6인 라이브 편성 시뮬레이터
- 리더 1명 + 멤버 5명의 프리셋 조건과 자동 TOP 5 추천
- 최고 유닛 스코어 / 최고 잠재 스코어 목표
- 카드 레벨, 개화, 리더, 액티브, 패시브, 스페셜 스킬 계산
- 악곡·난이도·AUTO/Manual FC별 점수 projection
- Master 풀콤보 노트 수와 note/combo score rules
- Exact SUS metadata의 노트 타임라인·SP 슬롯 시각 계산
- Exact 채보에서 멤버 5명 전체의 SP1~SP5 순서 최적화
- 계산 상세, 스킬 진단표, 개인/팀 발동 타임라인
- 내 보유 카드 관리와 JSON 내보내기/가져오기
- 카드 상세 정보, 검색, 필터, 정렬
- 한국어 / English / 日本語 로컬라이징
- 라이트 / 다크 테마 및 반응형 PC/모바일 UI
- Pretendard Variable 기반 공통 typography 계층
- HolodoriDB Master 자동 동기화와 검증 PR 파이프라인
- Exact chart hash/note-count stale protection
- GitHub Pages 자동 배포

### Changed

- 멤버 프리셋을 슬롯 위치 고정이 아닌 필수 포함 조건으로 변경
- Exact SP 채보에서는 프리셋 출신 멤버를 포함한 최종 5인 전체 순서를 재탐색
- 조합 탐색의 곡 context/kernel 캐시와 목표별 경량 평가 적용
- Exact 순열 평가에서 조합 불변 계산 재사용
- 노트 타임라인 평가를 sweep 방식으로 최적화
- 동일 벤치마크에서 조합+순서 탐색의 반복 계산 비용을 대폭 절감
- 프리셋·선택 팝업·보유 목록·결과 카드의 텍스트 계층 통일
- 결과 카드 리더 배지 높이를 일반 메타 행과 동일하게 정렬

### Infrastructure

- KO/EN/JA를 동일 `master_version` snapshot으로 정렬하는 sync resolver
- generated data 참조 무결성, 급격한 데이터 감소, 언어팩, 채보 hash 검증
- Python sync unit tests와 JavaScript chart/SP regression tests
- PR 검증 → Pages 배포 → VERSION 기반 GitHub Release의 공개 릴리스 흐름
