from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parent
BUILDER_PATH = BASE_DIR / "_excel_work" / "build_report.mjs"
OUTPUT_PATH = BASE_DIR / "investment_direction_report_ko.xlsx"


def find_node() -> Path | None:
    bundled = Path.home() / ".cache" / "codex-runtimes" / "codex-primary-runtime" / "dependencies" / "node" / "bin" / "node.exe"
    if bundled.exists():
        return bundled
    found = shutil.which("node")
    return Path(found) if found else None


def generate_excel_report() -> dict[str, Any]:
    node = find_node()
    result: dict[str, Any] = {"status": "실패", "path": str(OUTPUT_PATH), "error": ""}
    if not node:
        result["error"] = "Node.js 실행 파일을 찾지 못했습니다."
        return result
    if not BUILDER_PATH.exists():
        result["error"] = "엑셀 생성 스크립트를 찾지 못했습니다."
        return result
    env = os.environ.copy()
    env["SKIP_EXCEL_PREVIEWS"] = "1"
    try:
        completed = subprocess.run(
            [str(node), str(BUILDER_PATH)],
            cwd=str(BUILDER_PATH.parent),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
        exported = OUTPUT_PATH.exists() and f"EXPORTED:{OUTPUT_PATH.as_posix()}" in completed.stdout
        if exported:
            result.update({"status": "완료", "size": OUTPUT_PATH.stat().st_size})
        else:
            detail = (completed.stderr or completed.stdout or f"종료 코드 {completed.returncode}").strip()
            result["error"] = detail[-1000:]
    except (OSError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
    return result


if __name__ == "__main__":
    print(json.dumps(generate_excel_report(), indent=2, ensure_ascii=False))
