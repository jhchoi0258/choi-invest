from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

from app_settings import get_api_key
from investment_engine import load_analysis
from ticker_lookup import lookup_ticker


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DEEP_RESEARCH_PATH = DATA_DIR / "deep_research.json"


def k(value: str) -> str:
    return value.encode("ascii").decode("unicode_escape")


def fetch_json(url: str, timeout: int = 12) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": "investment-direction-dashboard/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def yahoo_summary(symbol: str) -> dict[str, Any]:
    modules = ",".join(
        [
            "price",
            "summaryDetail",
            "defaultKeyStatistics",
            "financialData",
            "calendarEvents",
            "earningsTrend",
            "recommendationTrend",
            "assetProfile",
        ]
    )
    encoded = urllib.parse.quote(symbol, safe="")
    url = f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{encoded}?modules={modules}"
    payload = fetch_json(url)
    return (payload.get("quoteSummary", {}).get("result") or [{}])[0]


def yahoo_chart(symbol: str, range_value: str = "1y", interval: str = "1d") -> dict[str, Any]:
    encoded = urllib.parse.quote(symbol, safe="")
    return fetch_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range={range_value}&interval={interval}")


def raw_value(obj: Any) -> Any:
    if isinstance(obj, dict):
        if "raw" in obj:
            return obj.get("raw")
        if "fmt" in obj:
            return obj.get("fmt")
    return obj


def get_nested(payload: dict[str, Any], section: str, key: str, default: Any = None) -> Any:
    return raw_value((payload.get(section) or {}).get(key, default))


def pct(value: Any) -> Any:
    try:
        return round(float(value) * 100, 2)
    except (TypeError, ValueError):
        return None


def round_num(value: Any, digits: int = 2) -> Any:
    try:
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return None
        return round(float(value), digits)
    except (TypeError, ValueError):
        return value


def _exchange_session_date(timestamp: int, symbol: str, tz_name: str = "") -> str:
    if ZoneInfo is not None and tz_name:
        try:
            return datetime.fromtimestamp(int(timestamp), tz=ZoneInfo(tz_name)).strftime("%Y-%m-%d")
        except Exception:
            pass
    dt_utc = datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
    sym_up = symbol.upper()
    if sym_up.endswith((".KS", ".KQ")) or sym_up in {"^KS11", "^KQ11"} or "Seoul" in tz_name:
        return (dt_utc + timedelta(hours=9)).strftime("%Y-%m-%d")
    if "London" in tz_name or sym_up == "KRW=X":
        y = dt_utc.year
        mar31 = datetime(y, 3, 31, 1, 0, tzinfo=timezone.utc)
        bst_start = mar31 - timedelta(days=(mar31.weekday() + 1) % 7)
        oct31 = datetime(y, 10, 31, 1, 0, tzinfo=timezone.utc)
        bst_end = oct31 - timedelta(days=(oct31.weekday() + 1) % 7)
        offset_h = 1 if bst_start <= dt_utc < bst_end else 0
        return (dt_utc + timedelta(hours=offset_h)).strftime("%Y-%m-%d")
    y = dt_utc.year
    mar1 = datetime(y, 3, 1, 7, 0, tzinfo=timezone.utc)
    first_sun_mar = mar1 + timedelta(days=(6 - mar1.weekday()) % 7)
    dst_start = first_sun_mar + timedelta(days=7)
    nov1 = datetime(y, 11, 1, 6, 0, tzinfo=timezone.utc)
    dst_end = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
    offset_h = -4 if dst_start <= dt_utc < dst_end else -5
    return (dt_utc + timedelta(hours=offset_h)).strftime("%Y-%m-%d")


def _compute_field_coverage(row: dict[str, Any]) -> int:
    has_pe = row.get("forward_pe") not in (None, "") or row.get("trailing_pe") not in (None, "")
    other_fields = [
        "price",
        "price_to_book",
        "profit_margin",
        "revenue_growth",
        "return_on_equity",
        "debt_to_equity",
        "current_ratio",
        "beta",
        "earnings_date",
    ]
    present = (1 if has_pe else 0) + sum(row.get(k_f) not in (None, "") for k_f in other_fields)
    return round(present / (1 + len(other_fields)) * 100)


