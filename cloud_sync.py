from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CLOUD_SYNC_STATUS_PATH = DATA_DIR / "cloud_sync_status.json"
EXPORT_FAILED_LOCK_PATH = DATA_DIR / "export_swap_failed.lock"

ALLOWED_PUBLIC_PATHS = (
    "docs/index.html",
    "docs/industry.html",
    "docs/manifest.webmanifest",
    "docs/app-icon.svg",
    "docs/version.json",
    "docs/.nojekyll",
    "sample_data.json",
    "data/external_snapshot.json",
    "data/daily_digest.json",
    "data/deep_research.json",
    "data/regulatory_snapshot.json",
    "data/screener_snapshot.json",
    "data/ai_analysis.json",
    "data/backtest_report.json",
    "data/score_history.json",
    "data/alert_dedup_state.json",
)

ALLOWED_PUBLIC_SYNC_SET = frozenset(ALLOWED_PUBLIC_PATHS)

ALLOWED_REPO_RELEASE_SET = ALLOWED_PUBLIC_SYNC_SET | frozenset(
    {
        ".gitignore",
        ".github/workflows/daily_mobile_publish.yml",
        "API_INTEGRATION_GUIDE.md",
        "CRAWLING_SOURCES_KO.md",
        "MOBILE_CLOUD_GUIDE.md",
        "README.md",
        "config.json",
        "data_sources.json",
        "data/watchlist.json",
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
    }
)

FORBIDDEN_FILE_TOKENS = (
    "app_settings",
    "kis_token",
    "portfolio.json",
    "account_cash",
    "trade_journal",
    "api_diagnostics",
    "alert_history",
    "cloud_sync_status",
    "exports/",
    "reports/",
    ".xlsx",
)

FORBIDDEN_CONTENT_TOKENS = (
    "dpapi:",
    "api_keys_encrypted",
    "AIzaSy",
    "sk-proj-",
)


def _find_git() -> str | None:
    default_win = Path(r"C:\Program Files\Git\cmd\git.exe")
    if default_win.exists():
        return str(default_win)
    return shutil.which("git")


def load_cloud_sync_status() -> dict[str, Any]:
    if not CLOUD_SYNC_STATUS_PATH.exists():
        return {"status": "대기", "synced_at": None, "pushed": False}
    try:
        return json.loads(CLOUD_SYNC_STATUS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"status": "대기", "synced_at": None, "pushed": False}


def _save_cloud_sync_status(payload: dict[str, Any]) -> dict[str, Any]:
    DATA_DIR.mkdir(exist_ok=True)
    tmp = CLOUD_SYNC_STATUS_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CLOUD_SYNC_STATUS_PATH)
    return payload


