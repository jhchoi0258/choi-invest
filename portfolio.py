from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
PORTFOLIO_PATH = DATA_DIR / "portfolio.json"
ACCOUNT_CASH_PATH = DATA_DIR / "account_cash.json"


def load_account_cash() -> dict[str, Any]:
    if not ACCOUNT_CASH_PATH.exists():
        return {}
    try:
        data = json.loads(ACCOUNT_CASH_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_account_cash(payload: dict[str, Any]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    tmp = ACCOUNT_CASH_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ACCOUNT_CASH_PATH)


def load_portfolio() -> list[dict[str, Any]]:
    if not PORTFOLIO_PATH.exists():
        return []
    try:
        data = json.loads(PORTFOLIO_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def save_portfolio(rows: list[dict[str, Any]]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    PORTFOLIO_PATH.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")


def add_holding(payload: dict[str, str]) -> None:
    ticker = payload.get("ticker", "").strip().upper()
    if not ticker:
        return
    rows = load_portfolio()
    rows.append(
        {
            "id": str(uuid.uuid4()),
            "date": payload.get("date", "").strip() or datetime.now().strftime("%Y-%m-%d"),
            "market": payload.get("market", "").strip() or "US",
            "exchange": payload.get("exchange", "").strip(),
            "ticker": ticker,
            "name": payload.get("name", "").strip() or ticker,
            "sector": payload.get("sector", "").strip() or "Unknown",
            "currency": payload.get("currency", "").strip() or "USD",
            "quantity": payload.get("quantity", "").strip() or "0",
            "average_cost": payload.get("average_cost", "").strip() or payload.get("price", "").strip() or "0",
            "current_price": payload.get("current_price", "").strip() or payload.get("price", "").strip() or "0",
            "price": payload.get("current_price", "").strip() or payload.get("price", "").strip() or "0",
            "target_weight": payload.get("target_weight", "").strip(),
            "thesis": payload.get("thesis", "").strip(),
            "invalidation": payload.get("invalidation", "").strip(),
            "note": payload.get("note", "").strip(),
        }
    )
    save_portfolio(rows)


def delete_holding(row_id: str) -> None:
    save_portfolio([row for row in load_portfolio() if row.get("id") != row_id])


def clear_portfolio() -> None:
    save_portfolio([])


def sync_portfolio_prices() -> dict[str, Any]:
    """Refresh current_price for every holding in portfolio.json using live KIS / Finnhub / Yahoo quotes."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from ticker_lookup import lookup_ticker

    rows = load_portfolio()
    if not rows:
        return {"status": "보유종목 없음", "updated": 0, "total": 0, "errors": []}

    updated_count = 0
    errors: list[str] = []
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")

    def _fetch_one(item: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        tkr = str(item.get("ticker") or "").strip().upper()
        info = lookup_ticker(tkr, use_network=True)
        return str(item.get("id") or tkr), info

    results_by_id: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(rows)))) as executor:
        futures = {executor.submit(_fetch_one, item): item for item in rows}
        for fut in as_completed(futures):
            item = futures[fut]
            try:
                rid, info = fut.result()
                results_by_id[rid] = info
            except Exception as exc:
                errors.append(f"{item.get('ticker')}: {exc}")

    for item in rows:
        rid = str(item.get("id") or item.get("ticker") or "")
        info = results_by_id.get(rid) or {}
        price = info.get("price")
        if price not in (None, "", 0, "0"):
            item["current_price"] = str(price)
            item["price"] = str(price)
            item["price_source"] = str(info.get("source") or "시세 자동조회")
            item["price_updated_at"] = now_iso
            if not item.get("currency") and info.get("currency"):
                item["currency"] = str(info["currency"])
            if (not item.get("sector") or item.get("sector") == "Unknown") and info.get("sector"):
                item["sector"] = str(info["sector"])
            updated_count += 1

    save_portfolio(rows)
    return {"status": "완료", "updated": updated_count, "total": len(rows), "errors": errors}


def seed_starter_portfolio(watchlist_rows: list[dict[str, Any]], usdkrw: float = 1400.0) -> list[dict[str, Any]]:
    """
    Create a balanced ~3,000만 원 simulation starter portfolio from the current watchlist
    using live cached prices so users can immediately inspect VaR, currency split, and stress tests.
    """
    from ticker_lookup import lookup_ticker

    budget_krw_per_slot = 6_000_000.0
    seeded: list[dict[str, Any]] = []
    today = datetime.now().strftime("%Y-%m-%d")
    for stock in (watchlist_rows or [])[:5]:
        tkr = str(stock.get("ticker") or "").strip().upper()
        if not tkr:
            continue
        info = lookup_ticker(tkr, use_network=True)
        currency = str(info.get("currency") or ("KRW" if tkr.endswith((".KS", ".KQ")) else "USD"))
        cur_p = float(info.get("price") or 0.0)
        if cur_p <= 0:
            continue
        unit_krw = cur_p * (usdkrw if currency == "USD" else 1.0)
        qty = max(1, int(budget_krw_per_slot // max(1.0, unit_krw)))
        # Set average cost ~2.5% below current price for a realistic starter simulation
        avg_cost = round(cur_p * 0.975, 2 if currency == "USD" else 0)
        seeded.append(
            {
                "id": str(uuid.uuid4()),
                "date": today,
                "market": "Korea" if currency == "KRW" else "US",
                "exchange": str(info.get("exchange") or ""),
                "ticker": tkr,
                "name": str(stock.get("name") or info.get("name") or tkr),
                "sector": str(info.get("sector") or "AI/반도체"),
                "currency": currency,
                "quantity": str(qty),
                "average_cost": str(avg_cost),
                "current_price": str(cur_p),
                "price": str(cur_p),
                "target_weight": "20",
                "thesis": "모의 체험 포트폴리오 (내 실제 수량·매입가로 변경하거나 삭제 가능)",
                "invalidation": "200일 장기추세선 이탈 또는 분기 실적 가이던스 하향 시 점검",
                "note": f"실시간 시세 자동반영 ({info.get('source', '시세 확인')})",
                "price_updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
        )
    if seeded:
        save_portfolio(seeded)
    return seeded


def import_kis_account_holdings() -> dict[str, Any]:
    """
    Read-only 1-click import of live KIS account holdings into portfolio.json,
    preserving any user-authored thesis/invalidation/target_weight notes for existing tickers.
    """
    import kis_connector
    from ticker_lookup import lookup_ticker

    res = kis_connector.fetch_account_holdings()
    live_rows = res.get("holdings") or []
    existing_by_ticker = {str(r.get("ticker") or "").upper(): r for r in load_portfolio()}

    merged: list[dict[str, Any]] = []
    today = datetime.now().strftime("%Y-%m-%d")
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")

    for h in live_rows:
        tkr = str(h.get("ticker") or "").upper()
        prev = existing_by_ticker.get(tkr, {})
        sector = str(prev.get("sector") or "")
        if not sector or sector == "Unknown":
            info = lookup_ticker(tkr, use_network=False)
            sector = str(info.get("sector") or ("AI/반도체" if tkr in {"005930.KS", "000660.KS", "NVDA"} else "기타 우량주"))
        merged.append(
            {
                "id": str(prev.get("id") or uuid.uuid4()),
                "date": str(prev.get("date") or today),
                "market": str(h.get("market") or "Korea"),
                "exchange": str(h.get("exchange") or "KRX"),
                "ticker": tkr,
                "name": str(h.get("name") or prev.get("name") or tkr),
                "sector": sector,
                "currency": str(h.get("currency") or "KRW"),
                "quantity": str(h.get("quantity")),
                "average_cost": str(h.get("average_cost")),
                "current_price": str(h.get("current_price")),
                "price": str(h.get("current_price")),
                "target_weight": str(prev.get("target_weight") or ""),
                "thesis": str(prev.get("thesis") or f"한투 실계좌({res.get('account_masked')}) 잔고 동기화"),
                "invalidation": str(prev.get("invalidation") or "200일선 이탈 또는 실적 가이던스 훼손 시 비중 점검"),
                "note": f"한투 읽기전용 실계좌 동기화 ({now_iso[:16]})",
                "price_source": "한국투자증권 실계좌 조회",
                "price_updated_at": now_iso,
            }
        )

    if merged:
        save_portfolio(merged)
    save_account_cash(
        {
            "account_masked": res.get("account_masked", ""),
            "cash_krw": float(res.get("cash_krw") or 0.0) if res.get("cash_krw") is not None else 0.0,
            "cash_usd": float(res.get("cash_usd") or 0.0) if res.get("cash_usd") is not None else 0.0,
            "has_kis_cash": (res.get("cash_krw") is not None) or (res.get("cash_usd") is not None),
            "fetched_at": res.get("fetched_at") or now_iso,
        }
    )
    return {
        "status": "완료" if merged else "보유주식 0건",
        "account_masked": res.get("account_masked", ""),
        "imported_count": len(merged),
        "cash_krw": res.get("cash_krw"),
        "cash_usd": res.get("cash_usd"),
        "warnings": res.get("warnings", []),
    }