def chart_metrics(symbol: str) -> dict[str, Any]:
    payload = yahoo_chart(symbol)
    result = payload["chart"]["result"][0]
    meta_tz = str((result.get("meta") or {}).get("exchangeTimezoneName") or "")
    quote = result["indicators"]["quote"][0]
    timestamps = result.get("timestamp") or []
    by_date: dict[str, dict[str, Any]] = {}
    for index, timestamp in enumerate(timestamps):
        close = (quote.get("close") or [])[index] if index < len(quote.get("close") or []) else None
        if close is None:
            continue
        day_str = _exchange_session_date(int(timestamp), symbol, meta_tz)
        by_date[day_str] = {
            "date": day_str,
            "open": round_num((quote.get("open") or [])[index]) if index < len(quote.get("open") or []) else None,
            "high": round_num((quote.get("high") or [])[index]) if index < len(quote.get("high") or []) else None,
            "low": round_num((quote.get("low") or [])[index]) if index < len(quote.get("low") or []) else None,
            "close": round_num(close),
            "volume": round_num((quote.get("volume") or [])[index], 0) if index < len(quote.get("volume") or []) else None,
        }
    history = [by_date[d] for d in sorted(by_date)]
    closes = [float(row["close"]) for row in history]
    if not closes:
        return {}
    last = closes[-1]

    def ret(days: int) -> Any:
        if len(closes) <= days or closes[-days - 1] == 0:
            return None
        return round((last / closes[-days - 1] - 1) * 100, 2)

    sma50 = sum(closes[-50:]) / min(50, len(closes))
    sma200 = sum(closes[-200:]) / min(200, len(closes))
    high = max(closes)
    low = min(closes)
    returns = []
    for idx in range(1, min(21, len(closes))):
        if closes[-idx - 1]:
            returns.append(closes[-idx] / closes[-idx - 1] - 1)
    volatility = None
    if returns:
        mean = sum(returns) / len(returns)
        variance = sum((row - mean) ** 2 for row in returns) / max(1, len(returns) - 1) if len(returns) > 1 else 0.0
        volatility = round((variance ** 0.5) * (252 ** 0.5) * 100, 2)
    return {
        "price": round_num(last),
        "chart_close": round_num(last),
        "chart_as_of": history[-1]["date"],
        "return_1m": ret(21),
        "return_3m": ret(63),
        "return_6m": ret(126),
        "distance_sma50": round((last / sma50 - 1) * 100, 2) if sma50 else None,
        "distance_sma200": round((last / sma200 - 1) * 100, 2) if sma200 else None,
        "drawdown_52w": round((last / high - 1) * 100, 2) if high else None,
        "range_position_52w": round((last - low) / (high - low) * 100, 1) if high != low else None,
        "volatility_20d": volatility,
        "price_history": history[-260:],
    }


def parse_earnings_date(calendar: dict[str, Any]) -> str:
    earnings = calendar.get("earnings") or {}
    dates = earnings.get("earningsDate") or []
    if not dates:
        return ""
    first = raw_value(dates[0])
    try:
        return datetime.fromtimestamp(int(first)).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return str(first)


def _daily_returns_by_date(history: list[dict[str, Any]]) -> dict[str, float]:
    rows = [
        (str(r.get("date")), float(r["close"]))
        for r in (history or [])
        if r.get("date") and r.get("close") not in (None, "", 0)
    ]
    rows.sort(key=lambda x: x[0])
    out: dict[str, float] = {}
    for idx in range(1, len(rows)):
        prev_c = rows[idx - 1][1]
        cur_c = rows[idx][1]
        if prev_c > 0:
            out[rows[idx][0]] = cur_c / prev_c - 1.0
    return out


def compute_empirical_beta(stock_history: list[dict[str, Any]], benchmark_returns: dict[str, float]) -> float | None:
    """Compute empirical 1-year daily return Beta = Cov(r_stock, r_bench) / Var(r_bench)."""
    if not stock_history or not benchmark_returns:
        return None
    stock_rets = _daily_returns_by_date(stock_history)
    common = sorted(set(stock_rets) & set(benchmark_returns))
    if len(common) < 60:
        return None
    xs = [benchmark_returns[d] for d in common]
    ys = [stock_rets[d] for d in common]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    var_x = sum((x - mean_x) ** 2 for x in xs)
    if var_x <= 1e-12:
        return None
    cov_xy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    beta = cov_xy / var_x
    return round(max(0.15, min(3.2, beta)), 2)


