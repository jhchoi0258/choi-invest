from __future__ import annotations

import json
import math
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app_settings import api_key_status, public_settings
from backtest_engine import load_backtest_report
from forecast_engine import build_forecast_report
from news_synthesizer import build_thematic_news_synthesis
from portfolio import load_account_cash, load_portfolio
from scheduler_manager import load_status as load_scheduler_status
from stock_screener import load_screener_snapshot
from trade_journal import load_journal


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DAILY_DIGEST_PATH = DATA_DIR / "daily_digest.json"
HISTORY_PATH = DATA_DIR / "score_history.json"
WATCHLIST_PATH = DATA_DIR / "watchlist.json"
EXTERNAL_SNAPSHOT_PATH = DATA_DIR / "external_snapshot.json"
REFRESH_STATUS_PATH = DATA_DIR / "last_refresh.json"
DEEP_RESEARCH_PATH = DATA_DIR / "deep_research.json"
REGULATORY_SNAPSHOT_PATH = DATA_DIR / "regulatory_snapshot.json"
AI_ANALYSIS_PATH = DATA_DIR / "ai_analysis.json"


FX_SENSITIVE_EXPORT = {"semiconductor", "auto", "battery", "energy", "반도체", "자동차", "2차전지", "에너지"}
FX_SENSITIVE_IMPORT = {"consumer", "retail", "airline", "platform", "소비", "유통", "항공", "플랫폼"}
STOCK_NEWS_ALIASES = {
    "MSFT": ["microsoft", "마이크로소프트"],
    "AAPL": ["apple", "애플"],
    "NVDA": ["nvidia", "엔비디아"],
    "GOOGL": ["alphabet", "google", "알파벳", "구글"],
    "AMZN": ["amazon", "아마존"],
    "META": ["meta platforms", "메타"],
    "TSLA": ["tesla", "테슬라"],
    "AMD": ["advanced micro devices", "amd"],
    "AVGO": ["broadcom", "브로드컴"],
    "JPM": ["jpmorgan", "jp morgan", "제이피모건"],
    "005930.KS": ["samsung electronics", "삼성전자"],
    "000660.KS": ["sk hynix", "sk하이닉스", "하이닉스"],
    "035420.KS": ["naver", "네이버"],
    "035720.KS": ["kakao", "카카오"],
    "005380.KS": ["hyundai motor", "현대차", "현대자동차"],
    "000270.KS": ["kia", "기아"],
    "373220.KS": ["lg energy solution", "lg에너지솔루션"],
    "042700.KS": ["hanmi semiconductor", "한미반도체"],
    "267260.KS": ["hd현대일렉트릭", "현대일렉트릭"],
    "012450.KS": ["hanwha aerospace", "한화에어로스페이스", "한화에어로"],
    "064350.KS": ["hyundai rotem", "현대로템"],
    "009540.KS": ["hd한국조선해양", "한국조선해양"],
    "105560.KS": ["kb financial", "kb금융"],
    "055550.KS": ["shinhan", "신한지주", "신한금융"],
    "207940.KS": ["samsung biologics", "삼성바이오로직스", "삼바"],
    "068270.KS": ["celltrion", "셀트리온"],
    "259960.KS": ["krafton", "크래프톤"],
    "005490.KS": ["posco", "posco홀딩스", "포스코홀딩스"],
    "003230.KS": ["samyang foods", "삼양식품", "불닭"],
    "TSM": ["tsmc", "taiwan semiconductor"],
    "NFLX": ["netflix", "넷플릭스"],
    "ETN": ["eaton", "이튼"],
    "ANET": ["arista", "아리스타"],
    "LLY": ["eli lilly", "일라이릴리", "릴리"],
    "LMT": ["lockheed martin", "록히드마틴", "록히드 마틴"],
    "XOM": ["exxon mobil", "exxonmobil", "엑슨모빌"],
    "COST": ["costco", "코스트코"],
    "COIN": ["coinbase", "코인베이스"],
}


def k(value: str) -> str:
    return value.encode("ascii").decode("unicode_escape")


KO = {
    "not_collected": k("\\uc544\\uc9c1 \\uc218\\uc9d1 \\uc804"),
    "accumulate": k("\\ubd84\\ud560\\ub9e4\\uc218 \\ud6c4\\ubcf4"),
    "watch": k("\\uad00\\uc2ec"),
    "hold": k("\\ubcf4\\uc720/\\uad00\\ub9dd"),
    "reduce": k("\\ube44\\uc911\\ucd95\\uc18c \\uac80\\ud1a0"),
    "quality": k("\\uc9c8\\uc801 \\uc9c0\\ud45c \\uc6b0\\uc218"),
    "trend": k("\\uc7a5\\uae30 \\ucd94\\uc138 \\uc591\\ud638"),
    "valuation": k("\\ubc38\\ub958\\uc5d0\\uc774\\uc158 \\ubd80\\ub2f4"),
    "drawdown": k("\\ud558\\ub77d \\ubcc0\\ub3d9\\uc131 \\uc8fc\\uc758"),
    "balanced": k("\\uade0\\ud615\\uc801\\uc778 \\uc0c1\\ud0dc"),
    "risk_on": k("\\uc704\\ud5d8\\uc790\\uc0b0 \\uc6b0\\ud638, \\uc120\\ubcc4 \\uc811\\uadfc"),
    "neutral": k("\\uc911\\ub9bd, \\ubd84\\ud560 \\uc9c4\\uc785"),
    "defensive": k("\\ubc29\\uc5b4\\uc801 \\ub300\\uc751"),
    "risk_on_exp": k("\\uc720\\ub3d9\\uc131\\uacfc \\uc2dc\\uc7a5 \\ud3ed\\uc774 \\uc7a5\\uae30 \\ubd84\\ud560\\ub9e4\\uc218\\ub97c \\uac80\\ud1a0\\ud560 \\ub9cc\\ud07c \\uc591\\ud638\\ud569\\ub2c8\\ub2e4."),
    "neutral_exp": k("\\uc5ec\\uac74\\uc774 \\ud63c\\uc7ac\\ub418\\uc5b4 \\uc788\\uc5b4 \\uc7a5\\uae30 \\ud22c\\uc790 \\uc9c4\\uc785\\uc740 \\uc2dc\\uac04\\uc744 \\ub098\\ub204\\ub294 \\ud3b8\\uc774 \\uc88b\\uc2b5\\ub2c8\\ub2e4."),
    "defensive_exp": k("\\ub9e4\\ud06c\\ub85c \\ub610\\ub294 \\uc720\\ub3d9\\uc131 \\ubd80\\ub2f4\\uc774 \\uc788\\uc5b4 \\ud604\\uae08 \\ube44\\uc911\\uacfc \\uc9c4\\uc785 \\uc18d\\ub3c4\\ub97c \\ubcf4\\uc218\\uc801\\uc73c\\ub85c \\ubcfc \\ud544\\uc694\\uac00 \\uc788\\uc2b5\\ub2c8\\ub2e4."),
    "high": k("\\ub192\\uc74c"),
    "medium": k("\\uc911\\uac04"),
    "low": k("\\ub0ae\\uc74c"),
}


@dataclass(frozen=True)
class DirectionResult:
    label: str
    score: float
    explanation: str
    confidence: float = 0.0
    coverage: float = 0.0
    usable_count: int = 0
    total_count: int = 0


