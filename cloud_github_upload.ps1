﻿$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Set-Location $PSScriptRoot

Write-Host "=================================================================" -ForegroundColor Cyan
Write-Host "  📱 스마트폰 클라우드 웹앱(GitHub Pages) 원클릭 업로드 마법사" -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor Cyan
Write-Host "이 도구는 API 키·개인 계좌정보를 완벽히 제외한 안전한 프로그램 코드만"
Write-Host "본인의 GitHub 저장소에 자동으로 올려 하루 4회 클라우드 자동 갱신을 켜줍니다.`n"

$existingOrigin = ""
try {
  $existingOrigin = (git remote get-url origin 2>$null)
} catch {}

if ($existingOrigin) {
  Write-Host "현재 연결된 GitHub 주소: $existingOrigin" -ForegroundColor Green
  $inputUrl = Read-Host "그대로 업로드하려면 [Enter], 새 주소를 쓰려면 주소를 붙여넣고 [Enter]"
  if ([string]::IsNullOrWhiteSpace($inputUrl)) {
    $repoUrl = $existingOrigin.Trim()
  } else {
    $repoUrl = $inputUrl.Trim()
  }
} else {
  Write-Host "1) 웹 브라우저에서 https://github.com/new 에 접속해 새 저장소를 만드세요." -ForegroundColor Yellow
  Write-Host "   - Repository name 예시: my-invest"
  Write-Host "   - Public(무료 웹앱 호스팅 지원) 선택 -> 맨 아래 [Create repository] 클릭`n"
  $repoUrl = (Read-Host "2) 생성된 GitHub 저장소 주소(예: https://github.com/아이디/my-invest)를 붙여넣고 [Enter]").Trim()
}

if ([string]::IsNullOrWhiteSpace($repoUrl)) {
  Write-Host "`n주소가 입력되지 않아 종료합니다." -ForegroundColor Red
  Read-Host "창을 닫으려면 Enter를 누르세요"
  exit 1
}

# Normalize URL
$cleanWebUrl = $repoUrl -replace '\.git$', '' -replace '/+$', ''
$gitRemoteUrl = "$cleanWebUrl.git"

# Register safe.directory automatically (prevents Windows folder ownership git error)
$safeDir = ($PSScriptRoot -replace '\\', '/')
git config --global --add safe.directory $safeDir 2>$null | Out-Null

# Ensure git user identity exists locally so commit never fails on fresh PCs
$uName = (git config user.name 2>$null)
$uEmail = (git config user.email 2>$null)
if ([string]::IsNullOrWhiteSpace($uName)) { git config user.name "InvestorDashboardUser" }
if ([string]::IsNullOrWhiteSpace($uEmail)) { git config user.email "investor@users.noreply.github.com" }

if (-not (Test-Path ".git")) {
  git init | Out-Null
}
git branch -M main

# Safety scrub: ensure no sensitive file or local personal report is ever tracked
git rm --cached --ignore-unmatch data/app_settings.json data/kis_token.json data/portfolio.json data/account_cash.json data/trade_journal.json data/alert_history.json data/api_diagnostics.json data/cloud_sync_status.json investment_direction_report.xlsx investment_direction_report_ko.xlsx 2>$null | Out-Null
git rm -r --cached --ignore-unmatch exports reports 2>$null | Out-Null

