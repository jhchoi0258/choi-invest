from __future__ import annotations

import io
import json
import os
import re
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from app_settings import get_api_key


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SNAPSHOT_PATH = DATA_DIR / "regulatory_snapshot.json"
SEC_TICKER_CACHE = DATA_DIR / "sec_ticker_map.json"
DART_CORP_CACHE = DATA_DIR / "dart_corp_map.json"
USER_AGENT = os.environ.get(
    "SEC_USER_AGENT",
    "InvestmentDirectionDashboard/1.0 contact=local-investor@example.com",
)

KNOWN_SEC_CIKS = {
    "AAPL": "0000320193",
    "MSFT": "0000789019",
    "NVDA": "0001045810",
    "AMZN": "0001018724",
    "GOOGL": "0001652044",
    "META": "0001326801",
    "TSLA": "0001318605",
    "JPM": "0000019617",
    "AVGO": "0001730168",
    "TSM": "0001046179",
    "AMD": "0000002488",
    "NFLX": "0001065280",
    "ETN": "0001551182",
    "ANET": "0001596532",
    "LLY": "0000059478",
    "LMT": "0000936468",
    "XOM": "0002115436",
    "COST": "0000909832",
    "COIN": "0001679788",
}


SEC_TAGS = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
    ],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "assets": ["Assets"],
    "liabilities": ["Liabilities"],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "operating_cashflow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
    ],
}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def load_json(path: Path, fallback: Any) -> Any:
    if not path.exists():
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return fallback