def load_json(path: str | Path, fallback: Any | None = None) -> Any:
    path = Path(path)
    if not path.exists():
        if fallback is not None:
            return fallback
        raise FileNotFoundError(path)
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def save_json(path: str | Path, payload: Any) -> None:
    path = Path(path)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}_{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def load_daily_digest() -> dict[str, Any]:
    return load_json(
        DAILY_DIGEST_PATH,
        {
            "summary": {
                "generated_at": None,
                "item_count": 0,
                "average_impact_score": 0,
                "supportive_count": 0,
                "caution_count": 0,
                "label": KO["not_collected"],
            },
            "items": [],
        },
    )


def weighted_score(values: dict[str, float], weights: dict[str, float]) -> float:
    total_weight = sum(weights.values())
    if total_weight == 0:
        return 0.0
    return sum(float(values.get(key, 0)) * weight for key, weight in weights.items()) / total_weight


def classify(score: float, thresholds: dict[str, float]) -> str:
    if score >= thresholds["accumulate"]:
        return KO["accumulate"]
    if score >= thresholds["watch"]:
        return KO["watch"]
    if score >= thresholds["reduce"]:
        return KO["hold"]
    return KO["reduce"]


def explain_stock(row: dict[str, Any]) -> str:
    parts: list[str] = []
    if row["quality"] >= 75:
        parts.append(KO["quality"])
    if row["trend"] >= 70:
        parts.append(KO["trend"])
    if row["valuation"] < 45:
        parts.append(KO["valuation"])
    if row["risk"] < 50:
        parts.append(KO["drawdown"])
    return ", ".join(parts) if parts else KO["balanced"]


INDICATOR_MAX_AGE_DAYS = {
    "US CPI Trend": 75,
    "US Unemployment Rate": 75,
    "US Payroll 1M Change": 75,
    "Korea Base Rate": 75,
    "Korea 3Y Treasury Yield": 15,
    "Korea Leading Index": 105,
    "Korea Export Growth": 150,
    "US Net Liquidity 4W": 21,
    "Treasury Cash 20D Change": 21,
    "Treasury Cash Balance": 21,
    "US Financial Conditions": 21,
    "US Trade Weighted Dollar 4W": 21,
    "CFTC S&P Asset Manager Positioning": 21,
    "CFTC Dollar Asset Manager Positioning": 21,
    "US 10Y Yield": 12,
    "US Real Yield": 12,
    "US Yield Curve": 12,
    "US HY OAS": 12,
    "VIX": 12,
    "KOSPI 200D Trend": 12,
    "KOSDAQ 200D Trend": 12,
    "Stablecoin Supply Trend": 12,
}


def annotate_market_regime(groups: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    annotated: dict[str, list[dict[str, Any]]] = {}
    for group_name, rows in groups.items():
        annotated[group_name] = []
        for source_row in rows:
            row = dict(source_row)
            status = str(row.get("data_status") or "")
            observed = parse_timestamp(row.get("last_updated"))
            age_days = round((datetime.now() - observed).total_seconds() / 86400, 1) if observed else None
            max_age = INDICATOR_MAX_AGE_DAYS.get(str(row.get("name")), 8)
            has_value = row.get("value") is not None and row.get("score") is not None
            explicitly_invalid = status in {"샘플", "미수집", "오류", "보류"}
            future_invalid = age_days is not None and age_days < -0.7
            usable = bool(
                has_value
                and observed
                and not explicitly_invalid
                and not future_invalid
                and age_days is not None
                and age_days <= max_age
            )
            if explicitly_invalid:
                freshness = status
                freshness_label = status
            elif not observed:
                freshness = "관측일 없음"
                freshness_label = "관측일 없음"
            elif future_invalid:
                freshness = "관측일 오류"
                freshness_label = f"미래 관측일 오류 ({str(row.get('last_updated') or '')[:10]})"
            elif age_days <= max_age:
                freshness = "최신" if status != "캐시" else "최신 캐시"
                obs_ymd = str(row.get("last_updated") or "")[:10]
                obs_md = obs_ymd[5:] if len(obs_ymd) >= 10 else obs_ymd
                if age_days >= 14:
                    freshness_label = f"공식 최신 ({int(round(age_days))}일 전 통계)"
                elif age_days >= 1.5 and obs_md:
                    freshness_label = f"{freshness} ({obs_md} 기준)"
                else:
                    freshness_label = f"{freshness} ({obs_md})" if obs_md else freshness
            elif age_days <= max_age * 2:
                freshness = "지연"
                freshness_label = f"지연 ({int(round(age_days))}일 경과)"
            else:
                freshness = "오래됨"
                freshness_label = f"오래됨 ({int(round(age_days))}일 경과)"
            row.update(
                {
                    "usable": usable,
                    "freshness": freshness,
                    "freshness_label": freshness_label,
                    "age_days": age_days,
                    "max_age_days": max_age,
                }
            )
            annotated[group_name].append(row)
    return annotated


def market_score(data: dict[str, Any], weights: dict[str, float]) -> DirectionResult:
    groups = data["market_regime"]
    group_scores: dict[str, float] = {}
    active_weights: dict[str, float] = {}
    total_count = 0
    usable_count = 0
    official_count = 0
    for group_name, weight in weights.items():
        rows = groups.get(group_name, [])
        total_count += len(rows)
        usable = [row for row in rows if row.get("usable")]
        usable_count += len(usable)
        official_count += sum(1 for row in usable if row.get("official"))
        if usable:
            group_scores[group_name] = sum(float(row["score"]) for row in usable) / len(usable)
            active_weights[group_name] = weight
    coverage = usable_count / max(1, total_count) * 100
    official_ratio = official_count / max(1, usable_count) * 100
    confidence = min(100, coverage * 0.75 + official_ratio * 0.25)
    if not group_scores or coverage < 60:
        return DirectionResult(
            "판단 보류",
            0.0,
            f"최신 유효 지표가 {usable_count}/{total_count}개({coverage:.0f}%)뿐입니다. 전체 새로고침과 API 연결 상태를 먼저 확인하세요.",
            round(confidence, 1),
            round(coverage, 1),
            usable_count,
            total_count,
        )
    score = weighted_score(group_scores, active_weights)
    if score >= 60:
        label, explanation = KO["risk_on"], KO["risk_on_exp"]
    elif score >= 48:
        label, explanation = KO["neutral"], KO["neutral_exp"]
    else:
        label, explanation = KO["defensive"], KO["defensive_exp"]
    return DirectionResult(
        label,
        round(score, 1),
        explanation,
        round(confidence, 1),
        round(coverage, 1),
        usable_count,
        total_count,
    )


def default_watchlist(data: dict[str, Any]) -> list[dict[str, Any]]:
    return data["stocks"]


def load_watchlist(data: dict[str, Any]) -> list[dict[str, Any]]:
    saved = load_json(WATCHLIST_PATH, {"stocks": default_watchlist(data)})
    stocks = saved.get("stocks", default_watchlist(data))
    return stocks or default_watchlist(data)


def save_watchlist(stocks: list[dict[str, Any]]) -> None:
    save_json(WATCHLIST_PATH, {"stocks": stocks})


def add_watch_stock(ticker: str, name: str, market: str) -> None:
    data = load_json(BASE_DIR / "sample_data.json")
    stocks = load_watchlist(data)
    ticker = ticker.strip().upper()
    if not ticker:
        return
    if any(row["ticker"].upper() == ticker for row in stocks):
        return
    stocks.append(
        {
            "ticker": ticker,
            "name": name.strip() or ticker,
            "market": market.strip() or "US",
            "valuation": 55,
            "quality": 55,
            "trend": 55,
            "risk": 55,
            "note": k("\\uc0ac\\uc6a9\\uc790\\uac00 \\ucd94\\uac00\\ud55c \\uad00\\uc2ec \\uc885\\ubaa9"),
        }
    )
    save_watchlist(stocks)


def remove_watch_stock(ticker: str) -> None:
    data = load_json(BASE_DIR / "sample_data.json")
    stocks = [row for row in load_watchlist(data) if row["ticker"].upper() != ticker.strip().upper()]
    save_watchlist(stocks)


RISK_ALERT_BUCKETS: list[tuple[str, str, set[str], str]] = [
    (
        "rates",
        "금리·할인율 압박",
        {"US 10Y Yield", "US Real Yield", "US Yield Curve", "Korea Base Rate", "Korea 3Y Treasury Yield", "Long Treasury 200D Trend"},
        "고평가 성장주 추격매수를 피하고 현금흐름이 검증된 실적주만 분할 접근하세요.",
    ),
    (
        "credit_vol",
        "유동성·신용·변동성 경계",
        {"US Net Liquidity 4W", "US HY OAS", "US Financial Conditions", "Treasury Cash 20D Change", "VIX", "High Yield ETF 200D Trend"},
        "레버리지·고부채 종목을 피하고 손실예산 한도를 보수적으로 유지하세요.",
    ),
    (
        "trend",
        "한·미 주가 장기추세 약화",
        {"S&P 500 200D Trend", "Russell 2000 200D Trend", "Semiconductor 200D Trend", "KOSPI 200D Trend", "KOSDAQ 200D Trend", "Bitcoin 200D Trend", "Copper 200D Trend"},
        "장기 200일선 지지 확인 전까지 목표 현금 비중을 지키며 성급한 물타기를 자제하세요.",
    ),
    (
        "fx_pos",
        "환율·선물 포지션 쏠림",
        {"USD/KRW", "US Trade Weighted Dollar 4W", "CFTC S&P Asset Manager Positioning", "CFTC Dollar Asset Manager Positioning"},
        "환율 및 외국인 수급 변동성에 대비해 한·미 통화 분산을 점검하세요.",
    ),
    (
        "macro_news",
        "경기·물가 및 뉴스 경계",
        {"US CPI Trend", "US Unemployment Rate", "US Payroll 1M Change", "Korea Leading Index", "Korea Export Growth", "Oil 200D Trend"},
        "주요 경제지표 및 분기 실적 가이던스를 확인한 뒤 진입 속도를 조절하세요.",
    ),
]


def build_risk_alerts(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    non_alert_items = {"Gold 200D Trend", "Treasury Cash Balance", "S&P 500 Index", "KOSPI Index", "KOSDAQ Index"}
    grouped: dict[str, list[dict[str, Any]]] = {b_id: [] for b_id, _, _, _ in RISK_ALERT_BUCKETS}
    raw_trigger_count = 0

    for group, items in analysis.get("market_regime", {}).items():
        if group == "indices":
            continue
        for item in items:
            raw_name = str(item.get("name") or "")
            if not item.get("usable") or item.get("score") is None or raw_name in non_alert_items:
                continue
            score = float(item["score"])
            if score <= 45:
                raw_trigger_count += 1
                ko_label = macro_label(raw_name)
                display = f"{ko_label} ({raw_name})" if ko_label != raw_name else raw_name
                bucket_id = "macro_news"
                for cand_id, _, member_set, _ in RISK_ALERT_BUCKETS:
                    if raw_name in member_set:
                        bucket_id = cand_id
                        break
                grouped[bucket_id].append(
                    {
                        "raw_name": raw_name,
                        "label": ko_label,
                        "display": display,
                        "raw_score": score,
                        "effective_score": score,
                    }
                )

    for stock in analysis.get("stocks", []):
        r_sc = safe_float(stock.get("risk", 55))
        if r_sc < 48:
            raw_trigger_count += 1
            tkr = str(stock.get("ticker") or "")
            grouped["macro_news"].append(
                {
                    "raw_name": tkr,
                    "label": f"{tkr} 변동성·재무 주의",
                    "display": tkr,
                    "raw_score": r_sc,
                    "effective_score": max(41.0, r_sc),
                }
            )

    digest = analysis.get("daily_digest", {})
    sup_cnt = int(digest.get("summary", {}).get("supportive_count", 0) or 0)
    cau_cnt = int(digest.get("summary", {}).get("caution_count", 0) or 0)
    if cau_cnt > sup_cnt:
        raw_trigger_count += 1
        grouped["macro_news"].append(
            {
                "raw_name": "뉴스/공시",
                "label": f"뉴스 주의 우세({cau_cnt}:{sup_cnt})",
                "display": "뉴스/공시",
                "raw_score": 0.0,
                "effective_score": 44.0,
            }
        )

    compressed: list[dict[str, Any]] = []
    for b_id, theme_title, _, advice in RISK_ALERT_BUCKETS:
        b_items = grouped[b_id]
        if not b_items:
            continue
        b_items.sort(key=lambda x: x["effective_score"])
        lead = b_items[0]
        worst_eff = lead["effective_score"]
        extra_cnt = len(b_items) - 1
        source_display = f"{theme_title} · {lead['display']}" + (f" 외 {extra_cnt}건" if extra_cnt > 0 else "")
        preview = ", ".join(
            f"{it['label']}({int(round(it['raw_score']))}점)" if it["raw_score"] > 0 else it["label"]
            for it in b_items[:3]
        )
        more_txt = f" 등 {len(b_items)}개 항목" if len(b_items) > 3 else ""
        observation_txt = f"{preview}{more_txt}에서 시장 부담 신호가 관측됩니다."
        compressed.append(
            {
                "level": KO["high"] if worst_eff <= 40 else KO["medium"],
                "theme": theme_title,
                "source": source_display,
                "observation": observation_txt,
                "advice": advice,
                "message": f"{preview}{more_txt}에서 시장 부담 신호로 봅니다. {advice}",
                "score": round(lead["raw_score"], 1),
                "grouped_count": len(b_items),
                "raw_total_count": raw_trigger_count,
                "items": [it["label"] for it in b_items],
            }
        )

    compressed.sort(key=lambda a: (0 if a["level"] == KO["high"] else 1, a["score"] if a["score"] > 0 else 44.0))
    return compressed[:4]


SECTOR_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": k("\\ubc18\\ub3c4\\uccb4/AI"),
        "keywords": ["semiconductor", "chip", "nvidia", "ai", "data center", "hbm", "foundry", "micron", "sk hynix", "samsung electronics", k("\\ubc18\\ub3c4\\uccb4"), k("\\uc5d4\\ube44\\ub514\\uc544"), k("\\ub9c8\\uc774\\ud06c\\ub860"), k("\\uc0bc\\uc131\\uc804\\uc790"), k("sk\\ud558\\uc774\\ub2c9\\uc2a4"), k("\\ud558\\uc774\\ub2c9\\uc2a4"), k("\\ub370\\uc774\\ud130\\uc13c\\ud130"), k("\\uc778\\uacf5\\uc9c0\\ub2a5")],
        "leaders": k("\\ubbf8\\uad6d: NVIDIA(NVDA), Broadcom(AVGO) / \\ud55c\\uad6d: SK\\ud558\\uc774\\ub2c9\\uc2a4(000660), \\uc0bc\\uc131\\uc804\\uc790(005930)"),
    },
    {
        "name": k("\\ube45\\ud14c\\ud06c/\\ud074\\ub77c\\uc6b0\\ub4dc"),
        "keywords": ["microsoft", "google", "amazon", "meta", "cloud", "software", "big tech", "hyperscaler", "msft", "aws", "azure", k("\\ube45\\ud14c\\ud06c"), k("\\ub9c8\\uc774\\ud06c\\ub85c\\uc18c\\ud504\\ud2b8"), k("\\uad6c\\uae00"), k("\\uc544\\ub9c8\\uc874"), k("\\uba54\\ud0c0"), k("\\ud074\\ub77c\\uc6b0\\ub4dc"), k("\\uc18c\\ud504\\ud2b8\\uc6e8\\uc5b4")],
        "leaders": k("\\ubbf8\\uad6d: Microsoft(MSFT), Alphabet(GOOGL), Amazon(AMZN) / \\ud55c\\uad6d: NAVER(035420)"),
    },
    {
        "name": k("\\ud50c\\ub7ab\\ud3fc/\\uc778\\ud130\\ub137"),
        "keywords": ["naver", "kakao", "alphabet", "meta platforms", "internet platform", "ecommerce", "online advertising", "search engine", k("\\ub124\\uc774\\ubc84"), k("\\uce74\\uce74\\uc624"), k("\\uc778\\ud130\\ub137 \\ud50c\\ub7ab\\ud3fc"), k("\\uc628\\ub77c\\uc778 \\uad11\\uace0"), k("\\ucee4\\uba38\\uc2a4"), k("\\uc6f9\\ud230")],
        "leaders": k("\\ud55c\\uad6d: NAVER(035420), \\uce74\\uce74\\uc624(035720) / \\ubbf8\\uad6d: Alphabet(GOOGL), Meta(META)"),
    },
    {
        "name": k("\\uc790\\ub3d9\\ucc28/2\\ucc28\\uc804\\uc9c0"),
        "keywords": ["ev", "battery", "tesla", "hyundai", "kia", "lg energy", "cathode", "lithium", k("\\uc804\\uae30\\ucc28"), k("\\ubc30\\ud130\\ub9ac"), k("2\\ucc28\\uc804\\uc9c0"), k("\\ud604\\ub300\\ucc28"), k("\\uae30\\uc544"), k("lg\\uc5d0\\ub108\\uc9c0\\uc194\\ub8e8\\uc158"), k("\\ud14c\\uc2ac\\ub77c"), k("\\ub9ac\\ud2ac")],
        "leaders": k("\\ubbf8\\uad6d: Tesla(TSLA) / \\ud55c\\uad6d: \\ud604\\ub300\\ucc28(005380), \\uae30\\uc544(000270), LG\\uc5d0\\ub108\\uc9c0\\uc194\\ub8e8\\uc158(373220)"),
    },
    {
        "name": k("\\uae08\\uc735"),
        "keywords": ["bank stocks", "commercial bank", "jpmorgan", "goldman sachs", "broker-dealer", "securities brokerage", "asset manager", "insurer", "net interest margin", k("\\uae08\\uc735\\uc9c0\\uc8fc"), k("\\uc740\\ud589\\uc8fc"), k("\\uc99d\\uad8c\\uc0ac"), k("\\ubcf4\\ud5d8\\uc0ac"), k("\\uc608\\ub300\\ub9c8\\uc9c4"), k("kb\\uae08\\uc735"), k("\\uc2e0\\ud55c\\uc9c0\\uc8fc"), k("\\ud558\\ub098\\uae08\\uc735")],
        "leaders": k("\\ubbf8\\uad6d: JPMorgan(JPM), Goldman Sachs(GS) / \\ud55c\\uad6d: KB\\uae08\\uc735(105560), \\uc2e0\\ud55c\\uc9c0\\uc8fc(055550)"),
    },
    {
        "name": k("\\ud5ec\\uc2a4\\ucf00\\uc5b4/\\ubc14\\uc774\\uc624"),
        "keywords": ["healthcare", "biotech", "pharma", "drug", "fda", "clinical", "bio", k("\\ud5ec\\uc2a4\\ucf00\\uc5b4"), k("\\ubc14\\uc774\\uc624"), k("\\uc81c\\uc57d"), k("\\uc784\\uc0c1"), k("\\uc140\\ud2b8\\ub9ac\\uc628"), k("\\uc0bc\\uc131\\ubc14\\uc774\\uc624")],
        "leaders": k("\\ubbf8\\uad6d: Eli Lilly(LLY), UnitedHealth(UNH) / \\ud55c\\uad6d: \\uc0bc\\uc131\\ubc14\\uc774\\uc624\\ub85c\\uc9c1\\uc2a4(207940), \\uc140\\ud2b8\\ub9ac\\uc628(068270)"),
    },
    {
        "name": k("\\uc5d0\\ub108\\uc9c0/\\uc6d0\\uc790\\uc7ac"),
        "keywords": ["oil", "gas", "crude", "energy", "lng", "copper", "commodity", "materials", k("\\uc6d0\\uc720"), k("\\uc720\\uac00"), k("\\uac00\\uc2a4"), k("\\uc5d0\\ub108\\uc9c0"), k("\\uad6c\\ub9ac"), k("\\uc6d0\\uc790\\uc7ac"), k("\\uc18c\\uc7ac")],
        "leaders": k("\\ubbf8\\uad6d: Exxon Mobil(XOM), Chevron(CVX) / \\ud55c\\uad6d: POSCO\\ud640\\ub529\\uc2a4(005490), S-Oil(010950)"),
    },
    {
        "name": k("\\ubc29\\uc0b0/\\uc6b0\\uc8fc"),
        "keywords": ["defense contractor", "aerospace", "missile", "military", "weapons", "lockheed martin", "raytheon", "rtx", "space launch", k("\\ubc29\\uc0b0"), k("\\ubc29\\uc0b0\\uc218\\ucd9c"), k("\\ubbf8\\uc0ac\\uc77c"), k("\\ubb34\\uae30"), k("\\ud55c\\ud654\\uc5d0\\uc5b4\\ub85c\\uc2a4\\ud398\\uc774\\uc2a4"), k("\\ud604\\ub300\\ub85c\\ud15c")],
        "leaders": k("\\ubbf8\\uad6d: Lockheed Martin(LMT), RTX(RTX) / \\ud55c\\uad6d: \\ud55c\\ud654\\uc5d0\\uc5b4\\ub85c\\uc2a4\\ud398\\uc774\\uc2a4(012450), \\ud604\\ub300\\ub85c\\ud15c(064350)"),
    },
    {
        "name": k("\\ucf54\\uc778/\\ube14\\ub85d\\uccb4\\uc778"),
        "keywords": ["bitcoin", "ethereum", "crypto", "stablecoin", "coinbase", "blockchain", k("\\ube44\\ud2b8\\ucf54\\uc778"), k("\\uc774\\ub354\\ub9ac\\uc6c0"), k("\\ucf54\\uc778"), k("\\uc2a4\\ud14c\\uc774\\ube14\\ucf54\\uc778"), k("\\ube14\\ub85d\\uccb4\\uc778")],
        "leaders": k("\\ubbf8\\uad6d: Coinbase(COIN), MicroStrategy(MSTR) / \\ud55c\\uad6d: \\uad00\\ub828\\uc8fc\\ub294 \\ubcc0\\ub3d9\\uc131\\uc774 \\ub192\\uc544 \\uac04\\uc811 \\ud655\\uc778 \\uad8c\\uc7a5"),
    },
    {
        "name": k("\\uc18c\\ube44/\\uc720\\ud1b5"),
        "keywords": ["consumer spending", "retail sales", "retailer", "walmart", "costco", "coupang", k("\\uc18c\\ube44\\uc2ec\\ub9ac"), k("\\uc18c\\ube44\\uc9c0\\ucd9c"), k("\\uc720\\ud1b5\\uc5c5"), k("\\uc18c\\ub9e4\\ud310\\ub9e4"), k("\\ucfe0\\ud321"), k("\\ud654\\uc7a5\\ud488"), k("\\uba74\\uc138"), k("\\uc5ec\\ud589")],
        "leaders": k("\\ubbf8\\uad6d: Walmart(WMT), Costco(COST), Amazon(AMZN) / \\ud55c\\uad6d: \\ucfe0\\ud321(CPNG), \\uc544\\ubaa8\\ub808\\ud37c\\uc2dc\\ud53d(090430)"),
    },
]


SECTOR_MACRO_PROFILES: dict[str, dict[str, Any]] = {
    k("\\ubc18\\ub3c4\\uccb4/AI"): {
        "base": 58,
        "tailwinds": ["Semiconductor 200D Trend", "Korea Export Growth", "US Net Liquidity 4W"],
        "headwinds": ["US 10Y Yield", "US Trade Weighted Dollar 4W"],
        "fx": "export",
        "style": "growth",
    },
    k("\\ube45\\ud14c\\ud06c/\\ud074\\ub77c\\uc6b0\\ub4dc"): {
        "base": 55,
        "tailwinds": ["S&P 500 200D Trend", "US Net Liquidity 4W"],
        "headwinds": ["US 10Y Yield"],
        "style": "growth",
    },
    k("\\ud50c\\ub7ab\\ud3fc/\\uc778\\ud130\\ub137"): {
        "base": 50,
        "tailwinds": ["KOSDAQ 200D Trend", "Korea Leading Index", "US Net Liquidity 4W"],
        "headwinds": ["USD/KRW", "US 10Y Yield", "Korea 3Y Treasury Yield"],
        "fx": "import",
        "style": "growth",
    },
    k("\\uc790\\ub3d9\\ucc28/2\\ucc28\\uc804\\uc9c0"): {
        "base": 49,
        "tailwinds": ["Korea Export Growth", "KOSPI 200D Trend", "S&P 500 200D Trend"],
        "headwinds": ["US 10Y Yield", "US Trade Weighted Dollar 4W"],
        "fx": "export",
        "style": "cyclical",
    },
    k("\\uae08\\uc735"): {
        "base": 52,
        "tailwinds": ["US HY OAS", "US Yield Curve", "Korea Leading Index"],
        "headwinds": ["Korea 3Y Treasury Yield"],
        "style": "value",
    },
    k("\\ud5ec\\uc2a4\\ucf00\\uc5b4/\\ubc14\\uc774\\uc624"): {
        "base": 51,
        "tailwinds": ["US HY OAS", "KOSDAQ 200D Trend"],
        "headwinds": ["US 10Y Yield"],
        "style": "defensive",
    },
    k("\\uc5d0\\ub108\\uc9c0/\\uc6d0\\uc790\\uc7ac"): {
        "base": 50,
        "tailwinds": ["Oil 200D Trend"],
        "headwinds": ["US Trade Weighted Dollar 4W"],
        "fx": "export",
        "style": "commodity",
    },
    k("\\ubc29\\uc0b0/\\uc6b0\\uc8fc"): {
        "base": 54,
        "tailwinds": ["US HY OAS", "Korea Export Growth"],
        "headwinds": ["US 10Y Yield"],
        "style": "defensive",
    },
    k("\\ucf54\\uc778/\\ube14\\ub85d\\uccb4\\uc778"): {
        "base": 45,
        "tailwinds": ["Bitcoin 200D Trend", "Stablecoin Supply Trend", "US Net Liquidity 4W"],
        "headwinds": ["US 10Y Yield", "US Trade Weighted Dollar 4W"],
        "style": "risk",
    },
    k("\\uc18c\\ube44/\\uc720\\ud1b5"): {
        "base": 48,
        "tailwinds": ["Korea Leading Index", "US HY OAS"],
        "headwinds": ["USD/KRW", "US CPI Trend", "Korea 3Y Treasury Yield"],
        "fx": "import",
        "style": "consumer",
    },
}


def sector_keyword_matches(text: str, keyword: str) -> bool:
    normalized_text = str(text or "").lower()
    normalized_keyword = str(keyword or "").strip().lower()
    if not normalized_keyword:
        return False
    if normalized_keyword.isascii():
        pattern = re.escape(normalized_keyword).replace(r"\ ", r"\s+")
        return re.search(rf"(?<![a-z0-9]){pattern}(?![a-z0-9])", normalized_text) is not None
    return normalized_keyword in normalized_text


def sector_item_matches(item: dict[str, Any], keywords: list[str]) -> bool:
    title = str(item.get("title") or "").lower()
    candidate = title or str(item.get("summary") or "").lower()
    for keyword in keywords:
        normalized_keyword = str(keyword or "").lower()
        if normalized_keyword == k("\\ud604\\ub300\\ucc28").lower() and k("\\ud604\\ub300\\ucc28\\uc99d\\uad8c").lower() in candidate:
            continue
        if sector_keyword_matches(candidate, normalized_keyword):
            return True
    return False


SECTOR_LEADER_TICKERS: dict[str, tuple[str, ...]] = {
    "반도체/AI": ("NVDA", "AVGO", "TSM", "AMD", "005930.KS", "000660.KS", "042700.KS"),
    "빅테크/클라우드": ("MSFT", "GOOGL", "AMZN", "META", "AAPL", "035420.KS"),
    "플랫폼/인터넷": ("035420.KS", "259960.KS", "NFLX", "GOOGL", "META"),
    "자동차/2차전지": ("005380.KS", "000270.KS", "373220.KS"),
    "금융": ("105560.KS", "055550.KS", "JPM"),
    "헬스케어/바이오": ("207940.KS", "068270.KS", "LLY"),
    "에너지/원자재": ("005490.KS", "XOM", "267260.KS", "ETN"),
    "방산/우주": ("012450.KS", "064350.KS", "009540.KS", "LMT"),
    "코인/블록체인": ("COIN",),
    "소비/유통": ("003230.KS", "COST", "AMZN"),
}


def _sector_leader_momentum(sector_name: str, screener_by_ticker: dict[str, dict[str, Any]]) -> float | None:
    tickers = SECTOR_LEADER_TICKERS.get(sector_name, ())
    if not tickers or not screener_by_ticker:
        return None
    scores = []
    for tkr in tickers:
        row = screener_by_ticker.get(tkr)
        if not row:
            continue
        # Use intrinsic stock base_timing_score so sector_analysis never forms a feedback loop with screener!
        base_disc = safe_float(row.get("base_timing_score")) or safe_float(row.get("discovery_score"))
        sup = safe_float(row.get("supply_score"))
        if base_disc > 0:
            scores.append(base_disc * 0.60 + (sup if sup > 0 else base_disc) * 0.40)
    return round(sum(scores) / len(scores), 1) if scores else None


def build_sector_analysis(digest: dict[str, Any], analysis_seed: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    items = digest.get("items", [])
    market_regime = (analysis_seed or {}).get("market_regime", {})
    m_obj = (analysis_seed or {}).get("market")
    market_score_value = safe_float(m_obj.score) if getattr(m_obj, "score", None) is not None else 50.0
    screener_items = (((analysis_seed or {}).get("screener") or {}).get("items")) or []
    screener_by_ticker = {str(r.get("ticker", "")).upper(): r for r in screener_items if r.get("ticker")}
    sectors: list[dict[str, Any]] = []
    for sector in SECTOR_DEFINITIONS:
        keywords = [keyword.lower() for keyword in sector["keywords"]]
        matched = []
        for item in items:
            if safe_float(item.get("impact_score")) > 0 and sector_item_matches(item, keywords):
                matched.append(item)
        macro_score, macro_factors = sector_macro_score(sector["name"], market_regime, market_score_value)
        leader_score = _sector_leader_momentum(sector["name"], screener_by_ticker)
        if leader_score is not None:
            macro_factors = list(macro_factors) + [f"대장주 수급·추세 {leader_score:.1f}"]
        if not matched:
            base_no_news = macro_score * 0.78 + leader_score * 0.22 if leader_score is not None else macro_score
            action, action_reason = sector_action(base_no_news, 0, 0, 0)
            thesis, positives, risks, checkpoints = sector_professional_view(sector["name"], [], macro_factors, base_no_news)
            sectors.append(
                {
                    "name": sector["name"],
                    "score": round(base_no_news, 1),
                    "percentile": f"{round(base_no_news, 1)}%",
                    "view": sector_view(base_no_news),
                    "action": action,
                    "action_reason": action_reason,
                    "news_count": 0,
                    "supportive_count": 0,
                    "caution_count": 0,
                    "news_score": 50.0,
                    "macro_score": round(macro_score, 1),
                    "leader_score": leader_score,
                    "market_score": round(market_score_value, 1),
                    "confidence": 20.0,
                    "unique_source_count": 0,
                    "leaders": sector["leaders"],
                    "summary": thesis,
                    "macro_factors": macro_factors,
                    "positives": positives,
                    "risks": risks,
                    "checkpoints": checkpoints,
                    "top_titles": [],
                }
            )
            continue
        supportive = sum(1 for item in matched if item.get("stance") == k("\\uc6b0\\ud638"))
        caution = sum(1 for item in matched if item.get("stance") == k("\\uc8fc\\uc758"))
        news_score, news_factors = sector_news_score(matched)
        source_count = len({str(item.get("source") or "") for item in matched if item.get("source")})
        directional_count = supportive + caution
        confidence = min(95.0, 25 + min(len(matched), 20) * 1.5 + min(source_count, 8) * 4 + min(directional_count, 10) * 1.2)
        adjusted_news_score = 50 + (news_score - 50) * confidence / 100
        if leader_score is not None:
            score = max(0.0, min(100.0, adjusted_news_score * 0.40 + macro_score * 0.35 + leader_score * 0.15 + market_score_value * 0.10))
        else:
            score = max(0.0, min(100.0, adjusted_news_score * 0.48 + macro_score * 0.42 + market_score_value * 0.10))
        view = sector_view(score)
        action, action_reason = sector_action(score, supportive, caution, len(matched))
        thesis, positives, risks, checkpoints = sector_professional_view(sector["name"], news_factors + macro_factors, macro_factors, score)
        sectors.append(
            {
                "name": sector["name"],
                "score": round(score, 1),
                "percentile": f"{round(score, 1)}%",
                "view": view,
                "action": action,
                "action_reason": action_reason,
                "news_count": len(matched),
                "supportive_count": supportive,
                "caution_count": caution,
                "news_score": round(news_score, 1),
                "adjusted_news_score": round(adjusted_news_score, 1),
                "macro_score": round(macro_score, 1),
                "leader_score": leader_score,
                "market_score": round(market_score_value, 1),
                "confidence": round(confidence, 1),
                "unique_source_count": source_count,
                "leaders": sector["leaders"],
                "summary": thesis,
                "macro_factors": macro_factors,
                "news_factors": news_factors,
                "positives": positives,
                "risks": risks,
                "checkpoints": checkpoints,
                "top_titles": [item.get("title", "") for item in sorted(matched, key=lambda row: row.get("impact_score", 0), reverse=True)[:3]],
            }
        )
    sectors.sort(key=lambda row: (row["score"], row.get("macro_score", 50), row["news_count"]), reverse=True)
    total = max(1, len(sectors) - 1)
    for index, row in enumerate(sectors):
        absolute_score = safe_float(row.get("score"))
        # Preserve 75% true fundamental/macro/news/leader score with 25% gentle rank spread (68..32),
        # eliminating the artificial 82->18 forced staircase distortion.
        rank_anchor = 68.0 - (index * 36.0 / total if total else 0.0)
        blended_score = max(0.0, min(100.0, absolute_score * 0.75 + rank_anchor * 0.25))
        if absolute_score < 35:
            blended_score = min(blended_score, 36.0)
        elif absolute_score < 42:
            blended_score = min(blended_score, 48.0)
        row["absolute_score"] = round(absolute_score, 1)
        row["score"] = round(blended_score, 1)
        row["percentile"] = f"{round(blended_score, 1)}점"
        row["view"] = sector_view(blended_score)
        row["action"], row["action_reason"] = sector_rank_action(
            absolute_score,
            blended_score,
            int(row.get("supportive_count", 0)),
            int(row.get("caution_count", 0)),
            int(row.get("news_count", 0)),
        )
    return sectors


def sector_news_score(matched: list[dict[str, Any]]) -> tuple[float, list[str]]:
    if not matched:
        return 50.0, []
    weighted = 0.0
    total_weight = 0.0
    factors: list[str] = []
    top_rows = sorted(matched, key=lambda row: row.get("impact_score", 0), reverse=True)[:6]
    for item in matched:
        impact = safe_float(item.get("impact_score"))
        credibility = max(1.0, safe_float(item.get("credibility")) or 3.0)
        weight = credibility * (1.0 + min(1.2, impact / 70.0))
        stance = item.get("stance")
        if stance == k("\\uc6b0\\ud638"):
            stance_score = 72 + min(16, impact * 0.22)
        elif stance == k("\\uc8fc\\uc758"):
            stance_score = 28 - min(12, impact * 0.12)
        else:
            stance_score = 50 + min(4, impact * 0.04)
        weighted += stance_score * weight
        total_weight += weight
    for item in top_rows:
        title = str(item.get("title", ""))[:54]
        stance = str(item.get("stance", ""))
        if title:
            factors.append(f"{stance}: {title}")
    return max(0.0, min(100.0, weighted / max(total_weight, 1.0))), factors


def sector_macro_score(name: str, market_regime: dict[str, Any], market_score_value: float) -> tuple[float, list[str]]:
    profile = SECTOR_MACRO_PROFILES.get(name, {"base": 50, "tailwinds": [], "headwinds": []})
    base = safe_float(profile.get("base", 50))
    factors: list[str] = []
    tailwind_scores: list[float] = []
    for item_name in profile.get("tailwinds", []):
        if name == k("\\uc5d0\\ub108\\uc9c0/\\uc6d0\\uc790\\uc7ac") and item_name == "Oil 200D Trend":
            oil_ratio = regime_item_value(market_regime, "Oil 200D Trend", 0.0)
            if oil_ratio <= 0:
                item_score = 50.0
            elif oil_ratio >= 1.04:
                item_score = 62.0
            elif oil_ratio >= 0.97:
                item_score = 50.0
            else:
                item_score = 43.0
        else:
            item_score = regime_item_score(market_regime, item_name, 50.0)
        tailwind_scores.append(item_score)
        factors.append(f"{macro_label(item_name)} {round(item_score, 1)}")
    headwind_scores: list[float] = []
    for item_name in profile.get("headwinds", []):
        item_score = regime_item_score(market_regime, item_name, 50.0)
        headwind_scores.append(item_score)
        factors.append(f"{macro_label(item_name)} {round(item_score, 1)}")

    tailwind_avg = sum(tailwind_scores) / len(tailwind_scores) if tailwind_scores else 50.0
    headwind_avg = sum(headwind_scores) / len(headwind_scores) if headwind_scores else 50.0
    # Normalized centering: when all inputs are neutral (50.0), score equals profile base (~45..58).
    score = (
        base
        + (market_score_value - 50.0) * 0.25
        + (tailwind_avg - 50.0) * 0.42
        + (headwind_avg - 50.0) * 0.33
    )

    usdkrw = regime_item_value(market_regime, "USD/KRW", 0)
    if profile.get("fx") == "export" and usdkrw >= 1420:
        score += 4
        factors.append("원/달러 고환율 수출주 방어")
    elif profile.get("fx") == "import" and usdkrw >= 1420:
        score -= 6
        factors.append("원/달러 고환율 내수·수입주 부담")
    elif profile.get("fx") == "import" and 900 <= usdkrw <= 1340:
        score += 3
        factors.append("원화 환율 안정 내수·플랫폼 우호")
    if profile.get("style") == "growth" and regime_item_score(market_regime, "US 10Y Yield", 50) < 45:
        score -= 3.5
        factors.append("미국 장기금리 성장주 밸류에이션 부담")
    if profile.get("style") == "risk" and regime_item_score(market_regime, "Bitcoin 200D Trend", 50) < 45:
        score -= 9
        factors.append("비트코인 장기추세 하회")
    return max(0.0, min(100.0, score)), factors[:6]


def macro_label(item_name: str) -> str:
    labels = {
        "US 10Y Yield": "미 10년물 금리",
        "US Real Yield": "미 10년 실질금리",
        "US Yield Curve": "미 장단기금리차",
        "US CPI Trend": "미 소비자물가(CPI)",
        "US Unemployment Rate": "미 실업률",
        "US Payroll 1M Change": "미 비농업 고용",
        "Korea Base Rate": "한국 기준금리",
        "Korea 3Y Treasury Yield": "한국 국고채 3년물 금리",
        "Korea Leading Index": "한국 경기선행지수",
        "Korea Export Growth": "한국 실질 수출 증감률",
        "USD/KRW": "원/달러 환율",
        "Global Liquidity Proxy": "글로벌 유동성",
        "Credit Spread Proxy": "신용스프레드",
        "Dollar Index Trend": "달러인덱스",
        "Bitcoin 200D Trend": "비트코인 200일 추세",
        "Stablecoin Supply Trend": "스테이블코인 공급",
        "S&P 500 Breadth": "S&P500 시장폭",
        "KOSPI Breadth": "코스피 시장폭",
        "US Net Liquidity 4W": "미국 순유동성 4주 변화",
        "US HY OAS": "미국 하이일드 스프레드",
        "US Financial Conditions": "미국 금융여건",
        "Treasury Cash 20D Change": "미 재무부 현금(TGA) 변화",
        "US Trade Weighted Dollar 4W": "무역가중 달러 4주 변화",
        "S&P 500 200D Trend": "S&P 500 장기 추세",
        "Russell 2000 200D Trend": "러셀 2000 장기 추세",
        "Semiconductor 200D Trend": "반도체 장기 추세",
        "KOSPI 200D Trend": "코스피 200일선 추세",
        "KOSDAQ 200D Trend": "코스닥 200일선 추세",
        "VIX": "VIX 변동성지수",
        "High Yield ETF 200D Trend": "하이일드 ETF 장기 추세",
        "Long Treasury 200D Trend": "미 장기국채 ETF 추세",
        "CFTC S&P Asset Manager Positioning": "CFTC S&P 기관 선물 포지션",
        "CFTC Dollar Asset Manager Positioning": "CFTC 달러 기관 선물 포지션",
        "Copper 200D Trend": "구리 장기 추세",
        "Gold 200D Trend": "금 장기 추세",
        "Oil 200D Trend": "유가 장기 추세",
    }
    return labels.get(item_name, item_name)


def sector_view(score: float) -> str:
    if score >= 68:
        return k("\\ub9e4\\uc218 \\uc6b0\\uc704")
    if score >= 56:
        return k("\\uc120\\ubcc4 \\uae0d\\uc815")
    if score >= 45:
        return k("\\uc911\\ub9bd")
    if score >= 35:
        return k("\\uc8fc\\uc758")
    return k("\\uc704\\ud5d8")


def sector_rank_action(absolute_score: float, relative_score: float, supportive: int, caution: int, news_count: int) -> tuple[str, str]:
    if news_count == 0:
        return (
            k("\\uc815\\ubcf4 \\ubd80\\uc871, \\uad00\\ub9dd"),
            k("\\uac70\\uc2dc \\ubc30\\uacbd\\ub9cc\\uc73c\\ub85c\\ub294 \\ud655\\uc2e0\\ud558\\uae30 \\uc5b4\\ub835\\uc2b5\\ub2c8\\ub2e4. \\uad00\\ub828 \\ub274\\uc2a4\\uc640 \\uc2e4\\uc801 \\uac00\\uc774\\ub358\\uc2a4 \\ud655\\uc778 \\uc804\\uae4c\\uc9c0 \\uad00\\ub9dd\\uc774 \\ud569\\ub9ac\\uc801\\uc785\\ub2c8\\ub2e4."),
        )
    if relative_score >= 62 and absolute_score >= 56 and supportive >= caution:
        return (
            k("\\uc0c1\\ub300 \\uc6b0\\uc704, \\ubd84\\ud560 \\uad00\\uc2ec"),
            k("\\uc804\\uccb4 \\uc2dc\\uc7a5\\uc740 \\uc911\\ub9bd\\uc5d0 \\uac00\\uae5d\\uc9c0\\ub9cc, \\ud574\\ub2f9 \\uc139\\ud130\\ub294 \\ub274\\uc2a4 \\ubaa8\\uba58\\ud140\\uacfc \\uac70\\uc2dc \\uc9c0\\ud45c \\uc870\\ud569\\uc774 \\uc0c1\\ub300\\uc801\\uc73c\\ub85c \\uc591\\ud638\\ud569\\ub2c8\\ub2e4. \\ub300\\uc7a5\\uc8fc \\uc870\\uc815 \\uc2dc \\ubd84\\ud560 \\uad00\\uc2ec\\uc774 \\uac00\\ub2a5\\ud569\\ub2c8\\ub2e4."),
        )
    if relative_score >= 56 and absolute_score >= 50:
        return (
            "중립권 내 상대 우위",
            "추적 섹터 중 순위가 높고 거시·수급 여건이 비교적 양호합니다. 추격매수보다 실적·수급이 검증된 대장주 분할 접근이 우선입니다.",
        )
    if relative_score >= 52:
        return (
            k("\\uc120\\ubcc4 \\uad00\\uc2ec"),
            k("\\uc139\\ud130 \\uc804\\uccb4 \\ubca0\\ud305\\ubcf4\\ub2e4 \\uc774\\uc775 \\uac00\\uc2dc\\uc131\\uc774 \\ub192\\uc740 \\ub300\\uc7a5\\uc8fc \\uc911\\uc2ec\\uc73c\\ub85c \\uc555\\ucd95\\ud574 \\ubcf4\\ub294 \\uad6c\\uac04\\uc785\\ub2c8\\ub2e4."),
        )
    if relative_score >= 44:
        return (
            k("\\uc911\\ub9bd/\\ud655\\uc778 \\ud544\\uc694"),
            k("\\uc0c1\\ub300 \\uc21c\\uc704\\ub294 \\uc911\\uac04\\uad8c\\uc774\\uc9c0\\ub9cc \\ud638\\uc7ac\\uc640 \\ub9ac\\uc2a4\\ud06c\\uac00 \\ud63c\\uc7ac\\ub429\\ub2c8\\ub2e4. \\uc2e4\\uc801 \\ubc1c\\ud45c, \\uc218\\uae09, \\ud658\\uc728 \\ubcc0\\ud654\\ub97c \\ud655\\uc778\\ud55c \\ud6c4 \\uc811\\uadfc\\ud558\\ub294 \\ud3b8\\uc774 \\uc88b\\uc2b5\\ub2c8\\ub2e4."),
        )
    if caution > supportive:
        return (
            k("\\uc2e0\\uaddc\\ub9e4\\uc218 \\ubcf4\\ub958"),
            k("\\uc0c1\\ub300 \\ub9e4\\ub825\\ub3c4\\uac00 \\ub0ae\\uace0 \\uc8fc\\uc758 \\ub274\\uc2a4 \\ube44\\uc911\\uc774 \\ub192\\uc2b5\\ub2c8\\ub2e4. \\ubcf4\\uc720 \\uc885\\ubaa9\\uc740 \\ube44\\uc911\\uacfc \\uc190\\uc808\\uae30\\uc900\\uc744 \\uc810\\uac80\\ud558\\ub294 \\ud3b8\\uc774 \\uc88b\\uc2b5\\ub2c8\\ub2e4."),
        )
    return (
        k("\\ubcf4\\uc218\\uc801 \\uad00\\ucc30"),
        k("\\uc0c1\\ub300 \\ub9e4\\ub825\\ub3c4\\uac00 \\ub0ae\\uc544 \\ud655\\uc2e4\\ud55c \\uc2e4\\uc801/\\uc218\\uae09 \\ubc18\\uc804 \\uc804\\uae4c\\uc9c0 \\uc801\\uadf9 \\uc9c4\\uc785\\uc740 \\ubd80\\ub2f4\\uc785\\ub2c8\\ub2e4."),
    )


def sector_professional_view(name: str, factors: list[str], macro_factors: list[str], score: float) -> tuple[str, list[str], list[str], list[str]]:
    if score >= 68:
        thesis = k("\\ub274\\uc2a4 \\ubaa8\\uba58\\ud140\\uacfc \\ub9e4\\ud06c\\ub85c \\ubc30\\uacbd\\uc774 \\ud568\\uaed8 \\ubc1b\\uce68\\ub418\\ub294 \\uad6c\\uac04\\uc785\\ub2c8\\ub2e4. \\ub2e8\\uae30 \\ucd94\\uaca9\\ubcf4\\ub2e4 \\uc8fc\\ub3c4\\uc8fc \\uc870\\uc815 \\uc2dc \\ubd84\\ud560 \\ube44\\uc911 \\ud655\\ub300\\uac00 \\ud569\\ub9ac\\uc801\\uc785\\ub2c8\\ub2e4.")
    elif score >= 56:
        thesis = k("\\uc0b0\\uc5c5 \\ubaa8\\uba58\\ud140\\uc740 \\ud655\\uc778\\ub418\\uc9c0\\ub9cc \\uae08\\ub9ac, \\ud658\\uc728, \\uc218\\uae09 \\ubd80\\ub2f4\\uc774 \\uac19\\uc774 \\uc788\\uc2b5\\ub2c8\\ub2e4. \\uc139\\ud130 \\uc804\\uccb4\\ubcf4\\ub2e4 \\uc774\\uc775 \\uac00\\uc2dc\\uc131\\uc774 \\ub192\\uc740 \\ub300\\uc7a5\\uc8fc \\uc911\\uc2ec\\uc774 \\uc720\\ub9ac\\ud569\\ub2c8\\ub2e4.")
    elif score >= 45:
        thesis = k("\\ud638\\uc7ac\\uc640 \\uc545\\uc7ac\\uac00 \\ud63c\\uc7ac\\ub41c \\uad6c\\uac04\\uc785\\ub2c8\\ub2e4. \\uc2e0\\uaddc \\ub9e4\\uc218\\ub294 \\uc11c\\ub450\\ub974\\uae30\\ubcf4\\ub2e4 \\uc2e4\\uc801, \\uc218\\uae09, \\uac00\\uc774\\ub358\\uc2a4\\uac00 \\uac19\\uc774 \\uac1c\\uc120\\ub418\\ub294\\uc9c0 \\ud655\\uc778\\ud558\\ub294 \\uc804\\ub7b5\\uc774 \\ub0ab\\uc2b5\\ub2c8\\ub2e4.")
    elif score >= 35:
        thesis = k("\\ub274\\uc2a4 \\ud750\\ub984\\uacfc \\uac70\\uc2dc \\uc5ec\\uac74\\uc774 \\uc544\\uc9c1 \\uc9c4\\uc785\\uc5d0 \\uc6b0\\ud638\\uc801\\uc774\\uc9c0 \\uc54a\\uc2b5\\ub2c8\\ub2e4. \\ubcf4\\uc720 \\uc885\\ubaa9\\uc740 \\ube44\\uc911\\uacfc \\uc190\\uc808\\uae30\\uc900\\uc744 \\uc810\\uac80\\ud558\\uace0, \\uc2e0\\uaddc \\uc9c4\\uc785\\uc740 \\uc9c0\\uc5f0\\ud558\\ub294 \\ud3b8\\uc774 \\uc88b\\uc2b5\\ub2c8\\ub2e4.")
    else:
        thesis = k("\\uc139\\ud130 \\ub0b4 \\uc545\\uc7ac \\ubc00\\ub3c4\\uac00 \\ub192\\uace0 \\ub9e4\\ud06c\\ub85c \\ubc30\\uacbd\\ub3c4 \\ubd80\\ub2f4\\uc785\\ub2c8\\ub2e4. \\ubc18\\ub4f1\\uc740 \\ube44\\uc911 \\ucd95\\uc18c \\ub610\\ub294 \\ud604\\uae08\\ud654 \\uae30\\ud68c\\ub85c \\ud574\\uc11d\\ud558\\ub294 \\ubcf4\\uc218\\uc801 \\uc811\\uadfc\\uc774 \\ud544\\uc694\\ud569\\ub2c8\\ub2e4.")
    positives = [text for text in factors if k("\\uc6b0\\ud638") in text or "상승" in text or "호조" in text][:3]
    risks = [text for text in factors if k("\\uc8fc\\uc758") in text or k("\\ubd80\\ub2f4") in text or "하회" in text][:3]
    if not positives:
        positives = macro_factors[:2] or [k("\\ud655\\uc778\\ub41c \\uc6b0\\ud638 \\uc694\\uc778\\uc740 \\uc81c\\ud55c\\uc801\\uc785\\ub2c8\\ub2e4.")]
    if not risks:
        risks = [k("\\uae08\\ub9ac, \\ud658\\uc728, \\uc2dc\\uc7a5 \\ud3ed \\ubcc0\\ud654\\uc5d0 \\ub530\\ub77c \\ud310\\ub2e8\\uc774 \\ubc14\\ub00c\\uc218 \\uc788\\uc2b5\\ub2c8\\ub2e4.")]
    checkpoints = sector_checkpoints(name)
    return thesis, positives, risks, checkpoints


def sector_checkpoints(name: str) -> list[str]:
    mapping = {
        k("\\ubc18\\ub3c4\\uccb4/AI"): [k("HBM/AI \\uc218\\uc694"), k("\\ubbf8 10\\ub144\\ubb3c"), k("\\uc0bc\\uc131\\uc804\\uc790/SK\\ud558\\uc774\\ub2c9\\uc2a4 \\uc2e4\\uc801")],
        k("\\ube45\\ud14c\\ud06c/\\ud074\\ub77c\\uc6b0\\ub4dc"): [k("\\ud074\\ub77c\\uc6b0\\ub4dc \\ub9e4\\ucd9c"), k("AI CAPEX"), k("\\uae08\\ub9ac")],
        k("\\uc790\\ub3d9\\ucc28/2\\ucc28\\uc804\\uc9c0"): [k("\\ubbf8/\\uc720\\ub7fd EV \\uc218\\uc694"), k("\\ub9ac\\ud2ac \\uac00\\uaca9"), k("\\ud658\\uc728")],
        k("\\uc18c\\ube44/\\uc720\\ud1b5"): [k("\\uc18c\\ube44\\uc2ec\\ub9ac"), k("\\uc6d0/\\ub2ec\\ub7ec"), k("\\ubb3c\\uac00")],
        k("\\uae08\\uc735"): [k("\\uc608\\ub300\\ub9c8\\uc9c4"), k("\\uc5f0\\uccb4\\uc728"), k("\\uc2e0\\uc6a9\\uc2a4\\ud504\\ub808\\ub4dc")],
    }
    return mapping.get(name, [k("\\uc2e4\\uc801 \\uac00\\uc774\\ub358\\uc2a4"), k("\\uc218\\uae09"), k("\\ub9e4\\ud06c\\ub85c \\uc9c0\\ud45c")])


def sector_action(score: float, supportive: int, caution: int, news_count: int) -> tuple[str, str]:
    if news_count == 0:
        return (
            k("\\uc815\\ubcf4 \\ubd80\\uc871, \\uad00\\ub9dd"),
            k("\\uad00\\ub828 \\ub274\\uc2a4\\uac00 \\ubd80\\uc871\\ud574 \\ud310\\ub2e8 \\uc2e0\\ub8b0\\ub3c4\\uac00 \\ub0ae\\uc2b5\\ub2c8\\ub2e4."),
        )
    if score >= 70 and supportive >= caution:
        return (
            k("\\ube44\\uc911 \\ud655\\ub300 \\ud6c4\\ubcf4"),
            k("\\uc810\\uc218\\uac00 \\ub192\\uace0 \\uc6b0\\ud638 \\uc2e0\\ud638\\uac00 \\ubc1b\\uce68\\ub429\\ub2c8\\ub2e4. \\ub2e4\\ub9cc \\ubd84\\ud560 \\uc811\\uadfc\\uc774 \\uc88b\\uc2b5\\ub2c8\\ub2e4."),
        )
    if score >= 55:
        return (
            k("\\uc120\\ubcc4 \\ubd84\\ud560\\ub9e4\\uc218"),
            k("\\uc77c\\ubd80 \\uc6b0\\ud638 \\uc2e0\\ud638\\uac00 \\uc788\\uc9c0\\ub9cc \\uc885\\ubaa9\\ubcc4 \\ucc28\\ubcc4\\ud654\\uac00 \\ud544\\uc694\\ud569\\ub2c8\\ub2e4."),
        )
    if score >= 40:
        return (
            k("\\uad00\\ub9dd, \\uc18c\\uc561\\ub9cc \\uc810\\uac80"),
            k("\\uc7ac\\ub8cc\\uac00 \\ud63c\\uc7ac\\ub418\\uc5b4 \\uc788\\uc5b4 \\ub300\\uae30\\ud558\\uba74\\uc11c \\ud655\\uc778\\ud560 \\uad6c\\uac04\\uc785\\ub2c8\\ub2e4."),
        )
    if caution > supportive:
        return (
            k("\\uc2e0\\uaddc\\ub9e4\\uc218 \\ubcf4\\ub958/\\ube44\\uc911 \\uc810\\uac80"),
            k("\\uc8fc\\uc758 \\uc2e0\\ud638\\uac00 \\uc6b0\\uc138\\ud574 \\uc9c4\\uc785 \\uc18d\\ub3c4\\ub97c \\ub0ae\\ucd94\\ub294 \\ud3b8\\uc774 \\uc88b\\uc2b5\\ub2c8\\ub2e4."),
        )
    return (
        k("\\ubcf4\\uc218\\uc801 \\uad00\\ucc30"),
        k("\\uc810\\uc218\\uac00 \\ub0ae\\uc544 \\ud655\\uc778 \\uc804\\uae4c\\uc9c0 \\uc801\\uadf9 \\uc9c4\\uc785\\uc740 \\ubd80\\ub2f4\\uc785\\ub2c8\\ub2e4."),
    )


def safe_float(value: Any) -> float:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def percentile_view(score: float) -> str:
    if score >= 70:
        return k("\\ubd84\\ud560\\ub9e4\\uc218 \\uc6b0\\ud638")
    if score >= 55:
        return k("\\uc911\\ub9bd/\\uc120\\ubcc4 \\ub9e4\\uc218")
    if score >= 40:
        return k("\\uad00\\ub9dd/\\uc18d\\ub3c4 \\uc870\\uc808")
    return k("\\uc8fc\\uc758/\\ube44\\uc911 \\uc810\\uac80")


def pct_metric(name: str, score: float, memo: str, raw: str = "") -> dict[str, Any]:
    score = round(max(0, min(100, score)), 1)
    return {
        "name": name,
        "score": score,
        "percentile": f"{score}%",
        "direction": percentile_view(score),
        "value": raw or f"{score}%",
        "view": percentile_view(score),
        "memo": memo,
    }


def regime_item_score(market_regime: dict[str, Any], item_name: str, default: float = 50.0) -> float:
    for rows in market_regime.values():
        for row in rows:
            if row.get("name") == item_name and row.get("usable", True) and row.get("score") is not None:
                return safe_float(row.get("score"))
    return default


def regime_item_value(market_regime: dict[str, Any], item_name: str, default: float = 0.0) -> float:
    for rows in market_regime.values():
        for row in rows:
            if row.get("name") == item_name and row.get("usable", True) and row.get("value") is not None:
                return safe_float(row.get("value"))
    return default


def build_reference_indicators(analysis_seed: dict[str, Any]) -> dict[str, Any]:
    sectors = analysis_seed.get("sector_analysis", [])
    sector_lookup = {row["name"]: row for row in sectors}
    semiconductor = sector_lookup.get(k("\\ubc18\\ub3c4\\uccb4/AI"), {})
    bigtech = sector_lookup.get(k("\\ube45\\ud14c\\ud06c/\\ud074\\ub77c\\uc6b0\\ub4dc"), {})
    crypto = sector_lookup.get(k("\\ucf54\\uc778/\\ube14\\ub85d\\uccb4\\uc778"), {})
    risk_alerts = analysis_seed.get("risk_alerts", [])
    market_regime = analysis_seed.get("market_regime", {})
    digest = analysis_seed.get("daily_digest", {})
    summary = digest.get("summary", {})
    items = digest.get("items", [])
    m_obj = analysis_seed.get("market")
    market_score_value = safe_float(m_obj.score) if getattr(m_obj, "score", None) is not None else 50.0
    news_score = 50 + safe_float(summary.get("supportive_count")) * 2 - safe_float(summary.get("caution_count")) * 1.2
    news_score = max(0, min(100, news_score))
    breadth_score = (
        regime_item_score(market_regime, "S&P 500 200D Trend")
        + regime_item_score(market_regime, "Russell 2000 200D Trend")
        + regime_item_score(market_regime, "Semiconductor 200D Trend")
        + regime_item_score(market_regime, "KOSPI 200D Trend")
        + regime_item_score(market_regime, "KOSDAQ 200D Trend")
    ) / 5
    macro_score = (
        regime_item_score(market_regime, "US 10Y Yield")
        + regime_item_score(market_regime, "Korea Base Rate")
        + regime_item_score(market_regime, "Korea 3Y Treasury Yield")
        + regime_item_score(market_regime, "Korea Leading Index")
        + regime_item_score(market_regime, "USD/KRW")
    ) / 5
    liquidity_score = (
        regime_item_score(market_regime, "US Net Liquidity 4W")
        + regime_item_score(market_regime, "US HY OAS")
        + regime_item_score(market_regime, "US Financial Conditions")
        + regime_item_score(market_regime, "US Trade Weighted Dollar 4W")
    ) / 4
    crypto_score = regime_item_score(market_regime, "Bitcoin 200D Trend")

    def count_keywords(words: list[str]) -> int:
        matched_articles = 0
        for item in items:
            title = str(item.get("title", "")).lower()
            if title and any(sector_keyword_matches(title, word) for word in words):
                matched_articles += 1
        return matched_articles

    earnings_hits = count_keywords(["earnings", "guidance", "eps", "revenue", "profit", "실적", "가이던스", "영업이익"])
    valuation_hits = count_keywords(["valuation", "per", "pbr", "multiple", "expensive", "cheap", "밸류", "고평가", "저평가"])
    revision_hits = count_keywords(["upgrade", "downgrade", "estimate", "forecast", "raised", "상향", "하향", "목표주가"])
    flow_hits = count_keywords(["foreign", "inflow", "outflow", "etf", "기관", "외국인", "순매수", "순매도", "수급"])

    deep_rows = (analysis_seed.get("deep_research") or {}).get("items") or []
    forward_pes = sorted(safe_float(r.get("forward_pe")) for r in deep_rows if 0 < safe_float(r.get("forward_pe")) < 120)
    if forward_pes:
        median_pe = forward_pes[len(forward_pes) // 2]
        pe_base_score = clamp_score(78.0 - max(0.0, median_pe - 12.0) * 1.15 - min(valuation_hits, 8) * 1.0)
        pe_raw = f"중앙 PER {median_pe:.1f}배 · 뉴스 {valuation_hits}건"
    else:
        pe_base_score = max(35.0, 62.0 - min(valuation_hits, 12) * 1.5)
        pe_raw = f"{valuation_hits}{k('\\uac74 \\uac10\\uc9c0')}"

    valuation = [
        pct_metric("PER/PBR/PSR/EV-EBITDA", pe_base_score, "추적 종목 예상 PER 중앙값과 밸류에이션 뉴스 빈도를 함께 반영합니다.", pe_raw),
        pct_metric("FCF Yield", 55 + min(valuation_hits, 5), k("\\ud604\\uae08\\ucc3d\\ucd9c\\ub825\\uc740 \\uc7a5\\uae30 \\ud22c\\uc790 \\uc9c8\\uc744 \\ubcf4\\ub294 \\ud575\\uc2ec \\uc9c0\\ud45c\\uc785\\ub2c8\\ub2e4."), k("\\ub300\\uc6a9 \\ud310\\ub2e8")),
    ]
    earnings = [
        pct_metric(k("\\uc2e4\\uc801 \\uc774\\ubca4\\ud2b8 \\uc704\\ud5d8"), 70 - min(earnings_hits * 2, 35), k("\\uc2e4\\uc801 \\uad00\\ub828 \\ub274\\uc2a4\\uac00 \\ub9ce\\uc744\\uc218\\ub85d \\ubcc0\\ub3d9\\uc131 \\uc704\\ud5d8\\uc744 \\ub192\\uac8c \\ubd05\\ub2c8\\ub2e4."), f"{earnings_hits}{k('\\uac74 \\uac10\\uc9c0')}"),
        pct_metric(k("EPS/\\ub9e4\\ucd9c \\ubaa8\\uba58\\ud140"), 50 + min(earnings_hits, 20), k("\\uc2e4\\uc801 \\ub274\\uc2a4\\ub294 \\uc2e4\\uc81c EPS, \\ub9e4\\ucd9c, \\uac00\\uc774\\ub358\\uc2a4 \\ud655\\uc778\\uc774 \\ud544\\uc694\\ud569\\ub2c8\\ub2e4."), f"{earnings_hits}{k('\\uac74 \\uac10\\uc9c0')}"),
    ]
    estimate_revisions = [
        pct_metric(k("\\uc774\\uc775 \\ucd94\\uc815\\uce58 \\uc0c1\\ud5a5/\\ud558\\ud5a5"), 50 + min(revision_hits * 1.5, 25) - safe_float(summary.get("caution_count")) * 0.2, k("\\uc804\\ub9dd \\ubcc0\\ud654 \\ud0a4\\uc6cc\\ub4dc\\ub97c \\ubc18\\uc601\\ud55c \\uc810\\uc218\\uc785\\ub2c8\\ub2e4."), f"{revision_hits}{k('\\uac74 \\uac10\\uc9c0')}"),
        pct_metric(k("\\ub9c8\\uc9c4 \\uc804\\ub9dd"), macro_score, k("\\uae08\\ub9ac, \\ud658\\uc728, \\uacbd\\uae30 \\ubbfc\\uac10\\ub3c4\\ub97c \\ud569\\uc131\\ud55c \\ub300\\uc6a9 \\uc810\\uc218\\uc785\\ub2c8\\ub2e4."), f"{round(macro_score,1)}%"),
    ]
    flow = [
        pct_metric(k("\\ud55c\\uad6d \\uc678\\uad6d\\uc778/\\uae30\\uad00 \\uc218\\uae09"), 50 + min(flow_hits, 20) - safe_float(summary.get("caution_count")) * 0.15, k("\\uc218\\uae09 \\ud0a4\\uc6cc\\ub4dc\\uc640 \\ud55c\\uad6d \\uc2dc\\uc7a5 \\uc810\\uc218\\ub97c \\ud568\\uaed8 \\ubcf8 \\ub300\\uc6a9 \\uc810\\uc218\\uc785\\ub2c8\\ub2e4."), f"{flow_hits}{k('\\uac74 \\uac10\\uc9c0')}"),
        pct_metric(k("\\ubbf8\\uad6d ETF/\\uae30\\uad00 \\ubcf4\\uc720 \\ubcc0\\ud654"), liquidity_score, k("\\ub300\\ud615 ETF \\uc790\\uae08 \\ud750\\ub984\\uc740 \\uc720\\ub3d9\\uc131 \\uc810\\uc218\\ub85c \\ub300\\uc6a9 \\ud310\\ub2e8\\ud569\\ub2c8\\ub2e4."), f"{round(liquidity_score,1)}%"),
    ]
    etf = [
        pct_metric("SPY / QQQ", (market_score_value + breadth_score) / 2, k("\\uc9c0\\uc218 \\uc790\\uae08 \\ud750\\ub984\\uc740 \\uc2dc\\uc7a5 \\uc810\\uc218\\uc640 \\uc2dc\\uc7a5 \\ud3ed\\uc73c\\ub85c \\ub300\\uc6a9 \\ud310\\ub2e8\\ud569\\ub2c8\\ub2e4."), f"{round((market_score_value + breadth_score) / 2,1)}%"),
        pct_metric("SMH / SOXX", safe_float(semiconductor.get("score", 50)), k("\\ubc18\\ub3c4\\uccb4 \\ub274\\uc2a4 \\ubd84\\uc11d \\uc810\\uc218\\ub97c ETF \\ub300\\uc6a9 \\uc2e0\\ud638\\ub85c \\uc0ac\\uc6a9\\ud569\\ub2c8\\ub2e4."), f"{semiconductor.get('news_count',0)}{k('\\uac74')}"),
        pct_metric("XLK / XLF / XLE", sum(safe_float(row.get("score")) for row in sectors[:5]) / max(1, min(5, len(sectors))), k("\\uc0c1\\uc704 \\uc139\\ud130 \\uc810\\uc218 \\ud3c9\\uade0\\uc73c\\ub85c \\uc139\\ud130 \\ub85c\\ud14c\\uc774\\uc158\\uc744 \\ub300\\uc6a9 \\ud310\\ub2e8\\ud569\\ub2c8\\ub2e4."), k("\\uc0c1\\uc704 \\uc139\\ud130 \\ud3c9\\uade0")),
    ]
    risk = [
        pct_metric("VIX", regime_item_score(market_regime, "VIX"), "VIX 실제 관측값으로 주식시장 기대 변동성을 평가합니다.", f"{regime_item_value(market_regime, 'VIX')}"),
        pct_metric("MOVE", macro_score, k("\\uae08\\ub9ac/\\ud658\\uc728 \\ubd80\\ub2f4\\uc744 \\ucc44\\uad8c \\ubcc0\\ub3d9\\uc131 \\ub300\\uc6a9 \\uc810\\uc218\\ub85c \\uc0ac\\uc6a9\\ud569\\ub2c8\\ub2e4."), f"{round(macro_score,1)}%"),
        pct_metric(k("\\ud558\\uc774\\uc77c\\ub4dc \\uc2a4\\ud504\\ub808\\ub4dc"), regime_item_score(market_regime, "US HY OAS"), "FRED 하이일드 OAS로 신용 위험을 평가합니다.", f"{regime_item_value(market_regime, 'US HY OAS')}%"),
        pct_metric(k("\\ud604\\uc7ac \\uc704\\ud5d8 \\uc54c\\ub9bc"), max(0, 85 - len(risk_alerts) * 10), k("\\uc54c\\ub9bc\\uc774 \\ub9ce\\uc73c\\uba74 \\uc9c4\\uc785 \\uc18d\\ub3c4\\ub97c \\ub0ae\\ucd94\\ub294 \\ud3b8\\uc774 \\uc88b\\uc2b5\\ub2c8\\ub2e4."), f"{len(risk_alerts)}{k('\\uac1c')}"),
    ]
    breadth = [
        pct_metric(k("52\\uc8fc \\uc2e0\\uace0\\uac00/\\uc2e0\\uc800\\uac00"), breadth_score, k("\\uc9c0\\uc218\\uc640 \\uc2dc\\uc7a5 \\ud3ed\\uc744 \\ub300\\uc6a9\\ud574 \\ub0b4\\ubd80 \\uccb4\\ub825\\uc744 \\ud310\\ub2e8\\ud569\\ub2c8\\ub2e4."), f"{round(breadth_score,1)}%"),
        pct_metric(k("\\uc0c1\\uc2b9/\\ud558\\ub77d \\uc885\\ubaa9 \\ube44\\uc728"), breadth_score, k("\\uc0c1\\uc2b9\\uc774 \\uc18c\\uc218 \\ub300\\ud615\\uc8fc\\uc5d0 \\uce58\\uc6b0\\uce58\\ub294\\uc9c0 \\ubcf4\\ub294 \\ub300\\uc6a9 \\uc9c0\\ud45c\\uc785\\ub2c8\\ub2e4."), f"{round(breadth_score,1)}%"),
        pct_metric("20/50/200D", breadth_score, k("\\uc774\\ub3d9\\ud3c9\\uade0 \\uc704 \\uc885\\ubaa9 \\ube44\\uc728\\ub85c \\ucd94\\uc138 \\uac74\\uac15\\ub3c4\\ub97c \\ud655\\uc778\\ud569\\ub2c8\\ub2e4."), f"{round(breadth_score,1)}%"),
    ]
    rotation = [
        pct_metric(row["name"], safe_float(row.get("score")), row["summary"], f"{row.get('news_count', 0)}{k('\\uac74')}")
        for row in sectors[:5]
    ]
    usdkrw_val = regime_item_value(market_regime, "USD/KRW")
    fx_band_label = f"원/달러 환율 ({int(usdkrw_val // 100) * 100}원대)" if usdkrw_val >= 900 else "원/달러 환율 여건"
    fx = [
        pct_metric(fx_band_label, regime_item_score(market_regime, "USD/KRW"), k("\\uc218\\ucd9c\\uc8fc\\ub294 \\uc77c\\ubd80 \\uc218\\ud61c, \\ub0b4\\uc218/\\uc218\\uc785 \\ube44\\uc911 \\uae30\\uc5c5\\uc740 \\ubd80\\ub2f4\\uc73c\\ub85c \\ud310\\ub2e8\\ud569\\ub2c8\\ub2e4."), f"{usdkrw_val} KRW"),
        pct_metric(k("\\ub2ec\\ub7ec \\uac15\\uc138"), regime_item_score(market_regime, "US Trade Weighted Dollar 4W"), "무역가중 달러의 4주 강세가 완화되는지 확인합니다.", f"{regime_item_value(market_regime, 'US Trade Weighted Dollar 4W')}%"),
        pct_metric(k("\\ube45\\ud14c\\ud06c \\ud658\\uc728 \\ubbfc\\uac10\\ub3c4"), safe_float(bigtech.get("score", 50)), k("\\ud574\\uc678 \\ub9e4\\ucd9c \\ube44\\uc911\\uc774 \\ub192\\uc544 \\ud658\\uc728\\uacfc \\ub9c8\\uc9c4 \\uc601\\ud5a5\\uc744 \\ud568\\uaed8 \\ubd10\\uc57c \\ud569\\ub2c8\\ub2e4."), f"{bigtech.get('news_count',0)}{k('\\uac74')}"),
    ]
    return {
        "earnings_calendar": earnings,
        "valuation": valuation,
        "estimate_revisions": estimate_revisions,
        "flows": flow,
        "etf_flows": etf,
        "risk_dashboard": risk,
        "market_breadth_detail": breadth,
        "sector_rotation": rotation,
        "fx_sensitivity": fx,
    }


def build_portfolio_analysis(market_regime: dict[str, Any] | None = None) -> dict[str, Any]:
    rows = load_portfolio()
    currencies = {str(row.get("currency") or "USD").upper() for row in rows}
    if market_regime is None and len(currencies) <= 1:
        base_currency = next(iter(currencies), "KRW")
        fx_rates = {base_currency: 1.0}
    else:
        base_currency = "KRW"
        usdkrw = regime_item_value(market_regime or {}, "USD/KRW", 0.0)
        fx_rates = {"KRW": 1.0, "USD": usdkrw if usdkrw > 0 else None}
    total = 0.0
    total_cost = 0.0
    enriched: list[dict[str, Any]] = []
    by_market: dict[str, float] = {}
    by_sector: dict[str, float] = {}
    by_currency: dict[str, float] = {}
    for row in rows:
        quantity = safe_float(row.get("quantity"))
        average_cost = safe_float(row.get("average_cost") or row.get("price"))
        current_price = safe_float(row.get("current_price") or row.get("price"))
        currency = str(row.get("currency") or "USD").upper()
        native_cost_basis = quantity * average_cost
        native_value = quantity * current_price
        fx_rate = fx_rates.get(currency, 1.0 if currency == base_currency else None)
        converted = fx_rate is not None and fx_rate > 0
        cost_basis = native_cost_basis * fx_rate if converted else 0.0
        value = native_value * fx_rate if converted else 0.0
        unrealized_pnl = value - cost_basis
        return_pct = unrealized_pnl / cost_basis * 100 if cost_basis else 0.0
        total += value
        total_cost += cost_basis
        enriched.append(
            {
                **row,
                "average_cost": average_cost,
                "current_price": current_price,
                "native_cost_basis": round(native_cost_basis, 2),
                "native_value": round(native_value, 2),
                "fx_rate": round(fx_rate, 4) if converted else None,
                "converted": converted,
                "cost_basis": round(cost_basis, 2),
                "value": round(value, 2),
                "unrealized_pnl": round(unrealized_pnl, 2),
                "return_pct": round(return_pct, 2),
                "native_return_pct": round((native_value - native_cost_basis) / native_cost_basis * 100, 2) if native_cost_basis else 0.0,
            }
        )
        by_market[row.get("market", "Unknown")] = by_market.get(row.get("market", "Unknown"), 0.0) + value
        by_sector[row.get("sector", "Unknown")] = by_sector.get(row.get("sector", "Unknown"), 0.0) + value
        by_currency[row.get("currency", "Unknown")] = by_currency.get(row.get("currency", "Unknown"), 0.0) + value

    for row in enriched:
        weight = safe_float(row.get("value")) / total * 100 if total else 0.0
        target_weight = safe_float(row.get("target_weight")) if row.get("target_weight") not in (None, "") else None
        row["weight"] = round(weight, 1)
        row["target_gap"] = round(target_weight - weight, 1) if target_weight is not None else None

    def pct_map(values: dict[str, float]) -> list[dict[str, Any]]:
        return [
            {"name": key, "value": round(value, 2), "weight": round(value / total * 100, 1) if total else 0.0}
            for key, value in sorted(values.items(), key=lambda item: item[1], reverse=True)
        ]

    alerts: list[str] = []
    missing_fx = sorted({str(row.get("currency") or "USD").upper() for row in enriched if not row.get("converted")})
    if missing_fx:
        alerts.append(f"환율 미수집 통화는 합계·비중에서 제외했습니다: {', '.join(missing_fx)}")
    for row in pct_map(by_sector):
        if row["weight"] >= 45:
            alerts.append(f"{row['name']} {k('\\uc139\\ud130 \\ube44\\uc911\\uc774 \\ub192\\uc2b5\\ub2c8\\ub2e4')}: {row['weight']}%")
    for row in pct_map(by_currency):
        if row["name"].upper() == "USD" and row["weight"] >= 60:
            alerts.append(f"USD {k('\\ud658\\uc728 \\ub178\\ucd9c\\uc774 \\ub192\\uc2b5\\ub2c8\\ub2e4')}: {row['weight']}%")
    for row in enriched:
        if safe_float(row.get("weight")) >= 25:
            alerts.append(f"{row.get('ticker')} 단일 종목 비중이 {row.get('weight')}%입니다.")
        if safe_float(row.get("return_pct")) <= -15:
            alerts.append(f"{row.get('ticker')} 평가손실이 {row.get('return_pct')}%입니다. 투자 논리와 무효화 조건을 다시 확인하세요.")
        if not str(row.get("thesis", "")).strip() or not str(row.get("invalidation", "")).strip():
            alerts.append(f"{row.get('ticker')} 투자 논리 또는 무효화 조건이 비어 있습니다.")
    if not rows:
        alerts.append(k("\\ubcf4\\uc720 \\uc885\\ubaa9\\uc744 \\uc785\\ub825\\ud558\\uba74 \\uad6d\\uac00/\\uc139\\ud130/\\ud658\\uc728 \\ub178\\ucd9c\\uc744 \\uc790\\ub3d9 \\uc810\\uac80\\ud569\\ub2c8\\ub2e4."))

    cash_meta = load_account_cash() if market_regime is not None else {}
    cash_krw = safe_float(cash_meta.get("cash_krw"))
    cash_usd = safe_float(cash_meta.get("cash_usd"))
    usd_fx_for_cash = safe_float(fx_rates.get("USD")) or 1350.0
    total_cash_krw = round(cash_krw + cash_usd * usd_fx_for_cash, 0)
    total_assets_krw = round(total + total_cash_krw, 0) if base_currency == "KRW" else round(total, 2)
    cash_weight_pct = round(total_cash_krw / total_assets_krw * 100, 1) if (base_currency == "KRW" and total_assets_krw > 0) else 0.0

    return {
        "holdings": enriched,
        "total_value": round(total, 2),
        "total_cost": round(total_cost, 2),
        "unrealized_pnl": round(total - total_cost, 2),
        "return_pct": round((total - total_cost) / total_cost * 100, 2) if total_cost else 0.0,
        "base_currency": base_currency,
        "fx_rates": {key: value for key, value in fx_rates.items() if value is not None},
        "fx_complete": not missing_fx,
        "return_basis": (
            "원통화 가격 수익률 기준(매수 환율 미입력 시 매입·평가에 현재 환율 동일 적용, 과거 환차손익 미포함)"
            if "USD" in by_currency
            else "원화 매입단가 대비 평가손익 기준"
        ),
        "by_market": pct_map(by_market),
        "by_sector": pct_map(by_sector),
        "by_currency": pct_map(by_currency),
        "alerts": alerts,
        "account_cash": {
            "account_masked": str(cash_meta.get("account_masked") or ""),
            "cash_krw": cash_krw,
            "cash_usd": cash_usd,
            "total_cash_krw": total_cash_krw,
            "total_assets_krw": total_assets_krw,
            "cash_weight_pct": cash_weight_pct,
            "has_kis_cash": bool(cash_meta.get("has_kis_cash")),
            "fetched_at": cash_meta.get("fetched_at"),
        },
    }


def stock_sector_name(stock: dict[str, Any], sectors: list[dict[str, Any]]) -> str:
    text = f"{stock.get('ticker', '')} {stock.get('name', '')} {stock.get('sector', '')} {stock.get('note', '')}".lower()
    explicit = {
        "005930.KS": "반도체/AI",
        "000660.KS": "반도체/AI",
        "042700.KS": "반도체/AI",
        "NVDA": "반도체/AI",
        "AVGO": "반도체/AI",
        "TSM": "반도체/AI",
        "AMD": "반도체/AI",
        "ANET": "반도체/AI",
        "MSFT": "빅테크/클라우드",
        "AAPL": "빅테크/클라우드",
        "GOOGL": "빅테크/클라우드",
        "AMZN": "빅테크/클라우드",
        "META": "빅테크/클라우드",
        "035420.KS": "플랫폼/인터넷",
        "035720.KS": "플랫폼/인터넷",
        "259960.KS": "플랫폼/인터넷",
        "NFLX": "플랫폼/인터넷",
        "005380.KS": "자동차/2차전지",
        "000270.KS": "자동차/2차전지",
        "373220.KS": "자동차/2차전지",
        "TSLA": "자동차/2차전지",
        "105560.KS": "금융",
        "055550.KS": "금융",
        "086790.KS": "금융",
        "JPM": "금융",
        "GS": "금융",
        "207940.KS": "헬스케어/바이오",
        "068270.KS": "헬스케어/바이오",
        "LLY": "헬스케어/바이오",
        "UNH": "헬스케어/바이오",
        "012450.KS": "방산/우주",
        "064350.KS": "방산/우주",
        "009540.KS": "방산/우주",
        "LMT": "방산/우주",
        "RTX": "방산/우주",
        "267260.KS": "에너지/원자재",
        "ETN": "에너지/원자재",
        "005490.KS": "에너지/원자재",
        "010950.KS": "에너지/원자재",
        "XOM": "에너지/원자재",
        "CVX": "에너지/원자재",
        "WMT": "소비/유통",
        "COST": "소비/유통",
        "CPNG": "소비/유통",
        "090430.KS": "소비/유통",
        "003230.KS": "소비/유통",
        "COIN": "코인/블록체인",
        "MSTR": "코인/블록체인",
    }
    ticker = str(stock.get("ticker", "")).upper()
    if ticker in explicit:
        return explicit[ticker]
    for sector in sectors:
        leader_text = str(sector.get("leaders", "")).lower()
        base_tkr = ticker.lower().replace(".ks", "").replace(".kq", "")
        if (base_tkr and base_tkr in leader_text) or (stock.get("name") and str(stock.get("name", "")).lower() in leader_text):
            return str(sector.get("name", ""))
    if any(word in text for word in ["nvda", "nvidia", "samsung", "hynix", "semiconductor", "memory", "hbm", "chip", "ai", "반도체", "하이닉스"]):
        return "반도체/AI"
    if any(word in text for word in ["msft", "microsoft", "apple", "cloud", "software", "빅테크", "클라우드"]):
        return "빅테크/클라우드"
    if any(word in text for word in ["naver", "kakao", "platform", "네이버", "카카오", "플랫폼"]):
        return "플랫폼/인터넷"
    if any(word in text for word in ["hyundai", "kia", "tesla", "battery", "ev", "현대차", "기아", "에너지솔루션", "2차전지", "배터리", "자동차"]):
        return "자동차/2차전지"
    if any(word in text for word in ["bank", "financial", "jpmorgan", "금융", "은행", "증권", "지주", "보험"]):
        return "금융"
    if any(word in text for word in ["bio", "pharma", "health", "lilly", "바이오", "제약", "헬스케어", "셀트리온"]):
        return "헬스케어/바이오"
    if any(word in text for word in ["defense", "aerospace", "hanwha", "조선", "방산", "에어로", "우주", "로템"]):
        return "방산/우주"
    if any(word in text for word in ["energy", "oil", "power", "electric", "eaton", "일렉트릭", "전력", "에너지", "정유", "철강", "원자재"]):
        return "에너지/원자재"
    if any(word in text for word in ["retail", "consumer", "walmart", "costco", "coupang", "소비", "유통", "화장품"]):
        return "소비/유통"
    if any(word in text for word in ["crypto", "bitcoin", "coinbase", "코인", "블록체인", "비트코인"]):
        return "코인/블록체인"
    return "미분류"


def related_news_for_stock(stock: dict[str, Any], digest: dict[str, Any]) -> list[dict[str, Any]]:
    full_ticker = str(stock.get("ticker", "")).upper()
    ticker = full_ticker.replace(".KS", "").replace(".KQ", "")
    name = str(stock.get("name", ""))
    tokens = [token for token in [ticker, name, full_ticker, *STOCK_NEWS_ALIASES.get(full_ticker, [])] if token]
    rows = []
    for item in digest.get("items", []):
        text = f"{item.get('title', '')} {item.get('summary', '')}".lower()
        if safe_float(item.get("impact_score")) > 0 and any(sector_keyword_matches(text, token) for token in tokens):
            rows.append(item)
    return sorted(rows, key=lambda row: safe_float(row.get("impact_score")), reverse=True)[:5]


def score_range(value: Any, good_low: float, good_high: float, low_score: float = 35, high_score: float = 85) -> float:
    if value in (None, ""):
        return 50.0
    number = safe_float(value)
    if number <= good_low:
        return high_score
    if number >= good_high:
        return low_score
    return high_score - (number - good_low) / (good_high - good_low) * (high_score - low_score)


def score_high_better(value: Any, weak: float, strong: float) -> float:
    if value in (None, ""):
        return 50.0
    number = safe_float(value)
    if number <= weak:
        return 35.0
    if number >= strong:
        return 85.0
    return 35.0 + (number - weak) / (strong - weak) * 50.0


def score_positive_multiple(value: Any, good_low: float, good_high: float, low_score: float = 35, high_score: float = 85) -> float:
    if value in (None, ""):
        return 50.0
    number = safe_float(value)
    if number <= 0:
        return 28.0
    return score_range(number, good_low, good_high, low_score, high_score)


def deep_metric_score(row: dict[str, Any], regulatory: dict[str, Any] | None = None) -> tuple[float, list[str], list[str], dict[str, Any]]:
    filing = regulatory or {}
    if not row and not filing:
        return 50.0, [k("\\uc2ec\\uce35 \\uc7ac\\ubb34 \\ub370\\uc774\\ud130 \\ubbf8\\uc218\\uc9d1")], [], {}
    technicals = (row or {}).get("technicals") or {}
    filing_net_margin = filing.get("net_margin")
    if filing_net_margin is None and filing.get("net_income") is not None and filing.get("revenue"):
        try:
            filing_net_margin = round(float(filing["net_income"]) / float(filing["revenue"]) * 100, 2)
        except (TypeError, ValueError, ZeroDivisionError):
            filing_net_margin = None
    true_net_margin = row.get("profit_margin") if row.get("profit_margin") is not None else filing_net_margin
    profit_margin = true_net_margin if true_net_margin is not None else filing.get("operating_margin")
    roe = row.get("return_on_equity") if row.get("return_on_equity") is not None else filing.get("roe")
    fcf = row.get("free_cashflow") if row.get("free_cashflow") is not None else filing.get("free_cashflow")
    ann_fcf = row.get("annualized_fcf") if row.get("annualized_fcf") is not None else filing.get("annualized_fcf")
    fcf_ocf_ratio = row.get("fcf_ocf_ratio") if row.get("fcf_ocf_ratio") is not None else filing.get("fcf_ocf_ratio")
    mcap = row.get("market_cap")
    rev_growth = row.get("revenue_growth") if row.get("revenue_growth") is not None else filing.get("revenue_yoy")
    earn_growth = row.get("earnings_growth") if row.get("earnings_growth") is not None else filing.get("net_income_yoy")
    raw_dte = row.get("debt_to_equity")
    if raw_dte is not None and "Finnhub" in str(row.get("source", "")) and 0 < safe_float(raw_dte) < 5:
        raw_dte = round(safe_float(raw_dte) * 100, 2)
    if raw_dte is None and filing.get("debt_ratio") is not None:
        dr = safe_float(filing.get("debt_ratio"))
        raw_dte = round(dr / max(5.0, 100.0 - dr) * 100, 1)

    pe_for_val = row.get("forward_pe") if row.get("forward_pe") not in (None, "") else row.get("trailing_pe")
    valuation_score = (
        score_positive_multiple(pe_for_val, 10, 45)
        + score_positive_multiple(row.get("price_to_book"), 1, 12)
    ) / 2
    quality_parts = [score_high_better(profit_margin, 0, 25)]
    if roe is not None:
        quality_parts.append(score_high_better(roe, 0, 30))
    if ann_fcf is not None and mcap and safe_float(mcap) > 0:
        fcf_yield = safe_float(ann_fcf) / safe_float(mcap) * 100.0
        quality_parts.append(score_high_better(fcf_yield, -1.0, 6.0))
    elif fcf_ocf_ratio is not None:
        quality_parts.append(score_high_better(fcf_ocf_ratio, -10.0, 75.0))
    elif fcf is not None and mcap and safe_float(mcap) > 0:
        fcf_yield = safe_float(fcf) / safe_float(mcap) * 100.0
        quality_parts.append(score_high_better(fcf_yield, -1.0, 6.0))
    elif fcf is not None:
        quality_parts.append(68.0 if safe_float(fcf) > 0 else 32.0)
    quality_score = sum(quality_parts) / len(quality_parts)
    growth_score = (score_high_better(rev_growth, -10, 25) + score_high_better(earn_growth, -20, 35)) / 2
    balance_score = (score_range(raw_dte, 20, 250) + score_high_better(row.get("current_ratio"), 0.8, 2.2)) / 2
    vol_raw = technicals.get("volatility_20d")
    vol_component = score_range(abs(safe_float(vol_raw)), 15, 65) if vol_raw not in (None, "") else 50.0
    trend_score = (
        score_high_better(technicals.get("distance_sma200"), -25, 20)
        + score_high_better(technicals.get("return_3m"), -20, 20)
        + vol_component
    ) / 3
    kis_supply = (row or {}).get("kis_supply") or {}
    supply_sc = kis_supply.get("supply_score")
    analyst_dig = (row or {}).get("analyst_digest") or {}
    buy_pct = analyst_dig.get("buy_pct") if int(analyst_dig.get("total_analysts") or 0) > 0 else None
    analyst_score: float | None = None
    analyst_basis = "미수집"
    if row.get("target_upside") is not None and supply_sc is not None:
        analyst_score = (score_high_better(row.get("target_upside"), -15, 35) + safe_float(supply_sc)) / 2
        analyst_basis = "목표주가 괴리율 + 외인·기관 수급"
    elif supply_sc is not None:
        analyst_score = safe_float(supply_sc)
        analyst_basis = "한투 20일 외인·기관 수급"
    elif row.get("target_upside") is not None:
        analyst_score = score_high_better(row.get("target_upside"), -15, 35)
        analyst_basis = "월가 목표주가 괴리율"
    elif buy_pct is not None:
        analyst_score = clamp_score(30.0 + safe_float(buy_pct) * 0.58)
        analyst_basis = f"월가 투자의견 컨센서스(매수 {safe_float(buy_pct):.0f}%)"

    if analyst_score is not None:
        total = valuation_score * 0.18 + quality_score * 0.24 + growth_score * 0.20 + balance_score * 0.12 + trend_score * 0.16 + analyst_score * 0.10
    else:
        base_sum = 0.18 + 0.24 + 0.20 + 0.12 + 0.16
        total = (valuation_score * 0.18 + quality_score * 0.24 + growth_score * 0.20 + balance_score * 0.12 + trend_score * 0.16) / base_sum
    positives: list[str] = []
    risks: list[str] = []
    if kis_supply:
        maj_20 = safe_float(kis_supply.get("major_20d_eok"))
        if maj_20 >= 250:
            positives.append(f"외인·기관 20일 순매수 유입 ({maj_20:+,.0f}억 원)")
        elif maj_20 <= -500:
            risks.append(f"외인·기관 20일 순매도 우위 ({maj_20:+,.0f}억 원)")
        cred_r = safe_float(kis_supply.get("credit_loan_rate_pct"))
        if cred_r >= 3.5:
            risks.append(f"신용융자 잔고 과열 주의 ({cred_r:.2f}%)")
    if safe_float(rev_growth) >= 15 and filing.get("revenue_yoy") is None:
        positives.append(f"매출 성장: {rev_growth}%")
    if true_net_margin is not None and safe_float(true_net_margin) >= 15:
        positives.append(f"순이익률: {true_net_margin}%")
    if roe is not None and safe_float(roe) >= 18:
        positives.append(f"자기자본이익률(ROE): {roe}%")
    if safe_float(row.get("target_upside")) >= 15:
        positives.append(f"애널리스트 목표가 여력: {row.get('target_upside')}%")
    if safe_float(row.get("forward_pe")) >= 45:
        risks.append(f"높은 Forward PER: {row.get('forward_pe')}")
    if safe_float(raw_dte) >= 180:
        risks.append(f"부채비율 부담: {raw_dte}%")
    if safe_float(technicals.get("drawdown_52w")) <= -30:
        risks.append(f"52주 고점 대비 낙폭: {technicals.get('drawdown_52w')}%")
    metrics = {
        "valuation_score": round(valuation_score, 1),
        "quality_score": round(quality_score, 1),
        "growth_score": round(growth_score, 1),
        "balance_score": round(balance_score, 1),
        "trend_score": round(trend_score, 1),
        "analyst_score": round(analyst_score, 1) if analyst_score is not None else None,
        "analyst_basis": analyst_basis,
    }
    return round(max(0, min(100, total)), 1), positives, risks, metrics


def clamp_score(value: Any) -> float:
    return round(max(0.0, min(100.0, safe_float(value))), 1)


def regulatory_metric_score(row: dict[str, Any]) -> tuple[float, list[str], list[str], dict[str, Any]]:
    if not row:
        return 50.0, [], ["SEC/OpenDART 원문 재무 데이터 미수집"], {}
    validation = row.get("validation", {})
    validation_warnings = [f"공시 검산: {warning}" for warning in validation.get("warnings", [])]
    if not validation.get("usable_for_scoring", True):
        return 50.0, [], validation_warnings or ["공시 원문 값 검산이 필요합니다."], {"filing_validation": "원문 확인 필요"}
    growth_values = [value for value in (row.get("revenue_yoy"), row.get("net_income_yoy")) if value is not None]
    growth_score = (
        sum(score_high_better(value, -15, 25) for value in growth_values) / len(growth_values)
        if growth_values
        else 50.0
    )
    margin_mom = row.get("margin_momentum_pp")
    if margin_mom is not None:
        growth_score = max(25.0, min(92.0, growth_score + max(-6.0, min(6.0, safe_float(margin_mom) * 1.4))))
    margin_score = score_high_better(row.get("operating_margin"), 0, 25)
    leverage_score = 100 - score_high_better(row.get("debt_ratio"), 35, 85) + 20 if row.get("debt_ratio") is not None else 50
    leverage_score = max(25, min(85, leverage_score))
    cashflow_score = 50.0
    if row.get("free_cashflow") is not None:
        cashflow_score = 78.0 if safe_float(row.get("free_cashflow")) > 0 else 32.0
    total = growth_score * 0.35 + margin_score * 0.30 + leverage_score * 0.20 + cashflow_score * 0.15
    positives: list[str] = []
    risks: list[str] = list(validation_warnings)
    if safe_float(row.get("revenue_yoy")) >= 10:
        positives.append(f"공시 매출 증가율 {row.get('revenue_yoy')}%")
    if safe_float(row.get("operating_margin")) >= 12:
        positives.append(f"공시 영업이익률 {row.get('operating_margin')}%")
    if margin_mom is not None and safe_float(margin_mom) >= 1.5:
        positives.append(f"최근 분기 단독 마진 가속 ({safe_float(margin_mom):+.2f}%p)")
    elif margin_mom is not None and safe_float(margin_mom) <= -2.0:
        risks.append(f"최근 분기 단독 마진 둔화 ({safe_float(margin_mom):+.2f}%p)")
    if row.get("free_cashflow") is not None and safe_float(row.get("free_cashflow")) > 0:
        positives.append("공시 기준 잉여현금흐름 양호")
    if row.get("revenue_yoy") is not None and safe_float(row.get("revenue_yoy")) < 0:
        risks.append(f"공시 매출 감소율 {row.get('revenue_yoy')}%")
    if row.get("net_income_yoy") is not None and safe_float(row.get("net_income_yoy")) < -10:
        risks.append(f"공시 순이익 감소율 {row.get('net_income_yoy')}%")
    if safe_float(row.get("debt_ratio")) >= 75:
        risks.append(f"자산 대비 부채 비율 {row.get('debt_ratio')}%")
    return (
        clamp_score(total),
        positives,
        risks,
        {
            "filing_growth_score": round(growth_score, 1),
            "filing_margin_score": round(margin_score, 1),
            "filing_leverage_score": round(leverage_score, 1),
            "filing_cashflow_score": round(cashflow_score, 1),
            "filing_validation": validation.get("status", "검산 정보 없음"),
        },
    )


def days_until(date_text: Any) -> int | None:
    if not date_text:
        return None
    try:
        event_date = datetime.fromisoformat(str(date_text)[:10]).date()
        return (event_date - datetime.now().date()).days
    except ValueError:
        return None


def build_entry_plan(score: float, deep: dict[str, Any], confidence: float, event_days: int | None) -> dict[str, str]:
    technicals = deep.get("technicals") or {}
    distance_200 = safe_float(technicals.get("distance_sma200"))
    price = safe_float(deep.get("price"))
    ticker = str(deep.get("ticker") or "").upper()
    is_krw = str(deep.get("currency") or "").upper() == "KRW" or ticker.endswith((".KS", ".KQ"))

    def _fmt_p(val: float) -> str:
        return f"{val:,.0f}원" if is_krw else f"${val:,.2f}"

    sma200 = price / (1 + distance_200 / 100) if price and distance_200 > -99 else 0
    hist_closes = [
        safe_float(pt.get("close"))
        for pt in (technicals.get("price_history") or [])[-60:]
        if isinstance(pt, dict) and safe_float(pt.get("close")) > 0
    ]
    recent_support = min(hist_closes) if hist_closes else (price * 0.92 if price else 0.0)
    if price and recent_support >= price * 0.985:
        recent_support = price * 0.93

    if event_days is not None and 0 <= event_days <= 7:
        action = "실적 확인 후 판단"
        entry = "실적 발표가 7일 이내입니다. 발표 전 신규 진입은 평소 계획 비중의 절반 이하로 제한합니다."
    elif score >= 70 and confidence >= 65 and distance_200 <= 18:
        action = "3회 분할매수 검토"
        entry = "초기 30%, 조정 확인 30%, 실적·추세 재확인 후 40%로 나누어 접근합니다."
    elif score >= 62 and confidence >= 65 and distance_200 <= 25:
        action = "소규모 탐색 진입"
        entry = (
            "주가가 장기 평균선 아래 조정권에 있어 계획 비중의 20~30%만 분할 탐색하고 바닥 지지 및 실적 유지를 확인합니다."
            if distance_200 < 0
            else "계획 비중의 20~30%만 먼저 진입하고 다음 실적 또는 50일선 지지 여부를 확인합니다."
        )
    elif distance_200 > 25:
        action = "추격매수 보류"
        entry = "200일선 이격이 커 가격 부담이 높습니다. 가격 조정이나 이익 추정치 상향을 기다립니다."
    elif score < 48:
        action = "신규매수 보류"
        entry = "재무·추세·뉴스 중 두 가지 이상이 개선될 때까지 관찰합니다."
    else:
        action = "관찰 유지"
        entry = "점수와 추세 회복 신호가 확인될 때까지 관찰하며 분할 진입 가격대를 대기합니다."

    invalidation_parts = ["다음 분기 실적에서 매출·영업이익 가이던스가 하향될 때"]
    if sma200 and price:
        if distance_200 >= 0:
            invalidation_parts.append(f"종가가 200일 장기 평균선({_fmt_p(sma200)}) 아래로 하향 이탈해 연속 약세를 보일 때")
        elif recent_support > 0:
            invalidation_parts.append(f"200일선({_fmt_p(sma200)}) 회복에 실패한 채 최근 60일 지지 저점({_fmt_p(recent_support)})을 종가로 이탈할 때")
    if deep.get("target_mean_price"):
        invalidation_parts.append("현재가가 목표가에 근접했는데 이익 추정치가 따라오지 못할 때")
    return {
        "action": action,
        "entry": entry,
        "invalidation": " 또는 ".join(invalidation_parts),
        "position_rule": "단일 종목은 총 투자자산의 10%, 고변동 종목은 5% 이내를 기본 상한으로 점검합니다.",
    }


def build_equity_research(
    stocks: list[dict[str, Any]],
    sectors: list[dict[str, Any]],
    digest: dict[str, Any],
    market: DirectionResult,
    deep_snapshot: dict[str, Any] | None = None,
    regulatory_snapshot: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    sector_lookup = {row.get("name"): row for row in sectors}
    deep_lookup = {str(row.get("ticker", "")).upper(): row for row in (deep_snapshot or {}).get("items", [])}
    regulatory_lookup = {str(row.get("ticker", "")).upper(): row for row in (regulatory_snapshot or {}).get("items", [])}
    reports = []
    for stock in stocks[:12]:
        sector_name = stock_sector_name(stock, sectors)
        sector = sector_lookup.get(sector_name, {})
        news = related_news_for_stock(stock, digest)
        supportive = sum(1 for item in news if item.get("stance") == "우호")
        caution = sum(1 for item in news if item.get("stance") == "주의")
        sector_relative = safe_float(sector.get("score", 50))
        sector_absolute = safe_float(sector.get("absolute_score", sector_relative))
        sector_confidence = safe_float(sector.get("confidence", 20))
        relative_weight = min(0.30, max(0.0, sector_confidence / 100 * 0.30))
        sector_score = sector_absolute * (1 - relative_weight) + sector_relative * relative_weight
        stock_score = safe_float(stock.get("score", 50))
        deep = deep_lookup.get(str(stock.get("ticker", "")).upper(), {})
        regulatory = regulatory_lookup.get(str(stock.get("ticker", "")).upper(), {})
        deep_score, deep_positives, deep_risks, deep_metrics = deep_metric_score(deep, regulatory)
        filing_score, filing_positives, filing_risks, filing_metrics = regulatory_metric_score(regulatory)
        news_score = clamp_score(50 + (supportive - caution) * 10)
        has_analyst = deep_metrics.get("analyst_score") is not None
        components = {
            "밸류에이션": safe_float(deep_metrics.get("valuation_score", stock.get("valuation", 50))),
            "사업 품질": safe_float(deep_metrics.get("quality_score", stock.get("quality", 50))),
            "성장성": safe_float(deep_metrics.get("growth_score", 50)),
            "재무 건전성": round((safe_float(deep_metrics.get("balance_score", 50)) + filing_score) / 2, 1),
            "가격 추세": safe_float(deep_metrics.get("trend_score", stock.get("trend", 50))),
            "수급/컨센서스": safe_float(deep_metrics.get("analyst_score")) if has_analyst else 0.0,
            "뉴스/공시": news_score,
            "섹터 환경": sector_score,
            "시장 환경": safe_float(market.score),
        }
        raw_weights = {
            "밸류에이션": 0.15,
            "사업 품질": 0.16,
            "성장성": 0.15,
            "재무 건전성": 0.12,
            "가격 추세": 0.12,
            "수급/컨센서스": 0.07 if has_analyst else 0.0,
            "뉴스/공시": 0.08,
            "섹터 환경": 0.08,
            "시장 환경": 0.07,
        }
        w_sum = sum(raw_weights.values()) or 1.0
        weights = {k_w: v_w / w_sum for k_w, v_w in raw_weights.items() if v_w > 0}
        components = {k_c: v_c for k_c, v_c in components.items() if k_c in weights}
        research_score = round(sum(components[key] * weight for key, weight in weights.items()), 1)
        available_fields = [
            deep.get("forward_pe") if deep.get("forward_pe") not in (None, "") else deep.get("trailing_pe"),
            deep.get("revenue_growth"),
            deep.get("profit_margin"),
            deep.get("debt_to_equity"),
            (deep.get("technicals") or {}).get("distance_sma200"),
            regulatory.get("revenue_yoy"),
            regulatory.get("operating_margin"),
            regulatory.get("debt_ratio"),
        ]
        coverage = sum(value not in (None, "") for value in available_fields) / len(available_fields)
        confidence = clamp_score(30 + coverage * 55 + min(15, len(news) * 3))
        if research_score >= 72:
            opinion = "핵심 보유/분할매수 후보"
        elif research_score >= 62:
            opinion = "선별 매수 후보"
        elif research_score >= 52:
            opinion = "관찰 유지"
        elif research_score >= 42:
            opinion = "보수적 관망"
        else:
            opinion = "비중 축소 검토"
        event_days = days_until(deep.get("earnings_date"))
        entry_plan = build_entry_plan(research_score, deep, confidence, event_days)
        thesis = (
            f"{stock.get('name', stock.get('ticker'))}는 공시 재무 {filing_score:.1f}, 시장 데이터 {deep_score:.1f}, "
            f"뉴스·공시 {news_score:.1f}, 섹터 {sector_score:.1f}, 시장 환경 {market.score:.1f}을 가중 반영했습니다. "
            f"현재 판단은 '{opinion}', 실행 의견은 '{entry_plan['action']}'이며 데이터 신뢰도는 {confidence:.0f}%입니다."
        )
        reports.append(
            {
                "ticker": stock.get("ticker", ""),
                "name": stock.get("name", ""),
                "market": stock.get("market", ""),
                "sector": sector_name,
                "score": max(0, min(100, research_score)),
                "confidence": confidence,
                "opinion": opinion,
                "thesis": thesis,
                "valuation": stock.get("valuation", 0),
                "quality": stock.get("quality", 0),
                "trend": stock.get("trend", 0),
                "risk": stock.get("risk", 0),
                "deep_score": deep_score,
                "filing_score": filing_score,
                "deep_metrics": deep_metrics,
                "deep_data": deep,
                "regulatory_data": regulatory,
                "filing_metrics": filing_metrics,
                "components": [{"name": name, "score": round(score, 1), "weight": int(weights[name] * 100)} for name, score in components.items()],
                "positives": (filing_positives + deep_positives)[:5],
                "risks": (filing_risks + deep_risks)[:5],
                "news_titles": [item.get("title", "") for item in news[:3]],
                "news_count": len(news),
                "news_supportive_count": supportive,
                "news_caution_count": caution,
                "entry_plan": entry_plan,
                "earnings_date": deep.get("earnings_date", ""),
                "earnings_estimated": bool(deep.get("earnings_estimated")),
                "event_days": event_days,
                "data_sources": [source for source in [deep.get("source"), regulatory.get("source"), "뉴스/공시 수집기"] if source],
                "checks": [
                    "다음 실적 발표와 가이던스",
                    "섹터 절대환경·상대순위와 거래대금",
                    "환율/금리 변화가 밸류에이션에 주는 영향",
                ],
            }
        )
    return sorted(reports, key=lambda row: row["score"], reverse=True)


def build_ai_research_brief(analysis: dict[str, Any]) -> dict[str, Any]:
    ai_snapshot = analysis.get("ai_analysis", {})
    ai_result = ai_snapshot.get("analysis", {}) if ai_snapshot.get("status") == "완료" else {}
    if ai_result:
        return {
            "title": "오늘의 AI 리서치 브리핑",
            "stance": ai_result.get("market_stance", "중립/확인 필요"),
            "confidence": ai_result.get("confidence", 0),
            "summary": ai_result.get("executive_summary", ""),
            "top_ideas": [
                f"{row.get('sector', '-')}: {row.get('opinion', '-')} - {row.get('rationale', '')}"
                for row in ai_result.get("sector_views", [])
                if str(row.get("opinion", "")) in {"상대우위", "선별관심"}
            ][:4],
            "avoid_list": [
                f"{row.get('sector', '-')}: {row.get('opinion', '-')} - {', '.join(row.get('risks', [])[:2])}"
                for row in ai_result.get("sector_views", [])
                if str(row.get("opinion", "")) in {"중립", "비중축소"}
            ][:4],
            "questions": ai_result.get("watch_items", [])[:5],
            "drivers": ai_result.get("key_drivers", [])[:6],
            "limitations": ai_result.get("limitations", []),
            "method": f"{ai_snapshot.get('provider') or 'AI'} {ai_snapshot.get('model', '')}".strip(),
            "generated_at": ai_snapshot.get("generated_at"),
        }
    digest_summary = analysis["daily_digest"].get("summary", {})
    sectors = analysis.get("sector_analysis", [])
    top_sectors = sectors[:3]
    weak_sectors = sectors[-3:]
    market = analysis["market"]
    tone = "공격적 확대보다는 선별 압축"
    if safe_float(market.score) >= 60:
        tone = "우량 성장주와 주도 섹터 중심의 분할 확대"
    elif safe_float(market.score) < 48:
        tone = "현금 비중과 방어적 리스크 관리 우선"
    return {
        "title": "오늘의 AI 리서치 브리핑",
        "stance": tone,
        "summary": (
            f"전체 시장 점수는 {market.score:.1f}이며 뉴스 흐름은 {digest_summary.get('label', '-') }입니다. "
            f"수집 자료 {digest_summary.get('item_count', 0)}건 중 우호 {digest_summary.get('supportive_count', 0)}건, "
            f"주의 {digest_summary.get('caution_count', 0)}건으로 단기 뉴스 톤은 보수적입니다. "
            "따라서 섹터 전체를 넓게 사기보다 상대 우위 섹터와 이익 가시성이 높은 종목으로 압축하는 전략이 적합합니다."
        ),
        "top_ideas": [f"{row.get('name')} - {row.get('action')}" for row in top_sectors],
        "avoid_list": [f"{row.get('name')} - {row.get('action')}" for row in weak_sectors],
        "questions": [
            "주의 뉴스가 실제 이익 추정치 하향으로 이어지는가?",
            "원/달러 환율이 수출주에는 도움이지만 내수주에는 부담으로 작동하는가?",
            "상위 섹터의 대장주가 지수보다 강한 상대강도를 유지하는가?",
        ],
        "confidence": 35,
        "drivers": [],
        "limitations": ["AI API(Gemini/OpenAI) 응답이 없어 내장 규칙 기반 점수와 키워드 빈도로 작성했습니다."],
        "method": "규칙 기반 대체 분석",
        "generated_at": digest_summary.get("generated_at"),
    }


def parse_timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo:
            return parsed.astimezone().replace(tzinfo=None)
        return parsed
    except ValueError:
        try:
            return datetime.fromisoformat(str(value)[:10])
        except ValueError:
            return None


def source_health(name: str, timestamp: Any, count: int, expected: int, errors: list[Any], purpose: str) -> dict[str, Any]:
    parsed = parse_timestamp(timestamp)
    age_hours = round((datetime.now() - parsed).total_seconds() / 3600, 1) if parsed else None
    completeness = min(100, round(count / max(1, expected) * 100))
    if count == 0:
        status = "미수집"
        score = 10
    elif age_hours is None:
        status = "시각 확인 필요"
        score = 45
    elif age_hours <= 6:
        status = "정상"
        score = 96
    elif age_hours <= 24:
        status = "정상"
        score = 92
    elif age_hours <= 84:
        status = "정상"
        score = 85
    elif age_hours <= 168:
        status = "지연"
        score = 58
    else:
        status = "오래됨"
        score = 30
    score = clamp_score(score * 0.65 + completeness * 0.35 - min(25, len(errors) * 3))
    return {
        "name": name,
        "purpose": purpose,
        "status": status,
        "score": score,
        "updated_at": timestamp,
        "age_hours": age_hours,
        "count": count,
        "expected": expected,
        "completeness": completeness,
        "errors": [str(item) for item in errors[:3]],
    }


def build_data_quality(analysis: dict[str, Any]) -> dict[str, Any]:
    stocks = analysis.get("stocks", [])
    expected = max(1, len(stocks))
    digest = analysis.get("daily_digest", {})
    external = analysis.get("external_snapshot", {})
    deep = analysis.get("deep_research", {})
    regulatory = analysis.get("regulatory_snapshot", {})
    ai_snapshot = analysis.get("ai_analysis", {})
    deep_items = deep.get("items", [])
    deep_lookup = {str(row.get("ticker", "")).upper(): row for row in deep_items}
    regulatory_lookup = {str(row.get("ticker", "")).upper(): row for row in regulatory.get("items", [])}
    usable_regulatory_items = [
        row
        for row in regulatory.get("items", [])
        if row.get("validation", {}).get("usable_for_scoring", True)
        and any(row.get(key) not in (None, "") for key in ["revenue", "operating_income", "net_income", "assets", "liabilities"])
    ]
    research_rows: list[dict[str, Any]] = []
    for stock in stocks:
        ticker = str(stock.get("ticker", "")).upper()
        detail = deep_lookup.get(ticker, {})
        filing = regulatory_lookup.get(ticker, {})
        quote_ok = detail.get("price") not in (None, "")
        technical_ok = bool(detail.get("technicals"))
        valuation_ok = any(detail.get(key) not in (None, "") for key in ["forward_pe", "trailing_pe", "price_to_book", "enterprise_to_ebitda"])
        fundamental_ok = any(
            detail.get(key) not in (None, "")
            for key in ["profit_margin", "revenue_growth", "return_on_equity", "free_cashflow"]
        ) or any(
            filing.get(key) not in (None, "")
            for key in ["revenue", "operating_income", "net_income", "assets", "liabilities"]
        )
        coverage = round(sum([quote_ok, technical_ok, valuation_ok, fundamental_ok]) / 4 * 100)
        research_rows.append(
            {
                "ticker": ticker,
                "ready": bool(quote_ok and technical_ok and fundamental_ok),
                "coverage": coverage,
                "valuation": valuation_ok,
                "cached_fields": detail.get("cached_fields", []),
                "cached_fields_as_of": detail.get("cached_fields_as_of"),
            }
        )
    usable_research = [row for row in research_rows if row["ready"]]
    average_research_coverage = round(sum(row["coverage"] for row in research_rows) / max(1, len(research_rows)))
    weighted_groups = {"macro", "liquidity", "crypto", "breadth", "risk"}
    market_rows = [
        row
        for group, rows in analysis.get("market_regime", {}).items()
        if group in weighted_groups
        for row in rows
    ]
    usable_market = sum(1 for row in market_rows if row.get("usable"))
    market_completeness = round(usable_market / max(1, len(market_rows)) * 100)
    live_market_items = int(external.get("live_item_count", len(external.get("items", []))))
    digest_summary = digest.get("summary", {})
    usable_news = int(digest_summary.get("usable_item_count", digest_summary.get("item_count", 0)))
    news_errors = digest_summary.get("collection_errors", [])
    news_source_coverage = safe_float(digest_summary.get("source_coverage"))
    sources = [
        source_health(
            "시장·거시 시세",
            external.get("generated_at"),
            usable_market,
            max(1, len(market_rows)),
            external.get("errors", []),
            "출처와 관측일이 확인된 금리·유동성·환율·위험 지표만 점수에 반영합니다.",
        ),
        source_health(
            "뉴스·공시",
            digest_summary.get("generated_at"),
            usable_news,
            40,
            news_errors,
            "언론·정책·공시의 방향과 촉매를 확인합니다.",
        ),
        source_health(
            "종목 상세 데이터",
            deep.get("generated_at"),
            len(usable_research),
            expected,
            list(deep.get("errors", [])) + list(deep.get("warnings", [])),
            "현재가·가격 추세와 SEC/OpenDART 원문 재무를 종목별로 결합합니다.",
        ),
        source_health(
            "원문 재무·공시",
            regulatory.get("generated_at"),
            len(usable_regulatory_items),
            expected,
            list(regulatory.get("errors", [])) + list(regulatory.get("warnings", [])),
            "SEC XBRL과 OpenDART 재무제표로 2차 검증합니다.",
        ),
    ]
    sources[0]["completeness"] = market_completeness
    sources[0]["count"] = usable_market
    sources[0]["expected"] = len(market_rows)
    sources[0]["score"] = clamp_score(sources[0]["score"] * 0.55 + market_completeness * 0.45)
    if news_source_coverage:
        sources[1]["score"] = clamp_score(sources[1]["score"] * 0.7 + news_source_coverage * 0.3)
    sources[2]["field_completeness"] = average_research_coverage
    sources[2]["score"] = clamp_score(sources[2]["score"] * 0.65 + average_research_coverage * 0.35)
    weights = [0.30, 0.25, 0.25, 0.20]
    score = round(sum(row["score"] * weight for row, weight in zip(sources, weights)), 1)
    blockers: list[str] = []
    if market_completeness < 60:
        blockers.append(f"최신 시장 지표 {usable_market}/{len(market_rows)}개({market_completeness}%)")
        score = min(score, 44.0)
    if live_market_items < 6:
        blockers.append(f"이번 새로고침의 실시간·공식 시장 자료가 {live_market_items}개뿐임")
        score = min(score, 44.0)
    if usable_news < 12:
        blockers.append(f"분석 가능한 뉴스·공시가 {usable_news}건뿐임")
        score = min(score, 59.0)
    deep_coverage = sources[2]["completeness"]
    if stocks and deep_coverage < 50:
        blockers.append(f"관심종목 상세 데이터 완전성 {deep_coverage}%")
        score = min(score, 59.0)
    regulatory_coverage = sources[3]["completeness"]
    if stocks and regulatory_coverage < 35:
        blockers.append(f"SEC/OpenDART 원문 재무 완전성 {regulatory_coverage}%")
    if score >= 80:
        grade, guidance = "A / 실전 점검 가능", "핵심 원문과 최신 시각을 확인한 뒤 의사결정 보조로 사용할 수 있습니다."
    elif score >= 65:
        grade, guidance = "B / 제한적 사용", "일부 데이터가 비어 있습니다. 신뢰도가 높은 종목만 선별적으로 확인하세요."
    elif score >= 45:
        grade, guidance = "C / 관찰용", "수집 공백이 커 실제 주문 판단에는 부족합니다. API 연동과 새로고침이 먼저입니다."
    else:
        grade, guidance = "D / 사용 보류", "표시값이 샘플 또는 오래된 값일 수 있어 데이터 갱신 전 사용을 보류하세요."
    warnings = []
    for row in sources:
        if row["status"] != "정상" or row["completeness"] < 70:
            warnings.append(f"{row['name']}: {row['status']}, 완전성 {row['completeness']}%")
    missing_valuation = [row["ticker"] for row in research_rows if not row["valuation"]]
    if missing_valuation:
        warnings.append(f"밸류에이션 원자료 미수집: {', '.join(missing_valuation[:8])}")
    stale_cached_research = []
    for row in research_rows:
        if not row.get("cached_fields"):
            continue
        as_of_dt = parse_timestamp(row.get("cached_fields_as_of"))
        age_h = (datetime.now() - as_of_dt).total_seconds() / 3600.0 if as_of_dt else 999.0
        if age_h > 24.0:
            stale_cached_research.append(row["ticker"])
    if stale_cached_research:
        warnings.append(f"24시간 경과 상세 캐시 일부 사용: {', '.join(stale_cached_research[:8])}")
    ai_available = ai_snapshot.get("status") == "완료"
    return {
        "score": score,
        "grade": grade,
        "guidance": guidance,
        "sources": sources,
        "warnings": warnings,
        "blockers": blockers,
        "decision_ready": score >= 65 and not blockers,
        "market_coverage": market_completeness,
        "usable_market_count": usable_market,
        "market_indicator_count": len(market_rows),
        "usable_news_count": usable_news,
        "news_source_coverage": news_source_coverage,
        "research_coverage": average_research_coverage,
        "research_detail": research_rows,
        "ai_optional": {
            "available": ai_available,
            "status": ai_snapshot.get("status", "미연동"),
            "message": "AI는 수집한 원자료를 설명하는 선택 기능이며, 미연동이어도 원자료 품질 점수는 낮아지지 않습니다.",
        },
    }


def build_decision_center(quality: dict[str, Any], market: DirectionResult) -> dict[str, Any]:
    score = safe_float(quality.get("score"))
    blockers = list(quality.get("blockers", []))
    if not quality.get("decision_ready"):
        status = "판단 보류"
        guidance = "새 주문 판단에 사용하지 말고, 데이터 수집 공백을 먼저 해결하세요."
        allowed = ["기존 보유 현황 점검", "공식 원문 확인", "API 연결 및 전체 새로고침"]
    elif score < 80 or market.confidence < 70:
        status = "제한적 사용"
        guidance = "소액·분할 관찰만 검토하고, 종목별 실적과 가격을 원문에서 다시 확인하세요."
        allowed = ["관심종목 압축", "이벤트 전후 변동성 점검", "소규모 분할 접근 검토"]
    else:
        status = "의사결정 보조 사용 가능"
        guidance = "데이터 품질은 양호합니다. 그래도 주문 전 거래소 시세와 공시 원문을 확인하세요."
        allowed = ["섹터 상대강도 비교", "종목별 진입·무효화 조건 검토", "포트폴리오 비중 조정 검토"]
    return {
        "status": status,
        "guidance": guidance,
        "allowed_actions": allowed,
        "blockers": blockers,
        "quality_score": score,
        "market_confidence": market.confidence,
        "market_coverage": market.coverage,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


VALID_DECISION_MODES = {
    "의사결정 보조 사용 가능": "full",
    "제한적 사용": "limited",
}


def apply_decision_gate(result: dict[str, Any]) -> None:
    center = result.setdefault("decision_center", {})
    raw_status = str(center.get("status") or "").strip()
    mode = VALID_DECISION_MODES.get(raw_status, "blocked")
    center["mode"] = mode
    if mode == "blocked":
        center["status"] = "판단 보류" if raw_status in {"", "판단 보류"} else f"판단 보류 ({raw_status})"
        reason = center.get("guidance") or "운용 판단 상태가 확인되지 않아 신규 매수·비중 권고를 중단합니다."
        for row in result.get("sector_analysis", []):
            row["action"] = "판단 보류"
            row["action_reason"] = reason
        for row in result.get("stocks", []):
            row["direction"] = "데이터 확인"
        for rows in result.get("reference_indicators", {}).values():
            for row in rows:
                row["direction"] = "판단 보류"
                row["view"] = "판단 보류"
        desk = result.get("research_desk", {})
        brief = desk.get("brief", {})
        brief["stance"] = "판단 보류"
        brief["summary"] = f"{reason} 현재 표시되는 순위와 점수는 관찰용이며 매수·매도 지시가 아닙니다."
        brief["top_ideas"] = []
        for row in desk.get("equity_research", []):
            row["opinion"] = "판단 보류"
            entry_plan = row.setdefault("entry_plan", {})
            entry_plan["action"] = "신규매수 판단 보류"
            entry_plan["entry"] = reason
    elif mode == "limited":
        lim_guide = center.get("guidance", "일부 원천 지연·누락이 있어 소액 관찰 및 공시 원문 재확인만 허용됩니다.")
        for row in result.get("sector_analysis", []):
            if any(word in str(row.get("action", "")) for word in ["확대", "매수", "우위"]):
                row["action"] = "관찰·소액 점검"
                row["action_reason"] = lim_guide
        desk = result.get("research_desk", {})
        for row in desk.get("equity_research", []):
            if any(word in str(row.get("opinion", "")) for word in ["매수", "보유"]):
                row["opinion"] = "제한적 관찰 후보"
            entry_plan = row.setdefault("entry_plan", {})
            if any(word in str(entry_plan.get("action", "")) for word in ["매수", "진입", "확대"]):
                entry_plan["action"] = "소액 관찰 (원문 확인 필수)"


def build_event_radar(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    deep_lookup = {str(row.get("ticker", "")).upper(): row for row in analysis.get("deep_research", {}).get("items", [])}
    regulatory_lookup = {str(row.get("ticker", "")).upper(): row for row in analysis.get("regulatory_snapshot", {}).get("items", [])}
    routine_dart_patterns = (
        "임원ㆍ주요주주특정증권등소유상황보고서",
        "동일인등출자계열회사와의상품ㆍ용역거래",
        "특수관계인과의내부거래",
        "특수관계인에대한",
        "최대주주등소유주식변동신고서",
    )
    events: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()

    for event in analysis.get("external_snapshot", {}).get("economic_calendar", []):
        event_days = days_until(event.get("date"))
        if event_days is None or event_days < 0:
            continue
        key = ("거시", str(event.get("date", "")), str(event.get("name", "")).strip())
        if key in seen_keys:
            continue
        seen_keys.add(key)
        events.append(
            {
                "date": event.get("date", ""),
                "ticker": "거시",
                "name": event.get("name", "미국 경제지표 발표"),
                "type": "경제지표 발표",
                "urgency": "임박" if event_days <= 3 else "예정",
                "impact": f"{event.get('name', '경제지표')} 발표 — 예상치 대비 실제값과 금리·환율 반응을 확인합니다.",
                "source": event.get("source", "FRED"),
                "url": event.get("source_url", ""),
                "sort_days": event_days,
                "is_future": True,
            }
        )

    for stock in analysis.get("stocks", []):
        ticker = str(stock.get("ticker", "")).upper()
        deep = deep_lookup.get(ticker, {})
        earnings_date = deep.get("earnings_date")
        days = days_until(earnings_date)
        if earnings_date and days is not None and days >= -7:
            is_est = bool(deep.get("earnings_estimated"))
            urgency = "임박" if 0 <= days <= 7 else "예정" if days > 7 else "결과 확인"
            ev_type = "정기 실적 시즌(예정)" if is_est else "실적 발표"
            key = (ticker, str(earnings_date), ev_type)
            if key not in seen_keys:
                seen_keys.add(key)
                events.append(
                    {
                        "date": earnings_date,
                        "ticker": ticker,
                        "name": stock.get("name", ticker),
                        "type": ev_type,
                        "urgency": urgency,
                        "impact": "분기 매출·영업이익률과 다음 분기 가이던스(전망치) 상향 여부를 확인합니다.",
                        "source": "K-IFRS 정기보고 일정" if is_est else (deep.get("price_source") or "시세 데이터"),
                        "url": "",
                        "sort_days": days,
                        "is_future": days >= 0,
                    }
                )
        kept_filings = 0
        routine_kept = False
        raw_filings = list(regulatory_lookup.get(ticker, {}).get("events", []))
        raw_filings.sort(
            key=lambda ev: (
                any(pat in " ".join(str(ev.get("title", "")).split()) for pat in routine_dart_patterns),
                "" if not ev.get("date") else f"-{ev.get('date')}",
            )
        )
        for event in raw_filings:
            title_clean = " ".join(str(event.get("title", "")).split())
            is_routine = any(pat in title_clean for pat in routine_dart_patterns)
            if is_routine and routine_kept:
                continue
            dedup_key = (ticker, title_clean, "")
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            if is_routine:
                routine_kept = True
            event_days = days_until(event.get("date"))
            events.append(
                {
                    "date": event.get("date", ""),
                    "ticker": ticker,
                    "name": stock.get("name", ticker),
                    "type": event.get("type", "공시"),
                    "urgency": "주요 공시" if not is_routine else "일반 지분·내부거래 공시",
                    "impact": title_clean or "원문 공시 내용을 확인합니다.",
                    "source": event.get("source") or regulatory_lookup.get(ticker, {}).get("source", "공시 원문"),
                    "url": event.get("url", ""),
                    "sort_days": event_days if event_days is not None else -999,
                    "is_future": bool(event_days is not None and event_days >= 0),
                }
            )
            kept_filings += 1
            if kept_filings >= 2:
                break

    # Upcoming events first (nearest D-Day first), followed by recent material filings (most recent first)
    future_events = sorted([e for e in events if e.get("is_future")], key=lambda r: r.get("sort_days", 999))
    past_events = sorted([e for e in events if not e.get("is_future")], key=lambda r: r.get("date", ""), reverse=True)
    return (future_events + past_events)[:20]


def _return_series(history: list[dict[str, Any]]) -> dict[str, float]:
    rows = sorted(
        [(str(row.get("date", "")), safe_float(row.get("close"))) for row in history if row.get("date") and safe_float(row.get("close")) > 0],
        key=lambda item: item[0],
    )
    return {
        rows[index][0]: rows[index][1] / rows[index - 1][1] - 1
        for index in range(1, len(rows))
        if rows[index - 1][1] > 0
    }


def _correlation(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 20:
        return None
    mean_left = sum(left) / len(left)
    mean_right = sum(right) / len(right)
    covariance = sum((a - mean_left) * (b - mean_right) for a, b in zip(left, right))
    variance_left = sum((a - mean_left) ** 2 for a in left)
    variance_right = sum((b - mean_right) ** 2 for b in right)
    denominator = math.sqrt(variance_left * variance_right)
    return covariance / denominator if denominator else None


def build_historical_portfolio_risk(
    holdings: list[dict[str, Any]],
    deep_lookup: dict[str, dict[str, Any]],
    total_value: float,
    fx_returns: dict[str, float] | None = None,
) -> dict[str, Any]:
    series: dict[str, dict[str, float]] = {}
    raw_weights: dict[str, float] = {}
    covered_value = 0.0
    has_usd_holding = False
    fx_applied = False
    for holding in holdings:
        ticker = str(holding.get("ticker", "")).upper()
        h_val = safe_float(holding.get("value"))
        if h_val <= 0 or not ticker:
            continue
        currency = str(holding.get("currency") or ("KRW" if ticker.endswith((".KS", ".KQ")) else "USD")).upper()
        if currency == "USD":
            has_usd_holding = True
        if ticker not in series:
            history = (deep_lookup.get(ticker, {}).get("technicals") or {}).get("price_history") or []
            returns = _return_series(history)
            if len(returns) >= 40:
                if currency == "USD" and fx_returns:
                    returns = {
                        dt: (1.0 + r_val) * (1.0 + fx_returns.get(dt, 0.0)) - 1.0
                        for dt, r_val in returns.items()
                    }
                    fx_applied = True
                series[ticker] = returns
        if ticker in series:
            raw_weights[ticker] = raw_weights.get(ticker, 0.0) + h_val
            covered_value += h_val
    coverage = round(covered_value / total_value * 100, 1) if total_value else 0.0
    if not series or coverage < 60:
        return {
            "status": "계산 보류",
            "direction": "가격 이력 확보 후 판단",
            "message": "보유 종목을 저장하고 전체 새로고침을 실행하면 1년 가격 이력으로 위험을 계산합니다.",
            "coverage": coverage,
            "days": 0,
        }
    common_dates = sorted(set.intersection(*(set(values) for values in series.values())))
    if len(common_dates) < 40:
        return {
            "status": "계산 보류", "direction": "공통 거래일 부족", "coverage": coverage,
            "days": len(common_dates), "message": "종목 간 공통 가격 이력이 40거래일보다 적습니다.",
        }
    weight_total = sum(raw_weights.values())
    weights = {ticker: value / weight_total for ticker, value in raw_weights.items()} if weight_total else {}
    portfolio_returns = [sum(weights[ticker] * values[date] for ticker, values in series.items()) for date in common_dates]
    mean = sum(portfolio_returns) / len(portfolio_returns)
    variance = sum((value - mean) ** 2 for value in portfolio_returns) / max(1, len(portfolio_returns) - 1)
    volatility = math.sqrt(variance) * math.sqrt(252) * 100
    ordered = sorted(portfolio_returns)
    cutoff_index = max(0, int(len(ordered) * 0.05) - 1)
    cutoff = ordered[cutoff_index]
    tail = [value for value in ordered if value <= cutoff]
    var95 = max(0.0, -cutoff * 100)
    cvar95 = max(0.0, -(sum(tail) / len(tail)) * 100) if tail else var95
    wealth = 1.0
    peak = 1.0
    max_drawdown = 0.0
    for value in portfolio_returns:
        wealth *= 1 + value
        peak = max(peak, wealth)
        max_drawdown = min(max_drawdown, wealth / peak - 1)
    highest_pair: dict[str, Any] | None = None
    tickers = list(series)
    for left_index, left_ticker in enumerate(tickers):
        for right_ticker in tickers[left_index + 1:]:
            pair_dates = sorted(set(series[left_ticker]) & set(series[right_ticker]))
            correlation = _correlation(
                [series[left_ticker][date] for date in pair_dates],
                [series[right_ticker][date] for date in pair_dates],
            )
            if correlation is not None and (highest_pair is None or correlation > highest_pair["correlation"]):
                highest_pair = {"pair": f"{left_ticker} · {right_ticker}", "correlation": round(correlation, 2)}
    burdens = []
    for ticker, values in series.items():
        asset_values = list(values.values())
        asset_mean = sum(asset_values) / len(asset_values)
        asset_variance = sum((value - asset_mean) ** 2 for value in asset_values) / max(1, len(asset_values) - 1)
        burdens.append({"ticker": ticker, "raw": weights[ticker] * math.sqrt(asset_variance), "weight": round(weights[ticker] * 100, 1)})
    burden_total = sum(row["raw"] for row in burdens)
    for row in burdens:
        row["risk_share"] = round(row.pop("raw") / burden_total * 100, 1) if burden_total else 0
    burdens.sort(key=lambda row: row["risk_share"], reverse=True)
    if volatility >= 30 or var95 >= 2.5 or -max_drawdown * 100 >= 25:
        status, direction = "위험 높음", "신규 진입 축소·현금/헤지 비중 점검"
    elif volatility >= 20 or var95 >= 1.6 or -max_drawdown * 100 >= 15:
        status, direction = "주의", "분할 진입·손실예산 축소"
    else:
        status, direction = "관리 가능", "목표 비중 유지·정기 재조정"
    fx_note = (
        " (달러 보유분 일별 환율 변동 반영)"
        if fx_applied
        else (" (종목 원통화 일별 수익률 기준, 일별 환율 변동 별도)" if has_usd_holding else "")
    )
    cov_note = f" · 분석 커버리지 {coverage:.1f}% 자산 기준" if coverage < 99.9 else ""
    return {
        "status": status,
        "direction": direction,
        "message": f"과거 1년 공통 거래일({len(common_dates)}일) 수익률과 현재 비중을 고정한 위험 추정치입니다{fx_note}{cov_note}. 미래 손실 상한이 아닙니다.",
        "coverage": coverage,
        "covered_value": round(covered_value, 0),
        "days": len(common_dates),
        "annualized_volatility": round(volatility, 1),
        "var_95": round(var95, 2),
        "cvar_95": round(cvar95, 2),
        "max_drawdown": round(max_drawdown * 100, 1),
        "var_amount": round(covered_value * var95 / 100, 0),
        "portfolio_scaled_var_amount": round(total_value * var95 / 100, 0),
        "fx_adjusted": fx_applied,
        "highest_correlation": highest_pair,
        "risk_burdens": burdens[:5],
        "as_of": common_dates[-1],
    }


def build_advanced_portfolio_manager(
    portfolio: dict[str, Any],
    sectors: list[dict[str, Any]],
    market_regime: dict[str, Any],
    deep_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sector_scores = {row.get("name"): safe_float(row.get("absolute_score", row.get("score"))) for row in sectors}
    holdings = portfolio.get("holdings", [])
    weighted = 0.0
    total_value = safe_float(portfolio.get("total_value"))
    deep_lookup = {str(row.get("ticker", "")).upper(): row for row in (deep_snapshot or {}).get("items", [])}
    agg_by_ticker: dict[str, dict[str, Any]] = {}
    for row in holdings:
        value = safe_float(row.get("value"))
        weighted += value * sector_scores.get(row.get("sector"), 50)
        t_key = str(row.get("ticker") or "").upper()
        if t_key not in agg_by_ticker:
            agg_by_ticker[t_key] = {"ticker": row.get("ticker", ""), "name": row.get("name", ""), "value": 0.0}
        agg_by_ticker[t_key]["value"] += value
    position_weights = [
        {
            "ticker": item["ticker"],
            "name": item["name"],
            "weight": round(item["value"] / total_value * 100, 1) if total_value else 0,
        }
        for item in agg_by_ticker.values()
    ]
    portfolio_score = round(weighted / total_value, 1) if total_value else 0
    position_weights.sort(key=lambda row: row["weight"], reverse=True)
    concentration_hhi = round(sum((row["weight"] / 100) ** 2 for row in position_weights) * 100, 1)
    effective_count = round(100 / concentration_hhi, 1) if concentration_hhi else 0
    weighted_beta = 0.0
    beta_coverage = 0.0
    for row in holdings:
        weight = safe_float(row.get("value")) / total_value if total_value else 0
        beta = (deep_lookup.get(str(row.get("ticker", "")).upper(), {}) or {}).get("beta")
        if beta is not None:
            weighted_beta += weight * safe_float(beta)
            beta_coverage += weight
    normalized_beta = round(weighted_beta / beta_coverage, 2) if beta_coverage else None
    equity_shock = round(-10 * normalized_beta, 1) if normalized_beta is not None else None
    stress = [
        {
            "name": "원화 5% 추가 약세",
            "impact": "달러 자산의 원화 환산가치는 방어되지만 내수·수입원가 기업의 이익률은 압박받을 수 있습니다.",
            "estimate": "통화별 매출 비중 데이터가 없어 방향성 점검만 제공합니다.",
        },
        {
            "name": "미국 10년물 금리 재상승",
            "impact": "고PER 성장주 밸류에이션 부담, 현금흐름이 확실한 가치주·금융주 상대 방어",
            "estimate": "빅테크·반도체·플랫폼 합산 비중이 높다면 손실폭이 커질 수 있습니다.",
        },
        {
            "name": "주식시장 10% 조정",
            "impact": "보유 종목 베타를 이용한 1차 민감도 추정입니다.",
            "estimate": f"예상 포트폴리오 영향 {equity_shock}%" if equity_shock is not None else "베타 데이터 부족으로 수치 추정 불가",
        },
    ]
    actions = list(portfolio.get("alerts", []))
    if total_value:
        if position_weights and position_weights[0]["weight"] > 25:
            actions.append(f"단일 종목 {position_weights[0]['ticker']} 비중이 {position_weights[0]['weight']}%입니다. 25% 이하 분산을 우선 점검하세요.")
        for row in portfolio.get("by_sector", []):
            if safe_float(row.get("weight")) > 35:
                actions.append(f"{row.get('name')} 섹터 비중이 {row.get('weight')}%로 높습니다. 상관관계가 낮은 자산과 현금 비중을 검토하세요.")
        for row in portfolio.get("by_currency", []):
            if safe_float(row.get("weight")) > 75:
                actions.append(f"{row.get('name')} 통화 비중이 {row.get('weight')}%입니다. 환율 변동이 전체 수익률을 좌우할 수 있습니다.")
        if portfolio_score >= 65:
            actions.append("포트폴리오 섹터 품질은 양호하나 주도 섹터 쏠림은 점검하세요.")
        elif portfolio_score >= 45:
            actions.append("포트폴리오가 시장 평균권입니다. 신규 매수는 상위 섹터 대장주로 압축하는 편이 좋습니다.")
        else:
            actions.append("포트폴리오 섹터 매력도가 낮습니다. 약한 섹터 비중을 줄이고 현금/상대 우위 섹터로 재배치하세요.")
    return {
        "score": portfolio_score,
        "actions": actions,
        "stress": stress,
        "concentration": {
            "largest_positions": position_weights[:5],
            "hhi": concentration_hhi,
            "effective_count": effective_count,
            "weighted_beta": normalized_beta,
            "beta_coverage": round(beta_coverage * 100, 1),
        },
        "historical_risk": build_historical_portfolio_risk(holdings, deep_lookup, total_value),
        "macro_notes": [
            f"원/달러: {regime_item_value(market_regime, 'USD/KRW')} KRW",
            f"미 10년물 점수: {regime_item_score(market_regime, 'US 10Y Yield')}",
            f"비트코인 위험선호 점수: {regime_item_score(market_regime, 'Bitcoin 200D Trend')}",
        ],
    }


def build_journal_coach(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {
            "summary": "매매일지를 10건 이상 쌓으면 반복 실수, 성과가 좋은 전략, 손절 규칙 준수 여부를 자동 분석합니다.",
            "stats": [],
            "coaching": ["진입 이유, 손절가, 목표가, 감정 상태를 빠짐없이 기록하세요."],
        }
    total = len(rows)
    plan_miss = sum(1 for row in rows if "미준수" in str(row.get("plan_followed", "")))
    no_stop = sum(1 for row in rows if not str(row.get("stop_loss", "")).strip())
    no_reason = sum(1 for row in rows if not str(row.get("reason", "")).strip())
    strategies: dict[str, int] = {}
    for row in rows:
        key = str(row.get("strategy") or "미기재")
        strategies[key] = strategies.get(key, 0) + 1
    top_strategy = max(strategies.items(), key=lambda item: item[1])[0] if strategies else "미기재"
    coaching = []
    if plan_miss / total >= 0.25:
        coaching.append("계획 미준수 비율이 높습니다. 진입 전 손절가와 비중을 먼저 확정하세요.")
    if no_stop / total >= 0.35:
        coaching.append("손절가 미기재 거래가 많습니다. 모든 신규 진입에 무효화 가격을 기록하세요.")
    if no_reason / total >= 0.25:
        coaching.append("진입/청산 이유가 부족합니다. 뉴스 추격인지, 실적 기반인지, 수급 기반인지 구분하세요.")
    if not coaching:
        coaching.append("기록 습관은 양호합니다. 다음 단계는 전략별 승률과 평균 손익률 비교입니다.")
    return {
        "summary": f"총 {total}건의 매매일지를 분석했습니다. 가장 많이 사용한 전략은 '{top_strategy}'입니다.",
        "stats": [
            f"계획 미준수: {plan_miss}건",
            f"손절가 미기재: {no_stop}건",
            f"진입/청산 이유 미기재: {no_reason}건",
        ],
        "coaching": coaching,
    }


def build_research_desk(analysis: dict[str, Any]) -> dict[str, Any]:
    portfolio = analysis.get("portfolio_analysis", {})
    return {
        "brief": build_ai_research_brief(analysis),
        "equity_research": build_equity_research(
            analysis.get("stocks", []),
            analysis.get("sector_analysis", []),
            analysis.get("daily_digest", {}),
            analysis["market"],
            analysis.get("deep_research", {}),
            analysis.get("regulatory_snapshot", {}),
        ),
        "portfolio_manager": build_advanced_portfolio_manager(
            portfolio,
            analysis.get("sector_analysis", []),
            analysis.get("market_regime", {}),
            analysis.get("deep_research", {}),
        ),
        "journal_coach": build_journal_coach(analysis.get("trade_journal", [])),
        "event_radar": build_event_radar(analysis),
        "data_quality": build_data_quality(analysis),
    }


def load_history() -> list[dict[str, Any]]:
    return load_json(HISTORY_PATH, [])


def load_external_snapshot() -> dict[str, Any]:
    return load_json(
        EXTERNAL_SNAPSHOT_PATH,
        {
            "generated_at": None,
            "status": k("\\uc544\\uc9c1 \\uac31\\uc2e0 \\uc804"),
            "items": [],
            "errors": [],
        },
    )


def load_deep_research_snapshot() -> dict[str, Any]:
    return load_json(DEEP_RESEARCH_PATH, {"generated_at": None, "items": [], "errors": []})


def load_regulatory_snapshot() -> dict[str, Any]:
    return load_json(
        REGULATORY_SNAPSHOT_PATH,
        {"generated_at": None, "items": [], "errors": [], "coverage": {"requested": 0, "collected": 0}},
    )


def load_ai_analysis_snapshot() -> dict[str, Any]:
    return load_json(
        AI_ANALYSIS_PATH,
        {"generated_at": None, "model": "", "status": "아직 분석 전", "analysis": {}, "usage": {}, "error": ""},
    )


def load_refresh_status() -> dict[str, Any]:
    return load_json(
        REFRESH_STATUS_PATH,
        {
            "status": k("\\uc544\\uc9c1 \\uc0c8\\ub85c\\uace0\\uce68 \\uc804"),
            "started_at": None,
            "finished_at": None,
            "steps": [],
            "errors": [],
        },
    )


def save_history_snapshot(analysis: dict[str, Any]) -> None:
    import os as _os

    history = load_history()
    now_dt = datetime.now().astimezone()
    today = now_dt.strftime("%Y-%m-%d")
    row = {
        "date": today,
        "updated_at": now_dt.isoformat(timespec="seconds"),
        "market_score": analysis["market"].score,
        "market_label": analysis["market"].label,
        "top_stock": analysis["stocks"][0]["ticker"] if analysis["stocks"] else "",
        "top_stock_score": analysis["stocks"][0]["score"] if analysis["stocks"] else 0,
        "alert_count": len(analysis.get("risk_alerts", [])),
        "data_quality": analysis.get("decision_center", {}).get("quality_score", 0),
        "market_coverage": analysis.get("market", DirectionResult("", 0, "")).coverage,
        "decision_status": analysis.get("decision_center", {}).get("status", "미평가"),
        "portfolio_value": 0.0,
        "portfolio_base_currency": "KRW",
    }
    history = [item for item in history if item.get("date") != today]
    history.append(row)
    save_json(HISTORY_PATH, history[-365:])


def analyze(data: dict[str, Any], config: dict[str, Any], persist_history: bool = False) -> dict[str, Any]:
    equity_weights = config["weights"]["equity"]
    thresholds = config["thresholds"]
    data = {
        **data,
        "stocks": load_watchlist(data),
        "market_regime": annotate_market_regime(data.get("market_regime", {})),
    }
    market = market_score(data, config["weights"]["market"])

    stocks = []
    for row in data["stocks"]:
        score = weighted_score(row, equity_weights)
        stocks.append(
            {
                **row,
                "score": round(score, 1),
                "direction": classify(score, thresholds),
                "explanation": explain_stock(row),
            }
        )

    stocks.sort(key=lambda item: item["score"], reverse=True)
    result = {
        "as_of": data["as_of"],
        "market": market,
        "stocks": stocks,
        "market_regime": data["market_regime"],
        "daily_digest": load_daily_digest(),
        "history": load_history(),
        "external_snapshot": load_external_snapshot(),
        "deep_research": load_deep_research_snapshot(),
        "regulatory_snapshot": load_regulatory_snapshot(),
        "ai_analysis": load_ai_analysis_snapshot(),
        "refresh_status": load_refresh_status(),
        "settings": public_settings(),
        "api_key_status": api_key_status(),
        "scheduler_status": load_scheduler_status(),
        "trade_journal": load_journal(),
        "screener": load_screener_snapshot(),
    }
    from stock_screener import reconcile_screener_with_sectors

    result["sector_analysis"] = build_sector_analysis(result["daily_digest"], result)
    result["screener"] = reconcile_screener_with_sectors(result.get("screener"), result["sector_analysis"])
    result["risk_alerts"] = build_risk_alerts(result)
    result["reference_indicators"] = build_reference_indicators(result)
    result["portfolio_analysis"] = build_portfolio_analysis(result.get("market_regime", {}))
    quality = build_data_quality(result)
    result["decision_center"] = build_decision_center(quality, market)
    result["research_desk"] = build_research_desk(result)
    result["research_desk"]["data_quality"] = quality

    # Sync legacy watchlist stock rows with live fundamental/regulatory/technical equity_research scores
    eq_by_ticker = {
        str(row.get("ticker", "")).upper(): row
        for row in result["research_desk"].get("equity_research", [])
    }
    synced_any = False
    for stock in result["stocks"]:
        eq_row = eq_by_ticker.get(str(stock.get("ticker", "")).upper())
        if not eq_row or not (eq_row.get("deep_data") or eq_row.get("regulatory_data")):
            continue
        comp_map = {str(c.get("name")): safe_float(c.get("score")) for c in eq_row.get("components", [])}
        tech = (eq_row.get("deep_data") or {}).get("technicals") or {}
        vol_20d = safe_float(tech.get("volatility_20d")) or 28.0
        vol_safety = clamp_score(84.0 - max(0.0, vol_20d - 16.0) * 1.15)
        fin_safety = comp_map.get("재무 건전성", safe_float(stock.get("risk", 55)))
        live_val = round(comp_map.get("밸류에이션", safe_float(stock.get("valuation", 55))), 1)
        live_qual = round(comp_map.get("사업 품질", safe_float(stock.get("quality", 55))), 1)
        live_trend = round(comp_map.get("가격 추세", safe_float(stock.get("trend", 55))), 1)
        live_risk = round(clamp_score(fin_safety * 0.65 + vol_safety * 0.35), 1)
        stock.update(
            {
                "valuation": live_val,
                "quality": live_qual,
                "trend": live_trend,
                "risk": live_risk,
                "score": round(safe_float(eq_row.get("score", stock["score"])), 1),
                "direction": str(eq_row.get("opinion") or stock["direction"]),
            }
        )
        stock["explanation"] = explain_stock(stock)
        eq_row.update({"valuation": live_val, "quality": live_qual, "trend": live_trend, "risk": live_risk})
        synced_any = True
    if synced_any:
        result["stocks"].sort(key=lambda item: item["score"], reverse=True)
        result["risk_alerts"] = build_risk_alerts(result)
        result["reference_indicators"] = build_reference_indicators(result)

    apply_decision_gate(result)
    result["forecast"] = build_forecast_report(result)
    result["backtest"] = load_backtest_report()
    result["news_synthesis"] = build_thematic_news_synthesis(result.get("daily_digest", {}), result.get("ai_analysis", {}))
    stock_outlooks = result["forecast"].get("stock_outlooks", {})
    for row in result["research_desk"].get("equity_research", []):
        outlook = stock_outlooks.get(row.get("ticker", ""))
        if outlook:
            row["thesis"] = outlook["plain_meaning"]
            row["outlook"] = outlook
    if persist_history:
        save_history_snapshot(result)
        result["history"] = load_history()
    return result


PUBLIC_TOP_LEVEL_KEYS = (
    "as_of",
    "market",
    "stocks",
    "market_regime",
    "daily_digest",
    "external_snapshot",
    "deep_research",
    "regulatory_snapshot",
    "ai_analysis",
    "screener",
    "sector_analysis",
    "risk_alerts",
    "reference_indicators",
    "decision_center",
    "forecast",
    "backtest",
    "news_synthesis",
)

PUBLIC_DESK_KEYS = (
    "brief",
    "equity_research",
    "event_radar",
    "data_quality",
)

PUBLIC_HISTORY_KEYS = (
    "date",
    "updated_at",
    "market_score",
    "market_label",
    "top_stock",
    "top_stock_score",
    "alert_count",
    "data_quality",
    "market_coverage",
    "decision_status",
)


def sanitize_analysis_for_public(analysis: dict[str, Any]) -> dict[str, Any]:
    """
    Build a strict public allowlist object from scratch (never shallow-cloning `analysis`,
    `research_desk`, or `history` dicts) so unknown or personal account/portfolio/journal
    fields are omitted by default in every public cloud & read-only HTML export.
    """
    raw_desk = analysis.get("research_desk") if isinstance(analysis.get("research_desk"), dict) else {}
    desk: dict[str, Any] = {k: raw_desk[k] for k in PUBLIC_DESK_KEYS if k in raw_desk}
    desk["portfolio_manager"] = {
        "score": 0,
        "actions": [],
        "stress": [],
        "concentration": {
            "largest_positions": [],
            "hhi": 0,
            "effective_count": 0,
            "weighted_beta": None,
            "beta_coverage": 0,
        },
        "historical_risk": {
            "status": "비공개",
            "direction": "PC 개인 서버 전용",
            "message": "개인 보유 잔고 및 계좌 위험 지표는 공개 웹페이지에 포함되지 않습니다.",
            "coverage": 0,
            "days": 0,
        },
        "macro_notes": [],
    }
    desk["journal_coach"] = {
        "summary": "개인 매매일지 및 복기 통계는 PC 개인 서버에서만 열람·작성할 수 있습니다.",
        "stats": [],
        "coaching": [],
    }
    clean_history = [
        {
            **{hk: row.get(hk) for hk in PUBLIC_HISTORY_KEYS if hk in row},
            "portfolio_value": 0.0,
            "portfolio_base_currency": "KRW",
        }
        for row in (analysis.get("history") or [])
        if isinstance(row, dict)
    ]
    raw_refresh = analysis.get("refresh_status") if isinstance(analysis.get("refresh_status"), dict) else {}
    clean_public: dict[str, Any] = {k: analysis.get(k) for k in PUBLIC_TOP_LEVEL_KEYS if k in analysis}
    clean_public.update(
        {
            "research_desk": desk,
            "history": clean_history,
            "refresh_status": {
                "status": "공개 스냅샷",
                "progress": 100,
                "started_at": raw_refresh.get("started_at"),
                "finished_at": raw_refresh.get("finished_at"),
                "steps": [],
                "errors": [],
            },
            "portfolio_analysis": {
                "public_redacted": True,
                "holdings": [],
                "total_value": 0,
                "total_cost": 0,
                "unrealized_pnl": 0,
                "return_pct": 0,
                "base_currency": "KRW",
                "fx_rates": {},
                "fx_complete": True,
                "by_market": [],
                "by_sector": [],
                "by_currency": [],
                "alerts": ["개인 보유 포트폴리오 및 실계좌 잔고는 공개 페이지에서 자동 비공개 격리됩니다."],
                "account_cash": {
                    "account_masked": "",
                    "cash_krw": 0,
                    "cash_usd": 0,
                    "total_cash_krw": 0,
                    "total_assets_krw": 0,
                    "cash_weight_pct": 0,
                    "has_kis_cash": False,
                    "fetched_at": None,
                },
            },
            "trade_journal": [],
            "api_key_status": {},
            "settings": {},
            "scheduler_status": {},
        }
    )
    return clean_public


def load_analysis(persist_history: bool = False) -> dict[str, Any]:
    return analyze(load_json(BASE_DIR / "sample_data.json"), load_json(BASE_DIR / "config.json"), persist_history)
