# Holodori DeckSim

**v1.3.3** · 홀로라이브 드림스 보유 카드 기반 6인 라이브 편성 시뮬레이터

> 비공식 팬메이드 도구입니다. COVER Corporation, hololive production 및 게임 운영 주체와 제휴·후원·공식 인증 관계가 없습니다.

라이브 서비스: https://holosims.net/

다국어 공개 주소는 `/ko/`, `/en/`, `/ja/`입니다. `python scripts/build-localized-pages.py`가 공통 HTML과 앱 번역에서 언어별 HTML, `robots.txt`, `sitemap.xml`을 생성합니다. 로컬 서버 실행 전에도 이 명령을 실행하세요. Pages에서는 배포 리비전 주입 후 자동 생성합니다. 언어 주소가 저장된 언어 설정보다 우선하며, 루트 주소는 한국어 기본 화면을 제공합니다.

공개 운영 설정과 검색 등록은 [PUBLIC_SITE.md](PUBLIC_SITE.md)를 참고하세요.

계산식 검증과 v1.2.0 반영 범위는 [최신 검증 기록](SCORING_VALIDATION.md)과 [인수인계](HANDOFF_CURRENT.md)에 정리했습니다. `node scripts/run-scoring-validation.mjs` 또는 `node verify-handoff.mjs`로 서비스 실측 회귀와 당시 엔진을 사용하는 과거 연구 재현을 함께 실행합니다.

[AT 결과와 다음 대조](analysis/unit-score/reports/AT-validation-20260909.md)는 멤버 발동률·빈도 제거 기준점에서도 남는 비례/직접 차감 오차를 보존합니다. 리리카 판정 노드를 분리하는 AU를 사전 고정했으며 서비스 공식은 유지합니다.

## 주요 기능

- 리더 1자리 + 멤버 5자리의 6인 프리셋
- 보유 카드와 카드별 현재 레벨·개화 단계 저장
- 현재 레벨 / 카드 최대 레벨 계산 전환
- 리더/멤버 동일 홀로멤 분리 옵션
- `유닛 스코어` / `악곡 기대 스코어` / `악곡 최대 스코어` 목표별 TOP 5 자동 추천
- 악곡 목표에서 악곡·난이도·AUTO 플레이 / 수동 ALL PERFECT 조건 선택
- 카드 레벨·개화·리더·액티브·패시브·스페셜 스킬 반영
- `CardPotential`과 `master_refs` 구조 데이터를 우선 사용하는 카드 준비 계층
- 대상 지정 패시브 서포트를 해당 멤버의 액티브에 개별 적용
- 의상·패시브·SP 서포트는 같은 배율에 합산하며, 범용/집계 계산에서도 중복 곱셈 없이 적용
- 동일 액티브 주기의 중복/충돌 보정
- 악곡별 예상 평균 / 근사 최대 스코어
- Local Exact 및 Runtime Exact 채보의 실제 노트 시각·노트 타입·SP1~SP5 반영
- 악곡 선택 여부와 관계없이 조합마다 최대 `5! = 120`개 순서를 비교하여 대표 배치 하나만 표시
- 채보 밀도와 합법 편성 수에 따른 전수·단계별 탐색
- 큰 조합에서는 후보 탐색 후 전체 공간의 분기 한정 검증, 작은 조합에서는 전수 평가
- Web Worker 기반 편성 탐색과 중간 결과 반환
- 계산 입력 변경 시 stale Worker와 진행 중인 채보 fetch를 함께 취소
- 계산 근거, 스킬 진단표, 실제 Exact 발동 체크 기반 타임라인
- 카드 상세, 검색, 필터, 정렬
- 보유 카드 JSON 내보내기 / 가져오기
- 한국어 / English / 日本語
- 라이트 / 다크 테마, 반응형 PC·태블릿·모바일 UI
- Android Master·★4/★5 카드 이미지 자동 동기화와 검증 PR
- GitHub Pages 자동 배포 및 VERSION 기반 GitHub Release

## 기본 사용 흐름

