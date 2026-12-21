# KOSPI10000 — 매력도별 기준 구현 스펙 (다른 세션용 레퍼런스)

> **2026-11-17 갱신:** 메인 화면의 대표 점수는 QRI 통합 매력도(`docs/qri-integrated-score.md`)로 바뀌었다. 아래의 `total`(기본 vscore + 기술 technical_score, 200점 만점) 정렬과 '기본적 매력순'·클라이언트 '내재가치 매력순'은 화면에서 제거됐다. vscore(`data/fundamental_score.json`)는 QRI 입력과 호환용으로만 남아 있고, 기술적 매력순은 QRI와 섞지 않는 별도 정렬로 유지된다.

> 이 문서는 kospi10000 프로젝트(`C:\Users\h24795\claude\kospi10000`)에 **이미 구현되어 있는**
> "매력도별 기준" 4가지 축의 아키텍처를 정리한 것이다. 새 세션에서 이 시스템을 수정/확장할 때
> 코드베이스를 처음부터 다시 뒤지지 않도록, 파일 위치·산식·데이터 흐름을 그대로 프롬프트에
> 붙여넣어 쓸 수 있게 작성했다. **작성 시점 기준 스냅샷**이므로, 실제 작업 전에는 아래 명시된
> 파일·함수가 여전히 존재하는지 먼저 확인할 것(리네임/삭제됐을 수 있음).

## 요청 원문 (기준 4가지)

```
#매력도별 기준
1. 투자지표 및 밸류에이션 - 같은 업종대비 상대평가. (점수제)
2. 기술적 분석 - 마크미너비니 (SEPA) 추세추종
3. 투자자분석 (개인, 외국인, 기관)
4. 매력도별 보기 - 기술적, 기본적, 총점순으로 각 알약형태로 추가.
```

**중요: 4가지 모두 이미 구현되어 있다.** 이 문서를 참고하는 세션이 처음부터 새로 만들 필요는
없고, 기존 구조를 이해한 뒤 버그 수정·정확도 개선·중복 제거 같은 "다음 단계" 작업을 하면 된다.
아래 "알려진 갭 / 후속 작업 후보" 절 참고.

## 전체 아키텍처 한눈에 보기

| # | 기준 | 상태 | 핵심 파일 | 산출물 |
|---|------|------|-----------|--------|
| 1 | 투자지표·밸류에이션(업종 상대평가, 점수제) | ✅ 구현됨 | `update_daily_charts.ps1` (PowerShell) | 각 종목 페이지 `dp-vscore` 카드 + `index.html`의 `vscore` 필드 |
| 2 | 기술적 분석(눌림목매매 기준, 2026-09-07 개편) | ✅ 구현됨 | `technical_score/*.py` (Python 패키지) | `data/technical_score.json` → `js/chart-common.js`가 렌더 |
| 3 | 투자자분석(개인/외국인/기관) | ✅ 구현됨 (이중 구현) | (a) `update_daily_charts.ps1`의 `dp-investor-flow` 표 (b) `technical_score/investor_flow.py`의 수급점수 | (a) 종목 페이지 표 (b) 기술점수의 별도 트랙(10점) + 위험감점 |
| 4 | 매력도별 보기(기술·기본·총점 알약뱃지) | ✅ 구현됨 | `index.html`의 `renderScoreView()` | 홈페이지 "매력도별 보기" 탭 |

전체 파이프라인 흐름:

```
[매일 실행 — Windows 작업 스케줄러, 서로 독립적인 2개 예약 작업]

  update_daily_charts.ps1                    technical_score/run_daily.py
  ├─ Yahoo Finance 캔들 갱신                  ├─ index.html의 stocks[]에서
  ├─ PER/PBR/Forward PER/배당수익률 재계산    │   종목코드·종목명 로드
  ├─ ROE/EPS성장률/부채비율                   ├─ 종목별 OHLCV 수집(캐시)
  │   (사업보고서 연간 블록 파싱)             ├─ 배치 내 상대강도 백분위 계산
  ├─ 밸류에이션 매력도 점수(vscore) 계산      ├─ 8개 추세조건 + 7개 진입매력도
  │   (업종 내 percentile, 6개 지표)          │   + 위험감점 + 돌파신호 + 수급점수
  ├─ 종목 페이지에 dp-vscore 카드 삽입        └─ data/technical_score.json 저장
  ├─ 종목 페이지에 dp-investor-flow 표 삽입
  │   (네이버 금융 스크래핑, 표시 전용)
  └─ index.html의 stocks[].vscore 동기화

                    ↓                                      ↓
        stocks/*.html (105개 종목 페이지)      data/technical_score.json (전종목 통합)
                    ↓                                      ↓
                          index.html "매력도별 보기" 탭
                    (vscore + technical_score를 합쳐 정렬/뱃지 표시)
```

---

## 1. 투자지표 및 밸류에이션 — 업종 대비 상대평가 (점수제)

**파일**: `update_daily_charts.ps1` (PowerShell, 전 종목 순회 루프 안에서 매일 실행)

### 1-1. 점수 구성 (100점 만점, 2026-08-27 기준 — 최초 6지표에서 `per`가 `fpe`로 교체됨)

