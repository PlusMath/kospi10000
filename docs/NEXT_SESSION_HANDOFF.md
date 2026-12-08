# kospi10000 — 세션 인계 노트 (작성: 2026-08-20)

> 이 문서는 이번 세션에서 한 작업과 다음 세션이 알아야 할 상태를 정리한 것이다.
> **작성 시점 스냅샷**이므로, 아래 내용을 근거로 뭔가 실행하기 전에 실제 파일/git 상태를
> 다시 확인할 것 (특히 "현재 git 상태" 섹션 — 시간이 지나면 자동화 작업이 계속 커밋을 쌓는다).

## 기본 정보

- 저장소: `C:\Users\h24795\claude\kospi10000`
- 작업 브랜치: `detail-page-preview`
- 리모트: `origin` = PlusMath/kospi10000, `preview` = PlusMath/kospi10000_preview (GitHub Pages)
- **⚠️ 2026-08-21 변경**: `origin/detail-page-preview` 원격 브랜치는 preview 레포로 역할이
  넘어가 **삭제됨**. 로컬 브랜치 이름은 `detail-page-preview`로 그대로 유지하되(사용자 선택),
  더 이상 `git push origin detail-page-preview`로 푸시하지 않음(대상이 없어 에러).
- **푸시 루틴**: 커밋 후 `git push origin detail-page-preview:main && git push preview detail-page-preview:main`
  두 곳 다 푸시(둘 다 각 레포의 `main`으로 감). 세션이 만든 커밋을 `origin/main`(프로덕션)으로
  푸시하는 건 **사용자의 명시적 승인 없이는 절대 하지 않음** — 단, `update_daily_charts.ps1`의
  매일 자동 갱신 푸시(아래 "자동화 파이프라인" 참고)는 예외로 이미 승인된 것이니 건드리지 말 것.
- 빌드 확인: `gh api repos/PlusMath/kospi10000_preview/pages/builds/latest` 로 `"status":"built"`
  될 때까지 폴링 (보통 30~90초).
- 문법 검증: 수정한 파일마다 `<div`/`</div>` 개수 일치 확인(간단 grep) +
  `C:\Users\h24795\AppData\Local\Temp\claude\...\scratchpad\check_stock_syntax.ps1 -path <file>`
  (div/script/style/button/table/tr/td 태그 균형 + script 블록 중괄호/괄호 균형까지 검사).
  스크래치패드 경로는 세션마다 랜덤 UUID라 매번 바뀜 — 없으면 새로 만들면 됨(내용은 이 문서
  하단 "재사용 스크립트" 참고).

## ⚠️ 현재 git 상태 (2026-08-20 시점, 다음 세션에서 재확인 필수)

```
git rev-list --left-right --count origin/detail-page-preview...detail-page-preview
→ 0  1   (로컬이 origin보다 1커밋 앞섬, 아직 미푸시)
```

- 로컬에 `db0d7f7 일일 차트 데이터 자동 갱신 (2026-08-20, 107개 종목)` 커밋이 있는데
  **origin/preview 어디에도 푸시 안 된 상태**. 이건 Windows 작업 스케줄러가 매일 17:00에
  자동 실행하는 `update_daily_charts.ps1`이 로컬에서 알아서 커밋까지 하는 것 — 하지만
  **푸시는 자동화 안 되어 있어서 세션이 직접 눌러줘야 함**. 다음 세션 시작하면 먼저
  `git log --oneline -5`로 이 커밋이 여전히 안 올라간 상태인지 확인하고, 별문제 없으면
  (즉 사용자가 이 자동 갱신 자체를 원치 않는 게 아니라면) 푸시해주는 게 맞음.
- 그 위에 `data/news/*.json` 등 약 90여 개 파일이 **미커밋 상태(M)**로 떠 있을 수 있음 —
  이것도 자동화가 두 번째 실행되며 남긴 흔적일 가능성이 높음(뉴스 갱신은 하루에 여러 번 돌 수
  있음). 이 변경들은 내가 만든 게 아니라 자동화 산출물이므로, 커밋하고 싶으면
  "일일 데이터 자동 갱신" 스타일로 묶어서 커밋하면 되고, 굳이 급하지 않으면 다음 자동 실행이
  덮어쓸 것이므로 그대로 둬도 무방.
