# Registers the daily US Top 100 update (us/daily_update.py) in Windows Task Scheduler.
# Usage (from the repo root, after `git pull`):
#   powershell -NoProfile -ExecutionPolicy Bypass -File us\register_daily_task.ps1 -At 07:00
# Original PC: -At 07:00 (publishes). Second PC: -At 08:00 (double-checks; publishes only if the first PC failed).
#
# The task runs the script from a dedicated worktree (%LOCALAPPDATA%\kospi10000\auto) that is reset to
# origin/main on every run, so it always uses the latest published script and never touches your working copy.
param(
    [string]$At = "07:00",
    [string]$TaskName = "kospi10000-us-top100-daily"
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"
$auto = Join-Path $env:LOCALAPPDATA "kospi10000\auto"
if (-not (Test-Path $python)) { throw "Python venv not found: $python" }

git -C $repo fetch -q origin
if (-not (Test-Path (Join-Path $auto ".git"))) {
    git -C $repo worktree prune
    git -C $repo worktree add --detach $auto origin/main
    if ($LASTEXITCODE -ne 0) { throw "git worktree add failed" }
}
git -C $auto reset -q --hard origin/main
$script = Join-Path $auto "us\daily_update.py"
if (-not (Test-Path $script)) { throw "Script not found on origin/main: $script" }
# Task Scheduler does not get the interactive shell's PATH, so pass the git that works here explicitly.
$git = (Get-Command git -ErrorAction Stop).Source

$action = New-ScheduledTaskAction -Execute $python -Argument "`"$script`" --git `"$git`"" -WorkingDirectory $auto
$trigger = New-ScheduledTaskTrigger -Daily -At $At
# StartWhenAvailable: if the PC was off/asleep at the scheduled time, run as soon as it is back.
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "kospi10000: US market-cap Top 100 daily update + two-PC double check" -Force | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
$info = Get-ScheduledTaskInfo -TaskName $TaskName
Write-Output ("registered {0} at {1} -> next run {2}" -f $task.TaskName, $At, $info.NextRunTime)