def finnhub_bundle(symbol: str, api_key: str) -> dict[str, Any]:
    if symbol.endswith((".KS", ".KQ")):
        return {}
    token = urllib.parse.quote(api_key, safe="")
    encoded = urllib.parse.quote(symbol, safe="")

    warnings: list[str] = []

    def call(path: str, fallback: Any) -> Any:
        separator = "&" if "?" in path else "?"
        for attempt in range(2):
            try:
                return fetch_json(f"https://finnhub.io/api/v1/{path}{separator}token={token}")
            except urllib.error.HTTPError as exc:
                if exc.code in {401, 403, 404} or attempt == 1:
                    warnings.append(f"{path.split('?')[0]}: HTTP {exc.code}")
                    return fallback
            except Exception as exc:
                if attempt == 1:
                    warnings.append(f"{path.split('?')[0]}: {exc}")
                    return fallback
            time.sleep(0.8)
        return fallback

    profile = call(f"stock/profile2?symbol={encoded}", {})
    quote = call(f"quote?symbol={encoded}", {})
    metrics_payload = call(f"stock/metric?symbol={encoded}&metric=all", {})
    recommendations = call(f"stock/recommendation?symbol={encoded}", [])
    today = datetime.now().date()
    earnings = call(
        f"calendar/earnings?from={today.isoformat()}&to={(today + timedelta(days=120)).isoformat()}&symbol={encoded}",
        {},
    )
    metric = metrics_payload.get("metric") or {}
    rec = recommendations[0] if isinstance(recommendations, list) and recommendations else {}
    earnings_rows = earnings.get("earningsCalendar") or []
    next_earnings = earnings_rows[0].get("date", "") if earnings_rows else ""
    return {
        "name": profile.get("name") or symbol,
        "sector": profile.get("finnhubIndustry") or "",
        "currency": profile.get("currency") or "USD",
        "exchange": profile.get("exchange") or "US",
        "market_cap": round_num(profile.get("marketCapitalization") * 1_000_000 if profile.get("marketCapitalization") else None),
        "price": quote.get("c"),
        "trailing_pe": metric.get("peTTM") or metric.get("peNormalizedAnnual") or metric.get("peBasicExclExtraTTM"),
        "forward_pe": metric.get("forwardPE"),
        "price_to_book": metric.get("pbAnnual") or metric.get("pbQuarterly"),
        "enterprise_to_ebitda": metric.get("evEbitdaTTM") or metric.get("enterpriseValueEbitdaAnnual"),
        "beta": metric.get("beta"),
        "dividend_yield": metric.get("dividendYieldIndicatedAnnual") or metric.get("dividendYield5Y"),
        "profit_margin": metric.get("netProfitMarginTTM") or metric.get("netProfitMarginAnnual"),
        "operating_margin": metric.get("operatingMarginTTM") or metric.get("operatingMarginAnnual"),
        "revenue_growth": metric.get("revenueGrowthTTMYoy") or metric.get("revenueGrowth3Y"),
        "earnings_growth": metric.get("epsGrowthTTMYoy") or metric.get("epsGrowth3Y"),
        "return_on_equity": metric.get("roeTTM") or metric.get("roeAnnual"),
        "debt_to_equity": pct(metric.get("totalDebt/totalEquityAnnual") or metric.get("totalDebt/totalEquityQuarterly")),
        "current_ratio": metric.get("currentRatioAnnual") or metric.get("currentRatioQuarterly"),
        "free_cashflow": metric.get("freeCashFlowTTM") or metric.get("freeCashFlowAnnual"),
        "target_mean_price": None,
        "analyst_count": None,
        "earnings_date": next_earnings,
        "recommendation": {
            "strong_buy": rec.get("strongBuy", 0),
            "buy": rec.get("buy", 0),
            "hold": rec.get("hold", 0),
            "sell": rec.get("sell", 0),
            "strong_sell": rec.get("strongSell", 0),
        },
        "source": "Finnhub",
        "finnhub_warning": " / ".join(warnings),
    }


