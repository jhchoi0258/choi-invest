from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app_settings import get_api_key


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SNAPSHOT_PATH = DATA_DIR / "external_snapshot.json"
SAMPLE_DATA_PATH = BASE_DIR / "sample_data.json"


def k(value: str) -> str:
    return value.encode("ascii").decode("unicode_escape")


def fetch_json(url: str, timeout: int = 15) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "investment-direction-dashboard/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_json_with_headers(url: str, headers: dict[str, str], timeout: int = 15) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": "investment-direction-dashboard/1.0", **headers})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fred_latest(series_id: str, api_key: str) -> dict[str, Any]:
    params = urllib.parse.urlencode(
        {
            "series_id": series_id,
            "api_key": api_key,
            "file_type": "json",
            "sort_order": "desc",
            "limit": 1,
        }
    )
    payload = fetch_json(f"https://api.stlouisfed.org/fred/series/observations?{params}")
    observation = payload.get("observations", [{}])[0]
    return {"series": series_id, "date": observation.get("date"), "value": observation.get("value")}


def fred_cpi_yoy(api_key: str) -> dict[str, Any]:
    params = urllib.parse.urlencode(
        {
            "series_id": "CPIAUCSL",
            "api_key": api_key,
            "file_type": "json",
            "sort_order": "desc",
            "limit": 14,
        }
    )
    payload = fetch_json(f"https://api.stlouisfed.org/fred/series/observations?{params}")
    observations = [row for row in payload.get("observations", []) if row.get("value") not in (None, ".")]
    if len(observations) < 13:
        raise RuntimeError("CPI 전년 동월비 계산에 필요한 13개월 자료가 없습니다.")
    latest, year_ago = observations[0], observations[12]
    yoy = (float(latest["value"]) / float(year_ago["value"]) - 1) * 100
    return {"series": "CPIAUCSL", "date": latest.get("date"), "value": round(yoy, 3), "calculation": "YoY"}


def fred_history(series_id: str, api_key: str, limit: int = 120) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode(
        {
            "series_id": series_id,
            "api_key": api_key,
            "file_type": "json",
            "sort_order": "desc",
            "limit": limit,
        }
    )
    payload = fetch_json(f"https://api.stlouisfed.org/fred/series/observations?{params}")
    rows = []
    for row in payload.get("observations", []):
        if row.get("value") in (None, "."):
            continue
        try:
            rows.append({"date": row.get("date"), "value": float(row["value"])})
        except (TypeError, ValueError):
            continue
    if not rows:
        raise RuntimeError(f"{series_id}의 유효한 관측값이 없습니다.")
    return rows


def fred_release_calendar(api_key: str, days: int = 45) -> list[dict[str, Any]]:
    today = datetime.now().date()
    params = urllib.parse.urlencode(
        {
            "api_key": api_key,
            "file_type": "json",
            "realtime_start": today.isoformat(),
            "realtime_end": (today + timedelta(days=days)).isoformat(),
            "include_release_dates_with_no_data": "true",
            "limit": 1000,
            "sort_order": "asc",
        }
    )
    payload = fetch_json(f"https://api.stlouisfed.org/fred/releases/dates?{params}")
    # FRED's release calendar also contains continuously revised or daily placeholder
    # releases.  Keep only the market-moving scheduled publications whose names are
    # stable, otherwise entries such as "FOMC Press Release" appear every day.
    major_releases = {
        "Consumer Price Index": "미국 소비자물가지수(CPI)",
        "Employment Situation": "미국 고용보고서",
        "Gross Domestic Product": "미국 국내총생산(GDP)",
        "Personal Income and Outlays": "미국 개인소득·소비지출(PCE)",
        "Producer Price Index": "미국 생산자물가지수(PPI)",
        "Job Openings and Labor Turnover Survey": "미국 구인·이직보고서(JOLTS)",
        "G.17 Industrial Production and Capacity Utilization": "미국 산업생산·설비가동률",
        "Advance Monthly Sales for Retail and Food Services": "미국 소매판매",
        "Advance Report on Durable Goods Manufacturers' Shipments, Inventories, and Orders": "미국 내구재 주문",
        "New Residential Construction": "미국 주택착공·건축허가",
        "New Residential Sales": "미국 신규주택판매",
        "U.S. International Trade in Goods and Services": "미국 상품·서비스 무역수지",
        "Manufacturing and Trade Inventories and Sales": "미국 기업재고·판매",
    }
    today_iso = today.isoformat()
    events: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in payload.get("release_dates", []):
        name = str(row.get("release_name") or "")
        date = str(row.get("date") or "")[:10]
        if not date or date < today_iso or name not in major_releases:
            continue
        key = (date, name)
        if key in seen:
            continue
        seen.add(key)
        release_id = row.get("release_id")
        events.append(
            {
                "date": date,
                "name": major_releases[name],
                "source_name": name,
                "source": "FRED",
                "source_url": f"https://fred.stlouisfed.org/release?rid={release_id}" if release_id else "https://fred.stlouisfed.org/releases/calendar",
            }
        )
    return events


def previous_value(
    rows: list[dict[str, Any]],
    days: int,
    min_span_days: int | None = None,
) -> dict[str, Any] | None:
    if not rows:
        return None
    latest_date = datetime.fromisoformat(str(rows[0]["date"])[:10]).date()
    target = latest_date - timedelta(days=days)
    min_span = min_span_days if min_span_days is not None else max(1, int(days * 0.75))
    for row in rows:
        try:
            row_date = datetime.fromisoformat(str(row["date"])[:10]).date()
            if row_date <= target:
                return row
        except ValueError:
            continue
    if len(rows) > 1:
        try:
            oldest_date = datetime.fromisoformat(str(rows[-1]["date"])[:10]).date()
            if (latest_date - oldest_date).days >= min_span:
                return rows[-1]
        except ValueError:
            pass
    return None


def _row_on_or_before(
    rows: list[dict[str, Any]],
    target_date_str: str,
    max_lag_days: int = 7,
) -> dict[str, Any] | None:
    try:
        target = datetime.fromisoformat(str(target_date_str)[:10]).date()
    except ValueError:
        return None
    for row in rows:
        try:
            row_date = datetime.fromisoformat(str(row["date"])[:10]).date()
        except ValueError:
            continue
        if row_date <= target:
            if (target - row_date).days <= max_lag_days:
                return row
            return None
    return None