```powershell
$scoreMetricDefs = @(
    [PSCustomObject]@{ key='fpe';       label='Forward PER'; weight=25; lowerBetter=$true  }
    [PSCustomObject]@{ key='pbr';       label='PBR';        weight=20; lowerBetter=$true  }
    [PSCustomObject]@{ key='divYield';  label='배당수익률'; weight=15; lowerBetter=$false }
    [PSCustomObject]@{ key='roe';       label='ROE';        weight=15; lowerBetter=$false }
    [PSCustomObject]@{ key='epsGrowth'; label='EPS 성장률'; weight=15; lowerBetter=$false }
    [PSCustomObject]@{ key='debtRatio'; label='재무안전성'; weight=10; lowerBetter=$true  }
)
```

- **금융·보험·증권 업종은 `재무안전성`(부채비율) 지표를 제외**하고 나머지 5개로 100점 재분배
  (은행·보험은 예금·보험부채가 회계상 "부채"로 잡혀 제조업과 의미가 다르기 때문).
- **2026-08-27: 적자로 Forward PER 산출이 불가능한 것으로 확정된 종목은 `fpe` 지표를 통째로
  빼서 나머지 지표 가중치를 부풀리는 대신 0점(최저)으로 채점**(`Update-DpForwardPER`가
  note 텍스트에서 "적자/산출 불가/산정 불가" 문구를 감지해 `fpeIsLoss` 플래그 반환 →
  `valuationCandidates`의 `fpeLoss` 필드로 전달 → 스코어링 루프에서 가중치는 그대로 카운트하고
  score만 0으로 고정). 이전에는 지표 자체를 빼고 나머지로 100점 재분배해서, 만성 적자
  기업이라도 PBR·배당·ROE 등 나머지가 좋으면 총점이 부풀려질 수 있었음 — 이 왜곡을 막기 위한
  변경. 노트 텍스트 패턴이 다른(위 3개 문구가 전혀 없는) 진짜 "데이터 없음" 케이스는 여전히
  지표 제외(가중치 재분배)로 처리됨 — 확정된 적자만 0점 처리 대상.
- **2026-09-02: Forward PER 분모를 실제 증권사 컨센서스 EPS로 전환.** 이전엔 `Update-DpForwardPER`가
  기존 note에 박혀있던 "1H26 실적 단순연환산" EPS를 그대로 재사용만 했음(진짜 컨센서스가 아니라는
  게 P0 리뷰에서 지적됐지만 당시엔 실데이터 소스가 없어 보류). 네이버 금융 종목 메인 페이지
  (`finance.naver.com/item/main.naver?code=X`)의 "추정PER│EPS" 행(`id="_cns_eps"`)이 정확히
  증권사 컨센서스(에프앤가이드 제공, **3개 이상 증권사 추정치가 있을 때만 표시**)라는 걸 실측
  확인해 `Get-DpConsensusEps`로 매일 조회하도록 변경. 컨센서스가 음수(적자 예상)면 기존
  `fpeLoss`와 동일하게 확정 손실로 취급(0점, 지표 제외 아님). **컨센서스 미제공(3개 미만 커버리지)
  종목은 기존 1H 연환산 방식으로 폴백**(note에 "컨센서스 EPS"/"1H26 연환산" 문구가 각각 남아
  방식을 구분할 수 있음) — 소형주 coverage 손실 방지. 신규 상장주 등 실측상 소수 종목만 폴백 대상.
- 함수: `Get-DpScoreMetrics`(ROE/EPS성장률/부채비율 원본 파싱), `Get-Percentile`(백분위 계산),
  `Get-DpConsensusEps`(네이버 컨센서스 EPS 조회, 2026-09-02 신규), `Get-DpVscoreResult`
  (2026-08-27 신규 — 지표별 status/coverage/게시여부까지 판정하는 순수 함수, 부수효과 없어
  테스트에서 재사용), `Set-DpVscoreCard`/`Set-DpVscoreUnavailableCard`(카드 렌더링, 공용 삽입
  로직은 `Set-DpVscoreBlock`), `Get-DpVscoreGrade`(등급 문자열).

### 1-2. 백분위(percentile) 계산 — `Get-Percentile`

```powershell
function Get-Percentile([double[]]$pool, [double]$myVal, [bool]$lowerBetter) {
    $n = $pool.Count
    if ($n -lt 3) { return $null }   # 업종 내 비교 대상 3개 미만이면 그 지표 자체를 생략
    $worseCount = 0; $equalCount = 0
    foreach ($v in $pool) {
        if ($v -eq $myVal) { $equalCount++ }
        elseif ($lowerBetter -and $v -gt $myVal) { $worseCount++ }
        elseif ((-not $lowerBetter) -and $v -lt $myVal) { $worseCount++ }
    }
    $pct = ($worseCount + ($equalCount - 1) / 2.0) / ($n - 1)   # 동점은 평균 순위 처리
    return [Math]::Min(1.0, [Math]::Max(0.0, $pct))
}
```

- 지표별 점수 = `백분위(0~1) × 가중치`.
- **비교 가능한 지표가 3개 미만이면 카드 자체를 생략**(허위 정밀도 방지 원칙 — 계산 불가한
  종목은 아예 안 보여줌, 임의로 fabricate하지 않음).
- 계산 가능한 지표들의 가중치 합이 100이 안 되면(일부 지표 결측) `scaleFactor = 100 / totalWeight`로
  **비례 재분배**해서 항상 100점 기준으로 정규화.

### 1-3. 업종 그룹핑 (백분위 모집단 확보용, 표시용 업종명과는 별개)