1. `내 보유 카드`에서 사용할 카드를 등록하고 레벨·개화 상태를 설정합니다.
2. `편성하기` 프리셋에서 반드시 사용할 리더나 멤버가 있다면 선택합니다.
3. 육성 반영과 `리더를 편성에 제외` 여부를 설정합니다. 제외를 켜면 리더와 같은 홀로멤의 카드를 멤버로 사용할 수 없습니다.
4. `계산 설정`에서 세 목표 중 하나를 선택합니다. 악곡 목표에서는 악곡·난이도·플레이 기준도 선택합니다.
5. `추천 편성 계산`을 누르면 TOP 5와 계산 근거가 표시됩니다.

보유 카드·레벨·개화·프리셋·언어·테마는 브라우저 `localStorage`에 저장됩니다.

## 프리셋 규칙

프리셋은 **필수 조건**입니다.

- 리더 프리셋: 선택한 카드를 리더로 고정합니다.
- 멤버 프리셋: 선택한 카드를 최종 5인 멤버에 반드시 포함하지만 선택 당시의 멤버 슬롯에는 고정하지 않습니다.
- 비어 있는 자리는 목표에 맞춰 자동 탐색합니다.
- 최종 5명의 순서를 최대 `5! = 120`개까지 평가하며, 같은 리더·멤버 조합은 대표 배치 하나만 표시합니다.
- 악곡 미선택 시 유닛 점수가 가장 높은 배치를 고르고, 동점일 때만 공통 채보의 잠재 점수를 비교합니다. 악곡을 선택하면 해당 곡의 목표 점수로 배치를 고릅니다. 실제 SP 시각이 없는 Master/Estimated는 집계 근사이므로 여러 순서가 동점일 수 있습니다.

즉 멤버 프리셋의 의미는 `이 위치에 고정`이 아니라 **`이 카드를 반드시 사용`**입니다.

## 계산 목표

- **유닛 스코어:** 악곡과 무관한 범용 유닛 스코어로 조합을 평가합니다.
- **악곡 기대 스코어:** 선택한 악곡의 스킬 발동 확률을 반영한 기대 점수로 평가합니다.
- **악곡 최대 스코어:** 선택한 악곡에서 모든 유효 액티브가 성공하는 조건의 점수로 평가합니다.

유닛 스코어에서는 악곡·난이도·플레이 기준을 숨기고 계산에도 사용하지 않습니다. 악곡 목표로 돌아오면 이전 악곡 설정을 복원합니다. 악곡 목표에서 곡을 선택하지 않은 경우 계산 버튼이 비활성화됩니다. 기존 저장 데이터의 목표·악곡 조합은 새 목표로 자동 이전됩니다.

안정적인 덱과 이상적인 고점이 높은 덱은 서로 다른 TOP 5를 반환할 수 있습니다.

SP 스킬의 효과 자체는 범용 유닛스코어에도 포함하지만, 특정 악곡의 발동 위치와 배치 이득은 곡별 계산에서만 반영합니다.

유닛 스코어 결과는 **같은 리더 + 같은 멤버 5명 조합당 대표 순서 하나**를 표시합니다. 각 조합에서 가능한 120가지 순서 중 가장 높은 유닛 점수로 순위를 정합니다. 멤버 프리셋은 해당 카드의 포함을 보장하며 배치 위치는 고정하지 않습니다.

공통 채보는 110초·800개의 균등한 탭 노트·구간을 6등분한 경계의 SP 5개 지점(약 18.33·36.67·55·73.33·91.67초)을 가정하고 AUTO 기준으로 고정합니다. 저장된 악곡·난이도·플레이 기준은 이 공통 기준을 바꾸지 않습니다. 공통 채보 잠재 스코어는 대표 배치를 고르는 내부 기준으로만 사용합니다. 인게임 비교용 유닛스코어와 잠재 유닛스코어를 덮어쓰지 않으며, 악곡 목표에서는 해당 곡의 시간축과 선택한 계산 목표로 다시 배치합니다.

| 계산 대상 | 악곡의 SP 5개 지점·배치 순서 |
|---|---|
| 악곡 미선택 유닛스코어 | 유닛 점수가 같은 배치만 공통 채보의 잠재 점수로 비교 |
| 악곡 선택 예상 평균 | 각 SP 지점에 슬롯 순서대로 배정하고 실제 액티브 판정·노트 시각과 결합 |
| 악곡 선택 잠재 스코어 | 같은 시간축을 사용하며 유효 액티브의 발동 성공을 가정 |

