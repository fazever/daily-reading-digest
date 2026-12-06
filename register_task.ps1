param(
    [string]$TaskName = "Daily-Reading-Digest-Morning",
    [string]$Time = "07:30"
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BatPath = Join-Path $ProjectDir "run_digest.bat"

if (-not (Test-Path $BatPath)) {
    throw "未找到 $BatPath"
}

$Action = New-ScheduledTaskAction -Execute $BatPath -WorkingDirectory $ProjectDir
$Trigger = New-ScheduledTaskTrigger -Daily -At $Time
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -WakeToRun

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "每日早上自动整理热门 GitHub 项目、当日新闻与精选文章，经 DeepSeek 分析后发送至个人邮箱" `
    -Force | Out-Null

Write-Host "已注册 Windows 定时任务 [$TaskName]（每天 $Time 自动发送每日伴读日报，错过开机后自动补跑）。"
Write-Host "如需取消，可运行: Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
