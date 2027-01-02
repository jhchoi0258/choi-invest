from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

from app_settings import get_api_key


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SCREENER_PATH = DATA_DIR / "screener_snapshot.json"

# 36 Representative Liquid Sector Leaders (18 Korea + 18 US) spanning all 10 major investment sectors
DISCOVERY_UNIVERSE: list[dict[str, str]] = [
    # Korea Leaders (18)
    {"ticker": "005930.KS", "name": "삼성전자", "market": "Korea", "sector": "AI/반도체", "theme": "메모리·파운드리 대표"},
    {"ticker": "000660.KS", "name": "SK하이닉스", "market": "Korea", "sector": "AI/반도체", "theme": "AI HBM 메모리 선두"},
    {"ticker": "042700.KS", "name": "한미반도체", "market": "Korea", "sector": "AI/반도체", "theme": "HBM TC본더 핵심장비"},
    {"ticker": "267260.KS", "name": "HD현대일렉트릭", "market": "Korea", "sector": "전력/인프라", "theme": "북미 AI 데이터센터 변압기"},
    {"ticker": "012450.KS", "name": "한화에어로스페이스", "market": "Korea", "sector": "방산/우주", "theme": "글로벌 방산 수출 대장"},
    {"ticker": "064350.KS", "name": "현대로템", "market": "Korea", "sector": "방산/우주", "theme": "방산 K2전차·철도 수출 호조"},
    {"ticker": "009540.KS", "name": "HD한국조선해양", "market": "Korea", "sector": "산업재/인프라", "theme": "LNG·친환경 선박 수주 호황"},
    {"ticker": "005380.KS", "name": "현대차", "market": "Korea", "sector": "자동차/모빌리티", "theme": "하이브리드·수출·주주환원"},
    {"ticker": "000270.KS", "name": "기아", "market": "Korea", "sector": "자동차/모빌리티", "theme": "고수익 북미 SUV·저PER"},
    {"ticker": "105560.KS", "name": "KB금융", "market": "Korea", "sector": "금융/자본시장", "theme": "밸류업 자사주 소각·배당 선두"},
    {"ticker": "055550.KS", "name": "신한지주", "market": "Korea", "sector": "금융/자본시장", "theme": "저PBR 주주환원·배당 확대"},
    {"ticker": "207940.KS", "name": "삼성바이오로직스", "market": "Korea", "sector": "바이오/헬스케어", "theme": "글로벌 CDMO 수주 성장"},
    {"ticker": "068270.KS", "name": "셀트리온", "market": "Korea", "sector": "바이오/헬스케어", "theme": "글로벌 바이오시밀러·신약 확대"},
    {"ticker": "035420.KS", "name": "네이버", "market": "Korea", "sector": "플랫폼/콘텐츠", "theme": "국내 검색·커머스·AI 플랫폼"},
    {"ticker": "259960.KS", "name": "크래프톤", "market": "Korea", "sector": "플랫폼/콘텐츠", "theme": "글로벌 게임 IP·고마진 현금창출"},
    {"ticker": "373220.KS", "name": "LG에너지솔루션", "market": "Korea", "sector": "2차전지/전력", "theme": "북미 ESS·배터리 공급망"},
    {"ticker": "005490.KS", "name": "POSCO홀딩스", "market": "Korea", "sector": "에너지/소재", "theme": "철강 본업·리튬/소재 밸류체인"},
    {"ticker": "003230.KS", "name": "삼양식품", "market": "Korea", "sector": "소비/필수소비", "theme": "K-푸드 글로벌 수출 고성장"},
    # US Leaders (18)
    {"ticker": "NVDA", "name": "엔비디아 (NVIDIA)", "market": "US", "sector": "AI/반도체", "theme": "AI 가속기 독점 생태계"},
    {"ticker": "AVGO", "name": "브로드컴 (Broadcom)", "market": "US", "sector": "AI/반도체", "theme": "맞춤형 AI ASIC·네트워크"},
    {"ticker": "TSM", "name": "TSMC", "market": "US", "sector": "AI/반도체", "theme": "글로벌 초미세 AI 파운드리 독점"},
    {"ticker": "AMD", "name": "AMD", "market": "US", "sector": "AI/반도체", "theme": "데이터센터 GPU·서버 CPU 확장"},
    {"ticker": "MSFT", "name": "마이크로소프트", "market": "US", "sector": "빅테크/클라우드", "theme": "Azure 클라우드·기업용 AI"},
    {"ticker": "GOOGL", "name": "알파벳 (구글)", "market": "US", "sector": "빅테크/클라우드", "theme": "검색 현금흐름·Gemini·클라우드"},
    {"ticker": "AMZN", "name": "아마존 (Amazon)", "market": "US", "sector": "빅테크/클라우드", "theme": "AWS 마진 확대·물류 자동화"},
    {"ticker": "META", "name": "메타 (Meta)", "market": "US", "sector": "빅테크/클라우드", "theme": "AI 광고 효율 극대화"},
    {"ticker": "AAPL", "name": "애플 (Apple)", "market": "US", "sector": "빅테크/클라우드", "theme": "온디바이스 AI 생태계·자사주"},
    {"ticker": "NFLX", "name": "넷플릭스 (Netflix)", "market": "US", "sector": "플랫폼/콘텐츠", "theme": "글로벌 스트리밍·광고요금제 독주"},
    {"ticker": "ETN", "name": "이튼 (Eaton)", "market": "US", "sector": "전력/인프라", "theme": "미국 데이터센터 전력망 핵심"},
    {"ticker": "ANET", "name": "아리스타 네트웍스", "market": "US", "sector": "전력/인프라", "theme": "AI 데이터센터 초고속 스위치"},
    {"ticker": "LLY", "name": "일라이 릴리", "market": "US", "sector": "바이오/헬스케어", "theme": "비만·대사질환 신약 초고성장"},
    {"ticker": "JPM", "name": "JP모건 체이스", "market": "US", "sector": "금융/자본시장", "theme": "미국 최대 은행·고금리 수혜"},
    {"ticker": "LMT", "name": "록히드마틴", "market": "US", "sector": "방산/우주", "theme": "미국 방산·항공우주 핵심 수주"},
    {"ticker": "XOM", "name": "엑슨모빌 (Exxon)", "market": "US", "sector": "에너지/소재", "theme": "북미 메이저 에너지·고배당 현금흐름"},
    {"ticker": "COST", "name": "코스트코 (Costco)", "market": "US", "sector": "소비/필수소비", "theme": "북미 멤버십 유통·방어 성장주"},
    {"ticker": "COIN", "name": "코인베이스 (Coinbase)", "market": "US", "sector": "디지털자산/핀테크", "theme": "글로벌 디지털자산·스테이블코인 거래"},
]