def bls_history(series_id: str) -> list[dict[str, Any]]:
    payload = fetch_json(f"https://api.bls.gov/publicAPI/v2/timeseries/data/{urllib.parse.quote(series_id, safe='')}" )
    if payload.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError("; ".join(payload.get("message", [])) or "BLS 조회 실패")
    series = (payload.get("Results", {}).get("series") or [{}])[0]
    rows = []
    for row in series.get("data", []):
        period = str(row.get("period", ""))
        if not period.startswith("M") or period == "M13":
            continue
        try:
            rows.append(
                {
                    "date": f"{int(row['year']):04d}-{int(period[1:]):02d}-01",
                    "value": float(str(row.get("value", "")).replace(",", "")),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    rows.sort(key=lambda row: row["date"], reverse=True)
    if not rows:
        raise RuntimeError(f"BLS {series_id} 관측값이 없습니다.")
    return rows


def bls_cpi_yoy(series_id: str = "CUSR0000SA0") -> dict[str, Any]:
    rows = bls_history(series_id)
    latest = rows[0]
    latest_date = datetime.fromisoformat(latest["date"])
    target = latest_date.replace(year=latest_date.year - 1).strftime("%Y-%m-%d")
    year_ago = next((row for row in rows if row["date"] == target), None)
    if not year_ago:
        raise RuntimeError("BLS CPI 전년동월비 계산에 필요한 12개월 전 값이 없습니다.")
    yoy = (latest["value"] / year_ago["value"] - 1) * 100
    return {"series": series_id, "date": latest["date"], "value": round(yoy, 3), "calculation": "YoY"}


def bls_latest(series_id: str) -> dict[str, Any]:
    latest = bls_history(series_id)[0]
    return {"series": series_id, **latest}


def bls_payroll_change() -> dict[str, Any]:
    rows = bls_history("CES0000000001")
    if len(rows) < 2:
        raise RuntimeError("BLS 비농업고용 증감 계산에 필요한 값이 없습니다.")
    return {
        "series": "CES0000000001",
        "date": rows[0]["date"],
        "value": round(rows[0]["value"] - rows[1]["value"], 1),
        "calculation": "1M change",
    }


def treasury_tga_snapshot() -> dict[str, Any]:
    params = urllib.parse.urlencode(
        {
            "filter": "account_type:eq:Treasury General Account (TGA) Closing Balance",
            "sort": "-record_date",
            "page[size]": 40,
        }
    )
    url = f"https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance?{params}"
    payload = fetch_json(url)
    rows = []
    for row in payload.get("data", []):
        raw = row.get("close_today_bal")
        if raw in (None, "null", ""):
            raw = row.get("open_today_bal")
        try:
            rows.append({"date": row.get("record_date"), "value": float(str(raw).replace(",", ""))})
        except (TypeError, ValueError):
            continue
    if not rows:
        raise RuntimeError("미 재무부 TGA 잔액을 찾지 못했습니다.")
    prior = rows[min(19, len(rows) - 1)]
    return {
        "date": rows[0]["date"],
        "value": round(rows[0]["value"] / 1000, 2),
        "change_20d": round((rows[0]["value"] - prior["value"]) / 1000, 2),
        "unit": "USD bn",
        "source_url": url,
    }


def stablecoin_supply_snapshot() -> dict[str, Any]:
    url = "https://stablecoins.llama.fi/stablecoincharts/all"
    payload = fetch_json(url)
    rows = payload if isinstance(payload, list) else payload.get("data", [])

    def usd_total(row: dict[str, Any]) -> float:
        raw = row.get("totalCirculatingUSD") or row.get("totalCirculating") or 0
        if isinstance(raw, dict):
            return sum(float(value or 0) for value in raw.values())
        return float(raw or 0)

    parsed = []
    for row in rows:
        try:
            parsed.append({"timestamp": int(row.get("date")), "value": usd_total(row)})
        except (TypeError, ValueError):
            continue
    parsed.sort(key=lambda row: row["timestamp"])
    if len(parsed) < 2:
        raise RuntimeError("스테이블코인 공급 이력이 부족합니다.")
    latest = parsed[-1]
    target = latest["timestamp"] - 30 * 86400
    prior = min(parsed, key=lambda row: abs(row["timestamp"] - target))
    change = (latest["value"] / prior["value"] - 1) * 100 if prior["value"] else 0
    return {
        "date": datetime.fromtimestamp(latest["timestamp"], tz=timezone.utc).strftime("%Y-%m-%d"),
        "value": round(change, 2),
        "level": round(latest["value"] / 1_000_000_000, 2),
        "unit": "% 30D",
        "source_url": "https://defillama.com/stablecoins",
    }


def cftc_positioning(contract_pattern: str | tuple[str, ...]) -> dict[str, Any]:
    patterns = (contract_pattern,) if isinstance(contract_pattern, str) else tuple(contract_pattern)
    cleaned = [re.sub(r"[^A-Za-z0-9 .&/-]", "", p) for p in patterns if p]
    where_clause = " OR ".join(f"market_and_exchange_names like '%{p}%'" for p in cleaned if p)
    fields = ",".join(
        [
            "market_and_exchange_names",
            "report_date_as_yyyy_mm_dd",
            "asset_mgr_positions_long",
            "asset_mgr_positions_short",
            "lev_money_positions_long",
            "lev_money_positions_short",
            "open_interest_all",
        ]
    )
    params = urllib.parse.urlencode(
        {
            "$select": fields,
            "$where": where_clause,
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": 200,
        }
    )
    url = f"https://publicreporting.cftc.gov/resource/gpe5-46if.json?{params}"
    rows = fetch_json(url)
    values = []
    for row in rows if isinstance(rows, list) else []:
        try:
            open_interest = float(row.get("open_interest_all") or 0)
            if open_interest <= 0:
                continue
            asset_net = float(row.get("asset_mgr_positions_long") or 0) - float(row.get("asset_mgr_positions_short") or 0)
            leveraged_net = float(row.get("lev_money_positions_long") or 0) - float(row.get("lev_money_positions_short") or 0)
            values.append(
                {
                    "date": str(row.get("report_date_as_yyyy_mm_dd", ""))[:10],
                    "asset_net_pct": asset_net / open_interest * 100,
                    "leveraged_net_pct": leveraged_net / open_interest * 100,
                    "open_interest": open_interest,
                    "name": str(row.get("market_and_exchange_names", contract_pattern)).strip(),
                }
            )
        except (TypeError, ValueError):
            continue
    if not values:
        raise RuntimeError(f"CFTC {contract_pattern} 포지션을 찾지 못했습니다.")
    latest_date = values[0]["date"]
    latest_day_rows = [row for row in values if row["date"] == latest_date]
    # Pick the primary liquid contract (highest open interest) on the latest report date,
    # and compute the ~1-year percentile strictly within that exact contract series.
    latest = max(latest_day_rows, key=lambda row: row["open_interest"])
    same_contract = [row["asset_net_pct"] for row in values if row["name"] == latest["name"]][:52]
    historical = sorted(same_contract or [row["asset_net_pct"] for row in values])
    rank = sum(1 for value in historical if value <= latest["asset_net_pct"]) / len(historical) * 100
    return {
        "date": latest["date"],
        "value": round(latest["asset_net_pct"], 2),
        "leveraged_net_pct": round(latest["leveraged_net_pct"], 2),
        "percentile": round(rank, 1),
        "unit": "% OI",
        "contract": latest["name"],
        "source_url": "https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm",
    }


def ecos_base_rate(api_key: str) -> dict[str, Any]:
    encoded_key = urllib.parse.quote(api_key, safe="")
    url = f"https://ecos.bok.or.kr/api/KeyStatisticList/{encoded_key}/json/kr/1/100"
    payload = fetch_json(url)
    block = payload.get("KeyStatisticList", {})
    if block.get("RESULT"):
        raise RuntimeError(str(block["RESULT"].get("MESSAGE") or block["RESULT"]))
    rows = block.get("row", [])
    for row in rows:
        name = str(row.get("KEYSTAT_NAME", "")).replace(" ", "")
        if "한국은행기준금리" in name or name == "기준금리":
            return {
                "value": float(str(row.get("DATA_VALUE", "")).replace(",", "")),
                "date": row.get("CYCLE"),
                "unit": row.get("UNIT_NAME", "%"),
                "source_url": url,
            }
    raise RuntimeError("ECOS 100대 통계지표에서 한국은행 기준금리를 찾지 못했습니다.")


def coingecko_simple(ids: str = "bitcoin,ethereum") -> dict[str, Any]:
    params = urllib.parse.urlencode({"ids": ids, "vs_currencies": "usd", "include_24hr_change": "true"})
    return fetch_json(f"https://api.coingecko.com/api/v3/simple/price?{params}")


def yahoo_chart(symbol: str, range_value: str = "1y", interval: str = "1d") -> dict[str, Any]:
    encoded = urllib.parse.quote(symbol, safe="")
    return fetch_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range={range_value}&interval={interval}")


def yahoo_last(symbol: str) -> dict[str, Any]:
    payload = yahoo_chart(symbol, "5d", "1d")
    result = payload["chart"]["result"][0]
    closes = [value for value in result["indicators"]["quote"][0]["close"] if value is not None]
    timestamps = result.get("timestamp") or []
    observed_at = datetime.fromtimestamp(timestamps[-1]).astimezone().isoformat(timespec="seconds") if timestamps else None
    return {
        "symbol": symbol,
        "value": closes[-1] if closes else None,
        "date": observed_at[:10] if observed_at else None,
        "time": observed_at,
        "source_url": f"https://finance.yahoo.com/quote/{urllib.parse.quote(symbol, safe='')}",
    }


def yahoo_price_to_sma(symbol: str, days: int = 200) -> dict[str, Any]:
    payload = yahoo_chart(symbol, "1y", "1d")
    result = payload["chart"]["result"][0]
    closes = [value for value in result["indicators"]["quote"][0]["close"] if value is not None]
    last = closes[-1] if closes else None
    sma = sum(closes[-days:]) / min(days, len(closes)) if closes else None
    ratio = last / sma if last and sma else None
    timestamps = result.get("timestamp") or []
    observed_at = datetime.fromtimestamp(timestamps[-1]).astimezone().isoformat(timespec="seconds") if timestamps else None
    return {
        "symbol": symbol,
        "value": ratio,
        "last": last,
        "sma": sma,
        "date": observed_at[:10] if observed_at else None,
        "time": observed_at,
        "source_url": f"https://finance.yahoo.com/quote/{urllib.parse.quote(symbol, safe='')}",
    }


def score_usdkrw(value: float) -> tuple[int, str]:
    if value >= 1500:
        return 35, "KRW pressure"
    if value >= 1450:
        return 43, "KRW pressure"
    if value >= 1350:
        return 50, "Neutral-tight"
    return 60, "Contained"


def score_dollar_index(value: float) -> tuple[int, str]:
    if value >= 105:
        return 38, "Firm dollar"
    if value >= 100:
        return 49, "Firm dollar"
    return 58, "Contained"


def score_cpi_yoy(value: float) -> tuple[int, str]:
    if value >= 4:
        return 35, "Restrictive"
    if value >= 3:
        return 48, "Neutral-tight"
    if value >= 2:
        return 58, "Cooling slowly"
    return 65, "Contained"


def score_korea_rate(value: float) -> tuple[int, str]:
    if value >= 3.5:
        return 42, "Restrictive"
    if value >= 3:
        return 50, "Neutral-tight"
    if value >= 2:
        return 58, "Contained"
    return 65, "Contained"


def score_korea_3y_yield(value: float) -> tuple[int, str]:
    if value <= 2.8:
        return 64, "Discount-rate relief"
    if value <= 3.6:
        return 55, "Manageable"
    if value <= 4.2:
        return 44, "Rate pressure"
    return 32, "Severe rate pressure"


def score_korea_leading_index(value: float) -> tuple[int, str]:
    if value >= 101.0:
        return 64, "Korea cycle expanding"
    if value >= 100.0:
        return 56, "Korea cycle steady"
    if value >= 99.0:
        return 45, "Korea cycle cooling"
    return 34, "Korea cycle contracting"


def score_korea_export_growth(value: float) -> tuple[int, str]:
    if value >= 1.5:
        return 64, "Korea exports solid"
    if value >= 0.0:
        return 55, "Korea exports steady"
    if value >= -1.5:
        return 45, "Korea exports cooling"
    return 35, "Korea exports contracting"


def score_btc_ratio(value: float) -> tuple[int, str]:
    if value >= 1.05:
        return 68, "Risk appetite positive"
    if value >= 0.95:
        return 52, "Mixed"
    return 38, "Risk appetite weak"


def score_equity_trend(value: float) -> tuple[int, str]:
    if value >= 1.04:
        return 66, "Uptrend intact"
    if value >= 0.99:
        return 56, "Trend neutral"
    if value >= 0.93:
        return 45, "Below long-term trend"
    return 35, "Downtrend caution"


def score_oil_trend(value: float) -> tuple[int, str]:
    # 원유는 비용 인플레이션·수요의 양면 지표: 완만한 안정(0.85~1.03)이 증시 전반의 마진·물가에 가장 우호적
    if 0.85 <= value <= 1.03:
        return 60, "Oil cost contained"
    if 1.03 < value <= 1.12:
        return 46, "Oil cost firming"
    if value > 1.12:
        return 34, "Oil inflation shock"
    return 46, "Demand slowdown watch"


def score_gold_trend(value: float) -> tuple[int, str]:
    # 금은 안전자산 선호 교차지표: 급격한 쏠림(>1.16)만 위험회피 경계로 해석
    if 0.88 <= value <= 1.08:
        return 54, "Safe-haven neutral"
    if 1.08 < value <= 1.16:
        return 48, "Safe-haven bid"
    if value > 1.16:
        return 43, "Safe-haven crowding"
    return 52, "Safe-haven calm"


def score_bond_trend(value: float) -> tuple[int, str]:
    # 미국 장기채 ETF(TLT) 200일선 비율: 높을수록 장기금리 하향 안정, 낮을수록 금리 상승(채권 약세) 압력
    if value >= 1.02:
        return 62, "Duration supportive"
    if value >= 0.95:
        return 50, "Rate pressure moderate"
    if value >= 0.89:
        return 42, "Long-bond pressure"
    return 35, "Long-bond selloff"


def score_ten_year_yield(value: float) -> tuple[int, str]:
    if value <= 3.5:
        return 66, "Discount-rate relief"
    if value <= 4.25:
        return 56, "Manageable"
    if value <= 5.0:
        return 43, "Rate pressure"
    return 28, "Severe rate pressure"


def score_real_yield(value: float) -> tuple[int, str]:
    if value <= 1.0:
        return 68, "Discount-rate relief"
    if value <= 1.8:
        return 58, "Manageable"
    if value <= 2.5:
        return 45, "Valuation pressure"
    return 32, "High real-yield pressure"


def score_yield_curve(value: float) -> tuple[int, str]:
    if value >= 0.5:
        return 64, "Positive curve"
    if value >= 0:
        return 56, "Normalizing"
    if value >= -0.5:
        return 43, "Mild inversion"
    return 30, "Deep inversion"


def score_credit_spread(value: float) -> tuple[int, str]:
    if value < 3:
        return 70, "Credit calm"
    if value < 4:
        return 60, "Contained"
    if value < 5:
        return 46, "Credit caution"
    return 28, "Credit stress"


def score_vix(value: float) -> tuple[int, str]:
    if value < 15:
        return 68, "Low volatility"
    if value < 20:
        return 60, "Normal volatility"
    if value < 25:
        return 48, "Elevated volatility"
    if value < 30:
        return 38, "Risk-off volatility"
    return 24, "Volatility stress"


def score_nfci(value: float) -> tuple[int, str]:
    if value <= -0.5:
        return 70, "Loose financial conditions"
    if value <= 0:
        return 60, "Supportive conditions"
    if value <= 0.5:
        return 44, "Tightening conditions"
    return 28, "Restrictive conditions"


def score_change(value: float, positive_threshold: float = 0.0) -> tuple[int, str]:
    if value >= positive_threshold + 2:
        return 68, "Improving"
    if value >= positive_threshold:
        return 58, "Slightly improving"
    if value >= positive_threshold - 2:
        return 46, "Slightly weakening"
    return 32, "Weakening"


def score_tga_change(value: float) -> tuple[int, str]:
    # TGA 증가는 시중 유동성을 흡수하는 방향, 감소는 공급하는 방향으로 해석한다.
    if value <= -75:
        return 68, "Liquidity release"
    if value <= 25:
        return 55, "Neutral"
    if value <= 100:
        return 43, "Liquidity drain"
    return 30, "Strong liquidity drain"


def score_net_liquidity_change(value: float) -> tuple[int, str]:
    if value >= 50:
        return 70, "Net liquidity expanding"
    if value >= 0:
        return 58, "Net liquidity stable"
    if value >= -50:
        return 44, "Net liquidity contracting"
    return 28, "Sharp liquidity contraction"


def score_dollar_change(value: float) -> tuple[int, str]:
    if value <= -1:
        return 66, "Dollar pressure easing"
    if value <= 1:
        return 56, "Dollar broadly stable"
    if value <= 2.5:
        return 43, "Dollar firming"
    return 30, "Dollar surge"


def score_unemployment(value: float) -> tuple[int, str]:
    if value <= 4.2:
        return 62, "Labor market stable"
    if value <= 4.8:
        return 50, "Labor cooling"
    return 35, "Labor stress"


def score_payroll_change(value: float) -> tuple[int, str]:
    if value >= 150:
        return 64, "Job growth solid"
    if value >= 50:
        return 54, "Job growth cooling"
    if value >= 0:
        return 45, "Job growth weak"
    return 30, "Payroll contraction"


def score_positioning_percentile(value: float) -> tuple[int, str]:
    if 25 <= value <= 75:
        return 58, "Positioning balanced"
    if value > 90:
        return 38, "Crowded long"
    if value < 10:
        return 42, "Crowded short"
    return 50, "Positioning extended"


def market_item(
    source: str,
    name: str,
    payload: dict[str, Any],
    scorer: Any,
    unit: str,
    purpose: str,
    official: bool = True,
) -> dict[str, Any]:
    value = float(payload["value"])
    score, signal = scorer(value)
    return {
        "source": source,
        "name": name,
        **payload,
        "value": round(value, 4),
        "unit": payload.get("unit") or unit,
        "score": score,
        "signal": signal,
        "purpose": purpose,
        "official": official,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def score_index_level(_value: float) -> tuple[int, str]:
    return 50, "Index level updated"


def normalize_tnx(value: float) -> float:
    return value / 10 if value and value > 20 else value


def recent_business_dates(days: int = 8) -> list[str]:
    today = datetime.now().date()
    return [
        (today - timedelta(days=offset)).strftime("%Y%m%d")
        for offset in range(days)
        if (today - timedelta(days=offset)).weekday() < 5
    ]


def krx_kospi_latest(api_key: str) -> dict[str, Any]:
    last_error = "조회 결과 없음"
    for date_text in recent_business_dates(10):
        url = f"https://data-dbg.krx.co.kr/svc/apis/idx/kospi_dd_trd?basDd={date_text}"
        payload = fetch_json_with_headers(url, {"AUTH_KEY": api_key})
        rows = payload.get("OutBlock_1", [])
        for row in rows:
            idx_name = str(row.get("IDX_NM", "")).strip().upper()
            if idx_name in {"KOSPI", "코스피"}:
                value = str(row.get("CLSPRC_IDX", "")).replace(",", "")
                fmt_date = f"{date_text[:4]}-{date_text[4:6]}-{date_text[6:8]}" if len(date_text) == 8 else date_text
                return {"symbol": "KOSPI", "value": float(value), "date": fmt_date, "source_url": "https://openapi.krx.co.kr/"}
        last_error = str(payload.get("resultMsg") or last_error)
    raise RuntimeError(last_error)


def data_go_kr_stock_latest(api_key: str, ticker: str = "005930") -> dict[str, Any]:
    normalized_key = urllib.parse.quote(urllib.parse.unquote(api_key.strip()), safe="")
    params = f"serviceKey={normalized_key}&numOfRows=10&pageNo=1&resultType=json&likeSrtnCd={urllib.parse.quote(ticker, safe='')}"
    url = f"https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3?{params}"
    payload = fetch_json(url)
    response = payload.get("response", {})
    header = response.get("header", {})
    if str(header.get("resultCode", "")) not in {"00", "0"}:
        raise RuntimeError(str(header.get("resultMsg") or "공공데이터포털 응답 오류"))
    body = response.get("body", {})
    rows = (body.get("items") or {}).get("item") or []
    if isinstance(rows, dict):
        rows = [rows]
    for row in rows:
        if str(row.get("srtnCd", "")).lstrip("A") == ticker:
            raw_dt = str(row.get("basDt", ""))
            fmt_dt = f"{raw_dt[:4]}-{raw_dt[4:6]}-{raw_dt[6:8]}" if len(raw_dt) == 8 else raw_dt
            return {
                "symbol": ticker,
                "name": row.get("itmsNm", ticker),
                "value": float(str(row.get("clpr", "0")).replace(",", "")),
                "date": fmt_dt,
                "source_url": "https://www.data.go.kr/data/15094808/openapi.do",
            }
    raise RuntimeError(str(header.get("resultMsg") or "조회 결과 없음"))


def _source_item(
    source: str,
    name: str,
    payload: dict[str, Any],
    scorer: Any | None,
    unit: str,
    purpose: str,
    source_url: str,
    official: bool = True,
) -> dict[str, Any]:
    value = float(payload["value"])
    score, signal = scorer(value) if scorer else (50, "수준 확인")
    extra: dict[str, Any] = {}
    if payload.get("name") and payload.get("name") != name:
        extra["item_label"] = payload["name"]
    return {
        **payload,
        **extra,
        "source": source,
        "name": name,
        "value": round(value, 4),
        "unit": payload.get("unit") or unit,
        "score": score,
        "signal": signal,
        "purpose": purpose,
        "source_url": payload.get("source_url") or source_url,
        "official": official,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _fred_item(
    api_key: str,
    series_id: str,
    name: str,
    scorer: Any,
    unit: str,
    purpose: str,
) -> dict[str, Any]:
    payload = fred_latest(series_id, api_key)
    return _source_item(
        "FRED",
        name,
        payload,
        scorer,
        unit,
        purpose,
        f"https://fred.stlouisfed.org/series/{series_id}",
    )


def _withheld_fred_item(name: str, unit: str, reason: str, source_url: str, date_str: str | None = None) -> dict[str, Any]:
    return {
        "source": "FRED",
        "name": name,
        "date": date_str,
        "value": None,
        "unit": unit,
        "score": None,
        "signal": reason,
        "data_status": "보류",
        "usable": False,
        "purpose": reason,
        "source_url": source_url,
        "official": True,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _is_confirmed_us_fed_wednesday_holiday(wed_dt: Any) -> bool:
    """
    Return True ONLY when `wed_dt` is a Wednesday falling on a statutory US Federal Reserve / NY Fed
    RRP closing holiday (New Year's Day Jan 1, Juneteenth Jun 19 [>=2021], Independence Day Jul 4,
    Veterans Day Nov 11, Christmas Day Dec 25). All floating US holidays fall on Monday or Thursday.
    """
    if getattr(wed_dt, "weekday", lambda: -1)() != 2:
        return False
    md = (wed_dt.month, wed_dt.day)
    if md in {(1, 1), (7, 4), (11, 11), (12, 25)}:
        return True
    if wed_dt.year >= 2021 and md == (6, 19):
        return True
    return False


def _match_rrp_for_wednesday(rrp_by_date: dict[str, dict[str, Any]], wed_dt: Any) -> dict[str, Any] | None:
    exact_key = wed_dt.isoformat()
    if exact_key in rrp_by_date:
        return rrp_by_date[exact_key]
    if _is_confirmed_us_fed_wednesday_holiday(wed_dt):
        tue_key = (wed_dt - timedelta(days=1)).isoformat()
        return rrp_by_date.get(tue_key)
    return None


def _fred_net_liquidity(api_key: str) -> dict[str, Any]:
    """
    Compute 4-week US Net Liquidity change strictly from Wednesday closing series (`WALCL`, `WDTGAL`, `RRPONTSYD`)
    at exact Wednesday `T` vs exact `T - 28 days` (`4W`).
    - Never substitutes `WTREGEN`.
    - Rejects 21-day, 35-day, or non-Wednesday dates (`data_status='보류'`).
    - Accepts 1-day-prior Tuesday `RRPONTSYD` ONLY when that Wednesday is a confirmed US Federal Reserve holiday.
    - Marks `data_status='직전 완결주'` when falling back to the preceding complete Wednesday, and records all 6 source dates.
    """
    graph_url = "https://fred.stlouisfed.org/graph/?g=1AUrf"
    fed = fred_history("WALCL", api_key, 40)
    rrp = fred_history("RRPONTSYD", api_key, 90)
    try:
        tga = fred_history("WDTGAL", api_key, 40)
    except Exception:
        latest_dt = str(fed[0]["date"])[:10] if fed else None
        return _withheld_fred_item(
            "US Net Liquidity 4W",
            "USD bn / 4W",
            "수요일 마감 잔액(WDTGAL) 미확보 — 주간평균(WTREGEN) 대체 보류",
            graph_url,
            latest_dt,
        )

    fed_by_date = {str(r["date"])[:10]: r for r in fed if r.get("date")}
    tga_by_date = {str(r["date"])[:10]: r for r in tga if r.get("date")}
    rrp_by_date = {str(r["date"])[:10]: r for r in rrp if r.get("date")}

    latest_any_date = max(
        [str(rows[0]["date"])[:10] for rows in (fed, tga) if rows and rows[0].get("date")] or [""]
    )
    matched: tuple[bool, dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]] | None = None

    for idx, fed_row in enumerate(fed[:2]):
        d_str = str(fed_row.get("date") or "")[:10]
        if not d_str:
            continue
        try:
            cur_dt = datetime.fromisoformat(d_str).date()
        except ValueError:
            continue
        # Strictly enforce Wednesday (weekday == 2)
        if cur_dt.weekday() != 2:
            continue
        tga_cur = tga_by_date.get(d_str)
        rrp_cur = _match_rrp_for_wednesday(rrp_by_date, cur_dt)
        if tga_cur is None or rrp_cur is None:
            continue

        # Strictly enforce exact 28-day prior Wednesday key lookup (rejects 21d & 35d!)
        prior_dt = cur_dt - timedelta(days=28)
        if prior_dt.weekday() != 2:
            continue
        prior_str = prior_dt.isoformat()
        fed_old = fed_by_date.get(prior_str)
        tga_old = tga_by_date.get(prior_str)
        rrp_old = _match_rrp_for_wednesday(rrp_by_date, prior_dt)
        if fed_old is None or tga_old is None or rrp_old is None:
            continue

        is_prior_complete = (idx > 0) or (bool(latest_any_date) and d_str < latest_any_date)
        matched = (is_prior_complete, fed_row, tga_cur, rrp_cur, fed_old, tga_old, rrp_old)
        break

    if matched is None:
        latest_dt = str(fed[0]["date"])[:10] if fed else None
        return _withheld_fred_item(
            "US Net Liquidity 4W",
            "USD bn / 4W",
            "수요일 및 정확히 28일 전(4주) 6개 관측일 조건 미충족으로 점수 보류",
            graph_url,
            latest_dt,
        )

    is_prior_complete, fed_cur, tga_cur, rrp_cur, fed_old, tga_old, rrp_old = matched
    current = fed_cur["value"] / 1000.0 - rrp_cur["value"] - tga_cur["value"] / 1000.0
    prior = fed_old["value"] / 1000.0 - rrp_old["value"] - tga_old["value"] / 1000.0
    cur_dates = {"walcl": str(fed_cur["date"])[:10], "tga": str(tga_cur["date"])[:10], "rrp": str(rrp_cur["date"])[:10]}
    old_dates = {"walcl": str(fed_old["date"])[:10], "tga": str(tga_old["date"])[:10], "rrp": str(rrp_old["date"])[:10]}
    six_dates_label = (
        f"현재(WALCL {cur_dates['walcl']}·WDTGAL {cur_dates['tga']}·RRP {cur_dates['rrp']}) vs "
        f"28일전(WALCL {old_dates['walcl']}·WDTGAL {old_dates['tga']}·RRP {old_dates['rrp']})"
    )
    status_tag = "직전 완결주" if is_prior_complete else "최신"
    item = _source_item(
        "FRED",
        "US Net Liquidity 4W",
        {
            "date": cur_dates["walcl"],
            "prior_date": old_dates["walcl"],
            "value": current - prior,
            "level": round(current, 2),
            "tga_series": "WDTGAL",
            "is_prior_complete_week": is_prior_complete,
            "data_status": status_tag,
            "components_dates": cur_dates,
            "prior_components_dates": old_dates,
            "calculation": f"Fed assets(WALCL) - RRP(RRPONTSYD) - TGA(WDTGAL), exact Wednesday 28D change ({six_dates_label})",
        },
        score_net_liquidity_change,
        "USD bn / 4W",
        f"연준 자산에서 역레포·TGA(WDTGAL)를 차감한 순유동성의 수요일 28일 변화입니다. [{status_tag}: {six_dates_label}]",
        graph_url,
    )
    return item


def _fred_dollar_change(api_key: str) -> dict[str, Any]:
    rows = fred_history("DTWEXBGS", api_key, 60)
    prior = previous_value(rows, 28, min_span_days=21)
    if not prior or not prior["value"]:
        raise RuntimeError("달러 지수 4주 변화 계산값이 부족합니다.")
    change = (rows[0]["value"] / prior["value"] - 1) * 100
    return _source_item(
        "FRED",
        "US Trade Weighted Dollar 4W",
        {"date": rows[0]["date"], "prior_date": prior["date"], "value": change, "level": round(rows[0]["value"], 3)},
        score_dollar_change,
        "% / 4W",
        "광의 달러의 4주 변화로 글로벌 금융여건과 신흥국 부담을 확인합니다.",
        "https://fred.stlouisfed.org/series/DTWEXBGS",
    )


def _fred_tga_items(api_key: str) -> list[dict[str, Any]]:
    source_url = "https://fred.stlouisfed.org/series/WDTGAL"
    try:
        rows = fred_history("WDTGAL", api_key, 40)
    except Exception:
        return [
            _withheld_fred_item("Treasury Cash Balance", "USD bn", "수요일 마감 잔액(WDTGAL) 미확보 보류", source_url),
            _withheld_fred_item("Treasury Cash 20D Change", "USD bn / 4W", "수요일 마감 잔액(WDTGAL) 미확보(WTREGEN 대체 보류)", source_url),
        ]
    if not rows:
        return [
            _withheld_fred_item("Treasury Cash Balance", "USD bn", "WDTGAL 관측값 없음 보류", source_url),
            _withheld_fred_item("Treasury Cash 20D Change", "USD bn / 4W", "WDTGAL 관측값 없음 보류", source_url),
        ]

    by_date = {str(r["date"])[:10]: r for r in rows if r.get("date")}
    latest_str = str(rows[0]["date"])[:10]
    try:
        latest_dt = datetime.fromisoformat(latest_str).date()
    except ValueError:
        latest_dt = None

    if latest_dt is None or latest_dt.weekday() != 2:
        bal_item = _withheld_fred_item("Treasury Cash Balance", "USD bn", "WDTGAL 수요일 요일 조건 불일치 보류", source_url, latest_str)
    else:
        bal_item = _source_item(
            "FRED", "Treasury Cash Balance", {"date": latest_str, "value": rows[0]["value"] / 1000.0, "series": "WDTGAL"}, None, "USD bn",
            f"미 재무부 일반계정(수요일 마감 잔액 WDTGAL, {latest_str})으로 유동성 흡수 여력을 확인합니다.", source_url
        )

    matched_tga: tuple[bool, dict[str, Any], dict[str, Any]] | None = None
    for idx, cur_row in enumerate(rows[:2]):
        c_str = str(cur_row.get("date") or "")[:10]
        try:
            c_dt = datetime.fromisoformat(c_str).date()
        except ValueError:
            continue
        if c_dt.weekday() != 2:
            continue
        p_str = (c_dt - timedelta(days=28)).isoformat()
        p_row = by_date.get(p_str)
        if p_row is not None:
            matched_tga = (idx > 0, cur_row, p_row)
            break

    if matched_tga is None:
        chg_item = _withheld_fred_item(
            "Treasury Cash 20D Change", "USD bn / 4W", "TGA 수요일 및 정확히 28일 전 관측일 미충족 보류", source_url, latest_str
        )
    else:
        is_prior_wk, cur_row, prior_row = matched_tga
        c_str = str(cur_row["date"])[:10]
        p_str = str(prior_row["date"])[:10]
        change_value = (cur_row["value"] - prior_row["value"]) / 1000.0
        st_tag = "직전 완결주" if is_prior_wk else "최신"
        chg_item = _source_item(
            "FRED",
            "Treasury Cash 20D Change",
            {
                "date": c_str,
                "prior_date": p_str,
                "value": change_value,
                "series": "WDTGAL",
                "is_prior_complete_week": is_prior_wk,
                "data_status": st_tag,
                "name": "미 재무부 현금(TGA) 4주 변화",
            },
            score_tga_change,
            "USD bn / 4W",
            f"TGA(수요일 마감 잔액 WDTGAL) 정확히 28일({p_str} → {c_str}, {st_tag}) 증감으로 유동성 흡수·공급을 확인합니다.",
            source_url,
        )
    return [bal_item, chg_item]


def _fred_payroll_item(api_key: str) -> dict[str, Any]:
    rows = fred_history("PAYEMS", api_key, 12)
    if len(rows) < 2:
        raise RuntimeError("FRED 비농업고용 증감 계산에 필요한 값이 없습니다.")
    return _source_item(
        "FRED",
        "US Payroll 1M Change",
        {
            "series": "PAYEMS",
            "date": rows[0]["date"],
            "value": round(rows[0]["value"] - rows[1]["value"], 1),
            "calculation": "1M change",
        },
        score_payroll_change,
        "천 명 / 1M",
        "비농업 고용의 한 달 증감으로 경기와 소비 기반을 점검합니다.",
        "https://fred.stlouisfed.org/series/PAYEMS",
    )


def _bls_item(series_id: str, name: str, scorer: Any, unit: str, purpose: str) -> dict[str, Any]:
    payload = bls_latest(series_id)
    return _source_item(
        "미국 노동통계국(BLS)",
        name,
        payload,
        scorer,
        unit,
        purpose,
        "https://www.bls.gov/data/",
    )


def _bls_payroll_item() -> dict[str, Any]:
    return _source_item(
        "미국 노동통계국(BLS)",
        "US Payroll 1M Change",
        bls_payroll_change(),
        score_payroll_change,
        "천 명 / 1M",
        "비농업 고용의 한 달 증감으로 경기와 소비 기반을 점검합니다.",
        "https://www.bls.gov/ces/",
    )


def _bls_cpi_item() -> dict[str, Any]:
    return _source_item(
        "미국 노동통계국(BLS)",
        "US CPI Trend",
        bls_cpi_yoy(),
        score_cpi_yoy,
        "% YoY",
        "소비자물가의 전년 동월비로 통화정책 압력을 확인합니다.",
        "https://www.bls.gov/cpi/",
    )


def _treasury_items() -> list[dict[str, Any]]:
    payload = treasury_tga_snapshot()
    level = _source_item(
        "미국 재무부",
        "Treasury Cash Balance",
        {**payload, "value": payload["value"]},
        None,
        "USD bn",
        "재무부 일반계정 잔액입니다. 잔액 변화가 시중 유동성에 영향을 줄 수 있습니다.",
        payload["source_url"],
    )
    change = _source_item(
        "미국 재무부",
        "Treasury Cash 20D Change",
        {**payload, "value": payload["change_20d"]},
        score_tga_change,
        "USD bn / 20D",
        "TGA 증가는 유동성 흡수, 감소는 유동성 공급 방향으로 해석합니다.",
        payload["source_url"],
    )
    return [level, change]


def _stablecoin_item() -> dict[str, Any]:
    payload = stablecoin_supply_snapshot()
    return _source_item(
        "DefiLlama",
        "Stablecoin Supply 30D",
        payload,
        score_change,
        "% / 30D",
        "스테이블코인 총공급의 30일 변화로 디지털 자산 대기 유동성을 확인합니다.",
        payload["source_url"],
        official=False,
    )


def _cftc_item(contract_pattern: str | tuple[str, ...], name: str) -> dict[str, Any]:
    payload = cftc_positioning(contract_pattern)
    observed = datetime.fromisoformat(str(payload.get("date", ""))[:10]).date()
    if (datetime.now().date() - observed).days > 30:
        raise RuntimeError(f"최근 CFTC 계약을 찾지 못했습니다. 마지막 관측일: {payload.get('date')}")
    score, signal = score_positioning_percentile(float(payload["percentile"]))
    return {
        "source": "미국 상품선물거래위원회(CFTC)",
        "name": name,
        **payload,
        "score": score,
        "signal": signal,
        "purpose": "자산운용사 순포지션과 최근 약 1년 내 백분위를 이용해 쏠림을 확인합니다.",
        "official": True,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _yahoo_item(symbol: str, name: str | None = None, scorer: Any | None = None, unit: str = "") -> dict[str, Any]:
    payload = yahoo_last(symbol)
    return _source_item(
        "Yahoo Finance",
        name or symbol,
        payload,
        scorer,
        unit,
        "시장 종가를 확인하는 보조 시세입니다. 거래 전 거래소·증권사 시세와 교차 확인하세요.",
        payload["source_url"],
        official=False,
    )


def _yahoo_trend_item(symbol: str, name: str, purpose: str, scorer: Any = score_equity_trend) -> dict[str, Any]:
    payload = yahoo_price_to_sma(symbol)
    return _source_item(
        "Yahoo Finance",
        name,
        payload,
        scorer,
        "현재가/200일선",
        purpose,
        payload["source_url"],
        official=False,
    )


def _normalize_ecos_cycle(raw_cycle: Any) -> str:
    cycle = str(raw_cycle or "").strip().upper()
    if len(cycle) == 8 and cycle.isdigit():
        return f"{cycle[:4]}-{cycle[4:6]}-{cycle[6:8]}"
    if len(cycle) == 6 and cycle.isdigit():
        y, m = int(cycle[:4]), int(cycle[4:6])
        last_day = 28 if m == 2 else (30 if m in {4, 6, 9, 11} else 31)
        return f"{y:04d}-{m:02d}-{last_day:02d}"
    if len(cycle) == 6 and cycle[:4].isdigit() and cycle[4] == "Q" and cycle[5] in "1234":
        q_end = {"1": "03-31", "2": "06-30", "3": "09-30", "4": "12-31"}[cycle[5]]
        return f"{cycle[:4]}-{q_end}"
    if len(cycle) == 4 and cycle.isdigit():
        return f"{cycle}-12-31"
    return cycle


def _ecos_macro_bundle(api_key: str) -> list[dict[str, Any]]:
    encoded_key = urllib.parse.quote(api_key, safe="")
    url = f"https://ecos.bok.or.kr/api/KeyStatisticList/{encoded_key}/json/kr/1/100"
    payload = fetch_json(url)
    block = payload.get("KeyStatisticList", {})
    if block.get("RESULT"):
        raise RuntimeError(str(block["RESULT"].get("MESSAGE") or block["RESULT"]))

    items: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for row in block.get("row", []):
        clean_nm = str(row.get("KEYSTAT_NAME", "")).replace(" ", "")
        raw_val = str(row.get("DATA_VALUE", "")).replace(",", "").strip()
        if not raw_val:
            continue
        try:
            num_val = float(raw_val)
        except ValueError:
            continue
        iso_date = _normalize_ecos_cycle(row.get("CYCLE"))
        unit_nm = str(row.get("UNIT_NAME") or "%")

        spec: tuple[str, Any, str, str] | None = None
        if "한국은행기준금리" in clean_nm or clean_nm == "기준금리":
            spec = ("Korea Base Rate", score_korea_rate, "%", "한국 기준금리로 국내 금융여건과 내수 부담을 확인합니다.")
        elif "국고채수익률(3년)" in clean_nm:
            spec = ("Korea 3Y Treasury Yield", score_korea_3y_yield, "%", "한국 시장금리 기준인 국고채 3년물 금리로 국내 할인율 부담을 확인합니다.")
        elif "선행지수순환변동치" in clean_nm:
            spec = ("Korea Leading Index", score_korea_leading_index, "2020=100", "한국 경기선행지수 순환변동치(100 기준)로 국내 경기 확장·둔화 국면을 봅니다.")
        elif "재화의수출증감률" in clean_nm:
            spec = ("Korea Export Growth", score_korea_export_growth, "% 전기비", "한국 실질 수출 증감률로 반도체·자동차 등 국내 수출 이익 사이클을 점검합니다.")

        if spec and spec[0] not in seen_names:
            seen_names.add(spec[0])
            items.append(
                _source_item(
                    "한국은행 ECOS",
                    spec[0],
                    {"value": num_val, "date": iso_date, "unit": spec[2] or unit_nm, "source_url": "https://ecos.bok.or.kr/"},
                    spec[1],
                    spec[2],
                    spec[3],
                    "https://ecos.bok.or.kr/",
                )
            )
    if not items:
        raise RuntimeError("ECOS 핵심통계에서 한국은행 기준금리·거시지표를 찾지 못했습니다.")
    return items


def _recent_previous_item(previous: dict[str, Any], name: str, max_age_hours: float) -> dict[str, Any] | None:
    now_dt = datetime.now().astimezone()
    for row in previous.get("items", []):
        if row.get("name") != name or row.get("value") is None:
            continue
        ts_raw = row.get("fetched_at") or previous.get("generated_at")
        if not ts_raw:
            continue
        try:
            dt = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.astimezone()
            age_h = (now_dt - dt).total_seconds() / 3600.0
            if 0 <= age_h <= max_age_hours:
                reused = dict(row)
                reused.pop("cache_retained", None)
                return reused
        except ValueError:
            continue
    return None


def _pick_item(items: list[dict[str, Any]], *names: str) -> dict[str, Any] | None:
    matches = [item for item in items if item.get("name") in names]
    if not matches:
        return None
    return sorted(matches, key=lambda item: bool(item.get("cache_retained")))[0]


def update_sample_data(snapshot: dict[str, Any]) -> None:
    if not SAMPLE_DATA_PATH.exists():
        return
    data = json.loads(SAMPLE_DATA_PATH.read_text(encoding="utf-8"))
    items = snapshot.get("items", [])

    definitions: dict[str, list[tuple[str, tuple[str, ...], str]]] = {
        "macro": [
            ("US 10Y Yield", ("US 10Y Yield", "^TNX"), "%"),
            ("US Real Yield", ("US Real Yield",), "%"),
            ("US Yield Curve", ("US Yield Curve",), "%p"),
            ("US CPI Trend", ("US CPI Trend",), "% YoY"),
            ("US Unemployment Rate", ("US Unemployment Rate",), "%"),
            ("US Payroll 1M Change", ("US Payroll 1M Change",), "천 명"),
            ("Korea Base Rate", ("Korea Base Rate",), "%"),
            ("Korea 3Y Treasury Yield", ("Korea 3Y Treasury Yield",), "%"),
            ("Korea Leading Index", ("Korea Leading Index",), "2020=100"),
            ("Korea Export Growth", ("Korea Export Growth",), "% 전기비"),
            ("USD/KRW", ("USD/KRW", "KRW=X"), "KRW"),
        ],
        "liquidity": [
            ("US Net Liquidity 4W", ("US Net Liquidity 4W",), "USD bn / 4W"),
            ("US HY OAS", ("US HY OAS",), "%"),
            ("US Financial Conditions", ("US Financial Conditions",), "index"),
            ("Treasury Cash 20D Change", ("Treasury Cash 20D Change",), "USD bn / 20D"),
            ("US Trade Weighted Dollar 4W", ("US Trade Weighted Dollar 4W",), "% / 4W"),
        ],
        "crypto": [
            ("Bitcoin 200D Trend", ("Bitcoin 200D Trend", "BTC-USD ratio"), "현재가/200일선"),
            ("Stablecoin Supply Trend", ("Stablecoin Supply 30D",), "% / 30D"),
        ],
        "breadth": [
            ("S&P 500 200D Trend", ("S&P 500 200D Trend",), "현재가/200일선"),
            ("Russell 2000 200D Trend", ("Russell 2000 200D Trend",), "현재가/200일선"),
            ("Semiconductor 200D Trend", ("Semiconductor 200D Trend",), "현재가/200일선"),
            ("KOSPI 200D Trend", ("KOSPI 200D Trend",), "현재가/200일선"),
            ("KOSDAQ 200D Trend", ("KOSDAQ 200D Trend",), "현재가/200일선"),
        ],
        "risk": [
            ("VIX", ("VIX", "^VIX"), "index"),
            ("High Yield ETF 200D Trend", ("High Yield ETF 200D Trend",), "현재가/200일선"),
            ("Long Treasury 200D Trend", ("Long Treasury 200D Trend",), "현재가/200일선"),
        ],
        "positioning": [
            ("CFTC S&P Asset Manager Positioning", ("CFTC S&P Asset Manager Positioning",), "% OI"),
            ("CFTC Dollar Asset Manager Positioning", ("CFTC Dollar Asset Manager Positioning",), "% OI"),
        ],
        "cross_asset": [
            ("Copper 200D Trend", ("Copper 200D Trend",), "현재가/200일선"),
            ("Gold 200D Trend", ("Gold 200D Trend",), "현재가/200일선"),
            ("Oil 200D Trend", ("Oil 200D Trend",), "현재가/200일선"),
            ("Treasury Cash Balance", ("Treasury Cash Balance",), "USD bn"),
        ],
        "indices": [
            ("S&P 500 Index", ("S&P 500 Index", "^GSPC"), "index"),
            ("KOSPI Index", ("KRX KOSPI Official", "KOSPI Index", "^KS11"), "index"),
            ("KOSDAQ Index", ("KOSDAQ Index", "^KQ11"), "index"),
        ],
    }

    regime: dict[str, list[dict[str, Any]]] = {}
    for group, rows in definitions.items():
        regime[group] = []
        for display_name, aliases, default_unit in rows:
            item = _pick_item(items, *aliases)
            if not item:
                regime[group].append(
                    {
                        "name": display_name,
                        "value": None,
                        "unit": default_unit,
                        "score": None,
                        "signal": "미수집",
                        "last_updated": None,
                        "source": "",
                        "source_url": "",
                        "official": False,
                        "data_status": "미수집",
                    }
                )
                continue
            value = item.get("value")
            if display_name == "US 10Y Yield" and item.get("name") == "^TNX" and value is not None:
                value = normalize_tnx(float(value))
            regime[group].append(
                {
                    "name": display_name,
                    "value": round(float(value), 4) if value is not None else None,
                    "unit": item.get("unit") or default_unit,
                    "score": item.get("score"),
                    "signal": item.get("signal") or "수준 확인",
                    "last_updated": item.get("date") or item.get("time") or item.get("fetched_at"),
                    "source": item.get("source", ""),
                    "source_url": item.get("source_url", ""),
                    "official": bool(item.get("official")),
                    "data_status": item.get("data_status") or ("캐시" if item.get("cache_retained") else "최신"),
                    "purpose": item.get("purpose", ""),
                }
            )

    data["market_regime"] = regime
    data["as_of"] = str(snapshot.get("generated_at") or datetime.now().isoformat())[:10]
    tmp_sample = SAMPLE_DATA_PATH.with_suffix(f".{os.getpid()}.tmp")
    tmp_sample.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_sample.replace(SAMPLE_DATA_PATH)


def build_external_snapshot(quick_only: bool = False) -> dict[str, Any]:
    previous: dict[str, Any] = {}
    if SNAPSHOT_PATH.exists():
        try:
            previous = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous = {}

    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    jobs: dict[str, Any] = {}
    reused_fresh_items: list[dict[str, Any]] = []
    notices: list[str] = []
    fred_key = get_api_key("fred")

    slow_macro_names = (
        "US 10Y Yield", "US Real Yield", "US Yield Curve", "US HY OAS", "VIX",
        "US Financial Conditions", "US CPI Trend", "US Net Liquidity 4W",
        "US Trade Weighted Dollar 4W", "Treasury Cash Balance", "Treasury Cash 20D Change",
        "US Unemployment Rate", "US Payroll 1M Change", "Stablecoin Supply 30D",
        "CFTC S&P Asset Manager Positioning", "CFTC Dollar Asset Manager Positioning",
        "Korea Base Rate", "Korea 3Y Treasury Yield", "Korea Leading Index", "Korea Export Growth",
        "KRX KOSPI Official", "005930 Official Close",
    )
    if quick_only:
        for nm in slow_macro_names:
            fresh_prev = _recent_previous_item(previous, nm, 6.0)
            if fresh_prev:
                reused_fresh_items.append(fresh_prev)

    reused_names = {str(r.get("name")) for r in reused_fresh_items}

    if not quick_only or len(reused_names) < 8:
        if fred_key:
            fred_specs = [
                ("FRED 미국 10년물", "DGS10", "US 10Y Yield", score_ten_year_yield, "%", "미국 장기 할인율과 성장주 밸류에이션 부담을 봅니다."),
                ("FRED 실질금리", "DFII10", "US Real Yield", score_real_yield, "%", "물가를 차감한 실질 할인율로 위험자산의 밸류에이션 압력을 봅니다."),
                ("FRED 장단기금리차", "T10Y2Y", "US Yield Curve", score_yield_curve, "%p", "10년-2년 금리차로 경기 둔화와 금융주 환경을 확인합니다."),
                ("FRED 하이일드", "BAMLH0A0HYM2", "US HY OAS", score_credit_spread, "%", "하이일드 회사채 스프레드로 신용 스트레스를 확인합니다."),
                ("FRED VIX", "VIXCLS", "VIX", score_vix, "index", "주식시장 기대 변동성으로 단기 위험회피 강도를 봅니다."),
                ("FRED 금융여건", "NFCI", "US Financial Conditions", score_nfci, "index", "시카고 연은 금융여건지수로 자금조달 환경을 확인합니다."),
                ("FRED 실업률", "UNRATE", "US Unemployment Rate", score_unemployment, "%", "실업률로 미국 노동시장 둔화 정도를 봅니다."),
            ]
            for label, series, name, scorer, unit, purpose in fred_specs:
                jobs[label] = lambda s=series, n=name, sc=scorer, u=unit, p=purpose: _fred_item(fred_key, s, n, sc, u, p)
            jobs["FRED 고용"] = lambda: _fred_payroll_item(fred_key)
            jobs["FRED CPI"] = lambda: _source_item(
                "FRED", "US CPI Trend", fred_cpi_yoy(fred_key), score_cpi_yoy, "% YoY",
                "소비자물가 전년 동월비로 통화정책 압력을 확인합니다.", "https://fred.stlouisfed.org/series/CPIAUCSL"
            )
            jobs["FRED 순유동성"] = lambda: _fred_net_liquidity(fred_key)
            jobs["FRED 달러 4주"] = lambda: _fred_dollar_change(fred_key)
            jobs["FRED 재무부 현금"] = lambda: _fred_tga_items(fred_key)
            jobs["FRED 경제일정"] = lambda: {"_calendar": fred_release_calendar(fred_key)}
        else:
            notices.append("FRED API 키가 없어 실질금리·신용스프레드·순유동성은 갱신하지 못합니다.")
            # Protect unauthenticated BLS public API (25 req/day limit) by reusing <18h fresh monthly releases
            for bls_nm, bls_label, bls_fn in (
                ("US CPI Trend", "BLS CPI", _bls_cpi_item),
                ("US Unemployment Rate", "BLS 실업률", lambda: _bls_item("LNS14000000", "US Unemployment Rate", score_unemployment, "%", "실업률로 미국 노동시장 둔화 정도를 봅니다.")),
                ("US Payroll 1M Change", "BLS 고용", _bls_payroll_item),
            ):
                cached_bls = _recent_previous_item(previous, bls_nm, 18.0)
                if cached_bls:
                    reused_fresh_items.append(cached_bls)
                else:
                    jobs[bls_label] = bls_fn
            jobs["미 재무부 TGA"] = _treasury_items

        jobs["DefiLlama 스테이블코인"] = _stablecoin_item
        jobs["CFTC S&P"] = lambda: _cftc_item("E-MINI S&P 500", "CFTC S&P Asset Manager Positioning")
        jobs["CFTC 달러"] = lambda: _cftc_item(("USD INDEX", "U.S. DOLLAR INDEX"), "CFTC Dollar Asset Manager Positioning")

        ecos_key = get_api_key("ecos")
        if ecos_key:
            jobs["ECOS 한국거시"] = lambda: _ecos_macro_bundle(ecos_key)
        else:
            notices.append("ECOS API 키를 저장하면 한국은행 기준금리·국고채·경기선행지수·수출을 공식 통계로 갱신합니다.")

        krx_key = get_api_key("krx")
        if krx_key:
            jobs["KRX KOSPI"] = lambda: _source_item(
                "KRX Open API", "KRX KOSPI Official", krx_kospi_latest(krx_key), None, "index",
                "한국거래소 공식 KOSPI 종가를 교차 검증합니다.", "https://openapi.krx.co.kr/"
            )
        else:
            notices.append("KRX API 키를 저장하면 KOSPI 종가를 한국거래소 공식 값으로 교차 검증합니다.")

        data_go_key = get_api_key("data_go_kr")
        if data_go_key:
            jobs["공공데이터포털 삼성전자"] = lambda: _source_item(
                "공공데이터포털", "005930 Official Close", data_go_kr_stock_latest(data_go_key), None, "KRW",
                "금융위원회 공식 한국 종목 종가를 교차 검증합니다.", "https://www.data.go.kr/"
            )

    yahoo_levels = [
        ("Yahoo 원달러", "KRW=X", "USD/KRW", score_usdkrw, "KRW"),
        ("Yahoo 달러지수", "DX-Y.NYB", "Dollar Index Level", score_dollar_index, "index"),
        ("Yahoo S&P500", "^GSPC", "S&P 500 Index", None, "index"),
        ("Yahoo KOSPI", "^KS11", "KOSPI Index", None, "index"),
        ("Yahoo KOSDAQ", "^KQ11", "KOSDAQ Index", None, "index"),
    ]
    for label, symbol, name, scorer, unit in yahoo_levels:
        jobs[label] = lambda sy=symbol, n=name, sc=scorer, u=unit: _yahoo_item(sy, n, sc, u)
    yahoo_trends = [
        ("Yahoo 비트코인", "BTC-USD", "Bitcoin 200D Trend", "비트코인의 장기 추세로 위험선호를 보조 확인합니다.", score_btc_ratio),
        ("Yahoo S&P 추세", "^GSPC", "S&P 500 200D Trend", "대형주 지수의 장기 추세를 확인합니다.", score_equity_trend),
        ("Yahoo 러셀 추세", "^RUT", "Russell 2000 200D Trend", "중소형주의 참여도를 확인하는 보조 지표입니다.", score_equity_trend),
        ("Yahoo 반도체 추세", "SOXX", "Semiconductor 200D Trend", "반도체 업종의 장기 상대 추세를 확인합니다.", score_equity_trend),
        ("Yahoo 코스피 추세", "^KS11", "KOSPI 200D Trend", "한국 대형주(코스피)의 장기 추세와 국내 체감 온도를 확인합니다.", score_equity_trend),
        ("Yahoo 코스닥 추세", "^KQ11", "KOSDAQ 200D Trend", "한국 중소형·성장주(코스닥) 시장폭과 참여도를 확인합니다.", score_equity_trend),
        ("Yahoo 하이일드 추세", "HYG", "High Yield ETF 200D Trend", "하이일드 채권 가격 추세로 신용 위험을 교차 확인합니다.", score_equity_trend),
        ("Yahoo 장기채 추세", "TLT", "Long Treasury 200D Trend", "미국 장기채 가격 추세로 금리 방향을 교차 확인합니다.", score_bond_trend),
        ("Yahoo 구리 추세", "HG=F", "Copper 200D Trend", "구리 가격의 장기 추세로 제조업 경기 민감도를 봅니다.", score_equity_trend),
        ("Yahoo 금 추세", "GC=F", "Gold 200D Trend", "금 가격의 장기 추세로 안전자산 선호를 봅니다.", score_gold_trend),
        ("Yahoo 유가 추세", "CL=F", "Oil 200D Trend", "원유 가격의 장기 추세로 물가와 에너지 업종을 봅니다.", score_oil_trend),
    ]
    for label, symbol, name, purpose, scorer in yahoo_trends:
        jobs[label] = lambda sy=symbol, n=name, p=purpose, sc=scorer: _yahoo_trend_item(sy, n, p, sc)

    active_expected_names = {
        "US 10Y Yield", "US Real Yield", "US Yield Curve", "US HY OAS", "VIX",
        "US Financial Conditions", "US CPI Trend", "US Net Liquidity 4W",
        "US Trade Weighted Dollar 4W", "Treasury Cash Balance", "Treasury Cash 20D Change",
        "US Unemployment Rate", "US Payroll 1M Change", "Stablecoin Supply 30D",
        "CFTC S&P Asset Manager Positioning", "CFTC Dollar Asset Manager Positioning",
        "USD/KRW", "Dollar Index Level", "S&P 500 Index", "KOSPI Index", "KOSDAQ Index",
        "Bitcoin 200D Trend", "S&P 500 200D Trend", "Russell 2000 200D Trend",
        "Semiconductor 200D Trend", "KOSPI 200D Trend", "KOSDAQ 200D Trend",
        "High Yield ETF 200D Trend", "Long Treasury 200D Trend",
        "Copper 200D Trend", "Gold 200D Trend", "Oil 200D Trend",
        "Korea Base Rate", "Korea 3Y Treasury Yield", "Korea Leading Index", "Korea Export Growth",
        "KRX KOSPI Official", "005930 Official Close",
    }

    items: list[dict[str, Any]] = list(reused_fresh_items)
    economic_calendar: list[dict[str, Any]] = []
    errors: list[str] = []
    provider_status: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(job): label for label, job in jobs.items()}
        for future in as_completed(futures):
            label = futures[future]
            try:
                result = future.result()
                if isinstance(result, dict) and "_calendar" in result:
                    economic_calendar.extend(result.get("_calendar", []))
                    provider_status.append({"name": label, "status": "성공", "count": len(result.get("_calendar", []))})
                    continue
                produced = result if isinstance(result, list) else [result]
                items.extend(item for item in produced if isinstance(item, dict))
                provider_status.append({"name": label, "status": "성공", "count": len(produced)})
            except Exception as exc:
                errors.append(f"{label}: {exc}")
                provider_status.append({"name": label, "status": "실패", "count": 0, "error": str(exc)})

    # Deduplicate in case a fresh reused item was also refreshed live (prefer newly fetched live item)
    dedup_by_name: dict[str, dict[str, Any]] = {}
    for it in items:
        nm = str(it.get("name") or "")
        if nm:
            dedup_by_name[nm] = it
    items = list(dedup_by_name.values())

    current_names = {str(item.get("name")) for item in items if item.get("name")}
    retained_count = 0
    for old in previous.get("items", []):
        name = str(old.get("name") or "")
        if not name or name not in active_expected_names or name in current_names or old.get("value") is None:
            continue
        cached = dict(old)
        cached["cache_retained"] = True
        cached["data_status"] = "캐시"
        items.append(cached)
        retained_count += 1

    # Official Cross-Checks (KRX KOSPI vs Yahoo KOSPI + FSC Data.go.kr 005930 Official Close)
    by_name = {str(it.get("name")): it for it in items if it.get("name")}
    official_cross_checks: dict[str, Any] = {}
    if "KRX KOSPI Official" in by_name and "KOSPI Index" in by_name:
        krx_it = by_name["KRX KOSPI Official"]
        yh_it = by_name["KOSPI Index"]
        krx_v = float(krx_it.get("value") or 0)
        yh_v = float(yh_it.get("value") or 0)
        gap_pct = round(abs(krx_v - yh_v) / krx_v * 100, 3) if krx_v > 0 else 0.0
        official_cross_checks["kospi"] = {
            "official_value": krx_v,
            "official_date": krx_it.get("date"),
            "yahoo_value": yh_v,
            "yahoo_date": yh_it.get("date"),
            "gap_pct": gap_pct,
            "status": "일치" if gap_pct <= 2.0 else "시차·휴장일 확인",
        }
    if "005930 Official Close" in by_name:
        fsc_it = by_name["005930 Official Close"]
        official_cross_checks["005930_fsc"] = {
            "official_value": fsc_it.get("value"),
            "official_date": fsc_it.get("date"),
            "source": "금융위원회(공공데이터포털)",
            "status": "정상 확인",
        }

    live_count = sum(1 for item in items if not item.get("cache_retained"))
    successful = sum(1 for row in provider_status if row.get("status") == "성공")
    today_iso = datetime.now().strftime("%Y-%m-%d")
    if not economic_calendar:
        economic_calendar = previous.get("economic_calendar", [])
    seen_cal: set[tuple[str, str]] = set()
    filtered_cal: list[dict[str, Any]] = []
    for ev in economic_calendar:
        ev_date = str(ev.get("date") or "")[:10]
        ev_name = str(ev.get("name") or "").strip()
        if not ev_date or ev_date < today_iso or (ev_date, ev_name) in seen_cal:
            continue
        seen_cal.add((ev_date, ev_name))
        filtered_cal.append(ev)
    economic_calendar = sorted(filtered_cal, key=lambda r: str(r.get("date") or ""))
    snapshot: dict[str, Any] = {
        "generated_at": generated_at,
        "status": "완료" if live_count else "수집 실패",
        "items": items,
        "live_item_count": live_count,
        "retained_item_count": retained_count,
        "task_count": len(jobs),
        "successful_task_count": successful,
        "source_coverage": round(successful / max(1, len(jobs)) * 100, 1),
        "provider_status": sorted(provider_status, key=lambda row: row["name"]),
        "official_cross_checks": official_cross_checks,
        "economic_calendar": economic_calendar,
        "errors": errors,
        "notices": notices,
        "cache_retained": bool(retained_count),
    }
    DATA_DIR.mkdir(exist_ok=True)
    tmp_snap = SNAPSHOT_PATH.with_suffix(f".{os.getpid()}.tmp")
    tmp_snap.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_snap.replace(SNAPSHOT_PATH)
    update_sample_data(snapshot)
    return snapshot


def main() -> None:
    print(json.dumps(build_external_snapshot(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