발동률 증가만 있는 SP는 예상 평균을 올릴 수 있지만, 이미 모든 유효 액티브의 발동 성공을 가정한 잠재 점수에 추가 확률 이득을 주지 않습니다. 스코어 서포트 효과는 잠재 점수에서도 적용 위치와 지속시간에 따라 차이가 납니다. 실제 SP·노트 타임라인이 없는 Master/Estimated 경로는 집계 근사이므로 배치 효과를 정밀하게 구분하지 않습니다.

악곡 선택 결과도 같은 리더·멤버 5명 조합당 대표 순서 하나만 표시합니다. `악곡 기대 스코어`는 기대 점수가 최대인 순서를, `악곡 최대 스코어`는 모든 유효 액티브 성공 조건의 점수가 최대인 순서를 120가지 순서 중에서 선택합니다. 한 결과에 표시하는 기대·최대 점수는 모두 그 대표 순서의 값입니다. Master/Estimated에서는 해당 근사 모델의 최댓값을 사용합니다.

## 계산 엔진

현재 엔진 식별자:

```text
unit-score-v1.1-support-display + song-score-v0.5-independent-song-base
```

주요 계산 항목:

- 카드 레벨별 파라미터
- 등록한 4·5성 보유 카드 전부의 레벨별 강화율을 합산합니다. MAX 모드에서는 최대 레벨 기준입니다. 3성 등 등록하지 않은 카드의 기여분은 제외합니다.
- 멤버마다 기본 능력치·의상·패시브·보드의 합계에 강화율을 곱해 올림하고 메모리 효과는 별도로 더합니다.
- 그룹 능력치 보드는 대상별로 각 능력치 +900까지, 악곡 보너스 보드는 해당 곡에서 +10%까지 적용합니다.
- 개화 1: Active Lv2
- 개화 2: 전체 파라미터 +10%
- 개화 3: Special Lv2
- 개화 4: Passive Lv2
- 리더 기본/추가 조건과 효과
- 액티브 발동 확률·주기·지속시간·스코어 업
- 패시브 조건과 파라미터/액티브 효과 지원
- 같은 멤버·능력치에 적용되는 패시브 배율을 합산한 뒤 올림
- 대상 지정 Active Skill Effect Up의 멤버별 적용
- 인원 제한 패시브는 단일 능력치 효과도 기본 종합력이 높은 적격 멤버부터 적용하며, 동률이면 편성 순서 사용
- 스페셜 스킬 지속시간·스코어 효과 증가·발동률 증가
- 범용 상세의 200초 시간창과 동시 액티브 확률 정규화; 선택 악곡은 해당 시간축의 스킬 중첩 계산
- 악곡 재생시간·스코어 계수
- Master 풀콤보 노트 수
- 수동 ALL PERFECT의 PERFECT 노트 계수와 콤보 보너스
- Exact 채보의 실제 노트 시각·노트 타입·SP 슬롯 시각

악곡 점수는 종합력에 `K`를 적용한 스킬 제외 기준값에서 시작하고, 선택 채보의 노트·스킬 배율을 적용합니다. 환산 기준은 110초·800노트·계수 5의 AUTO로 고정하여 수동 ALL PERFECT의 노트 계수와 콤보 보너스를 보존합니다. 범용 표시용 스킬 보너스를 악곡 점수에 재사용하지 않으며, 최대 스코어는 발동 가능한 스킬의 모든 판정이 성공한 경우를 계산합니다. 채보가 없는 경우에도 액티브 주기·지속시간·중첩·곡 종료 시점은 시간 구간별로 계산하고, 노트 분포와 SP 효과는 평균값으로 근사합니다.

범용 유닛 스코어는 calibration fixture 기반 경험 상수 `K = 2.037342`를 사용합니다. 따라서 아래의 Exact 표기는 **채보 시간축이 Exact라는 의미**이며 공식 클라이언트의 전체 최종 점수식을 완전 복제했다는 의미는 아닙니다.

