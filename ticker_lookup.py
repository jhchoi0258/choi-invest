from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from app_settings import get_api_key
from data_connectors import data_go_kr_stock_latest
from kis_connector import quote as kis_quote


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CACHE_PATH = DATA_DIR / "ticker_cache.json"
SAMPLE_DATA_PATH = BASE_DIR / "sample_data.json"


def k(value: str) -> str:
    return value.encode("ascii").decode("unicode_escape")


TICKER_SECTORS = {
    "005930.KS": k("\\ubc18\\ub3c4\\uccb4/AI"),
    "000660.KS": k("\\ubc18\\ub3c4\\uccb4/AI"),
    "035420.KS": k("\\ud50c\\ub7ab\\ud3fc/\\uc778\\ud130\\ub137"),
    "AAPL": k("\\ube45\\ud14c\\ud06c/\\ud074\\ub77c\\uc6b0\\ub4dc"),
    "MSFT": k("\\ube45\\ud14c\\ud06c/\\ud074\\ub77c\\uc6b0\\ub4dc"),
    "NVDA": k("\\ubc18\\ub3c4\\uccb4/AI"),
}

TICKER_EXCHANGES = {
    "005930.KS": "Korea Exchange",
    "000660.KS": "Korea Exchange",
    "035420.KS": "Korea Exchange",
    "AAPL": "NASDAQ",
    "MSFT": "NASDAQ",
    "NVDA": "NASDAQ",
}

SECTOR_LABELS = {
    "Technology": k("\\ube45\\ud14c\\ud06c/\\ud074\\ub77c\\uc6b0\\ub4dc"),
    "Consumer Cyclical": k("\\uc18c\\ube44/\\uc720\\ud1b5"),
    "Consumer Defensive": k("\\uc18c\\ube44/\\uc720\\ud1b5"),
    "Financial Services": k("\\uae08\\uc735"),
    "Healthcare": k("\\ud5ec\\uc2a4\\ucf00\\uc5b4/\\ubc14\\uc774\\uc624"),
    "Energy": k("\\uc5d0\\ub108\\uc9c0/\\uc6d0\\uc790\\uc7ac"),
    "Industrials": k("\\uc0b0\\uc5c5\\uc7ac"),
    "Communication Services": k("\\ud50c\\ub7ab\\ud3fc/\\uc778\\ud130\\ub137"),
    "Basic Materials": k("\\uc5d0\\ub108\\uc9c0/\\uc6d0\\uc790\\uc7ac"),
    "Real Estate": k("\\ubd80\\ub3d9\\uc0b0/\\ub9ac\\uce20"),
    "Utilities": k("\\uc720\\ud2f8\\ub9ac\\ud2f0"),
}


def normalize_sector(sector: str, symbol: str) -> str:
    if symbol in TICKER_SECTORS:
        return TICKER_SECTORS[symbol]
    return SECTOR_LABELS.get(sector, sector)


def load_json(path: Path, fallback: Any) -> Any:
    if not path.exists():
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError):
        return fallback


