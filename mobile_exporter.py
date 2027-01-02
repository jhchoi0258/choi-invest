from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parent
DOCS_DIR = BASE_DIR / "docs"
EXPORT_DIR = BASE_DIR / "exports"
MOBILE_SINGLE_FILE = EXPORT_DIR / "mobile_dashboard.html"


APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 192 192">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0f766e"/>
      <stop offset="100%" stop-color="#1d4ed8"/>
    </linearGradient>
  </defs>
  <rect width="192" height="192" rx="42" fill="url(#g)"/>
  <circle cx="96" cy="108" r="54" fill="none" stroke="#ffffff" stroke-width="10" stroke-dasharray="170 200" stroke-dashoffset="-15"/>
  <line x1="96" y1="108" x2="128" y2="70" stroke="#fbbf24" stroke-width="10" stroke-linecap="round"/>
  <circle cx="96" cy="108" r="10" fill="#ffffff"/>
</svg>"""


def build_pwa_manifest(start_url: str = "/") -> dict[str, Any]:
    return {
        "name": "장기 투자 전망 & 시나리오 점검판",
        "short_name": "투자전망판",
        "description": "729개 미래 시나리오와 종목 전망을 한눈에 보는 투자 나침반",
        "start_url": start_url,
        "display": "standalone",
        "background_color": "#0f172a",
        "theme_color": "#0f766e",
        "lang": "ko",
        "icons": [
            {
                "src": "app-icon.svg" if start_url != "/" else "/app-icon.svg",
                "sizes": "192x192 512x512",
                "type": "image/svg+xml",
                "purpose": "any maskable",
            }
        ],
    }


def _collect_private_canary_strings() -> list[str]:
    """Collect local personal strings (account numbers, holding IDs/notes, journal lessons, chat IDs) that must NEVER appear in public `docs/`."""
    data_dir = BASE_DIR / "data"
    forbidden: list[str] = []
    cash_path = data_dir / "account_cash.json"
    if cash_path.exists():
        try:
            cash_obj = json.loads(cash_path.read_text(encoding="utf-8"))
            masked = str(cash_obj.get("account_masked") or "").strip()
            if len(masked) >= 4:
                forbidden.append(masked)
        except (OSError, json.JSONDecodeError):
            pass
    settings_path = data_dir / "app_settings.json"
    if settings_path.exists():
        try:
            s_obj = json.loads(settings_path.read_text(encoding="utf-8"))
            keys_map = s_obj.get("api_keys") if isinstance(s_obj.get("api_keys"), dict) else {}
            for priv_k in ("kis_account_no", "telegram_chat_id", "telegram_bot_token"):
                val = str(keys_map.get(priv_k) or "").strip()
                if len(val) >= 5 and not val.startswith("dpapi:"):
                    forbidden.append(val)
        except (OSError, json.JSONDecodeError):
            pass
    try:
        from app_settings import get_api_key

        for key_id in (
            "gemini", "openai", "fred", "opendart", "ecos", "naver_client_id", "naver_client_secret",
            "finnhub", "kis_app_key", "kis_app_secret", "kis_account_no", "telegram_bot_token",
            "telegram_chat_id", "krx", "data_go_kr", "newsapi", "alpha_vantage",
        ):
            secret_val = str(get_api_key(key_id) or "").strip()
            if len(secret_val) >= 6:
                forbidden.append(secret_val)
    except Exception:
        pass
    for fname, keys in (
        ("portfolio.json", ("id", "thesis", "invalidation", "note")),
        ("trade_journal.json", ("id", "lesson", "reason", "mistake")),
    ):
        fpath = data_dir / fname
        if not fpath.exists():
            continue
        try:
            raw = json.loads(fpath.read_text(encoding="utf-8"))
            rows = raw if isinstance(raw, list) else (raw.get("holdings") or raw.get("items") or [])
            for r in rows:
                if not isinstance(r, dict):
                    continue
                for k_name in keys:
                    txt = str(r.get(k_name) or "").strip()
                    min_len = 8 if k_name == "id" else 5
                    if len(txt) >= min_len:
                        forbidden.append(txt)
        except (OSError, json.JSONDecodeError):
            pass
    return list(dict.fromkeys(forbidden))


def assert_no_private_leak(html_text: str, extra_forbidden: list[str] | None = None) -> None:
    import re as _re

    secret_patterns = (
        r"AIzaSy[A-Za-z0-9_-]{12,}",
        r"(?<![A-Za-z0-9_-])(?:sk-proj-[A-Za-z0-9_-]{20,}|sk-svcacct-[A-Za-z0-9_-]{20,}|sk-(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{24,})",
        r"dpapi:[A-Za-z0-9+/=]{12,}",
        r"api_keys_encrypted",
        r"\b(?!12345678-01)\d{8}-\d{2}\b",
    )
    for pat in secret_patterns:
        if _re.search(pat, html_text):
            raise RuntimeError("공개 클라우드 발행본 보안 검증 실패: 비밀키 또는 계좌번호 패턴이 감지되어 발행을 중단했습니다.")
    checks = _collect_private_canary_strings() + list(extra_forbidden or [])
    for token in checks:
        if token and token in html_text:
            raise RuntimeError("공개 클라우드 발행본 개인정보 보호 검증 실패: 개인 메모 또는 계좌 식별 문자열이 감지되어 생성을 중단했습니다.")


def _build_industry_static_html(app_mod: Any) -> str:
    style = (BASE_DIR / "industry.css").read_text(encoding="utf-8")
    script = (BASE_DIR / "industry.js").read_text(encoding="utf-8")
    ind_payload = json.dumps(app_mod.industry_data(public_cloud=True), ensure_ascii=False).replace("</", "<\\/")
    offline_patch = (
        f"const __EMBEDDED_INDUSTRY__ = {ind_payload};\n"
        + script.replace(
            'const response = await fetch("/api/industry", { signal: AbortSignal.timeout(15000) })',
            'const response = { ok: true, json: async () => __EMBEDDED_INDUSTRY__ }',
        )
        .replace('href="/industry"', 'href="industry.html"')
        .replace('href="/"', 'href="index.html"')
        .replace('href="/#', 'href="index.html#')
    )
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
        <title>산업·기업 연구실 · 모바일 클라우드판</title><style>{style}</style>
        <body data-font="md"><header><nav>
        <a class="back-pill" href="index.html">← 메인 전망판으로</a>
        <strong>🔬 산업·기업 연구실</strong>
        <div class="nav-tools">
          <button type="button" data-font="md" class="font-btn on">가</button>
          <button type="button" data-font="lg" class="font-btn">가+</button>
          <button type="button" id="theme">🌙 밤 모드</button>
        </div>
        </nav></header>
        <main>자료를 불러오는 중입니다…</main><dialog></dialog><script>{offline_patch}</script></body></html>"""