def fetch_bytes(url: str, timeout: int = 18) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity", "Accept": "application/json,*/*"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_json(url: str, timeout: int = 18) -> dict[str, Any]:
    return json.loads(fetch_bytes(url, timeout).decode("utf-8"))


def watchlist() -> list[dict[str, Any]]:
    sample = load_json(BASE_DIR / "sample_data.json", {}).get("stocks", [])
    saved = load_json(DATA_DIR / "watchlist.json", {}).get("stocks", [])
    return saved or sample


def safe_number(value: Any) -> float | None:
    if value in (None, "", "-"):
        return None
    text = re.sub(r"[^0-9.\-]", "", str(value))
    if not text or text in {"-", ".", "-."}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def pct_change(current: Any, previous: Any) -> float | None:
    current_value = safe_number(current)
    previous_value = safe_number(previous)
    if current_value is None or previous_value in (None, 0):
        return None
    return round((current_value / previous_value - 1) * 100, 2)


def ratio(numerator: Any, denominator: Any) -> float | None:
    numerator_value = safe_number(numerator)
    denominator_value = safe_number(denominator)
    if numerator_value is None or denominator_value in (None, 0):
        return None
    return round(numerator_value / denominator_value * 100, 2)


def validate_financial_row(row: dict[str, Any]) -> dict[str, Any]:
    warnings: list[str] = []
    invalid_metrics: list[str] = []
    period_days = row.get("period_days")
    comparison_days = row.get("comparison_period_days")
    if period_days is not None and comparison_days is not None and abs(int(period_days) - int(comparison_days)) > 14:
        warnings.append(f"성장률 비교 기간 불일치: {period_days}일 대 {comparison_days}일")
        invalid_metrics.extend(["revenue_yoy", "net_income_yoy"])
    assets = safe_number(row.get("assets"))
    liabilities = safe_number(row.get("liabilities"))
    equity = safe_number(row.get("equity"))
    if assets and liabilities is not None and equity is not None:
        balance_gap = abs(assets - liabilities - equity) / abs(assets) * 100
        if balance_gap > 2:
            warnings.append(f"자산=부채+자본 검산 차이 {balance_gap:.1f}%")
            invalid_metrics.append("debt_ratio")
    operating_margin = safe_number(row.get("operating_margin"))
    if operating_margin is not None and abs(operating_margin) > 100:
        warnings.append(f"영업이익률 비정상 범위: {operating_margin}%")
        invalid_metrics.append("operating_margin")
    revenue = safe_number(row.get("revenue"))
    if revenue is None or revenue <= 0:
        warnings.append("매출 원문 값을 확인하지 못했습니다.")
        invalid_metrics.append("revenue")
    for metric in set(invalid_metrics):
        if metric in row:
            row[metric] = None
    row["validation"] = {
        "status": "검산 통과" if not warnings else "원문 확인 필요",
        "warnings": warnings,
        "invalid_metrics": sorted(set(invalid_metrics)),
        "usable_for_scoring": "revenue" not in invalid_metrics,
    }
    return row


def load_sec_ticker_map(refresh: bool = False) -> dict[str, str]:
    cached = load_json(SEC_TICKER_CACHE, {})
    if cached and not refresh:
        return cached
    payload = fetch_json("https://www.sec.gov/files/company_tickers.json")
    mapping = {
        str(row.get("ticker", "")).upper(): str(row.get("cik_str", "")).zfill(10)
        for row in payload.values()
        if row.get("ticker") and row.get("cik_str") is not None
    }
    DATA_DIR.mkdir(exist_ok=True)
    SEC_TICKER_CACHE.write_text(json.dumps(mapping, indent=2), encoding="utf-8")
    return mapping


def fact_rows(companyfacts: dict[str, Any], tags: list[str]) -> list[dict[str, Any]]:
    facts = companyfacts.get("facts", {}).get("us-gaap", {})
    combined: list[dict[str, Any]] = []
    for tag_idx, tag in enumerate(tags):
        fact = facts.get(tag, {})
        units = fact.get("units", {})
        rows = units.get("USD") or units.get("shares") or []
        tag_prio = len(tags) - tag_idx
        for row in rows:
            if row.get("form") in {"10-Q", "10-K", "20-F", "40-F"}:
                combined.append({**row, "_tag": tag, "_tag_prio": tag_prio})
    unique: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
    for row in combined:
        key = (
            str(row.get("start", "")),
            str(row.get("end", "")),
            str(row.get("fp", "")),
            str(row.get("form", "")),
            str(row.get("frame", "")),
        )
        current = unique.get(key)
        cand_rank = (bool(row.get("frame")), str(row.get("filed", "")), int(row.get("_tag_prio", 0)))
        cur_rank = (bool(current.get("frame")), str(current.get("filed", "")), int(current.get("_tag_prio", 0))) if current else None
        if not current or cand_rank > cur_rank:
            unique[key] = row
    return sorted(unique.values(), key=lambda row: (str(row.get("end", "")), str(row.get("filed", "")), bool(row.get("frame"))))


def _describe_duration_days(days: int | None) -> str:
    if days is None:
        return ""
    d = int(days)
    if 60 <= d <= 120:
        return "최근 분기(3개월)"
    if 165 <= d <= 205:
        return "반기 누적(6개월)"
    if 250 <= d <= 295:
        return "3분기 누적(9개월)"
    if 345 <= d <= 380:
        return "연간(12개월)"
    return f"{d}일 기간"


def fact_duration_days(row: dict[str, Any]) -> int | None:
    try:
        start = datetime.fromisoformat(str(row.get("start", ""))).date()
        end = datetime.fromisoformat(str(row.get("end", ""))).date()
        return (end - start).days + 1
    except ValueError:
        return None


def latest_and_comparable(rows: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    if not rows:
        return {}, {}
    latest_end = max(str(row.get("end", "")) for row in rows)
    latest_rows = [row for row in rows if str(row.get("end", "")) == latest_end]
    framed_rows = [row for row in latest_rows if row.get("frame")]
    selection_pool = framed_rows or latest_rows
    latest = max(selection_pool, key=lambda row: (str(row.get("filed", "")), str(row.get("frame", ""))))
    latest_end = str(latest.get("end", ""))
    latest_fp = str(latest.get("fp", ""))
    latest_duration = fact_duration_days(latest)
    try:
        target = datetime.fromisoformat(latest_end).date() - timedelta(days=365)
    except ValueError:
        target = None
    candidates = [
        row for row in rows
        if row is not latest
        and str(row.get("end", "")) != latest_end
        and (not latest_fp or str(row.get("fp", "")) == latest_fp)
    ]
    if target and candidates:
        def comparable_distance(row: dict[str, Any]) -> tuple[int, int, int]:
            try:
                date_distance = abs((datetime.fromisoformat(str(row.get("end"))).date() - target).days)
            except ValueError:
                date_distance = 9999
            duration = fact_duration_days(row)
            duration_distance = abs(duration - latest_duration) if duration is not None and latest_duration is not None else 0
            frame_penalty = 0 if bool(row.get("frame")) == bool(latest.get("frame")) else 1
            return duration_distance, date_distance, frame_penalty

        candidates.sort(key=comparable_distance)
        return latest, candidates[0]
    return latest, candidates[-1] if candidates else {}


def sec_metric(companyfacts: dict[str, Any], name: str) -> dict[str, Any]:
    latest, prior = latest_and_comparable(fact_rows(companyfacts, SEC_TAGS[name]))
    row = {
        "value": safe_number(latest.get("val")),
        "prior": safe_number(prior.get("val")),
        "period": latest.get("end", ""),
        "comparison_period": prior.get("end", ""),
        "period_days": fact_duration_days(latest),
        "comparison_period_days": fact_duration_days(prior),
        "form": latest.get("form", ""),
    }
    return row


def recent_sec_events(submissions: dict[str, Any], limit: int = 8) -> list[dict[str, Any]]:
    recent = submissions.get("filings", {}).get("recent", {})
    rows: list[dict[str, Any]] = []
    forms = recent.get("form", [])
    for index, form in enumerate(forms):
        if form not in {"10-K", "10-Q", "8-K", "6-K", "20-F", "DEF 14A", "SC 13D", "SC 13G"}:
            continue
        try:
            accession = str(recent.get("accessionNumber", [])[index]).replace("-", "")
            primary = str(recent.get("primaryDocument", [])[index])
            cik = int(str(submissions.get("cik", "0")))
            url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{primary}"
            rows.append(
                {
                    "date": str(recent.get("filingDate", [])[index]),
                    "type": form,
                    "title": f"{form} 공시",
                    "url": url,
                    "source": "SEC EDGAR",
                }
            )
        except (IndexError, ValueError):
            continue
        if len(rows) >= limit:
            break
    return rows


def collect_sec_company(ticker: str, cik: str) -> dict[str, Any]:
    cik = str(cik).zfill(10)
    companyfacts = fetch_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
    submissions = fetch_json(f"https://data.sec.gov/submissions/CIK{cik}.json")
    metrics = {name: sec_metric(companyfacts, name) for name in SEC_TAGS}
    revenue = metrics["revenue"]
    operating_income = metrics["operating_income"]
    net_income = metrics["net_income"]
    assets = metrics["assets"]
    liabilities = metrics["liabilities"]
    cur_assets = metrics["current_assets"]
    cur_liabilities = metrics["current_liabilities"]
    equity = metrics["equity"]
    operating_cashflow = metrics["operating_cashflow"]
    capex = metrics["capex"]
    current_ratio = (
        round(float(cur_assets["value"]) / float(cur_liabilities["value"]), 2)
        if (cur_assets["value"] and cur_liabilities["value"] and float(cur_liabilities["value"]) > 0)
        else None
    )
    free_cashflow = None
    op_cf_val = operating_cashflow["value"]
    capex_val = capex["value"]
    op_cf_days = operating_cashflow.get("period_days")
    capex_days = capex.get("period_days")
    same_cf_period = bool(
        operating_cashflow.get("period")
        and operating_cashflow.get("period") == capex.get("period")
    )
    same_cf_duration = bool(
        op_cf_days is not None
        and capex_days is not None
        and abs(int(op_cf_days) - int(capex_days)) <= 7
    )
    matched_capex = abs(capex_val) if (capex_val is not None and same_cf_period and same_cf_duration) else None
    if op_cf_val is not None and matched_capex is not None:
        free_cashflow = op_cf_val - matched_capex
        free_cashflow_note = "영업활동현금흐름 - 설비투자(동일 기간 단순 FCF)"
    else:
        free_cashflow_note = "동일 기간 설비투자(CapEx) XBRL 항목 미확인으로 단순 FCF 산출 생략"
    fcf_ocf_ratio = (
        round(free_cashflow / abs(op_cf_val) * 100, 1)
        if (free_cashflow is not None and op_cf_val)
        else None
    )
    cf_ann_factor = 365.0 / int(op_cf_days) if (op_cf_days and 60 <= int(op_cf_days) <= 300) else 1.0
    annualized_fcf = round(free_cashflow * cf_ann_factor, 2) if free_cashflow is not None else None
    p_days = revenue.get("period_days") or 365
    comp_days = revenue.get("comparison_period_days")
    ann_factor = 365.0 / p_days if 60 <= int(p_days) <= 300 else 1.0
    raw_roe = ratio(net_income["value"], equity["value"])
    est_roe = round(raw_roe * ann_factor, 2) if raw_roe is not None else None
    latest_op_margin = ratio(operating_income["value"], revenue["value"])
    prior_op_margin = (
        ratio(operating_income.get("prior"), revenue.get("prior"))
        if (comp_days is None or abs(int(p_days) - int(comp_days)) <= 14)
        else None
    )
    margin_momentum_pp = (
        round(latest_op_margin - prior_op_margin, 2)
        if (latest_op_margin is not None and prior_op_margin is not None)
        else None
    )
    is_quarterly = 60 <= int(p_days) <= 120
    row = {
        "ticker": ticker,
        "name": companyfacts.get("entityName") or submissions.get("name") or ticker,
        "market": "US",
        "period": revenue.get("period") or assets.get("period"),
        "statement_type": revenue.get("form") or assets.get("form"),
        "period_basis": _describe_duration_days(revenue.get("period_days")),
        "comparison_period": revenue.get("comparison_period"),
        "period_days": revenue.get("period_days"),
        "comparison_period_days": revenue.get("comparison_period_days"),
        "cashflow_period": operating_cashflow.get("period"),
        "cashflow_period_days": op_cf_days,
        "cashflow_period_basis": _describe_duration_days(op_cf_days),
        "revenue": revenue["value"],
        "revenue_yoy": pct_change(revenue["value"], revenue["prior"]),
        "recent_quarter_revenue_yoy": pct_change(revenue["value"], revenue["prior"]) if is_quarterly else None,
        "operating_income": operating_income["value"],
        "operating_margin": latest_op_margin,
        "recent_quarter_op_margin": latest_op_margin if is_quarterly else None,
        "margin_momentum_pp": margin_momentum_pp,
        "margin_momentum_basis": "yoy_quarter" if is_quarterly else "yoy_annual",
        "net_income": net_income["value"],
        "net_margin": ratio(net_income["value"], revenue["value"]),
        "net_income_yoy": pct_change(net_income["value"], net_income["prior"]),
        "assets": assets["value"],
        "liabilities": liabilities["value"],
        "equity": equity["value"],
        "current_ratio": current_ratio,
        "roe": est_roe,
        "debt_ratio": ratio(liabilities["value"], assets["value"]),
        "operating_cashflow": op_cf_val,
        "capex": matched_capex,
        "free_cashflow": free_cashflow,
        "free_cashflow_note": free_cashflow_note,
        "fcf_ocf_ratio": fcf_ocf_ratio,
        "annualized_fcf": annualized_fcf,
        "events": recent_sec_events(submissions),
        "source": "SEC EDGAR XBRL",
        "source_url": f"https://www.sec.gov/edgar/browse/?CIK={cik}",
    }
    return validate_financial_row(row)


def load_dart_corp_map(api_key: str, refresh: bool = False) -> dict[str, dict[str, str]]:
    cached = load_json(DART_CORP_CACHE, {})
    if cached and not refresh:
        return cached
    params = urllib.parse.urlencode({"crtfc_key": api_key})
    content = fetch_bytes(f"https://opendart.fss.or.kr/api/corpCode.xml?{params}")
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        xml_name = next(name for name in archive.namelist() if name.lower().endswith(".xml"))
        root = ElementTree.fromstring(archive.read(xml_name))
    mapping: dict[str, dict[str, str]] = {}
    for row in root.findall("list"):
        stock_code = (row.findtext("stock_code") or "").strip()
        if not stock_code:
            continue
        mapping[stock_code] = {
            "corp_code": (row.findtext("corp_code") or "").strip(),
            "name": (row.findtext("corp_name") or "").strip(),
        }
    DATA_DIR.mkdir(exist_ok=True)
    DART_CORP_CACHE.write_text(json.dumps(mapping, indent=2, ensure_ascii=False), encoding="utf-8")
    return mapping


def latest_report_candidates() -> list[tuple[int, str]]:
    today = datetime.now().date()
    current_year = today.year
    candidates: list[tuple[int, str]] = []
    if today.month >= 11:
        candidates.append((current_year, "11014"))
    if today.month >= 8:
        candidates.append((current_year, "11012"))
    if today.month >= 5:
        candidates.append((current_year, "11013"))
    candidates.extend(
        [
            (current_year - 1, "11011"),
            (current_year - 1, "11014"),
            (current_year - 1, "11012"),
            (current_year - 1, "11013"),
            (current_year - 2, "11011"),
        ]
    )
    return candidates


def fetch_dart_statement(api_key: str, corp_code: str) -> tuple[list[dict[str, Any]], int, str, str]:
    last_message = "조회 결과 없음"
    for year, report_code in latest_report_candidates():
        for fs_div in ("CFS", "OFS"):
            params = urllib.parse.urlencode(
                {
                    "crtfc_key": api_key,
                    "corp_code": corp_code,
                    "bsns_year": year,
                    "reprt_code": report_code,
                    "fs_div": fs_div,
                }
            )
            payload = fetch_json(f"https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json?{params}")
            if payload.get("status") == "000" and payload.get("list"):
                return payload["list"], year, report_code, fs_div
            last_message = str(payload.get("message") or last_message)
    raise RuntimeError(last_message)


def dart_account(
    rows: list[dict[str, Any]],
    ids: list[str],
    names: list[str],
    statement_sections: set[str] | None = None,
) -> dict[str, Any]:
    if statement_sections is None:
        if any(account_id in {"ifrs-full_Revenue", "dart_OperatingIncomeLoss", "ifrs-full_ProfitLossFromOperatingActivities", "ifrs-full_ProfitLoss"} for account_id in ids):
            statement_sections = {"IS", "CIS"}
        elif any(account_id in {"ifrs-full_Assets", "ifrs-full_Liabilities", "ifrs-full_Equity"} for account_id in ids):
            statement_sections = {"BS"}
        elif any("CashFlows" in account_id or "PropertyPlantAndEquipment" in account_id for account_id in ids):
            statement_sections = {"CF"}
    lowered_names = [name.lower().replace(" ", "") for name in names]
    candidates: list[tuple[int, dict[str, Any]]] = []
    for row in rows:
        if statement_sections and str(row.get("sj_div", "")) not in statement_sections:
            continue
        account_id = str(row.get("account_id", ""))
        account_name = str(row.get("account_nm", "")).lower().replace(" ", "")
        score = 0
        if account_id in ids:
            score = 1000 - ids.index(account_id)
        else:
            for index, target in enumerate(lowered_names):
                if account_name == target:
                    score = max(score, 700 - index)
                elif account_name.startswith(f"{target}(") or account_name.endswith(f"({target})"):
                    score = max(score, 500 - index)
                elif target in account_name:
                    score = max(score, 200 - index)
        if "주당" in account_name:
            score -= 1000
        if "부채총계" in lowered_names and "자본" in account_name:
            score -= 1000
        if score > 0:
            candidates.append((score, row))
    if candidates:
        _, row = max(candidates, key=lambda item: item[0])
        raw_thstrm = safe_number(row.get("thstrm_amount"))
        raw_frmtrm = safe_number(row.get("frmtrm_amount"))
        raw_frmtrm_q = safe_number(row.get("frmtrm_q_amount"))
        cum_current = safe_number(row.get("thstrm_add_amount"))
        cum_prior = safe_number(row.get("frmtrm_add_amount"))
        has_cum = cum_current is not None
        current = cum_current if has_cum else raw_thstrm
        prior = cum_prior if cum_prior is not None else (None if has_cum else raw_frmtrm)
        comp_period = str(row.get("frmtrm_add_nm") or row.get("frmtrm_nm") or "") if has_cum else str(row.get("frmtrm_nm") or "")
        q_comp_period = str(row.get("frmtrm_q_nm") or "") if has_cum else ""
        return {
            "value": current,
            "prior": prior,
            "q_value": raw_thstrm if has_cum else None,
            "q_prior": raw_frmtrm_q if has_cum else None,
            "name": row.get("account_nm", ""),
            "account_id": row.get("account_id", ""),
            "period": row.get("thstrm_add_nm") or row.get("thstrm_nm", "") if has_cum else row.get("thstrm_nm", ""),
            "comparison_period": comp_period,
            "q_comparison_period": q_comp_period,
            "period_basis": "누적" if has_cum else "당기",
        }
    return {"value": None, "prior": None, "q_value": None, "q_prior": None, "name": "", "period": "", "comparison_period": "", "q_comparison_period": ""}


def fetch_dart_events(api_key: str, corp_code: str, limit: int = 8) -> list[dict[str, Any]]:
    end = datetime.now().date()
    start = end - timedelta(days=120)
    params = urllib.parse.urlencode(
        {
            "crtfc_key": api_key,
            "corp_code": corp_code,
            "bgn_de": start.strftime("%Y%m%d"),
            "end_de": end.strftime("%Y%m%d"),
            "page_count": limit,
            "sort": "date",
            "sort_mth": "desc",
        }
    )
    payload = fetch_json(f"https://opendart.fss.or.kr/api/list.json?{params}")
    if payload.get("status") not in {"000", "013"}:
        raise RuntimeError(str(payload.get("message") or "OpenDART 공시 조회 실패"))
    events: list[dict[str, Any]] = []
    for row in payload.get("list", [])[:limit]:
        raw_date = str(row.get("rcept_dt", ""))
        event_date = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}" if len(raw_date) == 8 else raw_date
        events.append({
            "date": event_date,
            "type": "OpenDART",
            "title": str(row.get("report_nm", "")),
            "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={row.get('rcept_no', '')}",
            "source": "OpenDART",
        })
    return events


def collect_dart_company(ticker: str, name: str, corp_code: str, api_key: str) -> dict[str, Any]:
    rows, year, report_code, fs_div = fetch_dart_statement(api_key, corp_code)
    revenue = dart_account(rows, ["ifrs-full_Revenue"], ["매출액", "영업수익"])
    operating_income = dart_account(rows, ["dart_OperatingIncomeLoss", "ifrs-full_ProfitLossFromOperatingActivities"], ["영업이익"])
    net_income = dart_account(rows, ["ifrs-full_ProfitLoss"], ["당기순이익", "분기순이익", "반기순이익"])
    assets = dart_account(rows, ["ifrs-full_Assets"], ["자산총계"])
    liabilities = dart_account(rows, ["ifrs-full_Liabilities"], ["부채총계"])
    equity = dart_account(rows, ["ifrs-full_Equity"], ["자본총계"])
    cur_assets = dart_account(rows, ["ifrs-full_CurrentAssets"], ["유동자산"], {"BS"})
    cur_liab = dart_account(rows, ["ifrs-full_CurrentLiabilities"], ["유동부채"], {"BS"})
    current_ratio = (
        round(float(cur_assets["value"]) / float(cur_liab["value"]), 2)
        if (cur_assets["value"] and cur_liab["value"] and float(cur_liab["value"]) > 0)
        else None
    )
    op_cf = dart_account(
        rows,
        ["ifrs-full_CashFlowsFromUsedInOperatingActivities"],
        ["영업활동현금흐름", "영업활동으로인한현금흐름"],
        {"CF"},
    )
    capex = dart_account(
        rows,
        [
            "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
            "ifrs-full_PurchaseOfPropertyPlantAndEquipment",
        ],
        ["유형자산의취득", "유형자산의증가"],
        {"CF"},
    )
    free_cf = None
    matched_capex = abs(capex["value"]) if capex["value"] is not None else None
    if op_cf["value"] is not None and matched_capex is not None:
        free_cf = op_cf["value"] - matched_capex
        free_cf_note = "영업활동현금흐름 - 유형자산취득(동일 기간 단순 FCF)"
    else:
        free_cf_note = "동일 기간 설비투자(유형자산 취득) 계정 미확인으로 단순 FCF 산출 생략"
    fcf_ocf_ratio = (
        round(free_cf / abs(op_cf["value"]) * 100, 1)
        if (free_cf is not None and op_cf["value"])
        else None
    )

    # Annualize cumulative interim ROE & FCF (11013=1Q -> x4, 11012=2Q -> x2, 11014=3Q -> x4/3, 11011=Annual -> x1)
    ann_mult = {"11013": 4.0, "11012": 2.0, "11014": 4.0 / 3.0, "11011": 1.0}.get(str(report_code), 1.0)
    annualized_fcf = round(free_cf * ann_mult, 2) if free_cf is not None else None
    raw_roe = ratio(net_income["value"], equity["value"])
    est_roe = round(raw_roe * ann_mult, 2) if raw_roe is not None else None

    report_period_labels = {
        "11013": "1분기(3개월)",
        "11012": "반기 누적(6개월)",
        "11014": "3분기 누적(9개월)",
        "11011": "연간(12개월)",
    }
    readable_basis = report_period_labels.get(str(report_code), revenue.get("period_basis", ""))

    cum_op_margin = ratio(operating_income["value"], revenue["value"])
    q_op_margin = ratio(operating_income.get("q_value"), revenue.get("q_value"))
    prior_q_op_margin = ratio(operating_income.get("q_prior"), revenue.get("q_prior"))
    q_rev_yoy = pct_change(revenue.get("q_value"), revenue.get("q_prior"))
    margin_momentum_pp = (
        round(q_op_margin - cum_op_margin, 2)
        if (q_op_margin is not None and cum_op_margin is not None and str(report_code) != "11011")
        else None
    )
    margin_yoy_quarter_pp = (
        round(q_op_margin - prior_q_op_margin, 2)
        if (q_op_margin is not None and prior_q_op_margin is not None)
        else None
    )

    interim_comp_labels = {
        "11013": f"{int(year) - 1}년 1분기(동기)",
        "11012": f"{int(year) - 1}년 반기 누적(동기)",
        "11014": f"{int(year) - 1}년 3분기 누적(동기)",
    }
    bs_prior_nm = next(
        (str(r.get("frmtrm_nm") or r.get("frmtrm_dt") or "").strip() for r in rows if (r.get("frmtrm_nm") or r.get("frmtrm_dt"))),
        "",
    )
    fallback_comp = interim_comp_labels.get(str(report_code)) or bs_prior_nm or f"{int(year) - 1}년 동기"
    row = {
        "ticker": ticker,
        "name": name or ticker,
        "market": "Korea",
        "period": str(revenue.get("period") or (rows[0].get("thstrm_nm") if rows else "") or year),
        "comparison_period": str(revenue.get("comparison_period") or fallback_comp),
        "q_comparison_period": str(revenue.get("q_comparison_period") or ""),
        "statement_type": f"{report_code}/{fs_div}",
        "report_code": str(report_code),
        "period_basis": readable_basis,
        "cashflow_period_basis": readable_basis,
        "revenue": revenue["value"],
        "recent_quarter_revenue": revenue.get("q_value"),
        "revenue_yoy": pct_change(revenue["value"], revenue["prior"]),
        "recent_quarter_revenue_yoy": q_rev_yoy,
        "operating_income": operating_income["value"],
        "operating_margin": cum_op_margin,
        "recent_quarter_op_margin": q_op_margin,
        "margin_momentum_pp": margin_momentum_pp,
        "margin_momentum_basis": "quarter_vs_cum" if margin_momentum_pp is not None else "",
        "margin_yoy_quarter_pp": margin_yoy_quarter_pp,
        "net_income": net_income["value"],
        "net_margin": ratio(net_income["value"], revenue["value"]),
        "net_income_yoy": pct_change(net_income["value"], net_income["prior"]),
        "assets": assets["value"],
        "liabilities": liabilities["value"],
        "equity": equity["value"],
        "current_ratio": current_ratio,
        "roe": est_roe,
        "debt_ratio": ratio(liabilities["value"], assets["value"]),
        "operating_cashflow": op_cf["value"],
        "capex": matched_capex,
        "free_cashflow": free_cf,
        "free_cashflow_note": free_cf_note,
        "fcf_ocf_ratio": fcf_ocf_ratio,
        "annualized_fcf": annualized_fcf,
        "events": fetch_dart_events(api_key, corp_code),
        "source": "OpenDART 재무제표",
        "source_url": f"https://dart.fss.or.kr/dsab007/main.do?option=corp&selectKey={corp_code}",
    }
    return validate_financial_row(row)


def collect_regulatory_data(limit: int = 20) -> dict[str, Any]:
    previous = load_regulatory_snapshot()
    payload: dict[str, Any] = {
        "generated_at": now_iso(),
        "items": [],
        "errors": [],
        "coverage": {"requested": 0, "collected": 0, "us": 0, "korea": 0},
    }
    stocks = watchlist()[:limit]
    payload["coverage"]["requested"] = len(stocks)
    us_stocks = [row for row in stocks if not str(row.get("ticker", "")).upper().endswith((".KS", ".KQ"))]
    kr_stocks = [row for row in stocks if str(row.get("ticker", "")).upper().endswith((".KS", ".KQ"))]

    sec_map: dict[str, str] = dict(KNOWN_SEC_CIKS)
    if any(str(row.get("ticker", "")).upper() not in sec_map for row in us_stocks):
        try:
            sec_map.update(load_sec_ticker_map())
        except Exception as exc:
            payload["errors"].append(f"SEC 종목코드 목록: {exc}")
    for stock in us_stocks:
        ticker = str(stock.get("ticker", "")).upper()
        cik = sec_map.get(ticker)
        if not cik:
            payload["errors"].append(f"{ticker}: SEC CIK를 찾지 못했습니다.")
            continue
        try:
            payload["items"].append(collect_sec_company(ticker, cik))
            payload["coverage"]["us"] += 1
        except Exception as exc:
            payload["errors"].append(f"{ticker}: SEC 수집 실패 - {exc}")

    dart_key = get_api_key("opendart")
    if kr_stocks and not dart_key:
        payload["errors"].append("OpenDART API 키가 없어 한국 종목 원문 재무 수집을 건너뛰었습니다.")
    elif kr_stocks:
        try:
            corp_map = load_dart_corp_map(dart_key)
            for stock in kr_stocks:
                ticker = str(stock.get("ticker", "")).upper()
                stock_code = ticker.split(".")[0]
                company = corp_map.get(stock_code)
                if not company:
                    payload["errors"].append(f"{ticker}: OpenDART 고유번호를 찾지 못했습니다.")
                    continue
                try:
                    payload["items"].append(
                        collect_dart_company(ticker, company.get("name", str(stock.get("name", ""))), company["corp_code"], dart_key)
                    )
                    payload["coverage"]["korea"] += 1
                except Exception as exc:
                    payload["errors"].append(f"{ticker}: OpenDART 재무 수집 실패 - {exc}")
        except Exception as exc:
            payload["errors"].append(f"OpenDART 기업 목록: {exc}")

    # Preserve per-ticker previous OpenDART/SEC snapshots if skipped in keyless cloud environment or transient failure
    collected_tickers = {str(row.get("ticker", "")).upper() for row in payload["items"]}
    prev_by_ticker = {str(row.get("ticker", "")).upper(): row for row in previous.get("items", []) if row.get("ticker")}
    for stock in stocks:
        tkr = str(stock.get("ticker", "")).upper()
        if tkr not in collected_tickers and tkr in prev_by_ticker:
            retained_row = dict(prev_by_ticker[tkr])
            retained_row["cache_retained"] = True
            payload["items"].append(retained_row)
            if tkr.endswith((".KS", ".KQ")):
                payload["coverage"]["korea"] += 1
            else:
                payload["coverage"]["us"] += 1

    payload["coverage"]["collected"] = len(payload["items"])
    payload["warnings"] = [
        f"{row.get('ticker')}: {warning}"
        for row in payload["items"]
        for warning in row.get("validation", {}).get("warnings", [])
    ]
    payload["coverage"]["validated"] = sum(
        1 for row in payload["items"] if row.get("validation", {}).get("usable_for_scoring", True)
    )
    if not payload["items"] and previous.get("items"):
        payload = {
            **previous,
            "errors": payload["errors"],
            "refresh_attempted_at": payload["generated_at"],
            "cache_retained": True,
            "status": "직전 캐시 유지",
        }
    import os as _os

    payload["status"] = "완료" if not payload["errors"] else "일부 완료"
    DATA_DIR.mkdir(exist_ok=True)
    tmp_reg = SNAPSHOT_PATH.with_suffix(f".{_os.getpid()}.tmp")
    tmp_reg.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_reg.replace(SNAPSHOT_PATH)
    return payload


def load_regulatory_snapshot() -> dict[str, Any]:
    return load_json(
        SNAPSHOT_PATH,
        {"generated_at": None, "items": [], "errors": [], "coverage": {"requested": 0, "collected": 0}},
    )


if __name__ == "__main__":
    print(json.dumps(collect_regulatory_data(), indent=2, ensure_ascii=False))