- `add_back_nav.ps1` / `backfill_shares_outstanding.ps1` / `update_consensus_weekly.ps1` /
  `sharesOut.json` / `consensus_rotation_state.json` / `docs/` 등은 **untracked**(`??`) 상태.
  이건 내가 이번 세션에서 만든 게 아니라 이미 존재하던 별도 자동화 인프라로 보임(아래
  "예약 작업" 섹션 참고) — `.gitignore`에 안 걸려 있어서 계속 untracked로 뜨는 것뿐, 문제는
  아님. 임의로 지우지 말 것.

## 이번 세션에서 완료한 작업

### 1. 배당금 5개년 내역 — 시가총액 1~100위 전체 완료

각 종목 상세페이지 "배당수익률" 탭에 investing.com 배당 내역(및 필요시 각사 IR 공시)을 확인해
5개년(2021~2025) 배당금 표를 추가. 페이지에 이미 있는 DPS 서술과 반드시 교차검증 후 삽입.
배치별로 나눠서 커밋(커밋 로그에서 "배당금 내역 추가"로 검색하면 전부 나옴). 방법론:

- 결산연도 기준으로 귀속(중간배당은 그 해, 결산배당이 익년 2~4월 지급되면 전년도로 귀속).
- investing.com 수치가 소수점 이상한 값(액면분할 등으로 왜곡)이면 **절대 그대로 쓰지 않고**
  회사 IR 페이지나 언론보도로 재확인, 그래도 못 미더우면 그 종목은 스킵(표 자체를 안 넣음).
- 무배당 종목(배당수익률 0%)은 애초에 대상에서 제외.
- 삽입 위치: `data-metric="div"` 게이지 블록 안, `.dp-gauge-row`(신형) 또는 `.dp-gauge-note`
  (구형, `.dp-gauge-h` 구조) 바로 다음. 아래 "종목 페이지 구조 참고" 섹션에 정확한 예시 있음.

**스킵한 종목**(무배당이거나 데이터 신뢰 불가):
SK스퀘어·LG에너지솔루션·두산에너빌리티·SK바이오팜·한화솔루션·LG디스플레이·카카오페이·
엘앤에프·삼성바이오로직스·삼성SDI·한화오션·삼성중공업(무배당),
미래에셋증권·가온전선(소스 간 수치 불일치로 신뢰 불가),
현대차·HD현대중공업·LS ELECTRIC(배당 이력 자체가 신뢰 불가/스케일 불일치),
대한전선·대우건설·삼성에피스홀딩스(무배당).

**미완료**: `107_192650.html`(순위표상 100위 밖, 파일명 번호가 101 다음 107로 건너뜀)은
아직 배당금 5개년 표가 없음. 배당주인지부터 확인 후 필요하면 같은 방식으로 추가.
101위~106위에 해당하는 별도 파일은 없음(파일 번호 체계가 100 → 101 → 107로 건너뜀,
101/079_003230.html은 dp-gauge/dp-metric-nav 구조 자체가 달라 애초에 이 작업 전체에서 제외
대상 — 065_0126Z0.html은 반대로 구조는 정상이라 포함 대상).

### 2. 투자지표 각 탭에 정성적 "해석" 문장 — 104개 종목 전체 완료

삼성전자(001_005930.html)에서 손으로 먼저 검증한 `.dp-insight`("해석") 박스 패턴을 나머지
전 종목(104개)으로 자동 확대. 스크립트: 스크래치패드의 `add_insight_text.py`(아래 "재사용
스크립트" 섹션에 전체 소스 있음) — 각 게이지의 tier(low/mid/high, 이미 게이트 자동화가
계산해둔 값) + 동일업종 명칭(페이지 내 `dp-peercmp-h` 문구에서 추출)을 조합해 지표별
(PER·Forward PER·PBR·배당수익률·HC 대비·ROE·EPS 성장률·재무안정성) 템플릿 문장을 매칭.
**구체적 숫자 없이 정성적 서술만** — 매일 자동 갱신되는 수치와 무관하게 계속 유효하도록 함
(사용자가 명시적으로 요구한 제약).

### 3. PER 산정불가 종목 처리 개선

- LG에너지솔루션(006)·LG화학(033)·하이브(075) — 적자로 PER/Forward PER 자체가 nav에서
  통째로 빠져있던 3개 종목에 "산정불가" 값 + 사유를 담은 탭을 새로 추가(이미 다른 종목
  017/043/087/090/094/107에 적용돼 있던 패턴을 그대로 따름).
- **부수 발견 버그 수정**: 위 기존 6개 종목 중 7개 파일, 9곳에서 "해석" 자동화(작업 2번)가
  "산정불가"/N/A 게이지에도 마치 실제 배수가 있는 것처럼("낮은 편", "프리미엄" 등) 숫자 기반
  해석 문장을 잘못 생성해놓은 걸 발견해서 전부 적자/산출불가 상황에 맞는 문장으로 교체.