일부 업종은 종목 수가 너무 적어(3개 미만) 백분위 계산이 불가능했던 사례가 있어, **점수 계산
전용으로만** 인접 업종을 합침(`index.html`에 보이는 업종 라벨·업종별 뷰는 그대로 유지):

```powershell
$scoreIndustryGroupMap = @{
    '보험'='금융·은행·증권'; '게임·엔터테인먼트'='인터넷·게임·엔터'; '인터넷·플랫폼'='인터넷·게임·엔터'
    '화학·정유·에너지'='소재·화학·에너지'; '철강·비철금속·소재'='소재·화학·에너지'
    '건설·인프라'='건설·인프라·기계'; '전력·기계·인프라'='건설·인프라·기계'
    '물류·운송'='무역·물류·운송'; '상사·무역'='무역·물류·운송'
    '전자·가전'='반도체·전자'; '지주·투자회사'='지주·복합기업'
}
```

### 1-4. 원본 지표 추출 방식

| 지표 | 소스 |
|------|------|
| PER / Forward PER / PBR | 당일 종가 ÷ (EPS/BPS) — 각 종목 페이지의 `dp-share4`/EPS 게이지에서 이미 파싱해둔 값 재사용 |
| 배당수익률 | 배당 게이지 note에서 DPS 직접 파싱(아래 별도 절 참고, 2026-08-27 전면 재작성) |
| ROE / EPS 성장률 / 부채비율 | **"2. 기본적 분석 — 공시 원문"의 `사업보고서(연간)` 탭**에서 라벨 매칭으로 직접 파싱 (`Get-DpAnnualBlock`으로 `dpFundAnnual` 블록만 스코프 제한 — `dpFundQuarter`(분기/반기) 블록과 라벨이 동일해서 스코프를 안 좁히면 잘못 매칭될 위험이 있었음) |
| 우선주 | 백분위 모집단에서 **제외**(`name -notmatch '우[A-Z]?$'`) — 우선주는 밸류에이션 성격이 보통주와 달라 왜곡 방지. 2026-08-27: 이 제외가 `$industryStats`(업종 평균 PER/PBR 비교 문구용 median)에는 빠져있던 버그를 발견해 동일 기준으로 통일함(예: 삼성전자/삼성전자우가 같은 업종 median 풀에 둘 다 잡혀있던 사례) |

ROE/EPS성장률/부채비율 계산식:
```
ROE = 지배주주 순이익 ÷ 자본총계 × 100
EPS 성장률 = (최근연도 EPS - 최초연도 EPS) ÷ |최초연도 EPS| × 100   (dp-eps-flow 3개년 추이 카드 이용)
부채비율 = 부채총계 ÷ 자본총계 × 100
```
라벨 변형이 세션마다 제각각이라(11가지 변형 실측) `$script:DpNetIncomeLabels` 등 배열에
전부 등록해 매칭 — 매칭 실패 시 조용히 `$null` 반환(허위 데이터 생성 금지).

#### 배당수익률 파싱 (2026-08-27 전면 재작성)

기존 `Update-DpDividendYield`는 게이지 **wrapper 전체**(`Find-DpGaugeMatch` → 열림 태그부터
닫힘 태그까지)를 정규식으로 통째로 매칭했는데, 배당 게이지 뒤에 "최근 5개년 배당금" 표가
추가된 파일(실측 83/109개)에서 wrapper 매칭이 조용히 실패해 배당수익률이 가격 갱신·vscore
양쪽에서 전부 빠지는 버그가 있었다(실측: OLD 로직 재현 시 109개 중 성공 2개뿐). 수정 내용:

- `Find-DpGaugeRowOnlyMatch` + `Get-DpGaugeRowOnly{V2,V1,Old}Pattern`: wrapper 여는 태그부터
  "행"(gauge-row 또는 gauge-h+track+note) 닫힘까지만 좁게 매칭 — 뒤에 붙은 `dp-insight`·배당표는
  손대지 않고 그대로 보존.
- DPS note 정규식이 `DPS(\([^)]*\))?\s*([\d,]+)원(\([^)]*\))?\s*(?:÷\s*(?:현재가\s*)?[\d,]+원)?\s*(.*)$`로
  확장돼 실측된 변형(`DPS(보통주) N원`, `DPS N원(구주 기준)`, `÷ 현재가 M원`, `DPS 0원`(÷ 있음/없음
  둘 다)) 전부 지원.
- **DPS=0은 결측이 아니라 유효한 0% 관측치**(`status=zero_dividend`)로 반환 — 이전엔
  `DPS<=0`이면 `$null` 반환해 무배당 종목이 배당 15점 결측 처리(→ 나머지로 재분배)되는 바람에
  오히려 불이익을 피하는 왜곡이 있었음.
- 반환값이 `(content, yield, status)` 3-tuple로 바뀜(기존 2-tuple에서 확장) —
  status: `valid` | `zero_dividend` | `parse_error` | `missing`(게이지 자체 없음). "DPS 없이
  순수 서술형 문장"(예: "2년 연속 순손실로 배당보류...")처럼 원천적으로 숫자가 없는 노트는
  `parse_error`로 남고, 이건 파서를 더 고쳐도 해결 안 됨(원본 콘텐츠에 숫자가 없음 — 실측
  16/109건).

### 1-5. 등급 경계 — `Get-DpVscoreGrade`

