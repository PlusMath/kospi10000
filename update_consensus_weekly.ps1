<#
.SYNOPSIS
  KOSPI Top 100 리포트(stocks/*.html)의 "N. 애널리스트 컨센서스" 아코디언 섹션을
  매주 일부 종목씩 순환하며 실제 증권사 리포트 기준으로 갱신하는 스크립트.

.DESCRIPTION
  - 가격/캔들차트처럼 깨끗한 API가 없는 데이터라서 update_daily_charts.ps1과 달리
    순수 정규식 치환이 아니라, 헤드리스로 실행한 Claude Code 에이전트가 매번
    한경컨센서스/네이버증권 등에서 실제 리포트를 조사해서 다시 작성함.
  - 매주 전체 종목 중 BatchSize개씩 순환(rotation) — 파일 목록 순서대로 커서를
    consensus_rotation_state.json에 저장해두고 다음 실행 때 이어서 진행.
  - 대상 파일: stocks/NNN_CODE.html 중 새 아코디언 템플릿(dp-acc 마커 존재)인 파일만.
    (079_003230.html, 101_004370.html 같은 구형 템플릿 파일은 대상 아님)
  - 에이전트는 로컬 커밋 후 origin main + preview main에 직접 푸시까지 수행
    (2026-08-24부터, update_daily_charts.ps1의 일일 자동 푸시와 동일한 정책 —
    사용자 승인 하에 컨센서스 갱신도 자동 배포 대상에 포함됨).

.PARAMETER DryRun
  실제로 claude를 실행하지 않고, 이번에 대상이 될 배치 파일 목록만 로그로 출력.

.PARAMETER BatchSize
  이번 실행에서 처리할 종목 수 (기본 25).
#>
param(
    [switch]$DryRun,
    [int]$BatchSize = 25
)

$ErrorActionPreference = 'Stop'
$repoRoot   = "C:\Users\h24795\claude\kospi10000"
$stocksDir  = Join-Path $repoRoot "stocks"
$logDir     = Join-Path $repoRoot "logs"
$statePath  = Join-Path $repoRoot "consensus_rotation_state.json"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logFile = Join-Path $logDir ("consensus_update_{0}.log" -f (Get-Date -Format "yyyyMMdd_HHmmss"))

function Log($msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $msg
    [Console]::Out.WriteLine($line)
    Add-Content -Path $logFile -Value $line -Encoding UTF8
}

function Show-Toast($title, $body) {
    try {
        [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
        [Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
        [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
        $appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
        $escTitle = [System.Security.SecurityElement]::Escape($title)
        $escBody  = [System.Security.SecurityElement]::Escape($body)
        $xmlText = "<toast><visual><binding template=`"ToastGeneric`"><text>$escTitle</text><text>$escBody</text></binding></visual></toast>"
        $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
        $xml.LoadXml($xmlText)
        $toast = New-Object Windows.UI.Notifications.ToastNotification $xml
        [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
    } catch {
        Log "toast 알림 실패(무시): $($_.Exception.Message)"
    }
}

Log "=== 주간 컨센서스 갱신 시작 ==="

# ── 1) 대상 파일 목록: NNN_CODE.html 이름 규칙 + 새 아코디언 템플릿(dp-acc 마커)만 ──
$allFiles = Get-ChildItem -Path $stocksDir -Filter "*.html" |
    Where-Object { $_.Name -match '^\d{3}_([0-9A-Za-z]+)\.html$' } |
    Sort-Object Name |
    Where-Object { (Select-String -Path $_.FullName -Pattern 'dp-acc"' -Quiet) }

if ($allFiles.Count -eq 0) { Log "대상 파일 없음 — 종료"; exit 0 }
Log "전체 대상(신 템플릿) 파일: $($allFiles.Count)개"

# ── 2) 순환 상태 로드 ──
$lastIndex = 0
if (Test-Path $statePath) {
    try {
        $state = Get-Content -Raw -Path $statePath | ConvertFrom-Json
        if ($null -ne $state.lastIndex) { $lastIndex = [int]$state.lastIndex }
    } catch { Log "WARN 상태 파일 파싱 실패, 0부터 다시 시작: $($_.Exception.Message)" }
}
if ($lastIndex -ge $allFiles.Count) { $lastIndex = 0 }

# ── 3) 이번 배치 계산 (파일 개수를 넘어가면 처음부터 이어붙임) ──
$batch = New-Object System.Collections.Generic.List[string]
for ($i = 0; $i -lt [Math]::Min($BatchSize, $allFiles.Count); $i++) {
    $idx = ($lastIndex + $i) % $allFiles.Count
    $batch.Add("stocks/$($allFiles[$idx].Name)")
}
$nextIndex = ($lastIndex + $batch.Count) % $allFiles.Count

Log "이번 배치 (커서 $lastIndex 부터 $($batch.Count)개):"
$batch | ForEach-Object { Log "  $_" }

if ($DryRun) {
    Log "(DryRun 모드 — claude 미실행, 상태 파일 미갱신)"
    exit 0
}

# ── 4) 브랜치 정리 ──
Push-Location $repoRoot
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
git checkout detail-page-preview 2>&1 | ForEach-Object { Log "git: $_" }
$checkoutExit = $LASTEXITCODE
$pullExit = 0
if ($checkoutExit -eq 0) {
    git pull --no-rebase origin main 2>&1 | ForEach-Object { Log "git: $_" }
    $pullExit = $LASTEXITCODE
}
# 2026-10-15: checkout/pull 실패나 병합 충돌 상태로 아래 claude(편집·커밋·푸시)를 실행하지 않도록 중단
$conflicted = @(git diff --name-only --diff-filter=U 2>&1 | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] -and "$_" -notmatch '^(warning|hint):' -and "$_".Trim() })
$ErrorActionPreference = $prevEap
if ($checkoutExit -ne 0 -or $pullExit -ne 0 -or $conflicted.Count -gt 0) {
    if ($conflicted.Count -gt 0) { git merge --abort 2>&1 | ForEach-Object { Log "git: $_" } }
    Log "FAIL 브랜치 정리 실패(checkout exit $checkoutExit, pull exit $pullExit, 충돌 $($conflicted -join ', ')) — 이번 회차 중단"
    Pop-Location
    exit 1
}
Pop-Location

# ── 5) 헤드리스 Claude Code 프롬프트 구성 (single-quoted here-string + 치환: 백틱/달러 기호가 많은
#       마크다운·HTML 예시가 포함돼 있어 이중따옴표 here-string의 보간/이스케이프 처리를 피하기 위함) ──
$batchListText = ($batch | ForEach-Object { "- $_" }) -join "`n"

$promptTemplate = @'
너는 kospi10000 정적 사이트(저장소: C:\Users\h24795\claude\kospi10000, 현재 detail-page-preview 브랜치)의
종목 상세 리포트 파일들에서 "N. 애널리스트 컨센서스" 아코디언 섹션만 실제 증권사 리포트 기준으로 다시 조사해서
갱신하는 주간 루틴이다. 이 저장소를 처음 보는 상태이므로 아래 설명을 정확히 따를 것.

## 이번에 처리할 파일 목록 (총 %%BATCH_COUNT%%개, 반드시 이 순서/전체를 처리)
%%BATCH_LIST%%

## 각 파일의 구조
각 파일은 `<div class="dp-acc" id="dpAcc-consensus">` 블록 안에 다음 구조를 가진다 (없는 파일도 있음 — 커버리지가
얕아서 원래 생략된 경우):
```
<div class="dp-acc" id="dpAcc-consensus">
  <button class="dp-acc-h" onclick="dpToggle('consensus')"><span>N. 애널리스트 컨센서스</span><span class="dp-acc-chev">▾</span></button>
  <div class="dp-acc-body">
    <table>
      <thead><tr>
        <th class="dp-cons-th">증권사</th>
        <th class="dp-cons-th" style="text-align:right;">목표주가</th>
        <th class="dp-cons-th" style="text-align:center;">의견</th>
        <th class="dp-cons-th" style="text-align:right;">작성일</th>
      </tr></thead>
      <tbody>
        <tr><td class="dp-cons-td"><a href="실제 리포트/기사 URL" target="_blank" rel="noopener">증권사명</a></td><td class="dp-cons-td" style="text-align:right;font-weight:700;">NNN,NNN원</td><td class="dp-cons-td" style="text-align:center;"><span class="dp-cons-badge">매수</span></td><td class="dp-cons-td" style="text-align:right;color:var(--dp-text4);">YY.MM.DD</td></tr>
        ... (증권사 수만큼 반복 — 증권사명은 항상 <a href="..."> 로 감싸야 함, 예시 아님, 실제 규칙)
      </tbody>
    </table>
    <div class="dp-cons-summary">
      <div><span style="color:var(--dp-text3);">평균 목표주가</span> <strong>NNN,NNN원</strong></div>
      <div><span style="color:var(--dp-text3);">현재가 대비</span> <strong style="color:var(--dp-up);">+NN.N%</strong></div>
    </div>
  </div>
</div>
```
`stocks/001_005930.html`(삼성전자)을 열어서 정확한 형태를 참고할 것. 이 섹션의 `SECTION_IDS` 참조는 파일 하단
`<script>`의 `const SECTION_IDS = ['tech','fund','valuation','timeline','thesis','consensus'];` 배열에 있다
(컨센서스 섹션이 없는 파일은 이 배열에 'consensus'가 빠져 있음).

## 자료 조사 우선순위 (반드시 이 순서로, 절대 지어내지 말 것)
1. **한경컨센서스 (hkconsensus.hankyung.com)** — 종목명/코드로 검색해서 실제 리포트의 증권사명·목표주가·투자의견·
   발행일을 확인. 리포트 상세 페이지 URL을 링크로 사용.
2. **네이버증권 종목분석 탭** (`https://finance.naver.com/item/main.naver?code=CODE` 의 "투자의견"/"리포트" 섹션)
   — 1번에서 못 찾은 리포트나 교차 확인용. 리포트 링크가 있으면 그 URL을 사용.
3. **집계 서비스(Investing.com, FnGuide 등)** — 위 두 곳에서 개별 리포트를 3개 미만 찾았을 때만 보조로 사용.
   이 경우 개별 증권사 행을 지어내지 말고, "컨센서스 평균/최고/최저" 같은 집계 행으로 표시하고 그 집계 페이지로
   링크할 것 (`stocks/004_005935.html`의 삼성전자우 컨센서스 섹션이 이 패턴의 예시).

## 절대 규칙
- **모든 행의 증권사명(또는 집계 항목명)은 반드시 `<a href="실제 URL" target="_blank" rel="noopener">이름</a>`로
  감싼다. 하이퍼링크 없는 행은 절대 작성/유지하지 말 것.** 이건 부가 옵션이 아니라 이 섹션을 쓰는 이유 자체다 —
  링크 없이 숫자만 있는 행을 쓸 바엔 차라리 그 행을 빼라. 파일을 저장하기 직전 `grep -c '<a href' <파일>`로
  이번에 작성한 행 수만큼 `<a href`가 실제로 들어갔는지 반드시 확인할 것.
- 증권사명, 목표주가, 투자의견, 날짜 중 **하나라도 실제로 확인하지 못했다면 그 행 전체를 만들지 말 것**.
  날짜를 정확히 못 찾겠으면 "26.07 리포트"처럼 월 단위로만 표기하거나, 아예 그 리포트는 포함하지 말 것.
  절대로 정확한 날짜/가격/증권사명을 추측해서 채우지 말 것.
- 최신 리포트가 없거나(6개월 이상 지난 리포트뿐이거나) 종목 자체에 대한 커버리지가 거의 없으면, 억지로 채우지
  말고 그 파일은 "SKIP: 사유"로 보고하고 넘어갈 것. 기존 섹션이 이미 있었다면 건드리지 말고 그대로 둘 것
  (더 나쁜 정보로 덮어쓰지 말 것).
- 이 섹션(`dpAcc-consensus` 블록 및 필요시 `SECTION_IDS` 배열 안의 'consensus' 항목) **외의 다른 어떤 내용도
  수정하지 말 것** — 캔들 데이터, 재무 수치, 기술적분석, 투자포인트, CSS, JS 함수 등 전부 그대로 둘 것.
- 파일 하나를 완전히 끝내고(검증까지) 다음 파일로 넘어갈 것. 작업 중 중단되더라도 반쪽 상태로 저장하지 말 것 —
  못 끝냈으면 그 파일은 아예 건드리지 않은 상태로 남겨둘 것.

## 파일별 검증 (수정 직후 매번)
- 이번에 작성/수정한 모든 `dp-cons-td` 행에 `<a href` 하이퍼링크가 실제로 들어갔는지 `grep`으로 확인. 하나라도
  빠졌으면 그 파일을 다시 고칠 것 — 이 확인을 건너뛰고 다음 파일로 넘어가지 말 것.
- `<div`/`</div>` 개수가 수정 전후로 "추가한 행 수 × 그 행 안의 div 개수"만큼만 차이 나는지 확인 (즉 의도한 부분
  외에는 balance가 깨지지 않았는지).
- `<script`/`</script>` 개수는 여전히 2/2.
- 수정한 부분 외의 다른 섹션(기술적분석/기본적분석/투자지표/시계열이벤트/투자포인트)이 한 글자도 안 바뀌었는지
  `git diff`로 확인.

## 완료 후
1. 이번에 실제로 수정한 파일들만 `git add`.
2. 커밋 메시지 예: "애널리스트 컨센서스 주간 갱신 (YYYY-MM-DD, N개 종목)" — 어떤 종목을 갱신했는지 본문에 나열.
3. `git push origin detail-page-preview:main` 그리고 `git push preview detail-page-preview:main` 둘 다 실행
   (사용자가 2026-08-24 명시적으로 승인한 정책 — update_daily_charts.ps1의 일일 자동 푸시와 동일).
   **주의**: `git push origin detail-page-preview`처럼 브랜치명만 쓰는 plain push는 절대 하지 말 것 —
   그 이름의 원격 브랜치는 삭제된 상태라 그렇게 하면 옛날 브랜치가 다시 생겨버림. 반드시 `:main` refspec 사용.
4. 마지막에 짧은 요약 보고: 몇 개 갱신했는지, 스킵한 파일과 사유, 사용한 출처 URL 목록.
'@

$prompt = $promptTemplate.Replace('%%BATCH_COUNT%%', [string]$batch.Count).Replace('%%BATCH_LIST%%', $batchListText)

$promptFile = Join-Path $logDir ("consensus_prompt_{0}.txt" -f (Get-Date -Format "yyyyMMdd_HHmmss"))
[System.IO.File]::WriteAllText($promptFile, $prompt, (New-Object System.Text.UTF8Encoding($false)))
Log "프롬프트 저장: $promptFile"

# ── 6) 헤드리스 Claude Code 실행 ──
$allowedTools = @(
    'WebSearch', 'WebFetch', 'Read', 'Edit', 'Grep', 'Glob',
    'Bash(git status*)', 'Bash(git add*)', 'Bash(git commit*)', 'Bash(git push*)',
    'Bash(git pull*)', 'Bash(git diff*)', 'Bash(git log*)', 'Bash(git branch*)',
    'Bash(git checkout*)', 'Bash(grep*)', 'Bash(date*)'
)

Log "claude 헤드리스 실행 시작 (예산 상한 25달러, 최대 4시간)"
Push-Location $repoRoot
try {
    $claudeOutFile = Join-Path $logDir ("consensus_claude_output_{0}.log" -f (Get-Date -Format "yyyyMMdd_HHmmss"))
    # 프롬프트를 CLI 인자로 넘기면 Windows 프로세스 인자 인코딩(코드페이지) 변환 과정에서
    # 한글이 깨짐 — stdin 파이프로 넘기면 UTF-8이 그대로 보존됨 (직접 테스트로 확인).
    # 2026-10-15: PS 5.1의 기본 $OutputEncoding(ASCII)이면 stdin으로 넘긴 한글이 ?로 깨짐 — UTF-8(BOM 없음)로 고정
    $OutputEncoding = New-Object System.Text.UTF8Encoding $false
    Get-Content -Raw -Path $promptFile -Encoding UTF8 | & claude -p `
        --permission-mode bypassPermissions `
        --allowedTools $allowedTools `
        --max-budget-usd 25 `
        --output-format text 2>&1 | Tee-Object -FilePath $claudeOutFile | ForEach-Object { Log "claude: $_" }
    $claudeExit = $LASTEXITCODE
    Log "claude 종료 코드: $claudeExit"
} catch {
    Log "FAIL claude 실행 중 예외: $($_.Exception.Message)"
    $claudeExit = 1
} finally {
    Pop-Location
}

# ── 7) 순환 상태 갱신 ──
# claude가 정상 종료(exit 0)했을 때만 커서를 전진시킴. 세션 리미트 등으로 도중에 죽으면
# (exit != 0) 이번 배치를 거의 못 건드렸을 가능성이 높으므로 커서를 그대로 둬서 다음 주에
# 같은 배치를 다시 시도하게 함 — 예전엔 무조건 전진시켜서 리미트로 죽은 배치가 통째로
# 스킵되는 문제가 있었음(2026-08-09 발견, 026~050 배치가 이렇게 스킵될 뻔함).
if ($claudeExit -eq 0) {
    $newState = @{ lastIndex = $nextIndex; lastRunUtc = (Get-Date).ToUniversalTime().ToString("o") } | ConvertTo-Json
    [System.IO.File]::WriteAllText($statePath, $newState, (New-Object System.Text.UTF8Encoding($false)))
    Log "순환 커서 갱신: $lastIndex -> $nextIndex (전체 $($allFiles.Count)개 중)"
} else {
    Log "claude 비정상 종료(exit $claudeExit) — 순환 커서 유지 ($lastIndex), 다음 주에 같은 배치 재시도"
}

$today = Get-Date -Format "yyyy-MM-dd HH:mm"
if ($claudeExit -eq 0) {
    Show-Toast "KOSPI 컨센서스 주간 갱신 완료" "$($batch.Count)개 종목 배치 처리 완료 ($today) — 로그: $logFile"
} else {
    Show-Toast "KOSPI 컨센서스 주간 갱신 — 확인 필요" "claude 종료 코드 $claudeExit ($today) — 로그: $logFile"
}
Log "=== 주간 컨센서스 갱신 종료 ==="
