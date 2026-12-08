$ErrorActionPreference = 'Stop'
$stocksDir = "C:\Users\h24795\claude\kospi10000\stocks"
$backNav = '<div style="margin-bottom:12px;"><a href="../index.html" style="display:inline-flex;align-items:center;gap:4px;font-size:13px;font-weight:700;color:var(--color-text-info);text-decoration:none;">← 홈으로</a></div>'

$files = Get-ChildItem -Path $stocksDir -Filter "*.html"
$okCount = 0; $skipCount = 0
foreach ($f in $files) {
    $rawBytes = [System.IO.File]::ReadAllBytes($f.FullName)
    $hasBom = ($rawBytes.Length -ge 3 -and $rawBytes[0] -eq 0xEF -and $rawBytes[1] -eq 0xBB -and $rawBytes[2] -eq 0xBF)
    $content = [System.IO.File]::ReadAllText($f.FullName, [System.Text.Encoding]::UTF8)

    if ($content -match [regex]::Escape('<div style="padding:1rem 0;" class="box">')) {
        $anchor = '<div style="padding:1rem 0;" class="box">'
        $idx = $content.IndexOf($anchor) + $anchor.Length
        $newContent = $content.Substring(0, $idx) + "`r`n`r`n" + $backNav + $content.Substring($idx)
        [System.IO.File]::WriteAllText($f.FullName, $newContent, (New-Object System.Text.UTF8Encoding($hasBom)))
        Write-Output "OK   $($f.Name)"
        $okCount++
    } elseif ($content -match [regex]::Escape('<div class="wrap">')) {
        $anchor = '<div class="wrap">'
        $idx = $content.IndexOf($anchor) + $anchor.Length
        $newContent = $content.Substring(0, $idx) + "`r`n`r`n" + $backNav + $content.Substring($idx)
        [System.IO.File]::WriteAllText($f.FullName, $newContent, (New-Object System.Text.UTF8Encoding($hasBom)))
        Write-Output "OK   $($f.Name) (wrap variant)"
        $okCount++
    } else {
        Write-Output "SKIP $($f.Name): 앵커 패턴 없음"
        $skipCount++
    }
}
Write-Output "=== 완료: $okCount / 건너뜀 $skipCount (총 $($files.Count)) ==="
