<#
.SYNOPSIS
  index.html의 stocks 배열에 있는 모든 종목코드에 대해 Naver Finance에서
  상장주식수(발행주식수)를 1회 수집하여 sharesOut.json으로 저장하고,
  index.html의 각 stocks 항목에 "sharesOut": N 필드를 삽입한다.

.DESCRIPTION
  예약 작업이 아닌 1회성 수동 실행 스크립트. 액면분할 등으로 재수집이
  필요할 때만 다시 실행한다. 부분 실패 시 sharesOut.json을 보존하므로
  재실행 시 이미 수집된 코드는 건너뛴다(캐시).
#>
param(
    [switch]$SkipFetch  # 이미 있는 sharesOut.json으로 index.html 삽입만 재실행하고 싶을 때
)

$ErrorActionPreference = 'Stop'
$repoRoot = "C:\Users\h24795\claude\kospi10000"
$indexPath = Join-Path $repoRoot "index.html"
$jsonPath = Join-Path $repoRoot "sharesOut.json"
$ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

function Log($msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $msg
    [Console]::Out.WriteLine($line)
}

# ── 1) index.html에서 종목코드 목록 추출 ──
$indexRaw = [System.IO.File]::ReadAllText($indexPath, [System.Text.Encoding]::UTF8)
$codePattern = '"rank":\s*\d+,\s*"name":\s*"([^"]+)",\s*"code":\s*"([^"]+)"'
$codeMatches = [regex]::Matches($indexRaw, $codePattern)
$codes = $codeMatches | ForEach-Object { $_.Groups[2].Value } | Sort-Object -Unique
Log "index.html에서 종목코드 $($codes.Count)개 추출"

# ── 2) 기존 결과 로드 (캐시) ──
$results = @{}
if (Test-Path $jsonPath) {
    $existing = Get-Content $jsonPath -Raw | ConvertFrom-Json
    $existing.PSObject.Properties | ForEach-Object { $results[$_.Name] = $_.Value }
    Log "기존 sharesOut.json에서 $($results.Count)건 로드"
}

if (-not $SkipFetch) {
    $failCodes = New-Object System.Collections.Generic.List[string]
    foreach ($code in $codes) {
        if ($results.ContainsKey($code)) { continue }  # 캐시된 건 건너뜀
        try {
            $url = "https://finance.naver.com/item/main.naver?code=$code"
            $resp = Invoke-WebRequest -Uri $url -Headers @{ "User-Agent" = $ua } -TimeoutSec 20 -UseBasicParsing
            $html = $resp.Content
            $m = [regex]::Match($html, '상장주식수</th>\s*<td><em>([\d,]+)</em>')
            if ($m.Success) {
                $shares = [int64]($m.Groups[1].Value -replace ',', '')
                $results[$code] = $shares
                Log "OK   $code : $shares"
            } else {
                Log "WARN $code : 상장주식수 패턴 없음"
                $failCodes.Add($code)
            }
        } catch {
            Log "FAIL $code : $($_.Exception.Message)"
            $failCodes.Add($code)
        }
        Start-Sleep -Milliseconds 350
    }
    # 중간 저장 (부분 실패 대비)
    $results | ConvertTo-Json | Out-File -FilePath $jsonPath -Encoding utf8
    Log "sharesOut.json 저장 완료 ($($results.Count)건, 실패 $($failCodes.Count)건)"
    if ($failCodes.Count -gt 0) {
        Log "실패 코드: $($failCodes -join ', ')"
    }
} else {
    Log "SkipFetch 지정 — 기존 sharesOut.json($($results.Count)건)만 사용"
}

# ── 3) index.html의 stocks 배열에 sharesOut 필드 삽입 ──
$content = [System.IO.File]::ReadAllText($indexPath, [System.Text.Encoding]::UTF8)
$hasBom = $true
$injected = 0
$skippedNoData = 0
$skippedAlready = 0

foreach ($code in $codes) {
    if (-not $results.ContainsKey($code)) { $skippedNoData++; continue }
    $shares = $results[$code]
    # 이 code를 가진 stocks 항목 블록을 찾아 "page": "..." 뒤에 sharesOut 삽입
    # (이미 sharesOut이 있으면 값만 갱신)
    $entryPattern = '("code":\s*"' + [regex]::Escape($code) + '"[\s\S]*?"page":\s*"[^"]*")(,?\s*"sharesOut":\s*\d+)?'
    $m = [regex]::Match($content, $entryPattern)
    if (-not $m.Success) {
        Log "WARN $code : index.html에서 stocks 항목 매치 실패"
        continue
    }
    if ($m.Groups[2].Success) {
        # 이미 있으면 값 갱신
        $newBlock = $m.Groups[1].Value + ',
            "sharesOut": ' + $shares
        $skippedAlready++
    } else {
        $newBlock = $m.Groups[1].Value + ',
            "sharesOut": ' + $shares
        $injected++
    }
    $content = $content.Substring(0, $m.Index) + $newBlock + $content.Substring($m.Index + $m.Length)
}

[System.IO.File]::WriteAllText($indexPath, $content, (New-Object System.Text.UTF8Encoding($hasBom)))
Log "=== 완료: 신규삽입 $injected / 갱신 $skippedAlready / 데이터없음스킵 $skippedNoData (총 $($codes.Count)) ==="
