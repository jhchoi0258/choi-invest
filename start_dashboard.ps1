$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Test-PortInUse {
    param([int]$Port)

    try {
        $connections = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop
        return ($null -ne $connections)
    }
    catch {
        $netstat = netstat -ano -p tcp | Select-String -Pattern "^\s*TCP\s+\S+:${Port}\s+\S+\s+LISTENING\s+\d+\s*$"
        return ($null -ne $netstat)
    }
}

$existingUrl = $null
foreach ($port in 8765..8775) {
    $candidate = "http://127.0.0.1:$port/"
    try {
        $response = Invoke-WebRequest -Uri ($candidate + "api/health") -UseBasicParsing -TimeoutSec 1
        $health = $response.Content | ConvertFrom-Json
        if ($response.StatusCode -eq 200 -and $health.status -eq "ok") {
            $existingUrl = $candidate
            break
        }
    }
    catch {
        # 이 포트에는 실행 중인 대시보드가 없습니다.
    }
}

if ($null -ne $existingUrl) {
    Write-Host "이미 실행 중인 대시보드를 엽니다: $existingUrl"
    Start-Process $existingUrl
    exit 0
}

$selectedPort = $null
foreach ($port in 8765..8775) {
    if (-not (Test-PortInUse -Port $port)) {
        $selectedPort = $port
        break
    }
}

if ($null -eq $selectedPort) {
    Write-Host "8765~8775 포트에서 사용할 수 있는 주소를 찾지 못했습니다."
    Write-Host "기존 서버 창을 닫거나 Windows를 다시 시작한 뒤 실행해 주세요."
    exit 1
}

$env:INVESTMENT_DASHBOARD_PORT = [string]$selectedPort
$env:PYTHONUTF8 = "1"
$env:PYTHONUNBUFFERED = "1"
$url = "http://127.0.0.1:$selectedPort/"

Write-Host "투자 대시보드를 시작합니다."
Write-Host "접속 주소: $url"
Write-Host "서버는 백그라운드에서 실행됩니다."
Write-Host ""

$bundledPython = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$pythonExe = $null
$pythonArgs = @("app.py")
if (Test-Path -LiteralPath $bundledPython) {
    $pythonExe = $bundledPython
}
else {
    $pyCommand = Get-Command "py.exe" -ErrorAction SilentlyContinue
    if ($null -ne $pyCommand) {
        $pythonExe = $pyCommand.Source
        $pythonArgs = @("-3", "app.py")
    }
    else {
        $pythonCommand = Get-Command "python.exe" -ErrorAction SilentlyContinue
        if ($null -ne $pythonCommand) {
            $pythonExe = $pythonCommand.Source
        }
    }
}

if ($null -eq $pythonExe) {
    Write-Host "Python을 찾지 못했습니다. Codex에서 실행 환경을 다시 확인해 주세요."
    exit 1
}

$dataDir = Join-Path $PSScriptRoot "data"
New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
$stdoutLog = Join-Path $dataDir "dashboard_server.log"
$stderrLog = Join-Path $dataDir "dashboard_server_error.log"
$serverProcess = Start-Process -FilePath $pythonExe -ArgumentList $pythonArgs -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog -PassThru
Set-Content -LiteralPath (Join-Path $dataDir "dashboard_server.pid") -Value $serverProcess.Id -Encoding ASCII
Set-Content -LiteralPath (Join-Path $dataDir "dashboard_server_url.txt") -Value $url -Encoding ASCII

$ready = $false
foreach ($attempt in 1..30) {
    Start-Sleep -Seconds 1
    try {
        $response = Invoke-WebRequest -Uri ($url + "api/health") -UseBasicParsing -TimeoutSec 2
        if ($response.StatusCode -eq 200) {
            $ready = $true
            break
        }
    }
    catch {
        # Server is still starting.
    }
}

if (-not $ready) {
    if (-not $serverProcess.HasExited) {
        Stop-Process -Id $serverProcess.Id -ErrorAction SilentlyContinue
    }
    Write-Host "서버를 시작했지만 대시보드가 응답하지 않습니다."
    if (Test-Path -LiteralPath $stderrLog) {
        Write-Host "최근 오류:"
        Get-Content -LiteralPath $stderrLog -Tail 12
    }
    Write-Host "직접 열어 볼 주소: $url"
    exit 1
}

Start-Process $url
Write-Host "브라우저에서 대시보드를 열었습니다."
exit 0
