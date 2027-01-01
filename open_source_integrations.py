from __future__ import annotations

import csv
import importlib.util
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from portfolio import load_portfolio
from trade_journal import load_journal


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
EXPORT_DIR = BASE_DIR / "exports"


TOOLS = [
    {
        "id": "kis_official", "name": "한국투자증권 Open Trading API", "package": "",
        "status_mode": "builtin", "license": "공식 샘플",
        "url": "https://github.com/koreainvestment/open-trading-api",
        "purpose": "국내·미국 시세, 전략 빌더, 백테스터 공식 예제",
        "integration": "이 대시보드의 티커 조회에 읽기 전용 시세 공급자로 내장했습니다. 주문 API는 연결하지 않았습니다.",
    },
    {
        "id": "openbb", "name": "OpenBB", "package": "openbb", "status_mode": "package", "license": "AGPL-3.0",
        "url": "https://github.com/OpenBB-finance/OpenBB",
        "purpose": "다양한 금융 데이터 공급자를 하나의 Python·REST 인터페이스로 통합",
        "integration": "분석 스냅샷과 가격행렬 CSV를 내보내 OpenBB 연구 노트북과 함께 사용할 수 있습니다.",
    },
    {
        "id": "quantstats", "name": "QuantStats", "package": "quantstats", "status_mode": "package", "license": "Apache-2.0",
        "url": "https://github.com/ranaroussi/quantstats",
        "purpose": "Sharpe·Sortino·낙폭·월별 수익률·성과 리포트",
        "integration": "포트폴리오 일별 수익률 CSV를 내보냅니다. 최소 20거래일의 평가액 기록이 필요합니다.",
    },
    {
        "id": "pypfopt", "name": "PyPortfolioOpt", "package": "pypfopt", "status_mode": "package", "license": "MIT",
        "url": "https://github.com/PyPortfolio/PyPortfolioOpt",
        "purpose": "효율적 투자선·Black-Litterman·HRP 포트폴리오 최적화",
        "integration": "추적 종목의 날짜별 종가 가격행렬 CSV를 내보냅니다. 최적 비중은 참고값으로만 사용하세요.",
    },
    {
        "id": "backtesting", "name": "Backtesting.py", "package": "backtesting", "status_mode": "package", "license": "AGPL-3.0",
        "url": "https://github.com/kernc/backtesting.py",
        "purpose": "거래비용을 포함한 규칙 기반 전략 백테스트",
        "integration": "종목별 OHLCV CSV를 내보냅니다. 미래정보 사용·생존편향·과최적화를 별도로 점검해야 합니다.",
    },
]


def _load_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def tool_status() -> list[dict[str, Any]]:
    rows = []
    for tool in TOOLS:
        row = dict(tool)
        if tool["status_mode"] == "builtin":
            row.update({"installed": True, "status": "내장 연동"})
        else:
            installed = importlib.util.find_spec(str(tool["package"])) is not None
            row.update({"installed": installed, "status": "설치됨" if installed else "파일 연동 사용 가능"})
        rows.append(row)
    return rows


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(exist_ok=True)
    if not fieldnames:
        fieldnames = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value)[:40] or "ticker"


def export_open_source_data() -> dict[str, Any]:
    EXPORT_DIR.mkdir(exist_ok=True)
    portfolio = load_portfolio()
    journal = load_journal()
    watchlist_payload = _load_json(DATA_DIR / "watchlist.json", {"stocks": []})
    watchlist = watchlist_payload.get("stocks", []) if isinstance(watchlist_payload, dict) else []
    deep = _load_json(DATA_DIR / "deep_research.json", {"items": []})
    history = _load_json(DATA_DIR / "score_history.json", [])
    exported: list[dict[str, Any]] = []

    basic_files = [
        ("portfolio.csv", portfolio, "OpenBB·포트폴리오 분석"),
        ("trade_journal.csv", journal, "매매일지 분석"),
        ("watchlist.csv", watchlist, "관심종목 목록"),
    ]
    for filename, rows, purpose in basic_files:
        path = EXPORT_DIR / filename
        _write_csv(path, rows)
        exported.append({"name": filename, "path": str(path), "rows": len(rows), "purpose": purpose})

    value_rows = [row for row in history if float(row.get("portfolio_value") or 0) > 0]
    return_rows = []
    for index in range(1, len(value_rows)):
        before = float(value_rows[index - 1]["portfolio_value"])
        after = float(value_rows[index]["portfolio_value"])
        if before > 0:
            return_rows.append({"Date": value_rows[index].get("date"), "Return": after / before - 1})
    returns_path = EXPORT_DIR / "portfolio_returns.csv"
    _write_csv(returns_path, return_rows, ["Date", "Return"])
    exported.append({"name": returns_path.name, "path": str(returns_path), "rows": len(return_rows), "purpose": "QuantStats 일별 수익률"})

    price_by_date: dict[str, dict[str, Any]] = {}
    ohlcv_count = 0
    for item in deep.get("items", []):
        ticker = str(item.get("ticker") or "")
        price_history = (item.get("technicals") or {}).get("price_history") or []
        if not ticker or not price_history:
            continue
        normalized = [
            {
                "Date": row.get("date"), "Open": row.get("open"), "High": row.get("high"),
                "Low": row.get("low"), "Close": row.get("close"), "Volume": row.get("volume"),
            }
            for row in price_history
        ]
        path = EXPORT_DIR / f"ohlcv_{_safe_name(ticker)}.csv"
        _write_csv(path, normalized, ["Date", "Open", "High", "Low", "Close", "Volume"])
        exported.append({"name": path.name, "path": str(path), "rows": len(normalized), "purpose": "Backtesting.py OHLCV"})
        ohlcv_count += 1
        for row in price_history:
            if row.get("date") and row.get("close") is not None:
                price_by_date.setdefault(str(row["date"]), {"Date": row["date"]})[ticker] = row["close"]
    price_rows = [price_by_date[date] for date in sorted(price_by_date)]
    tickers = sorted({key for row in price_rows for key in row if key != "Date"})
    matrix_path = EXPORT_DIR / "price_matrix.csv"
    _write_csv(matrix_path, price_rows, ["Date", *tickers])
    exported.append({"name": matrix_path.name, "path": str(matrix_path), "rows": len(price_rows), "purpose": "PyPortfolioOpt 가격행렬"})

    manifest = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "files": exported,
        "portfolio_return_days": len(return_rows),
        "ohlcv_ticker_count": ohlcv_count,
        "ready": {
            "quantstats": len(return_rows) >= 20,
            "pypfopt": len(tickers) >= 2 and len(price_rows) >= 60,
            "backtesting": ohlcv_count > 0,
        },
    }
    (EXPORT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def load_export_manifest() -> dict[str, Any]:
    return _load_json(EXPORT_DIR / "manifest.json", {"generated_at": None, "files": [], "ready": {}})