def _run_git(git_bin: str, args: list[str], timeout: int = 45) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        [git_bin, *args],
        cwd=str(BASE_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def validate_public_bundle_safety(paths: list[str], allow_repo_code: bool = False) -> list[str]:
    import re as _re

    real_secret_regexes = (
        ("AIzaSy...", r"AIzaSy[A-Za-z0-9_-]{12,}"),
        ("sk-...", r"(?<![A-Za-z0-9_-])(?:sk-proj-[A-Za-z0-9_-]{20,}|sk-svcacct-[A-Za-z0-9_-]{20,}|sk-(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{24,})"),
        ("dpapi:...", r"dpapi:[A-Za-z0-9+/=]{12,}"),
    )
    allowed_set = ALLOWED_REPO_RELEASE_SET if allow_repo_code else ALLOWED_PUBLIC_SYNC_SET
    violations: list[str] = []
    if EXPORT_FAILED_LOCK_PATH.exists():
        violations.append("공개 번들 교체 중 오류가 감지되어 복원된 상태입니다 — 정상 재생성 전까지 게시를 차단합니다.")
    for rel in paths:
        norm = rel.replace("\\", "/").lstrip("./")
        if any(tok in norm for tok in FORBIDDEN_FILE_TOKENS):
            violations.append(f"개인 보안 파일 스테이징 차단: {norm}")
            continue
        if norm not in allowed_set:
            violations.append(f"승인 목록 외 파일 게시 차단: {norm}")
            continue
        fp = BASE_DIR / norm
        if fp.is_file() and fp.stat().st_size <= 8_000_000:
            try:
                content = fp.read_text(encoding="utf-8", errors="ignore")
                for label, pat in real_secret_regexes:
                    if _re.search(pat, content):
                        violations.append(f"민감 비밀키 패턴 감지 차단({label}): {norm}")
                if not norm.endswith(".py"):
                    for secret_tok in FORBIDDEN_CONTENT_TOKENS:
                        if secret_tok in content:
                            violations.append(f"민감 토큰 패턴 감지 차단({secret_tok}): {norm}")
            except OSError:
                pass
    return violations


def sync_public_pwa_to_cloud(reason: str = "pc-auto") -> dict[str, Any]:
    """
    Safely push ONLY approved public PWA (`docs/*`) and secret-free data snapshots to `origin/main`.
    If any unapproved personal work is already staged in the Git index, abort immediately WITHOUT
    modifying existing staging or committing unrelated files.
    """
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return {"status": "클라우드 실행 환경(건너뜀)", "pushed": False, "synced_at": now_iso}

    if EXPORT_FAILED_LOCK_PATH.exists():
        return _save_cloud_sync_status(
            {"status": "내보내기 복원 상태(게시 차단)", "pushed": False, "synced_at": now_iso}
        )

    git_bin = _find_git()
    if not git_bin or not (BASE_DIR / ".git").exists():
        return _save_cloud_sync_status({"status": "Git 미연결", "pushed": False, "synced_at": now_iso})

    remote_chk = _run_git(git_bin, ["remote", "get-url", "origin"], timeout=10)
    if remote_chk.returncode != 0 or not remote_chk.stdout.strip():
        return _save_cloud_sync_status({"status": "원격 저장소 미설정", "pushed": False, "synced_at": now_iso})

    # 1. Inspect pre-existing Git index BEFORE calling `git add`: never sweep or alter personal staged work!
    pre_staged_res = _run_git(git_bin, ["diff", "--cached", "--name-only"], timeout=15)
    pre_staged = [line.strip() for line in pre_staged_res.stdout.splitlines() if line.strip()]
    if pre_staged:
        pre_violations = validate_public_bundle_safety(pre_staged, allow_repo_code=False)
        if pre_violations:
            return _save_cloud_sync_status(
                {
                    "status": "보안 검수 차단(승인 외 기존 스테이징 감지 — 인덱스 보존)",
                    "pushed": False,
                    "errors": pre_violations,
                    "synced_at": now_iso,
                }
            )

    existing_targets = [rel for rel in ALLOWED_PUBLIC_PATHS if (BASE_DIR / rel).exists()]
    if not existing_targets:
        return _save_cloud_sync_status({"status": "동기화 대상 없음", "pushed": False, "synced_at": now_iso})

    target_violations = validate_public_bundle_safety(existing_targets, allow_repo_code=False)
    if target_violations:
        return _save_cloud_sync_status(
            {"status": "보안 검수 차단", "pushed": False, "errors": target_violations, "synced_at": now_iso}
        )

    _run_git(git_bin, ["add", "--", *existing_targets], timeout=20)
    staged_res = _run_git(git_bin, ["diff", "--cached", "--name-only"], timeout=15)
    staged_files = [line.strip() for line in staged_res.stdout.splitlines() if line.strip()]
    if not staged_files:
        return _save_cloud_sync_status(
            {"status": "최신 동기화 유지 중", "pushed": False, "file_count": 0, "synced_at": now_iso}
        )

    violations = validate_public_bundle_safety(staged_files, allow_repo_code=False)
    if violations:
        # Only unstage the sync targets we added, never pre-staged user files
        newly_added = [f for f in staged_files if f not in pre_staged]
        if newly_added:
            _run_git(git_bin, ["reset", "HEAD", "--", *newly_added], timeout=15)
        return _save_cloud_sync_status(
            {"status": "보안 검수 차단", "pushed": False, "errors": violations, "synced_at": now_iso}
        )

    commit_msg = f"chore(pc-sync): publish full 13-API snapshot & mobile PWA ({reason})"
    commit_res = _run_git(git_bin, ["commit", "-m", commit_msg, "--", *existing_targets], timeout=25)
    if commit_res.returncode != 0:
        return _save_cloud_sync_status(
            {
                "status": "커밋 확인 필요",
                "pushed": False,
                "error": (commit_res.stderr or commit_res.stdout).strip()[:200],
                "synced_at": now_iso,
            }
        )

    _run_git(git_bin, ["pull", "--rebase", "--autostash", "-X", "theirs", "origin", "main"], timeout=45)
    push_res = _run_git(git_bin, ["push", "origin", "main"], timeout=45)
    if push_res.returncode != 0:
        return _save_cloud_sync_status(
            {
                "status": "푸시 대기(네트워크 확인)",
                "pushed": False,
                "error": (push_res.stderr or push_res.stdout).strip()[:220],
                "synced_at": now_iso,
            }
        )

    return _save_cloud_sync_status(
        {
            "status": "스마트폰 클라우드 동기화 완료",
            "pushed": True,
            "file_count": len(staged_files),
            "synced_at": now_iso,
        }
    )


if __name__ == "__main__":
    print(json.dumps(sync_public_pwa_to_cloud("manual-cli"), indent=2, ensure_ascii=False))