# Bidirectional mapping between Screener discovery categories and 10 Engine SECTOR_DEFINITIONS
SCREENER_SECTOR_ALIASES: dict[str, tuple[str, ...]] = {
    "AI/반도체": ("반도체/AI",),
    "빅테크/클라우드": ("빅테크/클라우드",),
    "플랫폼/콘텐츠": ("플랫폼/인터넷",),
    "방산/우주": ("방산/우주",),
    "자동차/모빌리티": ("자동차/2차전지",),
    "2차전지/전력": ("자동차/2차전지",),
    "금융/자본시장": ("금융",),
    "바이오/헬스케어": ("헬스케어/바이오",),
    "전력/인프라": ("반도체/AI", "에너지/원자재"),
    "산업재/인프라": ("방산/우주", "에너지/원자재"),
    "에너지/소재": ("에너지/원자재",),
    "소비/필수소비": ("소비/유통",),
    "디지털자산/핀테크": ("코인/블록체인", "금융"),
}


def _resolve_sector_score(sector_label: str, sector_scores: dict[str, float], default: float = 52.0) -> float:
    if sector_label in sector_scores:
        return float(sector_scores[sector_label])
    targets = SCREENER_SECTOR_ALIASES.get(sector_label, ())
    matched = [float(sector_scores[t]) for t in targets if t in sector_scores]
    return round(sum(matched) / len(matched), 1) if matched else default


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _compute_rsi14(closes: list[float]) -> float | None:
    if len(closes) < 15:
        return None
    gains, losses = 0.0, 0.0
    for i in range(-14, 0):
        diff = closes[i] - closes[i - 1]
        if diff > 0:
            gains += diff
        elif diff < 0:
            losses -= diff
    if gains == 0.0 and losses == 0.0:
        return 50.0
    if losses == 0.0:
        return 100.0
    if gains == 0.0:
        return 0.0
    rs = (gains / 14.0) / (losses / 14.0)
    return round(100.0 - (100.0 / (1.0 + rs)), 1)