def collect_ticker(symbol: str, name: str = "", fast_quotes_only: bool = False) -> dict[str, Any]:
    chart: dict[str, Any] = {}
    chart_error = ""
    try:
        chart = chart_metrics(symbol)
    except Exception as exc:
        chart_error = str(exc)

    row: dict[str, Any] = {}
    source_names: list[str] = []
    if not fast_quotes_only:
        try:
            summary = yahoo_summary(symbol)
            if summary:
                financial = summary.get("financialData") or {}
                recommendation = summary.get("recommendationTrend") or {}
                trends = recommendation.get("trend") or []
                recent_rec = trends[0] if trends else {}
                row = {
                    "name": get_nested(summary, "price", "longName", name) or get_nested(summary, "price", "shortName", name),
                    "sector": get_nested(summary, "assetProfile", "sector", ""),
                    "industry": get_nested(summary, "assetProfile", "industry", ""),
                    "currency": get_nested(summary, "price", "currency", ""),
                    "exchange": get_nested(summary, "price", "exchangeName", ""),
                    "market_cap": get_nested(summary, "price", "marketCap", None),
                    "price": chart.get("price") or get_nested(summary, "price", "regularMarketPrice", None),
                    "trailing_pe": get_nested(summary, "summaryDetail", "trailingPE", None),
                    "forward_pe": get_nested(summary, "summaryDetail", "forwardPE", None),
                    "price_to_book": get_nested(summary, "defaultKeyStatistics", "priceToBook", None),
                    "enterprise_to_ebitda": get_nested(summary, "defaultKeyStatistics", "enterpriseToEbitda", None),
                    "beta": get_nested(summary, "summaryDetail", "beta", None),
                    "dividend_yield": pct(get_nested(summary, "summaryDetail", "dividendYield", None)),
                    "profit_margin": pct(get_nested(summary, "financialData", "profitMargins", None)),
                    "operating_margin": pct(get_nested(summary, "financialData", "operatingMargins", None)),
                    "revenue_growth": pct(get_nested(summary, "financialData", "revenueGrowth", None)),
                    "earnings_growth": pct(get_nested(summary, "financialData", "earningsGrowth", None)),
                    "return_on_equity": pct(get_nested(summary, "financialData", "returnOnEquity", None)),
                    "debt_to_equity": get_nested(summary, "financialData", "debtToEquity", None),
                    "current_ratio": get_nested(summary, "financialData", "currentRatio", None),
                    "free_cashflow": get_nested(summary, "financialData", "freeCashflow", None),
                    "target_mean_price": get_nested(summary, "financialData", "targetMeanPrice", None),
                    "recommendation_mean": get_nested(summary, "financialData", "recommendationMean", None),
                    "analyst_count": get_nested(summary, "financialData", "numberOfAnalystOpinions", None),
                    "earnings_date": parse_earnings_date(summary.get("calendarEvents") or {}),
                    "recommendation": {
                        "strong_buy": recent_rec.get("strongBuy", 0), "buy": recent_rec.get("buy", 0),
                        "hold": recent_rec.get("hold", 0), "sell": recent_rec.get("sell", 0),
                        "strong_sell": recent_rec.get("strongSell", 0),
                    },
                }
                source_names.append("Yahoo Finance")
        except Exception:
            pass

    finnhub_key = get_api_key("finnhub")
    if finnhub_key and not symbol.endswith((".KS", ".KQ")) and not fast_quotes_only:
        try:
            finnhub = finnhub_bundle(symbol, finnhub_key)
            if finnhub:
                for key, value in finnhub.items():
                    if value not in (None, "", {}):
                        row[key] = value
                source_names.append("Finnhub")
        except Exception as exc:
            row["finnhub_warning"] = str(exc)

    # US stocks: fallback/supplement live price + PER/PBR/MarketCap via KIS overseas_price_detail when available
    if not symbol.endswith((".KS", ".KQ")) and get_api_key("kis_app_key") and get_api_key("kis_app_secret"):
        if fast_quotes_only or row.get("price") in (None, "") or row.get("trailing_pe") in (None, ""):
            try:
                import kis_connector

                us_q = kis_connector.overseas_price_detail(symbol)
                if us_q.get("price"):
                    row["price"] = us_q["price"]
                if row.get("trailing_pe") in (None, "") and us_q.get("per"):
                    row["trailing_pe"] = us_q["per"]
                if row.get("price_to_book") in (None, "") and us_q.get("pbr"):
                    row["price_to_book"] = us_q["pbr"]
                if row.get("market_cap") in (None, "") and us_q.get("market_cap"):
                    row["market_cap"] = us_q["market_cap"]
                source_names.append("한국투자증권 Open API")
            except Exception:
                pass

    # Korean stocks: enrich with official KIS Open API live valuation (PER/PBR/MarketCap) & 20D Foreign/Institutional Flow
    if symbol.endswith((".KS", ".KQ")) and get_api_key("kis_app_key") and get_api_key("kis_app_secret"):
        try:
            import kis_connector

            kis_q = kis_connector.domestic_quote(symbol)
            if kis_q.get("price"):
                row["price"] = kis_q["price"]
            if row.get("trailing_pe") in (None, "") and kis_q.get("per"):
                row["trailing_pe"] = kis_q["per"]
            if row.get("price_to_book") in (None, "") and kis_q.get("pbr"):
                row["price_to_book"] = kis_q["pbr"]
            if row.get("market_cap") in (None, "") and kis_q.get("market_cap"):
                row["market_cap"] = kis_q["market_cap"]
            row["currency"] = "KRW"
            row["exchange"] = kis_q.get("exchange") or "KRX"
            flow = kis_connector.domestic_investor_flow(symbol, kis_q)
            if flow:
                row["kis_supply"] = flow
            source_names.append("한국투자증권 Open API(시세·외인/기관수급)")
        except Exception as exc:
            row["kis_warning"] = str(exc)

    lookup = lookup_ticker(symbol, use_network=not bool(row.get("price")))
    row.update(
        {
            "ticker": symbol,
            "name": row.get("name") or lookup.get("name") or name or symbol,
            "sector": row.get("sector") or lookup.get("sector") or "",
            "currency": row.get("currency") or lookup.get("currency") or "",
            "exchange": row.get("exchange") or lookup.get("exchange") or "",
            "price": row.get("price") or chart.get("price") or lookup.get("price"),
            "technicals": chart,
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source": " + ".join(dict.fromkeys(source_names + (["Yahoo Finance chart"] if chart else []))) or lookup.get("source", "로컬 캐시"),
        }
    )
    if chart_error:
        row["chart_warning"] = chart_error
    if row.get("price") and row.get("target_mean_price"):
        try:
            row["target_upside"] = round((float(row["target_mean_price"]) / float(row["price"]) - 1) * 100, 2)
        except (TypeError, ValueError, ZeroDivisionError):
            row["target_upside"] = None

    # Build analyst consensus digest when recommendation counts or target upside exist
    rec_obj = row.get("recommendation") if isinstance(row.get("recommendation"), dict) else {}
    sb = int(rec_obj.get("strong_buy") or 0)
    b = int(rec_obj.get("buy") or 0)
    h = int(rec_obj.get("hold") or 0)
    s = int(rec_obj.get("sell") or 0)
    ss = int(rec_obj.get("strong_sell") or 0)
    rec_tot = sb + b + h + s + ss
    if rec_tot > 0 or row.get("target_upside") is not None:
        buy_pct = round((sb + b) / rec_tot * 100.0, 1) if rec_tot > 0 else None
        upside = row.get("target_upside")
        if buy_pct is not None and buy_pct >= 75:
            c_label, c_tone = "월가 매수 컨센서스 강세", "positive"
        elif buy_pct is not None and buy_pct >= 55:
            c_label, c_tone = "매수 우위 컨센서스", "positive"
        elif buy_pct is not None and buy_pct < 40:
            c_label, c_tone = "투자의견 신중·중립", "caution"
        else:
            c_label, c_tone = "컨센서스 양호", "caution"
        row["analyst_digest"] = {
            "total_analysts": rec_tot,
            "buy_pct": buy_pct,
            "hold_count": h,
            "sell_count": s + ss,
            "target_mean_price": row.get("target_mean_price"),
            "target_upside": upside,
            "label": c_label,
            "tone": c_tone,
        }
    row["field_coverage"] = _compute_field_coverage(row)
    if not row.get("price"):
        raise RuntimeError("현재가와 차트 데이터를 수집하지 못했습니다.")
    return row


