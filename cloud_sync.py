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

ALLOWED_PUBLIC_PATHS = (
    "docs",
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


def validate_public_bundle_safety(paths: list[str]) -> list[str]:
    import re as _re

    real_secret_regexes = (
        ("AIzaSy...", r"AIzaSy[A-Za-z0-9_-]{12,}"),
        ("sk-...", r"(?<![A-Za-z0-9_-])(?:sk-proj-[A-Za-z0-9_-]{20,}|sk-svcacct-[A-Za-z0-9_-]{20,}|sk-(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{24,})"),
        ("dpapi:...", r"dpapi:[A-Za-z0-9+/=]{12,}"),
    )
    violations: list[str] = []
    for rel in paths:
        norm = rel.replace("\\", "/")
        if any(tok in norm for tok in FORBIDDEN_FILE_TOKENS):
            violations.append(f"개인 보안 파일 스테이징 차단: {norm}")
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
    Safely push the PC's 13-API enriched public mobile PWA (`docs/`) and secret-free
    data snapshots to `origin/main` so smartphone users always see the full-spec PC build
    without ever exposing API keys, DPAPI blobs, or personal account/cash balances.
    """
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return {"status": "클라우드 실행 환경(건너뜀)", "pushed": False, "synced_at": now_iso}

    git_bin = _find_git()
    if not git_bin or not (BASE_DIR / ".git").exists():
        return _save_cloud_sync_status({"status": "Git 미연결", "pushed": False, "synced_at": now_iso})

    remote_chk = _run_git(git_bin, ["remote", "get-url", "origin"], timeout=10)
    if remote_chk.returncode != 0 or not remote_chk.stdout.strip():
        return _save_cloud_sync_status({"status": "원격 저장소 미설정", "pushed": False, "synced_at": now_iso})

    existing_targets = [rel for rel in ALLOWED_PUBLIC_PATHS if (BASE_DIR / rel).exists()]
    if not existing_targets:
        return _save_cloud_sync_status({"status": "동기화 대상 없음", "pushed": False, "synced_at": now_iso})

    _run_git(git_bin, ["add", "--", *existing_targets], timeout=20)
    staged_res = _run_git(git_bin, ["diff", "--cached", "--name-only"], timeout=15)
    staged_files = [line.strip() for line in staged_res.stdout.splitlines() if line.strip()]
    if not staged_files:
        return _save_cloud_sync_status(
            {"status": "최신 동기화 유지 중", "pushed": False, "file_count": 0, "synced_at": now_iso}
        )

    violations = validate_public_bundle_safety(staged_files)
    if violations:
        _run_git(git_bin, ["reset", "HEAD", "--", *staged_files], timeout=15)
        return _save_cloud_sync_status(
            {"status": "보안 검수 차단", "pushed": False, "errors": violations, "synced_at": now_iso}
        )

    commit_msg = f"chore(pc-sync): publish full 13-API snapshot & mobile PWA ({reason})"
    commit_res = _run_git(git_bin, ["commit", "-m", commit_msg], timeout=25)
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