def _classify_screener_signal(
    *,
    discovery_score: float,
    supply_score: float,
    val_score: float,
    dist_200: float,
    ret_1m: float,
    rsi14: float | None,
    is_overheated: bool,
    is_truly_undervalued: bool,
    has_inst_flow: bool,
    major_20d_eok: float | None,
    major_5d_eok: float | None,
) -> tuple[str, str]:
    net_20d_pos = (major_20d_eok is not None and major_20d_eok > 0)
    net_5d_pos = (major_5d_eok is not None and major_5d_eok > 0)
    if is_overheated:
        return "⚡ 단기 과열 · 눌림 대기", "caution"
    if discovery_score >= 58.0 and supply_score >= 55.5 and dist_200 >= -2.0:
        if has_inst_flow:
            if net_20d_pos or net_5d_pos:
                return "🔥 수급·추세 동반 주도주", "positive"
            return "🔥 상승 추세 주도주", "positive"
        return "🔥 거래활력·추세 주도주", "positive"
    if is_truly_undervalued and val_score >= 62.0 and supply_score >= 53.5:
        if has_inst_flow:
            if net_20d_pos:
                return "💎 저평가·수급 유입 포착", "positive"
            if net_5d_pos:
                return "💎 저평가·단기 수급 전환 탐색", "positive"
            return "💎 저평가·바닥 다지기", "caution"
        return "💎 저평가·거래활력 회복", "positive"
    if discovery_score >= 54.0 and (supply_score >= 54.0 or ret_1m >= 2.0):
        if has_inst_flow and (net_20d_pos or net_5d_pos):
            return "📈 추세 회복·수급 유입", "positive"
        if has_inst_flow:
            return "📈 추세 회복 탐색", "positive"
        return "📈 추세 회복·거래량 동반", "positive"
    if is_truly_undervalued and val_score >= 62.0 and dist_200 >= -8.0:
        return "💎 저평가·바닥 다지기", ("positive" if discovery_score >= 53.5 else "caution")
    if dist_200 >= 0 and (rsi14 is None or 36 <= rsi14 <= 64):
        return "🛡️ 우량 상승추세 눌림목", "positive"
    return "👀 관망·바닥 확인 대기", "caution"