def load_deep_research() -> dict[str, Any]:
    if not DEEP_RESEARCH_PATH.exists():
        return {"generated_at": None, "items": [], "errors": []}
    try:
        return json.loads(DEEP_RESEARCH_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"generated_at": None, "items": [], "errors": []}


DEEP_CACHE_FIELDS = [
    "industry", "market_cap", "trailing_pe", "forward_pe", "price_to_book", "enterprise_to_ebitda",
    "beta", "dividend_yield", "profit_margin", "operating_margin", "revenue_growth", "earnings_growth",
    "return_on_equity", "debt_to_equity", "current_ratio", "free_cashflow", "target_mean_price",
    "target_upside", "recommendation_mean", "analyst_count", "earnings_date", "recommendation",
    "kis_supply", "analyst_digest",
]


def merge_recent_detail_cache(current: dict[str, Any], previous: dict[str, Any]) -> dict[str, Any]:
    if not previous:
        return current
    try:
        updated = datetime.fromisoformat(str(previous.get("updated_at", "")).replace("Z", "+00:00"))
        if updated.tzinfo is not None:
            updated = updated.astimezone().replace(tzinfo=None)
        if datetime.now() - updated > timedelta(days=14):
            return current
    except ValueError:
        return current
    retained: list[str] = []
    for field in DEEP_CACHE_FIELDS:
        if current.get(field) in (None, "", {}) and previous.get(field) not in (None, "", {}):
            if field == "forward_pe":
                if (
                    previous.get("forward_pe") == previous.get("trailing_pe")
                    and "Yahoo Finance +" not in str(previous.get("source") or "")
                    and "Finnhub" not in str(previous.get("source") or "")
                ):
                    continue
            if field == "earnings_date" and (
                previous.get("earnings_estimated")
                or (
                    str(current.get("ticker", "")).upper().endswith((".KS", ".KQ"))
                    and previous.get("earnings_date") == estimate_kr_next_earnings_date()
                )
            ):
                continue
            current[field] = previous[field]
            retained.append(field)
    if retained:
        current["cached_fields"] = retained
        current["cached_fields_as_of"] = previous.get("updated_at")
        current["source"] = f"{current.get('source', '')} + 직전 상세 캐시".strip(" +")
    current["field_coverage"] = _compute_field_coverage(current)
    return current