## 다음 세션에서 이어갈 수 있는 작업 후보

1. **107_192650.html 배당금 확인 + 필요시 추가** (위 참고, 작은 작업).
2. **밸류에이션 매력도(vscore) 시스템**: ⚠️ **이미 구현되어 있음.** 처음부터 새로 만들려고
   하지 말 것 — `docs/attractiveness-scoring-spec.md`(이 폴더에 같이 있음)가 현재 구현
   아키텍처를 상세히 정리해둔 레퍼런스 문서다. 그 문서의 "알려진 갭 / 후속 작업 후보" 절에
   우선순위 낮은 개선 후보 5가지가 이미 정리돼 있으니, 이 영역 작업 요청이 오면 그 문서부터
   읽을 것.
   - **참고**: `C:\Users\h24795\.claude\plans\wiggly-growing-parnas.md`에 이전 세션에서 짠
     "9개 섹터 재그룹화 + 별도 Python 스크립트(update_vscore.py)" 계획 파일이 남아있는데,
     실제로 구현된 시스템(`update_daily_charts.ps1`에 인라인, 기존 ~22개 업종 그대로 쓰되
     표본 부족한 몇 개만 병합)과 설계가 다르다. **그 계획 파일은 사실상 폐기된 초안으로 보고
     따르지 말 것** — `docs/attractiveness-scoring-spec.md`가 실제 최신 상태를 반영한 문서임.
3. **해석 문장 품질 개선**: 지금은 tier(low/mid/high) + 업종명만 반영한 템플릿 기반이라
   삼성전자(수동 작성)만큼 종목별로 정교하지는 않음. 사용자가 특정 종목/지표를 짚어서
   "이 해석 이상하다"고 하면 개별 수정하면 됨. 전면 재작성은 요청 없이 먼저 벌이지 말 것
   (104개 종목 재작업은 큰 작업임).
4. **PER/FPE 산정불가 잔여 케이스 재점검**: 이번에 007660 등 파일들도 확인했지만, 매일
   자동 갱신(가격/실적) 특성상 새로 적자 전환하거나 반대로 흑자 전환하는 종목이 계속 생길 수
   있음. `grep -l "산정불가\|N/A" stocks/*.html`로 주기적으로 스캔해서 (a) 탭이 숨겨진 채
   방치된 케이스, (b) 산정불가인데 해석 문장이 숫자 기반으로 잘못 붙은 케이스를 점검할 가치
   있음.

## 종목 페이지 구조 참고 (배당표/해석박스 삽입할 때)

두 가지 게이지 마크업이 혼재한다 — 어느 쪽인지 먼저 확인하고 맞는 삽입 지점을 쓸 것.

**신형** (`.dp-gauge-row` 사용):
```html
<div class="dp-gauge dp-metric-detail" data-metric="div">
  <div class="dp-gauge-row">
    ...(지표명/값/막대)...
  </div>
  <!-- ← 여기(.dp-gauge-row 닫힌 직후)에 .dp-insight("해석") 삽입 -->
  <!-- ← 그다음에 5개년 배당표 wrapper 삽입 (있다면) -->
</div>
```

**구형** (`.dp-gauge-h` 사용, `dp-gauge-note`가 마지막 요소):
```html
<div class="dp-gauge dp-metric-detail" data-metric="div">
  <div class="dp-gauge-h">...</div>
  <div class="dp-gauge-track">...</div>
  <div class="dp-gauge-note">...</div>
  <!-- ← 여기(.dp-gauge-note 닫힌 직후)에 삽입 -->
</div>
```

해석 박스 템플릿:
```html
<div class="dp-insight" style="margin-top:12px;">
  <div class="dp-insight-t">해석</div>
  <div class="dp-insight-b">{정성적 문장, 숫자 없이}</div>
</div>
```

배당표 템플릿:
```html
<div style="margin-top:14px;">
  <div class="dp-metrics-right-h" style="margin-bottom:6px;">최근 5개년 배당금 (보통주, ...)</div>
  <table style="width:100%;border-collapse:collapse;">
    <thead><tr><th class="dp-cons-th">연도</th><th class="dp-cons-th" style="text-align:right;">주당 배당금(DPS)</th></tr></thead>
    <tbody>
      <tr><td class="dp-cons-td">2021</td><td class="dp-cons-td" style="text-align:right;font-weight:700;">N원</td></tr>
      ...
    </tbody>
  </table>
  <div style="font-size:10.5px;color:var(--dp-text4);margin-top:6px;">출처 및 교차검증 근거</div>
</div>
```