EXPORT_FAILED_LOCK = BASE_DIR / "data" / "export_swap_failed.lock"


def _replace_staged_file(src: Path, dst: Path) -> None:
    src.replace(dst)


def export_mobile_bundle() -> dict[str, Any]:
    """
    Generate:
      1) `exports/mobile_dashboard.html`: Local-only standalone single HTML file (gitignored!)
      2) `docs/`: GitHub Pages / Cloudflare Pages ready static PWA site (`index.html`, `industry.html`, `manifest.webmanifest`, `app-icon.svg`, `version.json`)
    Both `index.html` and `industry.html` are rendered & verified in memory FIRST; if any mid-swap error occurs,
    the entire `docs/` file set rolls back atomically to its exact prior bytes and sets `EXPORT_FAILED_LOCK` to block publishing.
    """
    import os as _os
    import app

    EXPORT_DIR.mkdir(exist_ok=True)
    DOCS_DIR.mkdir(exist_ok=True)
    (BASE_DIR / "data").mkdir(exist_ok=True)

    # 1. Build and validate BOTH public cloud HTML artifacts in memory before touching docs/
    cloud_index = app.render_dashboard(
        mobile_standalone=True,
        industry_href="industry.html",
        pwa_relative=True,
        public_cloud=True,
    )
    industry_static = _build_industry_static_html(app)
    manifest_json = json.dumps(build_pwa_manifest("./index.html"), indent=2, ensure_ascii=False)
    version_json = json.dumps(app.latest_data_stamp(), indent=2, ensure_ascii=False)

    assert_no_private_leak(cloud_index)
    assert_no_private_leak(industry_static)
    assert_no_private_leak(version_json)

    # 2. Snapshot prior docs/ bytes in memory, stage new files, and roll back ALL files if any swap fails
    pid_tag = f".{_os.getpid()}.tmp"
    staged_pairs = [
        (DOCS_DIR / f"index.html{pid_tag}", DOCS_DIR / "index.html", cloud_index),
        (DOCS_DIR / f"industry.html{pid_tag}", DOCS_DIR / "industry.html", industry_static),
        (DOCS_DIR / f"app-icon.svg{pid_tag}", DOCS_DIR / "app-icon.svg", APP_ICON_SVG),
        (DOCS_DIR / f"manifest.webmanifest{pid_tag}", DOCS_DIR / "manifest.webmanifest", manifest_json),
        (DOCS_DIR / f"version.json{pid_tag}", DOCS_DIR / "version.json", version_json),
        (DOCS_DIR / f".nojekyll{pid_tag}", DOCS_DIR / ".nojekyll", ""),
    ]
    prior_bytes: dict[Path, bytes | None] = {
        final_path: (final_path.read_bytes() if final_path.exists() else None)
        for _, final_path, _ in staged_pairs
    }
    try:
        for tmp_path, _, content in staged_pairs:
            tmp_path.write_text(content, encoding="utf-8")
        for tmp_path, final_path, _ in staged_pairs:
            _replace_staged_file(tmp_path, final_path)
        if EXPORT_FAILED_LOCK.exists():
            try:
                EXPORT_FAILED_LOCK.unlink()
            except OSError:
                pass
    except Exception as exc:
        # Atomic full-set rollback: restore every file in docs/ to its exact pre-export state & block cloud publish
        for _, final_path, _ in staged_pairs:
            old_b = prior_bytes.get(final_path)
            try:
                if old_b is None:
                    if final_path.exists():
                        final_path.unlink()
                else:
                    final_path.write_bytes(old_b)
            except OSError:
                pass
        try:
            EXPORT_FAILED_LOCK.write_text(
                json.dumps({"failed_at": datetime.now().astimezone().isoformat(timespec="seconds"), "error": str(exc)}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass
        raise
    finally:
        for tmp_path, _, _ in staged_pairs:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    # 3. Local-only single portable HTML file (gitignored)
    single_html = app.render_dashboard(mobile_standalone=True, industry_href="#tab-stocks")
    tmp_single = MOBILE_SINGLE_FILE.with_suffix(f".{_os.getpid()}.tmp")
    tmp_single.write_text(single_html, encoding="utf-8")
    tmp_single.replace(MOBILE_SINGLE_FILE)

    return {
        "status": "완료",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "single_file": str(MOBILE_SINGLE_FILE),
        "docs_dir": str(DOCS_DIR),
        "size_bytes": MOBILE_SINGLE_FILE.stat().st_size if MOBILE_SINGLE_FILE.exists() else 0,
    }


if __name__ == "__main__":
    print(json.dumps(export_mobile_bundle(), indent=2, ensure_ascii=False))