2026-08-27: 산식이 실제로는 "절대적 저평가/고평가"가 아니라 **업종 내 상대순위(percentile)**일
뿐이라(업종 전체가 비싸도 반드시 상위/하위 종목이 생기고, 비교군이 3개면 사실상 0/50/100의
매우 거친 순위만 나옴) "저평가"라는 절대적 표현을 상대매력 표현으로 교체(임계값은 그대로):

```
score >= 80  → "업종 내 상대매력 최상위"
score >= 70  → "업종 내 상대매력 상위"
score >= 60  → "업종 내 상대매력 중상위"
score >= 40  → "업종 내 중립"
그 외         → "업종 내 상대매력 하위 또는 재무위험"
```
(JS 쪽 동일 로직: `index.html`의 `vscoreGrade()`, tier는 `tier-cheap`(≥60)/`tier-mid`(40~59)/
`tier-expensive`(<40)로 매핑 — tier 이름·경계는 변경 없음, label 텍스트만 교체)

### 1-6. 게시 기준(coverage 게이트) — 2026-08-27 신규

기존엔 "지표 3개 이상 계산되면 100점으로 재정규화해 카드 표시"였는데, 이러면 3개 지표만으로
100점 만점 재분배돼 과대평가되는 사례가 실측됨(예: LG유플러스 88점 = Forward PER/PBR/ROE 3개뿐,
삼성SDI 83점 = PBR/ROE/재무안전성 3개뿐 — 둘 다 배당수익률이 파싱 실패로 빠져있던 사례). 새 게이트
(`Get-DpVscoreResult`):

- **최소 4개 지표**(`$VscoreMinMetricCount`) 이상 관측돼야 함(기존 3개에서 상향).
- 그중 **가치지표(Forward PER 또는 PBR) 1개 이상**, **품질지표(ROE/EPS성장률/재무안전성) 1개
  이상**이 반드시 포함돼야 함(배당수익률만으로는 이 두 카테고리 어느 쪽도 채울 수 없음).
- **coverage**(= observedWeight ÷ eligibleWeight) **75% 이상**(`$VscoreCoverageThreshold`,
  상수로 분리) — eligibleWeight는 금융업 재무안전성 제외 등 "설계상 해당 없음"을 뺀 값, 25%
  이상이 결측 재분배면 표시 점수의 4분의 1 이상이 실측이 아닌 값이라 신뢰도가 낮다고 판단.
- 지표별 status: `valid`(정상 관측) / `zero_dividend`(무배당, 0%도 유효 관측치) /
  `loss`(적자로 Forward PER 산출 불가, 0점 확정이지만 유효 관측치) /
  `designed_not_applicable`(금융업 재무안전성처럼 의도적 제외) / `missing`(결측·파싱실패, 이
  값은 eligibleWeight엔 들어가지만 observedWeight엔 안 들어감).
- 게이트를 통과 못 하면 카드에 숫자 대신 "계산 불가/데이터 부족"과 미달 사유를 표시
  (`Set-DpVscoreUnavailableCard`), `index.html`의 `vscore`는 명시적으로 `null`로 씀(아래 1-7
  참고).

### 1-7. 렌더링 및 홈페이지 동기화

- 종목 페이지: `<!-- dp-vscore:start/end -->` 마커 안에 카드 삽입(`Set-DpVscoreCard`, 게이트
  통과 못 하면 `Set-DpVscoreUnavailableCard`). 두 함수 다 공용 삽입 로직(`Set-DpVscoreBlock`)을
  공유 — 마커 있으면 교체, 없으면(삼성전자처럼 마커 체계 이전에 손으로 넣은 케이스) legacy
  패턴 매칭, 그것도 없으면 3번 섹션 acc-body 앵커 뒤에 신규 삽입.
- 홈페이지: `index.html`의 `const stocks = [...]` 배열 각 항목에 `"vscore": N`(또는 `null`) 필드를
  코드 앵커 기반 정규식으로 동기화.
  **2026-08-27 변경**: 예전엔 "오늘 계산에서 빠진 종목은 이전 값을 그대로 둠"이었는데, 이게
  "이번 실행에서 시도했지만 게시 기준 미달"과 "이번 실행에서 아예 시도 안 함"을 구분 못 해서
  전자의 경우에도 옛 점수가 최신인 것처럼 남는 버그였음(실측: 상세페이지엔 옛 숫자 점수 카드가
  남아있는데 index는 이미 null인 불일치 케이스 등). 이제 `valuationCandidates`에 후보로
  들어간(=이번 실행에서 시도된) 종목은 게이트 통과 여부와 무관하게 **항상** `vscore`를 갱신하고
  (미달이면 명시적 `null`), **후보 자체에 안 들어간**(=신규 상장 직후 등으로 계산을 시도조차
  안 한) 종목만 이전 값을 그대로 둔다. index.html 저장 직전에 상세페이지 카드와 index의 숫자가
  실제로 일치하는지 재파싱해서 비교하는 검증 루프도 추가됨(불일치 시 WARN 로그).
- `data/fundamental_score.json`(2026-08-27 신규): 종목별 `score/grade/coverage/eligible_weight/
  observed_weight/peer_group/peer_count/calculated_at/price_as_of/financial_data_as_of/지표별
  breakdown`을 구조화 저장. 위 카드·index와 동일한 `Get-DpVscoreResult` 결과를 그대로
  직렬화하므로 숫자가 항상 일치. daily 스크립트의 `git add` 목록에도 포함시켜야 함(`data/news`,
  `data/technical_score.json`이 한동안 git add 누락으로 커밋 안 되던 것과 같은 실수를 반복하지
  않기 위해 명시적으로 챙김).