PER/Forward PER 산정불가 탭(구형 스타일로 통일돼 있음):
```html
<div class="dp-gauge dp-metric-detail" data-metric="per">
  <div class="dp-gauge-h"><span>PER</span><span>산정불가</span></div>
  <div class="dp-gauge-track"><div class="dp-gauge-fill" style="width:0%;"></div></div>
  <div class="dp-gauge-note">{적자 사유}.</div>
  <div class="dp-insight" style="margin-top:12px;">
    <div class="dp-insight-t">해석</div>
    <div class="dp-insight-b">적자로 인해 PER 산출이 불가능한 상태로, 이 지표만으로는 밸류에이션을 판단하기 어려움. 흑자전환 시점과 이후의 Forward PER 추이를 함께 살펴볼 필요가 있음.</div>
  </div>
</div>
```

동일업종 섹터명은 페이지 어딘가의 `dp-peercmp-h">동일업종 PER 비교 (섹터명` 패턴에서 추출
가능(grep으로 확인).

## 자동화 파이프라인 (Windows 작업 스케줄러)

| 작업 이름 | 주기 | 실행 스크립트 | 하는 일 |
|---|---|---|---|
| `KOSPI10000_DailyChartUpdate` | 매일 16:00 (2026-08-24부터, 기존 17:00에서 변경) | `update_daily_charts.ps1` | 캔들/PER/PBR/Forward PER/배당수익률/ROE/EPS성장률/부채비율 재계산, vscore 카드, 투자자매매동향 표(네이버 스크래핑), 뉴스 자동 수집(네이버뉴스 API, 언론사 체급 스코어링), **완료 후 로컬 git commit + `origin`/`preview` main으로 자동 push까지 실행**(2026-08-21부터, 사용자 승인된 예외 — 세션이 만든 다른 커밋까지 이 관례를 확장하지 말 것) |
| `KOSPI10000_TechnicalScoreDaily` | 매일 (별도) | `technical_score/run_daily.py` | 눌림목매매 기준(2026-09-07 개편, 구 Minervini SEPA/Trend Template) 기술점수, `data/technical_score.json`에 저장 |
| `KOSPI10000_WeeklyConsensusUpdate` | 매주 | `update_consensus_weekly.ps1` | 애널리스트 컨센서스 섹션을 종목 일부씩 순환 갱신 (`consensus_rotation_state.json`에 순환 위치 저장) |

**⚠️ 2026-08-21 추가 수정**: `origin/detail-page-preview` 브랜치 삭제로 로컬 브랜치의 upstream
추적이 끊기면서, `update_daily_charts.ps1`이 커밋 전에 실행하던 인자 없는 `git pull --no-rebase`가
"no tracking information" 에러로 깨지는 걸 확인·수정함 → `git pull --no-rebase origin main`으로
명시. 혹시 또 브랜치 구조를 바꾸면 이 pull 대상도 같이 재점검할 것.

확인 명령: `Get-ScheduledTask | Where-Object { $_.TaskName -like "*KOSPI10000*" }` /
`Get-ScheduledTaskInfo -TaskName "<이름>"`로 LastRunTime/LastTaskResult/NextRunTime 확인 가능.

## 재사용 스크립트 (스크래치패드에 있던 것, 세션 리셋되면 사라짐 — 필요하면 재생성)

- `add_insight_text.py`: 전 종목에 "해석" 박스 자동 삽입한 스크립트. 멱등성 있음(이미 있으면
  스킵). 새 종목이 추가되거나 특정 종목만 재실행하고 싶으면 이 스크립트 로직 참고해서
  재작성하면 됨 — 핵심은 (1) `data-metric="X"` 블록을 balanced-div 매칭으로 찾고,
  (2) 신형/구형 구조 판별, (3) tier 클래스(`tier-low/mid/high`) 또는 width%로 티어 추정,
  (4) 지표별 템플릿 뱅크에서 해시 기반으로 문장 선택(같은 종목 내 다양성 확보).
- `check_stock_syntax.ps1`: div/script/style/button/table/tr/td 태그 균형 + script 블록
  중괄호/괄호 균형 검사. `-path <파일>` 인자로 개별 파일 검사.
- `metric_tabs_rollout.py`: 예전 세션에서 투자지표 섹션을 가로 탭 바 구조로 개편할 때 쓴
  스크립트(이미 전종목 적용 완료, 참고용으로만 남겨둠).