# Abort without altering user's index if unapproved files are already staged
$preStaged = (git diff --cached --name-only)
$publicPaths = @(
  ".gitignore",
  ".github/workflows/daily_mobile_publish.yml",
  "API_INTEGRATION_GUIDE.md",
  "CRAWLING_SOURCES_KO.md",
  "MOBILE_CLOUD_GUIDE.md",
  "README.md",
  "config.json",
  "data_sources.json",
  "sample_data.json",
  "ai_analyzer.py",
  "alert_notifier.py",
  "api_diagnostics.py",
  "app.py",
  "app_settings.py",
  "backtest_engine.py",
  "cloud_github_upload.bat",
  "cloud_github_upload.ps1",
  "cloud_sync.py",
  "create_weekly_report.bat",
  "daily_collector.py",
  "dashboard.css",
  "dashboard.js",
  "data_connectors.py",
  "deep_research.py",
  "excel_report.py",
  "forecast_engine.py",
  "industry.css",
  "industry.js",
  "investment_engine.py",
  "kis_connector.py",
  "mobile_exporter.py",
  "news_synthesizer.py",
  "open_source_integrations.py",
  "portfolio.py",
  "refresh_all.py",
  "refresh_all_data.bat",
  "register_scheduler.bat",
  "regulatory_data.py",
  "run_collection_once.bat",
  "run_daily_collection.ps1",
  "run_daily_collection_forever.bat",
  "run_python.bat",
  "run_server.bat",
  "scheduler_manager.py",
  "start_dashboard.bat",
  "start_dashboard.ps1",
  "stock_screener.py",
  "stop_dashboard.bat",
  "stop_dashboard.ps1",
  "test_investment_program.py",
  "ticker_lookup.py",
  "trade_journal.py",
  "unregister_scheduler.bat",
  "update_ai_analysis.bat",
  "update_deep_research.bat",
  "update_excel_report.bat",
  "update_external_data.bat",
  "update_mobile_app.bat",
  "update_regulatory_data.bat",
  "weekly_report.py",
  "docs/index.html",
  "docs/industry.html",
  "docs/manifest.webmanifest",
  "docs/app-icon.svg",
  "docs/version.json",
  "docs/.nojekyll",
  "data/watchlist.json",
  "data/external_snapshot.json",
  "data/daily_digest.json",
  "data/deep_research.json",
  "data/regulatory_snapshot.json",
  "data/screener_snapshot.json",
  "data/ai_analysis.json",
  "data/backtest_report.json",
  "data/score_history.json",
  "data/alert_dedup_state.json"
)
foreach ($st in $preStaged) {
  $normSt = ($st -replace '\\', '/').Trim()
  if ($normSt -and ($publicPaths -notcontains $normSt)) {
    Write-Host "`n[보안 중단] 승인 목록 밖의 스테이징 파일($normSt)이 감지되어 기존 스테이징을 변경하지 않고 업로드를 중단합니다." -ForegroundColor Red
    exit 1
  }
}
foreach ($rel in $publicPaths) {
  if (Test-Path -LiteralPath $rel) {
    git add -- $rel 2>$null | Out-Null
  }
}
$hasChanges = (git status --porcelain)
if ($hasChanges) {
  $stamp = Get-Date -Format "yyyy-MM-dd HH:mm"
  git commit -m "Update investment dashboard & 4x daily cloud mobile app ($stamp)"
}

$hasOrigin = (git remote) -contains "origin"
if ($hasOrigin) {
  git remote set-url origin $gitRemoteUrl
} else {
  git remote add origin $gitRemoteUrl
}

Write-Host "`nGitHub로 프로그램 파일을 업로드합니다..." -ForegroundColor Cyan
Write-Host "(처음 실행 시 GitHub 로그인 팝업창이 뜨면 브라우저 로그인 [Sign in with your browser]을 눌러 승인해 주세요)`n" -ForegroundColor Yellow

git push -u origin main
if ($LASTEXITCODE -ne 0) {
  Write-Host "`n업로드 중 오류가 발생했습니다. 주소와 GitHub 로그인 상태를 확인한 뒤 다시 실행해 주세요." -ForegroundColor Red
  Read-Host "창을 닫으려면 Enter를 누르세요"
  exit 1
}

Write-Host "`n=================================================================" -ForegroundColor Green
Write-Host "  ✅ GitHub 업로드 성공! 이제 딱 3곳만 클릭하시면 완성됩니다!" -ForegroundColor Green
Write-Host "=================================================================" -ForegroundColor Green

if ($cleanWebUrl -match "github\.com[:/]([^/]+)/([^/]+)$") {
  $owner = $Matches[1]
  $repo = $Matches[2]
  $secretsUrl = "https://github.com/$owner/$repo/settings/secrets/actions"
  $pagesUrl = "https://github.com/$owner/$repo/settings/pages"
  $actionsUrl = "https://github.com/$owner/$repo/actions"
  $appUrl = "https://$owner.github.io/$repo/"

  Write-Host "`n[1단계] API 키 금고 등록 페이지 (자동으로 브라우저에 열어드립니다):" -ForegroundColor Yellow
  Write-Host "   $secretsUrl"
  Write-Host "`n[2단계] 스마트폰 웹사이트 켜기 (Source를 'GitHub Actions'로 변경):" -ForegroundColor Yellow
  Write-Host "   $pagesUrl"
  Write-Host "`n[3단계] 첫 화면 바로 생성하기 (Run workflow 클릭):" -ForegroundColor Yellow
  Write-Host "   $actionsUrl"
  Write-Host "`n📱 완성 후 내 스마트폰 전용 평생 접속 주소:" -ForegroundColor Cyan
  Write-Host "   $appUrl`n" -ForegroundColor Green

  Start-Process $secretsUrl
  Start-Process $pagesUrl
}

Read-Host "안내를 확인하셨으면 Enter를 눌러 창을 닫으세요"