---

## 2. 기술적 분석 — 눌림목매매 기준

> **2026-09-07 전면 개편**: 이전엔 Minervini SEPA/Trend Template(52주 신고가 근접·정배열
> 요구, 추세추종형)이었으나, 눌림목매매(이미 상승한 종목이 건강하게 조정받는 구간을 지지선
> 근처에서 매수) 기준으로 완전히 교체했다. 옛 모듈 `trend_qualification.py`는 삭제되고
> `setup_qualification.py`로 대체됐다. 아래는 새 기준 기준으로 갱신된 내용이다.

**파일**: `technical_score/` 파이썬 패키지 (데이터 수집과 계산이 완전히 분리된 구조)

| 파일 | 역할 |
|------|------|
| `data_collection.py` | OHLCV 수집(디스크 캐시 포함), `FetchResult`/`DataStatus` 정의 |
| `indicators.py` | SMA/RSI(Wilder)/ATR%/52주 고저/조정폭 탐지 + `find_recent_impulse`(임펄스 탐지, 눌림목 전용) |
| `setup_qualification.py` | **눌림목 셋업 적격성(40점)** — 5개 조건 (구 `trend_qualification.py` 대체) |
| `entry_desirability.py` | **진입 타이밍 매력도(60점)** — 6개 하위 항목 |
| `risk_penalty.py` | **위험 감점**(음수) — 4개 항목(+ 수급 연동 시 1개 추가) |
| `breakout_signal.py` | **돌파 신호**(100점 체계와 별도 10점 트랙, 변경 없음) |
| `investor_flow.py` | 네이버 금융 스크래핑 + **수급 점수**(별도 10점 트랙) + 개인단독매수 위험감점(변경 없음) |
| `scoring.py` | 위 항목들을 조합하는 오케스트레이션(`evaluate_technical_score`) |
| `batch.py` | 여러 종목을 배치로 평가(`evaluate_batch`) — 상대강도 백분위는 현재 미사용(하위호환용 파라미터만 유지) |
| `run_daily.py` | kospi10000 전 종목을 평가해 `data/technical_score.json` 저장(예약 실행 진입점) |

### 2-1. 최종 점수 공식

```
raw_total = 셋업적격성 점수(0~40) + 진입타이밍매력도 점수(0~60) + 위험감점(음수)
technical_score = clamp(raw_total, 0, 100)
```
돌파신호(0~10)와 수급점수(0~10)는 **100점 본점수에 포함되지 않는 별도 트랙**으로 함께 표시만 됨.
임펄스(선행 상승) 탐지는 `setup_qualification.evaluate_setup_qualification`에서 한 번만
계산해 `entry_desirability`/`risk_penalty`에 그대로 전달한다(중복 탐지·결과 불일치 방지).

### 2-2. 눌림목 셋업 적격성 — 5개 조건, 합 40점 (`setup_qualification.py`)

먼저 `indicators.find_recent_impulse`로 최근 60거래일 내 확정된 상승 임펄스(스윙저점→
스윙고점)를 찾는다(좌우 5봉 필요 — 최근 5거래일 내 고점은 아직 미확정 취급, 룩어헤드 방지).

1. **선행 상승 확인 (10점)**: 임펄스 상승폭 ≥ 20%
2. **되돌림 비율 10~61.8% (10점)**: (임펄스고점-종가)/임펄스고점×100이 이 구간 안 (최초
   30~61.8%로 설계했으나, 코스피 대형주 30종목 실측 결과 되돌림이 대부분 0~25%대에 머물러
   30% 기준으론 전종목 부적격이 나옴을 확인 → 10%로 하향 조정, 2026-09-07)
3. **지지선 유지 (10점)**: 종가 ≥ 지지선(임펄스 시작가 — 최초 설계는 60일선과의 max였으나
   실측 결과 60일선이 최근 급등을 아직 못 따라가 항상 더 높게 나와 사실상 60일선이
   지지선을 대신해버리는 문제를 발견, 임펄스 시작가만 쓰는 것으로 변경, 2026-09-07)
4. **조정 기간 적정성 (5점)**: 임펄스 고점 이후 경과일 3~20거래일
5. **임펄스 구간 거래량 증가 (5점)**: 임펄스 구간 평균거래량 ≥ 직전 동일 길이 구간의 150%

35점 이상이면 `qualified=true`. 조건 1·2·3(임펄스 존재·되돌림 범위·지지선 유지)이 계산
가능한데 하나라도 미충족이면 `warning: "셋업 부적격"` 플래그.

### 2-3. 진입 타이밍 매력도 — 6개 하위 항목 (`entry_desirability.py`, 합 60점)

