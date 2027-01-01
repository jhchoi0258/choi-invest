from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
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
    events: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in payload.get("release_dates", []):
        name = str(row.get("release_name") or "")
        date = str(row.get("date") or "")[:10]
        if not date or name not in major_releases:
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


def previous_value(rows: list[dict[str, Any]], days: int) -> dict[str, Any] | None:
    if not rows:
        return None
    latest_date = datetime.fromisoformat(str(rows[0]["date"])[:10]).date()
    target = latest_date - timedelta(days=days)
    for row in rows:
        try:
            if datetime.fromisoformat(str(row["date"])[:10]).date() <= target:
                return row
        except ValueError:
            continue
    return rows[-1] if len(rows) > 1 else None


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
        "date": datetime.utcfromtimestamp(latest["timestamp"]).strftime("%Y-%m-%d"),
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
            "$limit": 60,
        }
    )
    url = f"https://publicreporting.cftc.gov/resource/gpe5-46if.json?{params}"
    rows = fetch_json(url)
    values = []
    for row in rows if isinstance(rows, list) else []:
        try:
            open_interest = float(row.get("open_interest_all") or 0)
            asset_net = float(row.get("asset_mgr_positions_long") or 0) - float(row.get("asset_mgr_positions_short") or 0)
            leveraged_net = float(row.get("lev_money_positions_long") or 0) - float(row.get("lev_money_positions_short") or 0)
            values.append(
                {
                    "date": str(row.get("report_date_as_yyyy_mm_dd", ""))[:10],
                    "asset_net_pct": asset_net / open_interest * 100 if open_interest else 0,
                    "leveraged_net_pct": leveraged_net / open_interest * 100 if open_interest else 0,
                    "name": row.get("market_and_exchange_names", contract_pattern),
                }
            )
        except (TypeError, ValueError):
            continue
    if not values:
        raise RuntimeError(f"CFTC {contract_pattern} 포지션을 찾지 못했습니다.")
    latest = values[0]
    historical = sorted(row["asset_net_pct"] for row in values)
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


def score_btc_ratio(value: float) -> tuple[int, str]:
    if value >= 1.05:
        return 68, "Risk appetite positive"
    if value >= 0.95:
        return 52, "Mixed"
    return 38, "Risk appetite weak"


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