def estimate_kr_next_earnings_date() -> str:
    """Return upcoming K-IFRS quarterly earnings season target date (late Jan / Apr / Jul / Oct)."""
    today = datetime.now().date()
    y = today.year
    windows = [
        (y, 1, 29),
        (y, 4, 29),
        (y, 7, 30),
        (y, 10, 29),
        (y + 1, 1, 29),
    ]
    for wy, wm, wd in windows:
        cand = datetime(wy, wm, wd).date()
        if cand >= today:
            return cand.isoformat()
    return f"{y + 1}-01-29"


def enrich_from_regulatory_filing(current: dict[str, Any], reg_row: dict[str, Any]) -> dict[str, Any]:
    """Cross-fill missing fundamental ratios from verified SEC XBRL / OpenDART official filings."""
    if not reg_row or not reg_row.get("validation", {}).get("usable_for_scoring", True):
        return current
    filled = False

    def _fill(dst_key: str, val: Any) -> None:
        nonlocal filled
        if current.get(dst_key) in (None, "") and val not in (None, ""):
            current[dst_key] = val
            filled = True

    net_m = reg_row.get("net_margin")
    if net_m is None and reg_row.get("net_income") is not None and reg_row.get("revenue"):
        try:
            net_m = round(float(reg_row["net_income"]) / float(reg_row["revenue"]) * 100, 2)
        except (TypeError, ValueError, ZeroDivisionError):
            net_m = None
    _fill("profit_margin", net_m)
    _fill("operating_margin", reg_row.get("operating_margin"))
    _fill("revenue_growth", reg_row.get("revenue_yoy"))
    _fill("earnings_growth", reg_row.get("net_income_yoy"))
    _fill("return_on_equity", reg_row.get("roe"))
    _fill("free_cashflow", reg_row.get("free_cashflow"))
    _fill("annualized_fcf", reg_row.get("annualized_fcf"))
    _fill("fcf_ocf_ratio", reg_row.get("fcf_ocf_ratio"))
    _fill("current_ratio", reg_row.get("current_ratio"))
    if current.get("earnings_date") in (None, "") and str(current.get("ticker", "")).upper().endswith((".KS", ".KQ")):
        current["earnings_date"] = estimate_kr_next_earnings_date()
        current["earnings_estimated"] = True

    if current.get("debt_to_equity") in (None, ""):
        liab = reg_row.get("liabilities")
        eq = reg_row.get("equity")
        if liab is not None and eq and float(eq) > 0:
            _fill("debt_to_equity", round(float(liab) / float(eq) * 100, 1))
        elif reg_row.get("debt_ratio") is not None:
            dr = float(reg_row["debt_ratio"])
            if 0 < dr < 99:
                _fill("debt_to_equity", round(dr / (100.0 - dr) * 100, 1))

    if filled:
        reg_src = str(reg_row.get("source") or "공시 원문")
        if reg_src not in str(current.get("source") or ""):
            current["source"] = f"{current.get('source', '')} + {reg_src}".strip(" +")
    current["field_coverage"] = _compute_field_coverage(current)
    return current