| 항목 | 배점 | 요약 산식/구간 |
|------|------|----------------|
| 지지선 이격도 | 12 | (종가/지지선-1)×100 — 0~3%:12, 3~6%:10, 6~10%:6, 10~15%:3, 초과·지지선 아래:0 |
| 되돌림 위치 | 8 | 임펄스 고점 대비 되돌림% — 20~35%:8(이상적), 10~20%/35~45%:5, 45~61.8%:2, 범위 밖:0 |
| 조정중 거래량 감소 | 12 | 조정구간(임펄스 고점 이후) 평균거래량/임펄스구간 평균거래량×100 — 40%이하:12, ~60%:10, ~80%:7, ~100%:3, 초과:0 |
| 변동성 축소 | 10 (4+3+3) | ①최근20일 ATR%<이전20일(4) ②최근10일<최근20일(3) ③최근 조정폭<직전 조정폭(3) — 옛 로직 그대로, 배점만 재조정 |
| RSI 반등 | 10 | RSI(14) 구간별 기본점수(35~45:10 이상적, 30~35:8, 45~55:6, 55~65:3, 30미만·65이상:1) + 보정(30~55구간 전일比 상승:+1/하락:-1), 0~10 클램프 |
| 반전 캔들 신호 | 8 | 당일 종가의 당일 고저 범위 내 위치(0~1) — 0.7이상:8, 0.5이상:5, 0.3이상:2, 미만:0 (정교한 캔들패턴 인식이 아니라 종가 위치로 근사한 단순 지표임을 명시) |

### 2-4. 위험 감점 (`risk_penalty.py`)

| 항목 | 감점 |
|------|------|
| 종가 < 지지선(임펄스 시작가) | -20 |
| 최근10일 내 (전일比 -5%↓ & 거래량이 50일평균 초과)인 날 존재 | -10 |
| 60일선이 22거래일 전보다 낮음(하락 기울기 — 지지선 자체는 아니지만 별도 추세 건강도 신호) | -10 |
| 최근20일 평균 ATR% > 이전20일(변동성 확대) | -5 |
| (investor_flow 연동 시) 개인 단독 매수 지속 | -5 |

옛 SEPA 전용 감점(50일선 이격도 15% 초과, 피벗 돌파 후 재이탈)은 폐기 — 눌림목에서는
지지선에 "가까움"이 오히려 핵심 긍정 신호(2-3의 지지선 이격도)라 이격도를 감점 대상으로
두는 게 모순이고, 피벗 돌파 개념도 SEPA 특유의 것이라 가져올 이유가 없다. 대신 지지선
이탈은 눌림목 실패(=추세 전환 확정) 신호라 SEPA 시절(-15)보다 감점 폭을 키웠다(-20).

### 2-5. 돌파 신호 (별도 10점, `breakout_signal.py`) — 변경 없음

피벗가 = 오늘 제외 최근 20거래일 최고가. ①종가>피벗(4점) ②돌파일 거래량≥50일평균×1.5(4점)
③당일 종가 위치가 당일 고저 범위의 상단 30% 이내(2점).

### 2-6. 배치 백분위 (`batch.py`)

새 눌림목 기준에는 상대강도 백분위를 쓰지 않는다(임펄스/되돌림/지지선은 종목 자체
가격만으로 계산). `batch.py`는 여전히 52주/6개월 백분위를 계산해 `scoring.
evaluate_technical_score`에 넘기지만, 그 함수는 하위호환을 위해 파라미터만 받고 실제로는
쓰지 않는다 — 필요 없어지면 `batch.py` 쪽 계산도 제거할 수 있는 정리 후보(낮은 우선순위).

### 2-7. 등급 (`scoring.py: GRADE_BANDS`)

```
85~100 최상급 눌림목 / 75~84 눌림목 매력 우수 / 65~74 관심 종목
50~64 셋업 양호·타이밍 불리 / 0~49 눌림목 부적격
```
컷 자체(85/75/65/50)는 SEPA 시절과 동일하게 유지 — 등급 라벨 문구만 눌림목에 맞게 교체.

### 2-8. 유동성 게이트

최근 20거래일 평균 거래대금(종가×거래량) < 5억원이면 평가 자체를 제외(`data_status:
"excluded_low_liquidity"`).

### 2-9. 출력 & 렌더링

- `run_daily.py`가 `data/technical_score.json`에 `{종목코드: 평가결과}` 전체 저장(단일 파일,
  홈페이지가 한 번의 fetch로 전 종목을 다룰 수 있도록). JSON 최상위 필드명 `trend_score` →
  `setup_score`로 변경(다른 필드명은 동일).
- 종목 상세 페이지: `js/chart-common.js`의 `initTechnicalScore(code)`가 이 JSON을 fetch해서
  `dp-tscore` 카드 렌더링(1번 아코디언 "기술적 분석" 상단, `dpTscoreBody` 컨테이너).
- update_daily_charts.ps1(PowerShell)과 **완전히 독립된 별도 예약 작업**으로 실행 — 하나가
  실패해도 다른 하나에 영향 없음.

---

## 3. 투자자분석 (개인/외국인/기관)

**이중 구현**이 존재한다 — 목적이 다르다.

### 3-1. 표시 전용 — `update_daily_charts.ps1`

- 네이버 증권 모바일 API(`m.stock.naver.com/api/stock/{code}/trend?pageSize=10`)에서 최근 10일치 수집.
  (기존 `frgn.naver` 페이지는 2026-09-11부터 리다이렉트돼 수집 불가 → 2026-12-22 교체)
- 각 종목 페이지 "1. 기술적 분석" 아코디언 하단에 `<!-- dp-investor-flow:start/end -->` 마커로
  표(날짜/개인/외국인/기관) 삽입. `Get-DpInvestorFlow`, `Build-DpInvestorFlowInner`,
  `Set-DpInvestorFlowSection` 함수.