2026-09-10 BJ까지 범용 배분식의 적용 대상 53건에서 패시브·보드 두 항목은 52건 일치했고, 제공된 액티브·SP는 각각 49건 모두 일치했습니다. AX의 보드 0.1%p 차이와 BC·BI 재확인은 남겨 두었습니다. 2026-10-08에는 서포트 의상도 같은 200초 모형에 연결했고, 기존 I/J/M 기록과 새 보드 없는 기본/60% 의상 쌍의 10개 표시값을 재현했습니다. 기존 기록의 보드 상속 가정과 아직 실측하지 않은 혼합 의상 등의 한계는 보존합니다. 개인 계정 효과는 기본으로 입력되지 않으므로 실제 계정 화면과 비교할 때는 보드 조건을 맞춰야 합니다. 이는 내부 공식이나 실제 곡 점수의 완전한 검증을 뜻하지 않습니다. 수식과 적용 한계는 [검증 기록](SCORING_VALIDATION.md)을 참고하세요.

## 채보 정확도 계층

다음 순서로 가능한 가장 높은 정확도의 채보를 사용합니다.

```text
Local Exact metadata
  → 저장소에 포함된 검증된 노트 타임라인 + SP 시각
  ↓ 없으면
Runtime Exact metadata
  → 고정 공개 snapshot에서 선택한 채보 객체만 HTTP Range로 로드
  ↓ 없거나 무결성 검증 실패 시
Master chart
  → 실제 풀콤보 노트 수 + 집계형 SP 근사
  ↓ 없으면
Estimated
  → 난이도별 노트 밀도 추정
```