def collect_deep_research(limit: int = 20, fast_quotes_only: bool = False) -> dict[str, Any]:
    previous = load_deep_research()
    previous_by_ticker = {str(row.get("ticker", "")).upper(): row for row in previous.get("items", [])}
    reg_by_ticker: dict[str, dict[str, Any]] = {}
    reg_path = DATA_DIR / "regulatory_snapshot.json"
    if reg_path.exists():
        try:
            reg_raw = json.loads(reg_path.read_text(encoding="utf-8"))
            reg_by_ticker = {str(r.get("ticker", "")).upper(): r for r in reg_raw.get("items", []) if isinstance(r, dict)}
        except (OSError, json.JSONDecodeError):
            reg_by_ticker = {}
    analysis = load_analysis()
    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    stocks: list[tuple[str, str]] = []
    seen: set[str] = set()
    for stock in analysis.get("stocks", [])[:limit]:
        ticker = str(stock.get("ticker", "")).strip().upper()
        if ticker and ticker not in seen:
            seen.add(ticker)
            stocks.append((ticker, str(stock.get("name", ""))))
    for holding in analysis.get("portfolio_analysis", {}).get("holdings", []):
        ticker = str(holding.get("ticker", "")).strip().upper()
        if ticker and ticker not in seen and len(stocks) < limit:
            seen.add(ticker)
            stocks.append((ticker, str(holding.get("name", ""))))
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []

    # Pre-fetch 1Y daily benchmark returns (^KS11 for Korea, ^GSPC for US) once so every stock gets exact empirical Beta
    bench_returns: dict[str, dict[str, float]] = {}
    for b_mkt, b_sym in (("KR", "^KS11"), ("US", "^GSPC")):
        try:
            b_chart = chart_metrics(b_sym)
            bench_returns[b_mkt] = _daily_returns_by_date(b_chart.get("price_history") or [])
        except Exception:
            bench_returns[b_mkt] = {}

    with ThreadPoolExecutor(max_workers=min(8, max(1, len(stocks)))) as executor:
        futures = {executor.submit(collect_ticker, ticker, name, fast_quotes_only): ticker for ticker, name in stocks}
        for future in as_completed(futures):
            ticker = futures[future]
            try:
                row = enrich_from_regulatory_filing(future.result(), reg_by_ticker.get(ticker, {}))
                if row.get("beta") in (None, ""):
                    b_key = "KR" if ticker.endswith((".KS", ".KQ")) else "US"
                    emp_beta = compute_empirical_beta((row.get("technicals") or {}).get("price_history") or [], bench_returns.get(b_key, {}))
                    if emp_beta is not None:
                        row["beta"] = emp_beta
                row = merge_recent_detail_cache(row, previous_by_ticker.get(ticker, {}))
                row["field_coverage"] = _compute_field_coverage(row)
                items.append(row)
                transient = str(row.get("finnhub_warning", ""))
                if transient and any(endpoint in transient for endpoint in ["stock/metric", "stock/profile2", "quote", "calendar/earnings"]):
                    warnings.append(f"{ticker}: {transient}")
            except Exception as exc:
                errors.append(f"{ticker}: {exc}")
    items.sort(key=lambda row: next((index for index, item in enumerate(stocks) if item[0] == row.get("ticker")), 999))
    payload: dict[str, Any] = {
        "generated_at": generated_at,
        "items": items,
        "errors": errors,
        "warnings": warnings,
        "coverage": {
            "requested": len(stocks),
            "collected": len(items),
            "average_field_coverage": round(sum(float(row.get("field_coverage", 0)) for row in items) / max(1, len(items)), 1),
        },
    }
    if not items and previous.get("items"):
        payload = {**previous, "errors": errors, "refresh_attempted_at": generated_at, "cache_retained": True}
    DATA_DIR.mkdir(exist_ok=True)
    tmp_path = DEEP_RESEARCH_PATH.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(DEEP_RESEARCH_PATH)
    return payload


def main() -> None:
    print(json.dumps(collect_deep_research(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