- 개인 순매매는 API가 주는 실제값을 표시(3-2의 점수 쪽은 기존 기준 유지를 위해 잔차 근사 그대로).
- **점수화되지 않음** — 순수 정보 표시용.

### 3-2. 스코어링용 — `technical_score/investor_flow.py`

- 동일한 네이버 API를 **별도로** 호출(`fetch_investor_flow`, 최근 10일).
- **수급 점수**(0~10, 별도 트랙): 최근 5거래일 (외국인+기관) 순매매 합 ÷ 최근 20일 평균거래량
  × 100 = 수급강도(%) → `_band_for_intensity`로 점수화:
  ```
  ≥15%: 10점(강한 동반 순매수)  ≥5%: 7점(순매수 우위)  ≥-5%: 4점(중립)
  ≥-15%: 2점(순매도 우위)       그 외: 0점(강한 동반 순매도)
  ```
- **개인 단독 매수 경계 신호**(위험감점 -5): 최근 5거래일 중 4일 이상 "개인(근사)만 순매수,
  외국인+기관 합산은 순매도"이면 트리거. (한국 시장에서 개인 단독 순매수는 역신호로 읽히는
  경우가 많다는 통념 + 개인 수치 자체가 근사치라는 두 가지 이유로, 점수에 직접 반영하지 않고
  "경계 신호" 수준의 약한 감점만 적용)
- 외국인·기관은 "스마트머니" 신호로 취급해 점수화, 개인은 점수에 직접 반영하지 않음.

### 3-3. 알려진 중복

두 구현이 동일한 네이버 엔드포인트를 각자 스크래핑한다 — 통합하면 요청 수를 줄일 수 있으나,
현재는 서로 다른 실행 컨텍스트(PowerShell vs Python, 서로 다른 예약 작업)라 우선순위 낮은
리팩터링 후보로만 남겨둠(아래 "알려진 갭" 참고).

---

## 4. 매력도별 보기 — 기술적·기본적·총점 알약뱃지

**파일**: `index.html` (홈페이지)

### 4-1. UI 진입점

`<button class="view-btn" id="scoreViewBtn">매력도별 보기</button>` — 순위별 보기/업종별 보기와
나란히 있는 3번째 탭 버튼.

### 4-2. 정렬 모드 3가지 — `renderScoreView()`

```js
let scoreSortMode = 'total'; // 'fundamental' | 'technical' | 'total'
```
정렬바 버튼 3개(`score-sort-btn`): **기술적 매력순 / 기본적 매력순 / 총점순**. 클릭 시
`scoreSortMode` 갱신 후 재렌더링.

- `fundamental`: `stock.vscore` 내림차순(technical_score.json 불필요 — fetch 지연 최적화로,
  기본적 매력순만 볼 때는 fetch를 미룸)
- `technical`: `technicalScoreData[code].technical_score` 내림차순
- `total`: `vscore + technical_score`(200점 만점) 내림차순
- 각 모드에서 **정렬에 필요한 점수가 없는 종목은 목록에서 제외**(허위 순위 방지), 제외된 개수를
  하단 안내 문구에 표시.

### 4-3. 알약(pill) 뱃지 구조 — `createScoreRow()`

```html
<div class="score-badge-group dual">
  <div class="score-mini {tier}" title="기본적 매력(밸류에이션)">
    <span class="score-mini-l">기본</span><span class="score-mini-v">{vscore}</span>
  </div>
  <div class="score-mini {tier}" title="기술적 매력(Minervini SEPA/Trend Template)">
    <span class="score-mini-l">기술</span><span class="score-mini-v">{technical_score}</span>
  </div>
  <div class="score-mini total" title="총점(기본+기술)">
    <span class="score-mini-l">총점</span><span class="score-mini-v">{total}</span>
  </div>
</div>
```