운영 중인 카드·악곡 수와 Master 버전은 [운영 manifest](https://holosims.net/data/generated/manifest.json)에서 확인할 수 있습니다. [채보 인덱스](data/generated/chart-index.json)의 `metadataPath`가 있는 키와 [Runtime Exact 인덱스](data/generated/exact-runtime-index.json)의 `charts` 키를 합치고 중복을 제거하면 정밀 채보 수가 됩니다. 정밀 시간축이 없는 난이도는 Master 노트 수로 계산합니다.

### Runtime Exact 안전장치

Runtime Exact는 고정된 외부 채보 데이터의 범위 인덱스를 사용합니다. 사용자가 선택한 채보 객체만 가져옵니다.

사용 전 다음을 검증합니다.

- 현재 Master와 `musicId + difficulty`
- `chartHash`
- `fullComboNoteCount`
- `chartAssetId`
- `normalNoteCount`
- HTTP `206 Partial Content`
- 요청한 byte 구간과 `Content-Range`
- 반환 byte length
- 객체 SHA-256
- 노트 수·노트 타입·시간 순서
- 5개의 SP marker와 시간 순서

Local Exact도 악곡·난이도·해시·노트 수와 순서·SP 5개 슬롯을 검증합니다. 불완전하거나 다른 채보의 파일이면 Runtime Exact를 시도한 뒤 Master로 전환합니다.

검증할 수 없거나 하나라도 불일치하면 Runtime Exact를 사용하지 않고 Master fallback으로 내려갑니다. 단, 해당 계산 요청 자체가 취소된 경우에는 stale 요청이므로 fallback 계산을 이어가지 않고 종료합니다.

상세 감사 기록은 [EXACT_CHART_CORPUS.md](EXACT_CHART_CORPUS.md)를 참고하세요.

## 검색 알고리즘

리더·멤버 프리셋과 캐릭터 중복 제한을 적용한 뒤 합법 편성 수를 계산합니다. 유닛은 120,000개 이하를 전수 평가합니다. 편성별 가능한 유닛 점수 상한이 서로 다른 상위 편성의 5위 하한보다 낮으면 대표 배치 계산을 생략하고, 동점 후보는 유지합니다. 악곡은 합법 편성 수·120가지 배치·노트 수로 작업량을 추정해 작은 입력에서 모든 편성과 순서를 평가합니다.

큰 입력은 리더 조건·강화 스탯·패시브·SP 연계로 초기 TOP 5를 찾습니다. 초기 후보 탐색에는 최대 30초를 배분하고 이후에는 전체 합법 편성 공간을 분기 한정으로 검증합니다. 부분 편성의 안전한 점수 상한이 현재 5위보다 **엄격히 낮을 때만** 그 하위 조합을 제외하므로 동점과 순서별 대상 차이를 보존합니다. 악곡 검증은 악곡 점수 상한을 사용합니다. 초기 후보 수 제한이나 유닛 대리 점수로 검증 대상을 제거하지 않습니다.

탐색 대상은 4·5성 카드이며 자동 120초 종료는 없습니다. 계산 버튼을 다시 누르면 중단하고 마지막 TOP 5를 유지합니다. 모든 분기가 평가되거나 안전하게 제외된 경우에만 `searchComplete`와 `optimality.certified`가 참이 됩니다. 중간 결과는 최적성 미확정 상태입니다. 대규모 보유 목록의 검증 완료 시간은 보장하지 않으며, 제한 시간을 없앤 것만으로 즉시 최적 TOP 5가 확정되는 것은 아닙니다. 입력이 바뀌면 이전 요청과 중간 결과를 무효화합니다. 설계·검증 범위는 [탐색 품질 보고서](analysis/search/CERTIFIED_TOP5_20261215.md)를 참고하세요.

## 계산 범위와 제한

상세 검증 범위는 아래와 같습니다.

- 이 프로젝트는 공식 게임 클라이언트의 내부 최종 점수식을 그대로 복제한 도구가 아니라 확인 가능한 Master 데이터와 검증 fixture를 바탕으로 한 **편성 시뮬레이터**입니다.
- 저장한 홀로멤버 보드와 메모리 수는 유닛 점수, 악곡 점수, 추천 편성에 반영됩니다. 메모리 보정은 현재 Master 표의 마지막 수량까지 계산합니다.
- 보드에 연결한 카드의 Connect 효과 레벨에는 해당 카드의 개화 상태와 해금 조건을 적용합니다.
- **이벤트 보너스는 현재 계산에 포함하지 않습니다.**
- 수동 모드는 모든 노트가 PERFECT인 **수동 ALL PERFECT** 조건입니다.
- Exact metadata의 Fever 구간은 보존하지만 솔로 점수에 미확인 Fever 배율을 임의 적용하지 않습니다.
- 따라서 표시 점수는 편성 간 비교와 추천을 위한 예상값이며, 인게임 결과와 반올림·미확인 계정 보정·향후 Master 변경 등에 따라 차이가 날 수 있습니다.

## Exact 진단 데이터

Exact 악곡에서 점수 계산과 상세 결과가 서로 다른 모델을 사용하지 않도록 v1.1.0부터 실제 타임라인 평가에서 생성된 멤버별 체크 데이터를 진단 UI에 재사용합니다.

- 각 액티브 판정 시각
- 해당 판정의 combo
- 해당 판정의 SP 발동률 보정
- 실제 판정 확률
- 대상별 정적 support
- 해당 체크의 score-up
- 실제 노트 구간 기준 예상 coverage

Master/Estimated fallback에서는 기존 집계형 진단 모델을 사용합니다.

## 데이터 동기화

핵심 Master와 KO/EN/JA 번역은 `holodori-net/android-database`의 같은 커밋에서 가져옵니다. 해당 스냅샷의 `android-protos` descriptor로 기존 앱 형식과 enum 이름을 유지합니다.

삭제된 `chartHash`·`normalNoteCount`는 고정 버전 `HolodoriDB/holodori-asset-tools`로 현재 게임 에셋을 검증해 복원합니다. 마스터가 같아도 차트 원본의 변경을 확인합니다.

`.github/workflows/sync-master-data.yml`은 매일 00:15·12:15 KST에 전체 카탈로그를 확인하고, 2시간 간격으로 Master를 확인합니다. 변경이 있으면 다음을 수행합니다.

```text
Ubuntu에서 manifest/report 버전 일치 검증 및 커밋 고정
→ 같은 커밋의 Master 및 KO/EN/JA snapshot 해석
→ 현재 차트 에셋의 해시·헤더 검증 및 지원되는 SUS 타임라인 생성
→ cards / characters / music / skills 생성
→ i18n 생성
→ Master chart index / score rules 생성
→ pinned Runtime Exact index를 새 Master에 맞춰 재생성
→ 구조/회귀/Runtime coherence 검증
→ 생성 커밋 전체 검증
→ automation/master-data-sync 브랜치와 검토 PR
→ 검증한 HEAD·기준 main 확인 후 안전한 변경 자동 merge
→ 초상화와 독립적으로 Pages 배포
```

Runtime Exact source와 현재 에셋 해시가 다르면 예전 타임라인을 제외합니다. 검증된 새 Local Exact 타임라인이 있으면 사용하고, 없으면 Master fallback을 사용합니다. 신규 데이터는 생성된 커밋에 대한 전체 검증과 자동 병합 기준을 통과하면 `main`에 반영하고, 초상화 결과와 독립적으로 배포합니다. 변경 없는 정기 실행에서도 미완료 배포를 다시 시도합니다. 자세한 내용은 [DATA_SYNC.md](DATA_SYNC.md)를 참고하세요.

카드 portrait는 `.github/workflows/sync-card-assets.yml`에서 ★4/★5 대상만 별도로 감사합니다. 매일 한국 시간 11:23·23:23에 누락된 이미지를 재시도하며, 일부만 확보돼도 검증된 항목부터 자동 반영·배포합니다. 실패한 항목은 기록에 남겨 다음 실행에서 재시도하고 데이터 사용에는 영향을 주지 않습니다. 공개 스냅샷을 우선 사용하고 필요한 경우 Octo/UnityPy를 사용합니다. 자세한 내용은 [CARD_ASSET_SYNC.md](CARD_ASSET_SYNC.md)를 참고하세요.

## 검증

PR과 배포 파이프라인에서 다음을 자동 검증합니다.

- Python sync unit tests / release metadata
- JavaScript syntax와 ESM import
- Unit Score calibration fixture
- 프리셋 포함 조건 및 SP 120순열
- 대상 지정 Passive Support 회귀
- 작은 pool의 Exact 글로벌 완전탐색 parity
- Runtime Exact Content-Range / SHA / current-Master coherence
- stale A → 최신 B 역순 완료 시 최신 요청만 commit되는 session 회귀
- 계산 취소 시 Runtime/Local chart fetch AbortSignal 전파 회귀
- generated data와 KO/EN/JA completeness
- CSS semantic theme layering
- Pages 배포 후 `holosims.net`의 배포 SHA / manifest / JSON 경로 / 카드 WebP Production smoke

수동 브라우저 확인 항목은 [LOCAL_TEST.md](LOCAL_TEST.md)를 참고하세요.

## 로컬 실행

요구 환경:

- Node.js 24 이상
- Python 3.11 이상

```bash
python -m pip install -e '.[test]'
node scripts/build-i18n.mjs
node scripts/build-chart-index.mjs
python scripts/validate-generated-data.py
python -m pytest -q
node scripts/test-chart-scoring.mjs
node scripts/test-targeted-passive-support.mjs
node scripts/test-support-stacking.mjs
node scripts/test-card-preparation.mjs
node scripts/test-simulation-targets.mjs
node scripts/test-collision-choice.mjs
node scripts/test-exact-global-search.mjs
node scripts/test-exact-pruning.mjs
node scripts/test-beam-search.mjs
node scripts/test-exact-runtime-source.mjs
node scripts/test-optimization-session.mjs
node scripts/test-chart-abort.mjs
node scripts/test-browser-smoke.mjs
python -m http.server 8000
```

브라우저에서 `http://localhost:8000/`을 엽니다.

## 주요 구조

```text
index.html
styles.css
css/
js/
  app.js
  state.js
  recommend.js
  score.js
  card-prepare.js
  chart-data.js
  chart-score.js
  order.js
  optimizer-core.js
  optimizer-client.js
  optimizer-worker.js
  optimization-session.js
  ui/
src/holodori_decksim/
scripts/
data/generated/
  manifest.json
  cards.json
  characters.json
  music.json
  chart-index.json
  exact-runtime-index.json
  live-score-rules.json
  charts/
  i18n/
.github/workflows/
  validate.yml
  pages.yml
  sync-master-data.yml
  sync-card-assets.yml
  release.yml
  check-sync-network.yml
VERSION
CHANGELOG.md
LICENSE
NOTICE.md
```

## 라이선스와 출처

이 저장소에서 프로젝트 제작자가 직접 작성한 소스 코드와 문서는 `LICENSE`의 MIT License를 따릅니다. 게임 파생 데이터·이미지·상표와 외부 chart/SUS 자료의 권리는 각 원 출처 및 권리자에게 있으며 프로젝트의 MIT License로 재허가되지 않습니다.

자세한 출처와 권리 범위는 [NOTICE.md](NOTICE.md)를 확인하세요.