def update_sample_data(snapshot: dict[str, Any]) -> None:
    if not SAMPLE_DATA_PATH.exists():
        return
    data = json.loads(SAMPLE_DATA_PATH.read_text(encoding="utf-8"))
    values = {item.get("name"): item for item in snapshot.get("items", [])}

    mapping = {
        "US 10Y Yield": ("^TNX", None),
        "US CPI Trend": ("US CPI Trend", score_cpi_yoy),
        "Korea Base Rate": ("Korea Base Rate", score_korea_rate),
        "USD/KRW": ("KRW=X", score_usdkrw),
        "Dollar Index Trend": ("DX-Y.NYB", score_dollar_index),
        "Bitcoin 200D Trend": ("BTC-USD ratio", score_btc_ratio),
        "Stablecoin Supply Trend": ("Stablecoin Supply 30D", score_change),
    }
    for group_items in data.get("market_regime", {}).values():
        for row in group_items:
            mapped = mapping.get(row.get("name"))
            if not mapped:
                continue
            source_key, scorer = mapped
            item = values.get(source_key)
            if not item:
                if row.get("name") == "US 10Y Yield":
                    item = values.get("DGS10")
            if not item:
                if not row.get("data_status"):
                    row["data_status"] = "캐시" if row.get("last_updated") else "샘플"
                continue
            try:
                value = round(float(item["value"]), 3)
                if row.get("name") == "US 10Y Yield":
                    value = round(normalize_tnx(value), 3)
                row["value"] = value
                row["last_updated"] = item.get("date") or item.get("time") or snapshot.get("generated_at")
                if item.get("score") is not None:
                    row["score"] = item["score"]
                    row["signal"] = item.get("signal", row.get("signal", ""))
                elif scorer:
                    row["score"], row["signal"] = scorer(value)
                row["source"] = item.get("source", "")
                row["source_url"] = item.get("source_url", "")
                row["official"] = bool(item.get("official", False))
                row["data_status"] = "캐시" if snapshot.get("cache_retained") else "최신"
            except (TypeError, ValueError):
                continue

    dynamic_groups = {
        "macro": [
            "US Real Yield",
            "US Yield Curve",
            "US Unemployment Rate",
            "US Payroll 1M Change",
        ],
        "liquidity": [
            "US Net Liquidity 4W",
            "US HY OAS",
            "US Financial Conditions",
            "Treasury Cash 20D Change",
        ],
        "risk": ["VIX"],
        "positioning": ["CFTC S&P Asset Manager Positioning", "CFTC Dollar Asset Manager Positioning"],
    }
    for group, names in dynamic_groups.items():
        rows = data.setdefault("market_regime", {}).setdefault(group, [])
        existing = {row.get("name"): row for row in rows}
        for name in names:
            item = values.get(name)
            if not item:
                continue
            row = existing.get(name, {"name": name})
            row.update(
                {
                    "value": item.get("value"),
                    "unit": item.get("unit", ""),
                    "score": item.get("score", 50),
                    "signal": item.get("signal", "확인 필요"),
                    "last_updated": item.get("date") or item.get("time") or snapshot.get("generated_at"),
                    "source": item.get("source", ""),
                    "source_url": item.get("source_url", ""),
                    "official": bool(item.get("official", False)),
                    "data_status": "캐시" if snapshot.get("cache_retained") else "최신",
                    "purpose": item.get("purpose", ""),
                }
            )
            if name not in existing:
                rows.append(row)

    index_rows = []
    for name, source_key, unit in [
        ("S&P 500 Index", "^GSPC", "index"),
        ("KOSPI Index", "^KS11", "index"),
    ]:
        item = values.get("KRX KOSPI Official") if source_key == "^KS11" else values.get(source_key)
        if not item:
            item = values.get(source_key)
        if not item:
            continue
        try:
            value = round(float(item["value"]), 3)
        except (TypeError, ValueError):
            continue
        score, signal = score_index_level(value)
        index_rows.append(
            {
                "name": name,
                "value": value,
                "unit": unit,
                "score": score,
                "signal": signal,
                "last_updated": item.get("date") or item.get("time") or snapshot.get("generated_at"),
                "source": item.get("source", ""),
                "source_url": item.get("source_url", ""),
                "official": bool(item.get("official", False)),
                "data_status": "캐시" if snapshot.get("cache_retained") else "최신",
            }
        )
    if index_rows:
        data.setdefault("market_regime", {})["indices"] = index_rows
    data["as_of"] = datetime.now().strftime("%Y-%m-%d")
    SAMPLE_DATA_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def build_external_snapshot() -> dict[str, Any]:
    previous = {}
    if SNAPSHOT_PATH.exists():
        try:
            previous = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous = {}
    snapshot: dict[str, Any] = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "status": k("\\uc218\\uc9d1 \\uc2dc\\ub3c4"),
        "items": [],
        "errors": [],
        "notices": [],
    }

    fred_key = get_api_key("fred")
    if fred_key:
        for series in ["DGS10", "DTWEXBGS"]:
            try:
                latest = fred_latest(series, fred_key)
                snapshot["items"].append({"source": "FRED", "name": series, **latest})
            except Exception as exc:
                snapshot["errors"].append(f"FRED {series}: {exc}")
        try:
            snapshot["items"].append({"source": "FRED", "name": "US CPI Trend", **fred_cpi_yoy(fred_key)})
        except Exception as exc:
            snapshot["errors"].append(f"FRED CPI YoY: {exc}")
    else:
        snapshot["errors"].append(k("FRED_API_KEY\\uac00 \\uc5c6\\uc5b4 FRED \\uc9c0\\ud45c\\ub294 \\uac74\\ub108\\ub6f0\\uc5c8\\uc2b5\\ub2c8\\ub2e4."))

    ecos_key = get_api_key("ecos")
    if ecos_key:
        try:
            snapshot["items"].append({"source": "ECOS", "name": "Korea Base Rate", **ecos_base_rate(ecos_key)})
        except Exception as exc:
            snapshot["errors"].append(f"ECOS 한국 기준금리: {exc}")
    else:
        snapshot["notices"].append(k("ECOS API \\ud0a4\\ub97c \\uc800\\uc7a5\\ud558\\uba74 \\ud55c\\uad6d\\uc740\\ud589 \\uae30\\uc900\\uae08\\ub9ac\\ub97c \\uacf5\\uc2dd \\ud1b5\\uacc4\\ub85c \\uac31\\uc2e0\\ud569\\ub2c8\\ub2e4."))

    try:
        snapshot["items"].append({"source": "CoinGecko", "data": coingecko_simple()})
    except Exception as exc:
        snapshot["errors"].append(f"CoinGecko: {exc}")

    for symbol in ["^TNX", "KRW=X", "DX-Y.NYB", "^GSPC", "^KS11"]:
        try:
            snapshot["items"].append({"source": "Yahoo Finance", "name": symbol, **yahoo_last(symbol)})
        except Exception as exc:
            snapshot["errors"].append(f"Yahoo {symbol}: {exc}")

    try:
        snapshot["items"].append({"source": "Yahoo Finance", "name": "BTC-USD ratio", **yahoo_price_to_sma("BTC-USD")})
    except Exception as exc:
        snapshot["errors"].append(f"Yahoo BTC-USD ratio: {exc}")

    krx_key = get_api_key("krx")
    if krx_key:
        try:
            snapshot["items"].append({"source": "KRX Open API", "name": "KRX KOSPI Official", **krx_kospi_latest(krx_key)})
        except Exception as exc:
            snapshot["errors"].append(f"KRX KOSPI: {exc}")
    else:
        snapshot["notices"].append("KRX API 키를 저장하면 한국 지수를 공식 종가로 교차검증합니다.")

    data_go_key = get_api_key("data_go_kr")
    if data_go_key:
        try:
            snapshot["items"].append({"source": "공공데이터포털", "name": "005930 Official Close", **data_go_kr_stock_latest(data_go_key)})
        except Exception as exc:
            snapshot["errors"].append(f"공공데이터포털 005930: {exc}")
    else:
        snapshot["notices"].append("공공데이터포털 키를 저장하면 한국 종목 종가를 공식 데이터로 교차검증합니다.")

    if not snapshot["items"] and not previous.get("items") and SAMPLE_DATA_PATH.exists():
        try:
            cached_sample = json.loads(SAMPLE_DATA_PATH.read_text(encoding="utf-8"))
            cached_items = []
            cached_times = []
            for rows in cached_sample.get("market_regime", {}).values():
                for row in rows:
                    updated = row.get("last_updated")
                    if updated:
                        cached_times.append(str(updated))
                        cached_items.append(
                            {
                                "source": k("\\ub85c\\uceec \\uc815\\uc0c1 \\uce90\\uc2dc"),
                                "name": row.get("name"),
                                "value": row.get("value"),
                                "date": updated,
                            }
                        )
            if cached_items:
                previous = {
                    "generated_at": max(cached_times),
                    "status": k("\\uc9c1\\uc804 \\uce90\\uc2dc \\uc720\\uc9c0"),
                    "items": cached_items,
                    "errors": [],
                    "notices": [k("\\uc678\\ubd80 \\uc5f0\\uacb0 \\uc2e4\\ud328\\ub85c \\uc0d8\\ud50c \\ub370\\uc774\\ud130\\uc758 \\uc9c1\\uc804 \\uc815\\uc0c1\\uac12\\uc744 \\uc720\\uc9c0\\ud569\\ub2c8\\ub2e4.")],
                }
        except (OSError, json.JSONDecodeError, TypeError):
            pass
    if not snapshot["items"] and previous.get("items"):
        retained = dict(previous)
        retained["errors"] = snapshot["errors"]
        retained["notices"] = snapshot["notices"]
        retained["refresh_attempted_at"] = snapshot["generated_at"]
        retained["cache_retained"] = True
        retained["status"] = k("\\uc9c1\\uc804 \\uce90\\uc2dc \\uc720\\uc9c0")
        snapshot = retained
    else:
        snapshot["status"] = k("\\uc644\\ub8cc") if snapshot["items"] else k("\\ud655\\uc778 \\ud544\\uc694")
    DATA_DIR.mkdir(exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
    update_sample_data(snapshot)
    return snapshot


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
    return {
        "source": source,
        "name": name,
        **payload,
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


def _fred_net_liquidity(api_key: str) -> dict[str, Any]:
    fed = fred_history("WALCL", api_key, 40)
    rrp = fred_history("RRPONTSYD", api_key, 60)
    tga = fred_history("WTREGEN", api_key, 40)
    fed_old = previous_value(fed, 28)
    rrp_old = previous_value(rrp, 28)
    tga_old = previous_value(tga, 28)
    if not all([fed_old, rrp_old, tga_old]):
        raise RuntimeError("4주 전 순유동성 계산값이 부족합니다.")
    current = fed[0]["value"] / 1000 - rrp[0]["value"] - tga[0]["value"] / 1000
    prior = fed_old["value"] / 1000 - rrp_old["value"] - tga_old["value"] / 1000
    return _source_item(
        "FRED",
        "US Net Liquidity 4W",
        {
            "date": fed[0]["date"],
            "value": current - prior,
            "level": round(current, 2),
            "calculation": "Fed assets - reverse repo - TGA, 4W change",
        },
        score_net_liquidity_change,
        "USD bn / 4W",
        "연준 자산에서 역레포와 재무부 현금을 차감한 순유동성의 4주 변화를 봅니다.",
        "https://fred.stlouisfed.org/graph/?g=1AUrf",
    )


def _fred_dollar_change(api_key: str) -> dict[str, Any]:
    rows = fred_history("DTWEXBGS", api_key, 60)
    prior = previous_value(rows, 28)
    if not prior or not prior["value"]:
        raise RuntimeError("달러 지수 4주 변화 계산값이 부족합니다.")
    change = (rows[0]["value"] / prior["value"] - 1) * 100
    return _source_item(
        "FRED",
        "US Trade Weighted Dollar 4W",
        {"date": rows[0]["date"], "value": change, "level": round(rows[0]["value"], 3)},
        score_dollar_change,
        "% / 4W",
        "광의 달러의 4주 변화로 글로벌 금융여건과 신흥국 부담을 확인합니다.",
        "https://fred.stlouisfed.org/series/DTWEXBGS",
    )


def _fred_tga_items(api_key: str) -> list[dict[str, Any]]:
    rows = fred_history("WTREGEN", api_key, 40)
    prior = previous_value(rows, 28)
    if not prior:
        raise RuntimeError("TGA 4주 변화 계산값이 부족합니다.")
    level = rows[0]["value"] / 1000
    change_value = (rows[0]["value"] - prior["value"]) / 1000
    source_url = "https://fred.stlouisfed.org/series/WTREGEN"
    return [
        _source_item(
            "FRED", "Treasury Cash Balance", {"date": rows[0]["date"], "value": level}, None, "USD bn",
            "미 재무부 일반계정 잔액으로 유동성 흡수 여력을 확인합니다.", source_url
        ),
        _source_item(
            "FRED", "Treasury Cash 20D Change", {"date": rows[0]["date"], "value": change_value}, score_tga_change,
            "USD bn / 20D", "TGA 증가는 유동성 흡수, 감소는 공급 방향으로 해석합니다.", source_url
        ),
    ]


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


def _yahoo_trend_item(symbol: str, name: str, purpose: str) -> dict[str, Any]:
    payload = yahoo_price_to_sma(symbol)
    return _source_item(
        "Yahoo Finance",
        name,
        payload,
        score_btc_ratio,
        "현재가/200일선",
        purpose,
        payload["source_url"],
        official=False,
    )


def _ecos_base_rate_v2(api_key: str) -> dict[str, Any]:
    encoded_key = urllib.parse.quote(api_key, safe="")
    url = f"https://ecos.bok.or.kr/api/KeyStatisticList/{encoded_key}/json/kr/1/100"
    payload = fetch_json(url)
    block = payload.get("KeyStatisticList", {})
    if block.get("RESULT"):
        raise RuntimeError(str(block["RESULT"].get("MESSAGE") or block["RESULT"]))
    for row in block.get("row", []):
        name = str(row.get("KEYSTAT_NAME", "")).replace(" ", "")
        if "한국은행기준금리" in name or name == "기준금리":
            cycle = str(row.get("CYCLE") or "")
            if len(cycle) == 8 and cycle.isdigit():
                cycle = f"{cycle[:4]}-{cycle[4:6]}-{cycle[6:8]}"
            return {
                "value": float(str(row.get("DATA_VALUE", "")).replace(",", "")),
                "date": cycle,
                "unit": row.get("UNIT_NAME", "%"),
                "source_url": "https://ecos.bok.or.kr/",
            }
    raise RuntimeError("ECOS 핵심통계에서 한국은행 기준금리를 찾지 못했습니다.")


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
                    "data_status": "캐시" if item.get("cache_retained") else "최신",
                    "purpose": item.get("purpose", ""),
                }
            )

    data["market_regime"] = regime
    data["as_of"] = str(snapshot.get("generated_at") or datetime.now().isoformat())[:10]
    SAMPLE_DATA_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def build_external_snapshot() -> dict[str, Any]:
    previous: dict[str, Any] = {}
    if SNAPSHOT_PATH.exists():
        try:
            previous = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous = {}

    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    jobs: dict[str, Any] = {}
    notices: list[str] = []
    fred_key = get_api_key("fred")
    if fred_key:
        fred_specs = [
            ("FRED 미국 10년물", "DGS10", "US 10Y Yield", score_ten_year_yield, "%", "미국 장기 할인율과 성장주 밸류에이션 부담을 봅니다."),
            ("FRED 실질금리", "DFII10", "US Real Yield", score_real_yield, "%", "물가를 차감한 실질 할인율로 위험자산의 밸류에이션 압력을 봅니다."),
            ("FRED 장단기금리차", "T10Y2Y", "US Yield Curve", score_yield_curve, "%p", "10년-2년 금리차로 경기 둔화와 금융주 환경을 확인합니다."),
            ("FRED 하이일드", "BAMLH0A0HYM2", "US HY OAS", score_credit_spread, "%", "하이일드 회사채 스프레드로 신용 스트레스를 확인합니다."),
            ("FRED VIX", "VIXCLS", "VIX", score_vix, "index", "주식시장 기대 변동성으로 단기 위험회피 강도를 봅니다."),
            ("FRED 금융여건", "NFCI", "US Financial Conditions", score_nfci, "index", "시카고 연은 금융여건지수로 자금조달 환경을 확인합니다."),
        ]
        for label, series, name, scorer, unit, purpose in fred_specs:
            jobs[label] = lambda s=series, n=name, sc=scorer, u=unit, p=purpose: _fred_item(fred_key, s, n, sc, u, p)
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
        jobs["BLS CPI"] = _bls_cpi_item

    jobs["BLS 실업률"] = lambda: _bls_item(
        "LNS14000000", "US Unemployment Rate", score_unemployment, "%", "실업률로 미국 노동시장 둔화 정도를 봅니다."
    )
    jobs["BLS 고용"] = _bls_payroll_item
    if not fred_key:
        jobs["미 재무부 TGA"] = _treasury_items
    jobs["DefiLlama 스테이블코인"] = _stablecoin_item
    jobs["CFTC S&P"] = lambda: _cftc_item("E-MINI S&P 500", "CFTC S&P Asset Manager Positioning")
    jobs["CFTC 달러"] = lambda: _cftc_item(("USD INDEX", "U.S. DOLLAR INDEX"), "CFTC Dollar Asset Manager Positioning")

    yahoo_levels = [
        ("Yahoo 원달러", "KRW=X", "USD/KRW", score_usdkrw, "KRW"),
        ("Yahoo 달러지수", "DX-Y.NYB", "Dollar Index Level", score_dollar_index, "index"),
        ("Yahoo S&P500", "^GSPC", "S&P 500 Index", None, "index"),
        ("Yahoo KOSPI", "^KS11", "KOSPI Index", None, "index"),
    ]
    for label, symbol, name, scorer, unit in yahoo_levels:
        jobs[label] = lambda sy=symbol, n=name, sc=scorer, u=unit: _yahoo_item(sy, n, sc, u)
    yahoo_trends = [
        ("Yahoo 비트코인", "BTC-USD", "Bitcoin 200D Trend", "비트코인의 장기 추세로 위험선호를 보조 확인합니다."),
        ("Yahoo S&P 추세", "^GSPC", "S&P 500 200D Trend", "대형주 지수의 장기 추세를 확인합니다."),
        ("Yahoo 러셀 추세", "^RUT", "Russell 2000 200D Trend", "중소형주의 참여도를 확인하는 보조 지표입니다."),
        ("Yahoo 반도체 추세", "SOXX", "Semiconductor 200D Trend", "반도체 업종의 장기 상대 추세를 확인합니다."),
        ("Yahoo 하이일드 추세", "HYG", "High Yield ETF 200D Trend", "하이일드 채권 가격 추세로 신용 위험을 교차 확인합니다."),
        ("Yahoo 장기채 추세", "TLT", "Long Treasury 200D Trend", "미국 장기채 가격 추세로 금리 방향을 교차 확인합니다."),
        ("Yahoo 구리 추세", "HG=F", "Copper 200D Trend", "구리 가격의 장기 추세로 제조업 경기 민감도를 봅니다."),
        ("Yahoo 금 추세", "GC=F", "Gold 200D Trend", "금 가격의 장기 추세로 안전자산 선호를 봅니다."),
        ("Yahoo 유가 추세", "CL=F", "Oil 200D Trend", "원유 가격의 장기 추세로 물가와 에너지 업종을 봅니다."),
    ]
    for label, symbol, name, purpose in yahoo_trends:
        jobs[label] = lambda sy=symbol, n=name, p=purpose: _yahoo_trend_item(sy, n, p)

    ecos_key = get_api_key("ecos")
    if ecos_key:
        jobs["ECOS 기준금리"] = lambda: _source_item(
            "한국은행 ECOS", "Korea Base Rate", _ecos_base_rate_v2(ecos_key), score_korea_rate, "%",
            "한국 기준금리로 국내 금융여건과 내수 부담을 확인합니다.", "https://ecos.bok.or.kr/"
        )
    else:
        notices.append("ECOS API 키를 저장하면 한국은행 기준금리를 공식 통계로 갱신합니다.")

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

    active_expected_names = {
        "US 10Y Yield", "US Real Yield", "US Yield Curve", "US HY OAS", "VIX",
        "US Financial Conditions", "US CPI Trend", "US Net Liquidity 4W",
        "US Trade Weighted Dollar 4W", "Treasury Cash Balance", "Treasury Cash 20D Change",
        "US Unemployment Rate", "US Payroll 1M Change", "Stablecoin Supply 30D",
        "CFTC S&P Asset Manager Positioning", "CFTC Dollar Asset Manager Positioning",
        "USD/KRW", "Dollar Index Level", "S&P 500 Index", "KOSPI Index",
        "Bitcoin 200D Trend", "S&P 500 200D Trend", "Russell 2000 200D Trend",
        "Semiconductor 200D Trend", "High Yield ETF 200D Trend", "Long Treasury 200D Trend",
        "Copper 200D Trend", "Gold 200D Trend", "Oil 200D Trend",
        "Korea Base Rate", "KRX KOSPI Official", "005930 Official Close",
    }

    items: list[dict[str, Any]] = []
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
    if not economic_calendar:
        economic_calendar = previous.get("economic_calendar", [])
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
    SNAPSHOT_PATH.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
    update_sample_data(snapshot)
    return snapshot


def main() -> None:
    print(json.dumps(build_external_snapshot(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