- tier 클래스로 색상 구분: `tier-cheap`(초록, 상대적 매력 높음) / `tier-mid`(회색) /
  `tier-expensive`(빨강, 매력 낮음).
  - 기본(vscore) tier: `vscoreGrade()` — ≥60 cheap, 40~59 mid, <40 expensive.
  - 기술(technical) tier: `tscoreGradeTier()` — grade 문자열 매핑("최상급 진입 후보"/"기술적
    매력 우수"→cheap, "관심 종목"/"추세 양호·진입 위치 불리"→mid, 그 외→expensive).
  - 총점 뱃지는 tier 없이 항상 accent 색상 고정(`.score-mini.total`).
- CSS: `.score-mini`(46px 최소폭 세로 flex 박스, 배경 `oklch(0.97 0.004 90)`, radius 8px),
  `.score-mini-l`(8.5px 라벨), `.score-mini-v`(14px 굵은 숫자). 모바일 미디어쿼리에서 각각
  8px/12.5px로 축소.

### 4-4. 행/테이블 구조

`score-table-head` + `score-row`(grid-template-areas: `rank name price change score star`,
6컬럼: 순위/종목명/현재가/등락률/점수뱃지그룹/즐겨찾기). 클릭 시 `stock.page`로 이동, 즐겨찾기
별 버튼은 `stopPropagation()`.

### 4-5. 상호작용

- 즐겨찾기만 보기(`favOnlyActive`), 검색어 필터(`matchesSearch`)와 조합 가능(먼저 필터링 후 정렬).
- 페이지네이션(`RANK_PAGE_SIZE = 10`), 정렬 모드 전환 시 1페이지로 리셋.
- `technicalScoreData`는 최초 tab 클릭 시 1회만 fetch해서 메모리 캐시(이후 재방문 시 재요청 없음).

---

## 알려진 갭 / 후속 작업 후보

이 문서를 읽는 세션이 다음 작업을 요청받았을 때 참고할 것 — **아직 구현되지 않은 게 아니라,
이미 있는 걸 개선하는 작업들**이다.

1. **투자자분석 이중 스크래핑 통합**: PowerShell(`update_daily_charts.ps1`)과
   Python(`investor_flow.py`)이 동일 네이버 URL을 독립적으로 스크래핑. 하나로 통합하거나, 최소한
   한쪽 결과를 다른 쪽이 재사용하도록 캐시 공유를 고려할 수 있음(단, 서로 다른 예약 작업/언어라
   난이도 있음 — 우선순위 낮음).
2. **vscore 산출 근거의 페이지 노출 범위**: vscore는 `dpFundAnnual`(사업보고서 연간) 블록만
   읽는다. 반기/분기 실적 갱신 세션(`stocks/*.html`의 `dpFundQuarter` 블록 갱신)은 vscore 계산에
   영향을 주지 않는다 — 이는 의도된 설계(연 1회 재무제표 기준 유지)이지, 버그가 아님. 다만
   반기보고서가 사업보고서를 대체할 시점(다음 사업연도 정기공시)이 되면 자연히 갱신됨. P1 설계안
   ([vscore-p1-design.md](./vscore-p1-design.md) 5번)에서 TTM/분기 갱신 방식을 다룸.
3. **총점(vscore+technical_score) 정규화**: 현재 단순 합산(200점 만점) — "1차 버전"으로 명시된
   의도된 선택. 표준화(z-score) 결합 방식은 [vscore-p1-design.md](./vscore-p1-design.md) 7번에
   설계안으로 정리해둠(이번 P0 작업 범위 밖, 미구현).
4. **(2026-09-07 해결됨) 기술적 분석 기준 전면 교체**: Minervini SEPA/Trend Template →
   눌림목매매 기준. 상세는 위 "2. 기술적 분석 — 눌림목매매 기준" 참고. `trend_qualification.py`
   삭제, `setup_qualification.py`로 대체. JSON 필드명 `trend_score` → `setup_score`.
5. **새 종목 추가 시 vscore/technical_score 최초 계산**: 신규 상장 등으로 `index.html`의
   `stocks[]`에 새 항목이 추가되면, 다음 날 두 예약 작업이 각각 돌 때 자동으로 채워짐(수동 개입
   불필요) — 단, 그 전까지는 `vscore: null` 상태로 "매력도별 보기"에서 제외됨.

## 관련 파일 전체 목록 (빠른 참조)

```
update_daily_charts.ps1              # PowerShell 일일 배치: 캔들/PER/PBR/vscore/투자자매매표 등
technical_score/
  ├─ __init__.py
  ├─ data_collection.py              # OHLCV 수집 + 디스크 캐시
  ├─ indicators.py                   # SMA/RSI/ATR%/52주 고저 + find_recent_impulse(임펄스) 등
  ├─ setup_qualification.py          # 눌림목 셋업 적격성 40점(5조건)
  ├─ entry_desirability.py           # 진입 타이밍 매력도 60점(6항목)
  ├─ risk_penalty.py                 # 위험 감점(4항목 + 수급 연동시 1개)
  ├─ breakout_signal.py              # 돌파 신호 별도 10점
  ├─ investor_flow.py                # 네이버 스크래핑 + 수급점수 별도 10점
  ├─ scoring.py                      # 오케스트레이션(evaluate_technical_score)
  ├─ batch.py                        # 배치 평가 + 상대강도 백분위(evaluate_batch)
  ├─ run_daily.py                    # 실행 진입점 → data/technical_score.json
  └─ tests/                          # 각 모듈별 단위 테스트
data/
  ├─ technical_score.json            # 전종목 통합 기술점수 결과(Python 배치 산출물)
  └─ fundamental_score.json          # 2026-08-27 신규 — vscore 전종목 산출 근거(지표별 status/
                                      #   coverage/weight/percentile 포함), Get-DpVscoreResult 직렬화
js/
  └─ chart-common.js                 # initTechnicalScore() 등 종목 페이지 공통 렌더러
index.html                           # 홈페이지: renderScoreView(), vscoreGrade(), tscoreGradeTier()
stocks/*.html                        # 종목별 상세 페이지(109개) — dp-vscore/dp-tscore/dp-investor-flow 마커
tests/vscore/                        # 2026-08-27 신규 — vscore/배당파서 전용 테스트(라인 번호
  ├─ Import-VscoreFunctions.ps1      #   비의존, 브레이스 매칭으로 update_daily_charts.ps1에서
  ├─ vscore.tests.ps1                #   순수 함수만 추출해 dot-source). 실행:
  ├─ dividend.tests.ps1              #   powershell -ExecutionPolicy Bypass -File tests\vscore\run.ps1
  └─ run.ps1
docs/vscore-p1-design.md             # 2026-08-27 신규 — P1(미구현) 설계안: 가치/품질/성장 분리,
                                      #   업종별 모델, GICS 계층, XBRL, TTM 갱신, 백테스트, z-score 결합
```
