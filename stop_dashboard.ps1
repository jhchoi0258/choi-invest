$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$dataDir = Join-Path $PSScriptRoot "data"
$pidPath = Join-Path $dataDir "dashboard_server.pid"
$urlPath = Join-Path $dataDir "dashboard_server_url.txt"

if (-not (Test-Path -LiteralPath $pidPath)) {
    Write-Host "실행 중인 대시보드 기록이 없습니다."
    exit 0
}

$serverPid = [int](Get-Content -LiteralPath $pidPath -Raw)
$serverProcess = Get-Process -Id $serverPid -ErrorAction SilentlyContinue
if ($null -eq $serverProcess) {
    Write-Host "대시보드는 이미 종료되어 있습니다."
    Remove-Item -LiteralPath $pidPath -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $urlPath -Force -ErrorAction SilentlyContinue
    exit 0
}

$url = if (Test-Path -LiteralPath $urlPath) { (Get-Content -LiteralPath $urlPath -Raw).Trim() } else { "http://127.0.0.1:8765/" }
$port = ([uri]$url).Port
$listenPattern = "^\s*TCP\s+127\.0\.0\.1:${port}\s+\S+\s+LISTENING\s+${serverPid}\s*$"
$ownsDashboardPort = $null -ne (netstat -ano -p tcp | Select-String -Pattern $listenPattern)

if (-not $ownsDashboardPort -or $serverProcess.ProcessName -notlike "python*") {
    Write-Host "기록된 PID가 현재 대시보드 서버와 일치하지 않아 종료하지 않았습니다."
    Write-Host "Codex에서 서버 상태를 확인해 주세요."
    exit 1
}

Stop-Process -Id $serverPid
Remove-Item -LiteralPath $pidPath -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $urlPath -Force -ErrorAction SilentlyContinue
Write-Host "투자 대시보드 서버를 종료했습니다."
exit 0