def save_cache(cache: dict[str, Any]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    CACHE_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")


def normalize_ticker(ticker: str) -> str:
    symbol = ticker.strip().upper()
    if symbol.isdigit() and len(symbol) == 6:
        return f"{symbol}.KS"
    return symbol


def market_from_symbol(symbol: str, exchange: str = "") -> str:
    exchange_upper = exchange.upper()
    if symbol.endswith((".KS", ".KQ")) or exchange_upper in {"KSC", "KOE", "KRX"}:
        return "Korea"
    if symbol.endswith("-USD"):
        return "Crypto"
    return "US"


def currency_from_market(market: str) -> str:
    if market == "Korea":
        return "KRW"
    if market == "Crypto":
        return "USD"
    return "USD"


def fallback_lookup(symbol: str) -> dict[str, Any]:
    normalized = normalize_ticker(symbol)
    clean = normalized.replace(".KS", "").replace(".KQ", "")
    cache = load_json(CACHE_PATH, {})
    for key in {normalized, clean, symbol.upper()}:
        if key in cache:
            cached = dict(cache[key])
            cached_symbol = str(cached.get("ticker") or normalized)
            if cached_symbol in TICKER_SECTORS:
                cached["sector"] = TICKER_SECTORS[cached_symbol]
            if cached_symbol in TICKER_EXCHANGES:
                cached["exchange"] = TICKER_EXCHANGES[cached_symbol]
            cached["source"] = cached.get("source", k("\\uce90\\uc2dc"))
            return cached

    sample = load_json(SAMPLE_DATA_PATH, {})
    for row in sample.get("stocks", []):
        row_symbol = str(row.get("ticker", "")).upper()
        if row_symbol in {normalized, clean} or row_symbol.replace(".KS", "").replace(".KQ", "") == clean:
            market = row.get("market") or market_from_symbol(row_symbol)
            return {
                "ticker": row_symbol,
                "name": row.get("name") or row_symbol,
                "market": market,
                "exchange": TICKER_EXCHANGES.get(row_symbol, "Korea Exchange" if market == "Korea" else ""),
                "sector": row.get("sector") or TICKER_SECTORS.get(row_symbol, ""),
                "currency": row.get("currency") or currency_from_market(market),
                "price": row.get("price") or "",
                "source": k("\\uae30\\ubcf8 \\uad00\\uc2ec\\uc885\\ubaa9"),
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            }

    market = market_from_symbol(normalized)
    return {
        "ticker": normalized,
        "name": normalized,
        "market": market,
        "exchange": TICKER_EXCHANGES.get(normalized, "Korea Exchange" if market == "Korea" else ""),
        "sector": TICKER_SECTORS.get(normalized, ""),
        "currency": currency_from_market(market),
        "price": "",
        "source": k("\\ucd94\\uc815"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }


def fetch_json(url: str, timeout: int = 8) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": "investment-direction-dashboard/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def yahoo_quote(symbol: str) -> dict[str, Any]:
    encoded = urllib.parse.quote(symbol, safe="")
    quote_url = f"https://query1.finance.yahoo.com/v7/finance/quote?symbols={encoded}"
    quote_payload = fetch_json(quote_url)
    quote = (quote_payload.get("quoteResponse", {}).get("result") or [{}])[0]
    if not quote:
        raise ValueError("Yahoo quote empty")

    sector = ""
    try:
        summary_url = f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{encoded}?modules=assetProfile"
        summary_payload = fetch_json(summary_url)
        result = (summary_payload.get("quoteSummary", {}).get("result") or [{}])[0]
        sector = normalize_sector((result.get("assetProfile") or {}).get("sector") or "", symbol)
    except Exception:
        sector = ""

    exchange = quote.get("fullExchangeName") or quote.get("exchange") or ""
    market = market_from_symbol(symbol, exchange)
    currency = quote.get("currency") or currency_from_market(market)
    price = quote.get("regularMarketPrice") or quote.get("postMarketPrice") or quote.get("preMarketPrice") or ""
    return {
        "ticker": quote.get("symbol") or symbol,
        "name": quote.get("longName") or quote.get("shortName") or symbol,
        "market": market,
        "exchange": exchange,
        "sector": sector,
        "currency": currency,
        "price": price,
        "source": "Yahoo Finance",
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }


def finnhub_quote(symbol: str, api_key: str) -> dict[str, Any]:
    if symbol.endswith((".KS", ".KQ")):
        raise ValueError("Finnhub 무료 시세 보조는 미국 티커에만 사용합니다.")
    token = urllib.parse.quote(api_key, safe="")
    encoded = urllib.parse.quote(symbol, safe="")
    quote = fetch_json(f"https://finnhub.io/api/v1/quote?symbol={encoded}&token={token}")
    profile = fetch_json(f"https://finnhub.io/api/v1/stock/profile2?symbol={encoded}&token={token}")
    price = quote.get("c")
    if not price:
        raise ValueError("Finnhub 현재가가 없습니다.")
    return {
        "ticker": profile.get("ticker") or symbol,
        "name": profile.get("name") or symbol,
        "market": "US",
        "exchange": profile.get("exchange") or "US",
        "sector": normalize_sector(profile.get("finnhubIndustry") or "", symbol),
        "currency": profile.get("currency") or "USD",
        "price": price,
        "previous_close": quote.get("pc"),
        "day_high": quote.get("h"),
        "day_low": quote.get("l"),
        "source": "Finnhub",
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def alpha_vantage_quote(symbol: str, api_key: str) -> dict[str, Any]:
    params = urllib.parse.urlencode({"function": "GLOBAL_QUOTE", "symbol": symbol, "apikey": api_key})
    payload = fetch_json(f"https://www.alphavantage.co/query?{params}")
    quote = payload.get("Global Quote") or {}
    raw_price = quote.get("05. price")
    if not raw_price:
        raise ValueError(payload.get("Note") or payload.get("Information") or "Alpha Vantage 현재가가 없습니다.")
    market = market_from_symbol(symbol)
    return {
        "ticker": quote.get("01. symbol") or symbol,
        "name": symbol,
        "market": market,
        "exchange": TICKER_EXCHANGES.get(symbol, ""),
        "sector": TICKER_SECTORS.get(symbol, ""),
        "currency": currency_from_market(market),
        "price": float(raw_price),
        "previous_close": quote.get("08. previous close"),
        "source": "Alpha Vantage",
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def lookup_ticker(ticker: str, use_network: bool = True) -> dict[str, Any]:
    symbol = normalize_ticker(ticker)
    if not symbol:
        return {"error": k("\\ud2f0\\ucee4\\ub97c \\uc785\\ub825\\ud574 \\uc8fc\\uc138\\uc694.")}

    fallback = fallback_lookup(symbol)
    if not use_network:
        return fallback

    try:
        info = yahoo_quote(symbol)
        merged = {**fallback, **{key: value for key, value in info.items() if value not in ("", None)}}
        if symbol.endswith((".KS", ".KQ")):
            official_key = get_api_key("data_go_kr")
            if official_key:
                try:
                    official = data_go_kr_stock_latest(official_key, symbol.split(".")[0])
                    merged["official_close"] = official.get("value")
                    merged["official_date"] = official.get("date")
                    merged["official_source"] = "금융위원회 주식시세정보"
                    if not merged.get("name"):
                        merged["name"] = official.get("name")
                except Exception as exc:
                    merged["official_warning"] = str(exc)
        cache = load_json(CACHE_PATH, {})
        cache[symbol] = merged
        cache[symbol.replace(".KS", "").replace(".KQ", "")] = merged
        save_cache(cache)
        return merged
    except Exception as exc:
        fallback["warning"] = f"Yahoo Finance: {exc}"
        return fallback


def lookup_ticker(ticker: str, use_network: bool = True) -> dict[str, Any]:
    symbol = normalize_ticker(ticker)
    if not symbol:
        return {"error": "티커를 입력해 주세요."}
    fallback = fallback_lookup(symbol)
    if not use_network:
        return fallback

    provider_errors: list[str] = []
    providers: list[tuple[str, Any]] = []
    finnhub_key = get_api_key("finnhub")
    alpha_key = get_api_key("alpha_vantage")
    kis_ready = bool(get_api_key("kis_app_key") and get_api_key("kis_app_secret"))
    if symbol.endswith((".KS", ".KQ")) and kis_ready:
        providers.append(("한국투자증권 Open API", lambda: kis_quote(symbol, fallback.get("exchange", ""))))
    if finnhub_key and not symbol.endswith((".KS", ".KQ")):
        providers.append(("Finnhub", lambda: finnhub_quote(symbol, finnhub_key)))
    if kis_ready and not symbol.endswith((".KS", ".KQ")):
        providers.append(("한국투자증권 Open API", lambda: kis_quote(symbol, fallback.get("exchange", ""))))
    providers.append(("Yahoo Finance", lambda: yahoo_quote(symbol)))
    if alpha_key:
        providers.append(("Alpha Vantage", lambda: alpha_vantage_quote(symbol, alpha_key)))

    for provider_name, provider in providers:
        try:
            info = provider()
        except Exception as exc:
            provider_errors.append(f"{provider_name}: {exc}")
            continue
        merged = {**fallback, **{key: value for key, value in info.items() if value not in ("", None)}}
        if symbol.endswith((".KS", ".KQ")):
            official_key = get_api_key("data_go_kr")
            if official_key:
                try:
                    official = data_go_kr_stock_latest(official_key, symbol.split(".")[0])
                    merged["official_close"] = official.get("value")
                    merged["official_date"] = official.get("date")
                    merged["official_source"] = "금융위원회 주식시세정보"
                    if not merged.get("name"):
                        merged["name"] = official.get("name")
                except Exception as exc:
                    merged["official_warning"] = str(exc)
        cache = load_json(CACHE_PATH, {})
        cache[symbol] = merged
        cache[symbol.replace(".KS", "").replace(".KQ", "")] = merged
        save_cache(cache)
        return merged

    fallback["warning"] = " / ".join(provider_errors)
    fallback["source"] = fallback.get("source") or "로컬 캐시"
    return fallback


def enrich_fields(fields: dict[str, str]) -> dict[str, str]:
    ticker = fields.get("ticker", "")
    if not ticker:
        return fields
    info = lookup_ticker(ticker)
    enriched = dict(fields)
    mapping = {
        "ticker": "ticker",
        "name": "name",
        "market": "market",
        "exchange": "exchange",
        "sector": "sector",
        "currency": "currency",
    }
    for field, info_key in mapping.items():
        if field == "ticker" and info.get(info_key):
            enriched[field] = str(info[info_key])
        elif not enriched.get(field) and info.get(info_key):
            enriched[field] = str(info[info_key])
    if not enriched.get("price") and info.get("price"):
        enriched["price"] = str(info["price"])
    if not enriched.get("entry_price") and info.get("price"):
        enriched["entry_price"] = str(info["price"])
    return enriched