def _scan_one(
    candidate: dict[str, str],
    has_kis: bool,
    sector_scores: dict[str, float],
    deep_val_cache: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    from deep_research import chart_metrics

    ticker = candidate["ticker"]
    market = candidate["market"]
    currency = "KRW" if market == "Korea" else "USD"
    chart = chart_metrics(ticker)
    if not chart or not chart.get("price"):
        raise RuntimeError(f"{ticker}: 차트 시세 미수집")

    closes = [float(r["close"]) for r in (chart.get("price_history") or []) if r.get("close") is not None]
    rsi14 = _compute_rsi14(closes)
    price = float(chart["price"])
    ret_1m = float(chart.get("return_1m") or 0.0)
    ret_3m = float(chart.get("return_3m") or 0.0)
    dist_200 = float(chart.get("distance_sma200") or 0.0)
    pos_52w = float(chart.get("range_position_52w") or 50.0)

    per_val: float | None = None
    pbr_val: float | None = None
    supply_score = 52.0
    supply_badge = "글로벌 추세 양호" if dist_200 >= 0 else "추세 바닥 탐색"
    supply_detail = ""
    foreign_20d = None
    inst_20d = None
    major_20d = None
    major_5d = None
    has_inst_flow = False

    per_label = "PER"
    if market == "Korea" and has_kis:
        try:
            import kis_connector

            kq = kis_connector.domestic_quote(ticker)
            if kq.get("price"):
                price = float(kq["price"])
            per_val = kq.get("per")
            pbr_val = kq.get("pbr")
            per_label = "실적 PER"
            flow = kis_connector.domestic_investor_flow(ticker, kq)
            if flow:
                has_inst_flow = True
                supply_score = float(flow.get("supply_score") or 52.0)
                supply_badge = str(flow.get("supply_label") or "수급 중립")
                foreign_20d = flow.get("foreign_20d_eok")
                inst_20d = flow.get("inst_20d_eok")
                major_20d = flow.get("major_20d_eok")
                major_5d = flow.get("major_5d_eok")
                f_txt = f"{foreign_20d:+,.0f}억" if foreign_20d is not None else "-"
                i_txt = f"{inst_20d:+,.0f}억" if inst_20d is not None else "-"
                m5_txt = f" (5일 합산 {major_5d:+,.0f}억)" if major_5d is not None else ""
                supply_detail = f"20일 외인 {f_txt}·기관 {i_txt}{m5_txt}"
        except Exception:
            pass
    else:
        # US stocks: enrich live price + PER/PBR via KIS overseas_price_detail, synchronized with deep_research when watched
        if market == "US" and has_kis:
            try:
                import kis_connector

                uq = kis_connector.overseas_price_detail(ticker)
                if uq.get("price"):
                    price = float(uq["price"])
                per_val = uq.get("per")
                pbr_val = uq.get("pbr")
                per_label = "실적 PER"
            except Exception:
                pass
        if deep_val_cache and ticker.upper() in deep_val_cache:
            d_row = deep_val_cache[ticker.upper()]
            if d_row.get("trailing_pe"):
                per_val = round(float(d_row["trailing_pe"]), 2)
                per_label = "실적 PER"
            elif per_val is None and d_row.get("forward_pe"):
                per_val = round(float(d_row["forward_pe"]), 2)
                per_label = "예상 PER"
            if d_row.get("price_to_book"):
                pbr_val = round(float(d_row["price_to_book"]), 2)

        # Volume-confirmed price trend proxy when institutional daily flow isn't applicable (US)
        vol_rows = [float(r["volume"]) for r in (chart.get("price_history") or [])[-30:] if r.get("volume")]
        vol_ratio = (sum(vol_rows[-5:]) / 5.0) / (sum(vol_rows) / len(vol_rows)) if len(vol_rows) >= 15 and sum(vol_rows) > 0 else 1.0
        supply_score = _clamp(52.0 + ret_1m * 1.1 + (vol_ratio - 1.0) * 18.0, 25.0, 86.0)
        supply_badge = "거래량 동반 상승" if (ret_1m > 2 and vol_ratio >= 1.05) else ("장기 우상향 유지" if dist_200 > 0 else "눌림목 소화 중")
        supply_detail = f"최근 5일 거래활력 {vol_ratio:.2f}배(거래량 대용치)"

    # 1. Trend & Non-Overheated Momentum Score (0..100)
    is_overheated = bool((rsi14 and rsi14 >= 74.0) or dist_200 >= 34.0)
    overheat_penalty = max(0.0, (rsi14 - 70.0) * 2.2) if rsi14 else 0.0
    if dist_200 > 28.0:
        overheat_penalty += (dist_200 - 28.0) * 0.9
    trend_score = _clamp(
        54.0
        + max(-18.0, min(22.0, dist_200 * 0.75))
        + max(-14.0, min(16.0, ret_3m * 0.45))
        + max(-10.0, min(10.0, ret_1m * 0.5))
        - overheat_penalty,
        18.0,
        92.0,
    )

    # 2. Valuation / Pullback Attractiveness Score (require actual low PER/PBR for true undervaluation!)
    if per_val is not None and per_val > 0:
        val_score = _clamp(84.0 - (per_val - 10.0) * 1.35, 28.0, 88.0)
        if pbr_val is not None and 0 < pbr_val <= 1.2:
            val_score = min(90.0, val_score + 8.0)
    elif pbr_val is not None and pbr_val > 0:
        # EPS negative/missing while PBR is known (e.g., high-PBR turnaround battery/bio stock): score by PBR honestly
        val_score = _clamp(70.0 - (pbr_val - 1.0) * 8.0, 28.0, 74.0)
    else:
        # Pure technical pullback attractiveness when both PER and PBR are unavailable
        val_score = _clamp(68.0 - abs(pos_52w - 55.0) * 0.42, 34.0, 74.0)

    is_truly_undervalued = bool(
        (per_val is not None and 0 < per_val <= 16.5 and (pbr_val is None or pbr_val <= 3.0))
        or (pbr_val is not None and 0 < pbr_val <= 1.35 and (per_val is None or per_val <= 22.0))
    )

    # Intrinsic stock timing score (independent of sector_scores to avoid circular dependency!)
    base_timing_score = round(
        _clamp(
            (trend_score * 0.32 + supply_score * 0.30 + val_score * 0.18) / 0.80
            - (5.5 if is_overheated else 0.0),
            12.0,
            96.0,
        ),
        1,
    )

    # 3. Sector Tailwind Score (mapped cleanly from 10 Engine SECTOR_DEFINITIONS)
    sec_score = _resolve_sector_score(candidate["sector"], sector_scores, 52.0)

    discovery_score = round(
        trend_score * 0.32
        + supply_score * 0.30
        + sec_score * 0.20
        + val_score * 0.18
        - (5.5 if is_overheated else 0.0),
        1,
    )

    signal_tag, signal_tone = _classify_screener_signal(
        discovery_score=discovery_score,
        supply_score=supply_score,
        val_score=val_score,
        dist_200=dist_200,
        ret_1m=ret_1m,
        rsi14=rsi14,
        is_overheated=is_overheated,
        is_truly_undervalued=is_truly_undervalued,
        has_inst_flow=has_inst_flow,
        major_20d_eok=major_20d,
        major_5d_eok=major_5d,
    )

    reason_parts = [candidate["theme"]]
    if supply_detail:
        reason_parts.append(supply_detail)
    if per_val:
        reason_parts.append(f"{per_label} {per_val:.1f}배" + (f"·PBR {pbr_val:.2f}배" if pbr_val else ""))
    elif pbr_val:
        reason_parts.append(f"PBR {pbr_val:.2f}배")
    if rsi14:
        reason_parts.append(f"RSI {rsi14:.0f}")

    return {
        "ticker": ticker,
        "name": candidate["name"],
        "market": market,
        "currency": currency,
        "sector": candidate["sector"],
        "theme": candidate["theme"],
        "price": round(price, 2 if currency == "USD" else 0),
        "return_1m": round(ret_1m, 2),
        "return_3m": round(ret_3m, 2),
        "distance_sma200": round(dist_200, 1),
        "range_position_52w": round(pos_52w, 1),
        "rsi14": rsi14,
        "per": per_val,
        "per_label": per_label,
        "pbr": pbr_val,
        "foreign_20d_eok": foreign_20d,
        "inst_20d_eok": inst_20d,
        "major_20d_eok": major_20d,
        "major_5d_eok": major_5d,
        "has_inst_flow": has_inst_flow,
        "trend_score": round(trend_score, 2),
        "val_score": round(val_score, 2),
        "sector_score": round(sec_score, 1),
        "is_overheated": is_overheated,
        "is_truly_undervalued": is_truly_undervalued,
        "base_timing_score": base_timing_score,
        "supply_score": round(supply_score, 1),
        "supply_badge": supply_badge,
        "supply_detail": supply_detail,
        "chart_as_of": chart.get("chart_as_of", ""),
        "discovery_score": discovery_score,
        "signal_tag": signal_tag,
        "signal_tone": signal_tone,
        "reason_ko": " · ".join(reason_parts),
    }


def run_stock_screener(sector_analysis: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    sector_scores: dict[str, float] = {}
    for row in sector_analysis or []:
        if row.get("name"):
            sector_scores[str(row["name"])] = float(row.get("score") or 52.0)

    has_kis = bool(get_api_key("kis_app_key") and get_api_key("kis_app_secret"))
    if has_kis:
        try:
            import kis_connector

            kis_connector.get_access_token()
        except Exception:
            has_kis = False

    deep_val_cache: dict[str, dict[str, Any]] = {}
    deep_path = DATA_DIR / "deep_research.json"
    if deep_path.exists():
        try:
            deep_raw = json.loads(deep_path.read_text(encoding="utf-8"))
            deep_val_cache = {str(r.get("ticker", "")).upper(): r for r in deep_raw.get("items", []) if isinstance(r, dict)}
        except (OSError, json.JSONDecodeError):
            deep_val_cache = {}

    # Merge any user-added custom watchlist stocks outside the 36-leader base universe
    candidates_list = list(DISCOVERY_UNIVERSE)
    seen_tkrs = {c["ticker"].upper() for c in candidates_list}
    wl_path = DATA_DIR / "watchlist.json"
    if wl_path.exists():
        try:
            wl_rows = json.loads(wl_path.read_text(encoding="utf-8")).get("stocks", [])
            for w in wl_rows:
                wt = str(w.get("ticker") or "").strip().upper()
                if wt and wt not in seen_tkrs:
                    seen_tkrs.add(wt)
                    candidates_list.append(
                        {
                            "ticker": wt,
                            "name": str(w.get("name") or wt),
                            "market": "Korea" if wt.endswith((".KS", ".KQ")) else "US",
                            "sector": str(w.get("sector") or "빅테크/클라우드"),
                            "theme": "사용자 추가 관심종목 실시간 스캔",
                        }
                    )
        except (OSError, json.JSONDecodeError):
            pass

    items: list[dict[str, Any]] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {
            executor.submit(_scan_one, cand, has_kis, sector_scores, deep_val_cache): cand["ticker"]
            for cand in candidates_list
        }
        for fut in as_completed(futures):
            tkr = futures[fut]
            try:
                items.append(fut.result())
            except Exception as exc:
                errors.append(f"{tkr}: {exc}")

    # Sort strictly by timing/discovery score descending with deterministic ticker tie-breaker
    items.sort(
        key=lambda r: (
            -float(r["discovery_score"]),
            -(1 if r["signal_tone"] == "positive" else 0),
            -float(r.get("base_timing_score") or r["discovery_score"]),
            str(r.get("ticker") or ""),
        )
    )
    for rank_idx, row in enumerate(items, start=1):
        row["rank"] = rank_idx

    payload = {
        "status": "완료" if items else "수집 실패",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "universe_count": len(candidates_list),
        "scanned_count": len(items),
        "kis_supply_active": has_kis,
        "items": items,
        "errors": errors[:8],
    }
    if items:
        DATA_DIR.mkdir(exist_ok=True)
        tmp = SCREENER_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(SCREENER_PATH)
    return payload


def reconcile_screener_with_sectors(
    screener_payload: dict[str, Any] | None,
    sector_analysis: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """
    Unidirectional finalizer: applies the latest `sector_analysis` scores to screener items
    without re-fetching quotes, ensuring Quick Refresh and Full Refresh rankings never drift.
    """
    if not screener_payload or not screener_payload.get("items"):
        return screener_payload or {"status": "아직 스캔 전", "items": []}
    sector_scores = {
        str(row["name"]): float(row.get("score") or 52.0)
        for row in (sector_analysis or [])
        if row.get("name")
    }
    if not sector_scores:
        return screener_payload

    reconciled_items: list[dict[str, Any]] = []
    for raw_row in screener_payload.get("items", []):
        row = dict(raw_row)
        sec_score = _resolve_sector_score(str(row.get("sector") or ""), sector_scores, 52.0)
        row["sector_score"] = sec_score
        if row.get("trend_score") is not None and row.get("val_score") is not None:
            t_sc = float(row["trend_score"])
            s_sc = float(row.get("supply_score") or 52.0)
            v_sc = float(row["val_score"])
            overheated = bool(row.get("is_overheated"))
            undervalued = bool(row.get("is_truly_undervalued"))
            disc_sc = round(
                t_sc * 0.32 + s_sc * 0.30 + sec_score * 0.20 + v_sc * 0.18 - (5.5 if overheated else 0.0),
                1,
            )
            has_inst = bool(
                row.get("has_inst_flow")
                if "has_inst_flow" in row
                else (row.get("market") == "Korea" and row.get("foreign_20d_eok") is not None)
            )
            maj_20 = row.get("major_20d_eok")
            if maj_20 is None and row.get("foreign_20d_eok") is not None and row.get("inst_20d_eok") is not None:
                maj_20 = float(row["foreign_20d_eok"]) + float(row["inst_20d_eok"])
            sig_tag, sig_tone = _classify_screener_signal(
                discovery_score=disc_sc,
                supply_score=s_sc,
                val_score=v_sc,
                dist_200=float(row.get("distance_sma200") or 0.0),
                ret_1m=float(row.get("return_1m") or 0.0),
                rsi14=row.get("rsi14"),
                is_overheated=overheated,
                is_truly_undervalued=undervalued,
                has_inst_flow=has_inst,
                major_20d_eok=maj_20,
                major_5d_eok=row.get("major_5d_eok"),
            )
            row["discovery_score"] = disc_sc
            row["signal_tag"] = sig_tag
            row["signal_tone"] = sig_tone
        reconciled_items.append(row)

    reconciled_items.sort(
        key=lambda r: (
            -float(r.get("discovery_score") or 0.0),
            -(1 if r.get("signal_tone") == "positive" else 0),
            -float(r.get("base_timing_score") or r.get("discovery_score") or 0.0),
            str(r.get("ticker") or ""),
        )
    )
    for rank_idx, r_item in enumerate(reconciled_items, start=1):
        r_item["rank"] = rank_idx
    return {**screener_payload, "items": reconciled_items}


def load_screener_snapshot() -> dict[str, Any]:
    if not SCREENER_PATH.exists():
        return {"status": "아직 스캔 전", "universe_count": len(DISCOVERY_UNIVERSE), "scanned_count": 0, "items": []}
    try:
        return json.loads(SCREENER_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"status": "아직 스캔 전", "universe_count": len(DISCOVERY_UNIVERSE), "scanned_count": 0, "items": []}


if __name__ == "__main__":
    res = run_stock_screener()
    print(f"Scanned {res['scanned_count']}/{res['universe_count']} stocks. Top 5:")
    for r in res["items"][:5]:
        print(r["rank"], r["ticker"], r["name"], r["discovery_score"], r["signal_tag"], r["reason_ko"])
