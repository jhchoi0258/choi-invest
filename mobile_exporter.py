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
    """Collect local personal strings (masked account numbers, custom holding notes/journal lessons) that must NEVER appear in public `docs/`."""
    data_dir = BASE_DIR / "data"
    forbidden: list[str] = []
    cash_path = data_dir / "account_cash.json"
    if cash_path.exists():
        try:
            cash_obj = json.loads(cash_path.read_text(encoding="utf-8"))
            masked = str(cash_obj.get("account_masked") or "").strip()
            if len(masked) >= 5:
                forbidden.append(masked)
        except (OSError, json.JSONDecodeError):
            pass
    for fname, keys in (
        ("portfolio.json", ("thesis", "invalidation", "note")),
        ("trade_journal.json", ("lesson", "reason", "mistake")),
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
                    if len(txt) >= 10:
                        forbidden.append(txt)
        except (OSError, json.JSONDecodeError):
            pass
    return list(dict.fromkeys(forbidden))


def assert_no_private_leak(html_text: str, extra_forbidden: list[str] | None = None) -> None:
    checks = _collect_private_canary_strings() + list(extra_forbidden or [])
    for token in checks:
        if token and token in html_text:
            raise RuntimeError("공개 클라우드 발행본 개인정보 보호 검증 실패: 개인 메모 또는 계좌 식별 문자열이 감지되어 생성을 중단했습니다.")


def export_mobile_bundle() -> dict[str, Any]:
    """
    Generate:
      1) `exports/mobile_dashboard.html`: Local-only standalone single HTML file (gitignored!)
      2) `docs/`: GitHub Pages / Cloudflare Pages ready static PWA site (`index.html`, `industry.html`, `manifest.webmanifest`, `app-icon.svg`)
    Zero API keys, account numbers, holdings, or derived personal portfolio/journal data are ever included in `docs/`.
    """
    import app

    EXPORT_DIR.mkdir(exist_ok=True)
    DOCS_DIR.mkdir(exist_ok=True)

    # 1. Local-only single portable HTML file (gitignored)
    single_html = app.render_dashboard(mobile_standalone=True, industry_href="#tab-stocks")
    MOBILE_SINGLE_FILE.write_text(single_html, encoding="utf-8")

    # 2. Cloud Static PWA site (docs/) — public_cloud=True deep-sanitizes all personal data & derived metrics
    cloud_index = app.render_dashboard(
        mobile_standalone=True,
        industry_href="industry.html",
        pwa_relative=True,
        public_cloud=True,
    )
    assert_no_private_leak(cloud_index)
    (DOCS_DIR / "index.html").write_text(cloud_index, encoding="utf-8")
    (DOCS_DIR / "app-icon.svg").write_text(APP_ICON_SVG, encoding="utf-8")
    (DOCS_DIR / "manifest.webmanifest").write_text(
        json.dumps(build_pwa_manifest("./index.html"), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (DOCS_DIR / "version.json").write_text(
        json.dumps(app.latest_data_stamp(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")

    # Build standalone industry.html with embedded public snapshot JSON so /industry also works when PC is off!
    try:
        style = (BASE_DIR / "industry.css").read_text(encoding="utf-8")
        script = (BASE_DIR / "industry.js").read_text(encoding="utf-8")
        ind_payload = json.dumps(app.industry_data(public_cloud=True), ensure_ascii=False).replace("</", "<\\/")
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
        industry_static = f"""<!doctype html><html lang="ko"><meta charset="utf-8">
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
        assert_no_private_leak(industry_static)
        (DOCS_DIR / "industry.html").write_text(industry_static, encoding="utf-8")
    except OSError:
        pass

    return {
        "status": "완료",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "single_file": str(MOBILE_SINGLE_FILE),
        "docs_dir": str(DOCS_DIR),
        "size_bytes": MOBILE_SINGLE_FILE.stat().st_size if MOBILE_SINGLE_FILE.exists() else 0,
    }


if __name__ == "__main__":
    print(json.dumps(export_mobile_bundle(), indent=2, ensure_ascii=False))
