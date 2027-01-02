from __future__ import annotations

import itertools
import math
from typing import Any


def _num(value: Any, default: float | None = None) -> float | None:
    if value in (None, ""):
        return default
    try:
        v = float(str(value).replace(",", ""))
        return default if math.isnan(v) else v
    except (TypeError, ValueError):
        return default


def _clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


def _regime_map(market_regime: dict[str, Any]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for rows in (market_regime or {}).values():
        for row in rows or []:
            name = str(row.get("name") or "")
            if name:
                lookup[name] = row
    return lookup


def _usable_val(lookup: dict[str, dict[str, Any]], name: str) -> float | None:
    row = lookup.get(name) or {}
    if row.get("usable") is False:
        return None
    return _num(row.get("value"))


def _usable_score(lookup: dict[str, dict[str, Any]], name: str, fallback: float = 50.0) -> float:
    row = lookup.get(name) or {}
    if row.get("usable") is False or row.get("score") is None:
        return fallback
    return float(_num(row.get("score"), fallback) or fallback)


def _avg_scores(lookup: dict[str, dict[str, Any]], names: list[str], fallback: float = 50.0) -> float:
    vals = []
    for n in names:
        row = lookup.get(n) or {}
        if row.get("usable") is not False and row.get("score") is not None:
            v = _num(row.get("score"))
            if v is not None:
                vals.append(v)
    return round(sum(vals) / len(vals), 1) if vals else fallback


def _state_probabilities(score: float) -> dict[int, float]:
    """
    Convert a 0..100 axis score into smooth probabilities over 3 states:
      +1 (순풍 / 완화 / 강세), 0 (중립 / 혼조), -1 (역풍 / 긴축 / 약화).
    Centers: -1 -> 33, 0 -> 52, +1 -> 71 with Gaussian-logit kernel.
    """
    centers = {-1: 33.0, 0: 52.0, 1: 71.0}
    sigma = 12.5
    raw = {state: math.exp(-((score - c) ** 2) / (2 * sigma * sigma)) for state, c in centers.items()}
    total = sum(raw.values()) or 1.0
    return {state: raw[state] / total for state in (-1, 0, 1)}


def _axis_badge(score: float) -> tuple[str, str]:
    if score >= 60:
        return "순풍 (우호적)", "positive"
    if score < 48:
        return "역풍 (부담 구간)", "negative"
    return "중립 (혼조세)", "caution"


def build_core_drivers(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    lookup = _regime_map(analysis.get("market_regime", {}))
    digest_summary = (analysis.get("daily_digest") or {}).get("summary") or {}
    sup = int(_num(digest_summary.get("supportive_count"), 0) or 0)
    cau = int(_num(digest_summary.get("caution_count"), 0) or 0)

    # 1. 금리·할인율 중력
    us10y = _usable_val(lookup, "US 10Y Yield")
    real_y = _usable_val(lookup, "US Real Yield")
    kr_rate = _usable_val(lookup, "Korea Base Rate")
    kr_3y = _usable_val(lookup, "Korea 3Y Treasury Yield")
    rates_score = _avg_scores(
        lookup,
        ["US 10Y Yield", "US Real Yield", "Korea Base Rate", "Korea 3Y Treasury Yield", "Long Treasury 200D Trend"],
        50.0,
    )
    if us10y is not None and us10y >= 4.6:
        rates_meaning = (
            f"미국 10년물 금리({us10y:.2f}%)가 높은 수준이라 주식을 비싸게 사주기 어려운 환경입니다. "
            "막연한 기대감만 있는 테마주보다 당장 현금 이익을 확실히 찍어내는 우량 기업이 훨씬 안전합니다."
        )
    elif us10y is not None and us10y <= 3.7:
        rates_meaning = (
            f"장기 금리({us10y:.2f}%) 부담이 낮아져 성장주와 기술주 밸류에이션에 우호적인 바람이 불고 있습니다."
        )
    else:
        rates_meaning = "금리가 극단적인 위험 구간은 아니지만 빠른 금리 인하를 기대하기보다 실적 위주로 선별해야 하는 구간입니다."
    rates_fig = " · ".join(
        part
        for part in [
            f"미 10년 {us10y:.2f}%" if us10y is not None else "",
            f"실질금리 {real_y:.2f}%" if real_y is not None else "",
            f"국고채 3년 {kr_3y:.2f}%" if kr_3y is not None else (f"한국 기준 {kr_rate:.2f}%" if kr_rate is not None else ""),
        ]
        if part
    ) or "주요 금리 수집 확인"

    # 2. 물가·비용 압력
    cpi = _usable_val(lookup, "US CPI Trend")
    oil_ratio = _usable_val(lookup, "Oil 200D Trend")
    infl_score = _avg_scores(lookup, ["US CPI Trend", "Oil 200D Trend"], 50.0)
    if cpi is not None and cpi >= 3.2:
        if oil_ratio is not None and oil_ratio <= 0.97:
            infl_meaning = (
                f"미국 소비자물가(CPI {cpi:.1f}%, 연준 공식 목표는 PCE 2% 기준)는 아직 높은 편이지만, 국제유가({oil_ratio:.2f}배)가 장기 평균 아래로 안정되어 추가 원가 인플레이션 충격은 제한적입니다. "
                "가격 결정력이 높은 우량 기업이 유리합니다."
            )
        else:
            infl_meaning = (
                f"미국 소비자물가(CPI {cpi:.1f}%, 연준 공식 목표는 PCE 2% 기준)가 아직 높아 금리가 쉽게 내려가지 못하는 '끈적한 물가' 상태입니다. "
                "가격 결정력이 있는 독점적 기업이 원가 상승을 이겨냅니다."
            )
    elif cpi is not None:
        infl_meaning = f"소비자물가 상승률(CPI {cpi:.1f}%, 연준 목표 PCE 2% 참고)이 안정권에 가까워져 중앙은행이 시장에 우호적으로 대응할 여지가 넓어졌습니다."
    else:
        infl_meaning = "물가와 국제유가 흐름을 통해 기업 원가 부담과 금리 방향을 함께 확인하는 지표입니다."
    infl_fig = " · ".join(
        part
        for part in [
            f"미국 물가(CPI) {cpi:.2f}%" if cpi is not None else "",
            f"유가 추세 {oil_ratio:.2f}배" if oil_ratio is not None else "",
        ]
        if part
    ) or "물가 지표 확인"

    # 3. 실물 경기·고용 체력 (미국 고용 + 한국 선행지수·수출 사이클 동시 반영)
    unemp = _usable_val(lookup, "US Unemployment Rate")
    payroll = _usable_val(lookup, "US Payroll 1M Change")
    curve = _usable_val(lookup, "US Yield Curve")
    kr_lead = _usable_val(lookup, "Korea Leading Index")
    kr_exp = _usable_val(lookup, "Korea Export Growth")
    growth_score = _avg_scores(
        lookup,
        [
            "US Unemployment Rate",
            "US Payroll 1M Change",
            "US Yield Curve",
            "Korea Leading Index",
            "Korea Export Growth",
            "Copper 200D Trend",
            "Russell 2000 200D Trend",
        ],
        52.0,
    )
    if growth_score >= 56:
        growth_meaning = "한·미 실물 경기와 수출·일자리 체력이 비교적 단단합니다. 고금리에도 경제가 급격히 무너지는 '경기 침체 폭락' 가능성을 낮춰주는 든든한 버팀목입니다."
    elif growth_score < 45:
        growth_meaning = "고용이나 경기 민감 지표가 둔화 신호를 보내고 있습니다. 경기민감주 비중을 줄이고 소비·실적 둔화에 대비해야 합니다."
    else:
        growth_meaning = "미국 고용은 감속 중이나 한국 수출·선행지수가 버텨주는 등 완만한 혼조 구간입니다. 시장 전체 베팅보다 실적 성장 업종 선별이 중요해집니다."
    growth_fig = " · ".join(
        part
        for part in [
            f"미 실업률 {unemp:.1f}%({payroll:+,.0f}천명)" if (unemp is not None and payroll is not None) else (f"실업률 {unemp:.1f}%" if unemp is not None else ""),
            f"한국 선행지수 {kr_lead:.1f}" if kr_lead is not None else "",
            f"한국 수출 {kr_exp:+.1f}%" if kr_exp is not None else (f"금리차 {curve:+.2f}%p" if curve is not None else ""),
        ]
        if part
    ) or "고용·경기 지표 확인"

    # 4. 시중 유동성·신용 안전판
    hy_oas = _usable_val(lookup, "US HY OAS")
    net_liq = _usable_val(lookup, "US Net Liquidity 4W")
    liq_score = _avg_scores(
        lookup,
        ["US HY OAS", "US Net Liquidity 4W", "US Financial Conditions", "Treasury Cash 20D Change", "High Yield ETF 200D Trend"],
        52.0,
    )
    if hy_oas is not None and hy_oas < 4.0 and liq_score >= 52:
        liq_meaning = (
            f"기업 부도 위험을 뜻하는 신용스프레드({hy_oas:.2f}%)가 안정적입니다. "
            "즉, 금리는 높더라도 은행·기업에 돈이 막히는 '금융 위기' 징후는 낮다는 뜻입니다."
        )
    elif hy_oas is not None and hy_oas >= 4.5:
        liq_meaning = f"신용스프레드({hy_oas:.2f}%)가 벌어지며 자금 시장에 긴장감이 돌고 있습니다. 부채가 많은 기업은 피해야 합니다."
    else:
        liq_meaning = "시중 유동성이 폭발적으로 늘지는 않지만 신용시장은 큰 무리 없이 작동하고 있습니다."
    liq_fig = " · ".join(
        part
        for part in [
            f"신용스프레드 {hy_oas:.2f}%" if hy_oas is not None else "",
            f"순유동성 4주 {net_liq:+.0f}십억$" if net_liq is not None else "",
        ]
        if part
    ) or "유동성·신용 확인"

    # 5. 시장 추세·투자 심리
    vix = _usable_val(lookup, "VIX")
    sp_trend = _usable_val(lookup, "S&P 500 200D Trend")
    semi_trend = _usable_val(lookup, "Semiconductor 200D Trend")
    base_sent = _avg_scores(
        lookup,
        ["VIX", "S&P 500 200D Trend", "Semiconductor 200D Trend", "Bitcoin 200D Trend", "CFTC S&P Asset Manager Positioning"],
        52.0,
    )
    news_tilt = _clamp(50.0 + (sup - cau) * 0.6, 32.0, 68.0)
    sent_score = round(base_sent * 0.78 + news_tilt * 0.22, 1)
    if vix is not None and vix < 18 and (sp_trend or 1.0) >= 1.0:
        sent_meaning = (
            f"공포지수 VIX({vix:.1f})가 낮고 주요 지수가 200일 장기 추세선 위에 있습니다. "
            "시장의 큰 상승 흐름은 살아 있으나, 악재 뉴스가 나올 때 단기 차익실현 매물에는 유의해야 합니다."
        )
    elif vix is not None and vix >= 23:
        sent_meaning = f"공포지수 VIX({vix:.1f})가 높아 시장 심리가 불안정합니다. 급락 날 한 번에 매수하기보다 진정될 때까지 분할 접근이 유리합니다."
    else:
        sent_meaning = "투자 심리가 낙관과 경계 사이에서 균형을 잡는 중입니다. 실적과 뉴스 재료에 따라 종목별 주가가 민감하게 갈립니다."
    sent_fig = " · ".join(
        part
        for part in [
            f"공포지수(VIX) {vix:.1f}" if vix is not None else "",
            f"S&P 200일선 {sp_trend:.2f}배" if sp_trend is not None else "",
            f"뉴스 우호 {sup}/주의 {cau}",
        ]
        if part
    )

    # 6. 환율·한미 증시 여건 (원/달러 + 코스피·코스닥 국내 체감 추세 결합)
    usdkrw = _usable_val(lookup, "USD/KRW")
    dxy_4w = _usable_val(lookup, "US Trade Weighted Dollar 4W")
    ks_trend = _usable_val(lookup, "KOSPI 200D Trend")
    kq_trend = _usable_val(lookup, "KOSDAQ 200D Trend")
    fx_score = _avg_scores(lookup, ["USD/KRW", "US Trade Weighted Dollar 4W", "KOSPI 200D Trend", "KOSDAQ 200D Trend"], 48.0)
    if usdkrw is not None and usdkrw >= 1420:
        fx_meaning = (
            f"원/달러 환율({usdkrw:,.0f}원)이 높은 고환율 구간입니다. "
            "외국인이 한국 주식 전체를 대거 사기는 부담스럽지만, 달러를 벌어들이는 반도체·자동차 등 국내 수출 대기업과 미국 자산에는 방어력이 생깁니다."
        )
    elif ks_trend is not None and ks_trend < 0.94 and (sp_trend or 1.0) > ks_trend + 0.05:
        fx_meaning = (
            f"원/달러 환율({usdkrw:,.0f}원)은 안정권이지만 코스피({ks_trend:.2f}배)·코스닥이 200일선 아래에 있어 미국 증시 대비 국내 체감 온도가 낮습니다. "
            "국내 주식은 외국인·기관 수급이 확인되는 저평가 수출·실적 대장주로 압축해야 유리합니다."
        )
    elif usdkrw is not None and usdkrw <= 1340:
        fx_meaning = f"원화 가치가 안정({usdkrw:,.0f}원)되면서 한국 증시로 외국인 자금이 유입되기 좋은 환율 여건입니다."
    else:
        fx_meaning = "환율과 한·미 시장 여건이 중간권에서 움직이고 있어 한·미 시장 간 극단적 쏠림이 완화된 상태입니다."
    fx_fig = " · ".join(
        part
        for part in [
            f"원/달러 {usdkrw:,.1f}원" if usdkrw is not None else "",
            f"코스피 추세 {ks_trend:.2f}배" if ks_trend is not None else "",
            f"코스닥 {kq_trend:.2f}배" if kq_trend is not None else (f"달러 4주 {dxy_4w:+.1f}%" if dxy_4w is not None else ""),
        ]
        if part
    ) or "환율·국내 추세 확인"

    raw_axes = [
        ("rates", "① 금리·할인율 중력", rates_score, rates_fig, rates_meaning),
        ("inflation", "② 물가·원가 압력", infl_score, infl_fig, infl_meaning),
        ("growth", "③ 실물 경기·고용 체력", growth_score, growth_fig, growth_meaning),
        ("liquidity", "④ 자금·신용 안전판", liq_score, liq_fig, liq_meaning),
        ("sentiment", "⑤ 시장 추세·투자심리", sent_score, sent_fig, sent_meaning),
        ("fx", "⑥ 환율·한미 온도차", fx_score, fx_fig, fx_meaning),
    ]
    drivers = []
    for axis_id, title, sc, fig, meaning in raw_axes:
        label, tone = _axis_badge(sc)
        drivers.append(
            {
                "id": axis_id,
                "title": title,
                "score": round(sc, 1),
                "state_label": label,
                "tone": tone,
                "key_figure": fig,
                "meaning": meaning,
                "probs": _state_probabilities(sc),
            }
        )
    return drivers


SCENARIO_CATALOG: dict[str, dict[str, Any]] = {
    "higher_longer_quality": {
        "name": "고금리 버티기 속 우량 실적주 차별화 장세",
        "tone": "caution",
        "horizon": "향후 1~3개월",
        "summary": "금리와 물가가 쉽게 내려오지 않아 시장 전체가 급등하긴 어렵지만, 경기와 신용시장이 튼튼해 폭락 대신 '실적이 찍히는 AI·빅테크·수출 대장주'만 선별적으로 오르는 시나리오입니다.",
        "market_impact": "미국 대형 우량주 견조 · 한국 증시는 반도체 등 수출 실적주 위주 제한적 반등",
        "beneficiaries": "AI·반도체, 클라우드·빅테크, 현금흐름이 풍부한 배당·금융 우량주",
        "vulnerable": "적자 성장주, 부채비율이 높은 중소형주, 내수·수입원가 부담 업종",
        "action_plan": "지수가 흔들리는 날 검증된 1등 실적주만 2~3회 분할 매수하고, 현금 35~40%를 유지해 변동성에 대비하세요.",
        "cash_guide": "권장 비중: 우량주 60% · 현금/대기자금 40%",
        "trigger_to_watch": "미국 10년물 금리 4.5% 하향 안정 시 '강세 확장'으로 호전 / 신용스프레드 4.5% 돌파 시 '방어 전환' 경계",
    },
    "rate_valuation_digestion": {
        "name": "금리·고평가 부담에 따른 단기 숨고르기(기간·가격 조정)",
        "tone": "caution",
        "horizon": "향후 2~8주",
        "summary": "높아진 장기금리(실질금리)와 그간 많이 오른 기술주의 가격 부담을 소화하느라 주가가 5~10% 내외 등락하며 쉬어가는 시나리오입니다. 경제 자체가 무너지는 위기는 아닙니다.",
        "market_impact": "고PER 성장주 단기 변동성 확대 · 지수는 박스권 등락 후 실적 발표에 따라 재정렬",
        "beneficiaries": "실적 대비 저평가(낮은 PER) 우량주, 금융·방산, 단기 현금성 자산",
        "vulnerable": "최근 단기 급등해 200일선 이격도가 크게 벌어진 고평가 종목",
        "action_plan": "급등한 날 추격 매수를 절대 피하고, 미리 계산해 둔 2차·3차 분할매수 가격까지 내려올 때만 천천히 담으세요.",
        "cash_guide": "권장 비중: 주식 50~55% · 현금/대기자금 45~50%",
        "trigger_to_watch": "다음 분기 빅테크·반도체 실적 가이던스가 기대치를 웃돌면 조정을 마치고 재상승 전환",
    },
    "strong_dollar_us_export": {
        "name": "고환율·강달러 지속에 따른 미국·수출주 우위(한·미 온도차)",
        "tone": "caution",
        "horizon": "향후 1~3개월",
        "summary": "달러 강세와 높은 원/달러 환율이 이어지면서 외국인 수급이 약한 한국 내수주보다 미국 증시와 달러 매출 비중이 큰 한국 수출 대장주가 상대적으로 강한 시나리오입니다.",
        "market_impact": "원/달러 고환율 유지 · 미국 S&P500 상대 강세 · 한국은 수출 대형주 중심 방어",
        "beneficiaries": "미국 빅테크·클라우드, 한국 반도체·자동차·조선·방산 등 달러 매출 기업",
        "vulnerable": "원자재를 달러로 수입하는 내수 소비·유통·유틸리티·항공 업종",
        "action_plan": "국내 주식은 철저히 글로벌 수출 경쟁력이 있는 대표 기업으로 압축하고, 통화 분산을 유지하세요.",
        "cash_guide": "권장 비중: 미국·수출 우량주 55~60% · 현금 40~45%",
        "trigger_to_watch": "원/달러 환율이 뚜렷하게 하락 안정세로 돌아서면 국내 소외주·내수주로 순환매 확산",
    },
    "soft_landing_broad_rally": {
        "name": "물가 안정·유동성 순풍이 만드는 연착륙 강세 확산",
        "tone": "positive",
        "horizon": "향후 1~3개월",
        "summary": "물가와 금리 부담이 누그러지는 가운데 고용과 기업 이익이 함께 버텨주며 대형 기술주뿐 아니라 시장 전반으로 상승 온기가 넓게 퍼지는 가장 이상적인 시나리오입니다.",
        "market_impact": "한·미 증시 동반 상승 추세 강화 · 중소형주와 경기민감 업종까지 동반 회복",
        "beneficiaries": "반도체·AI, 플랫폼·소프트웨어, 우량 소비재, 2차전지·자동차 등 폭넓은 강세",
        "vulnerable": "과도한 현금 보유 시 시장 상승 소외(기회비용 발생)",
        "action_plan": "관심종목 중 점수와 신뢰도가 높은 상위 종목을 중심으로 계획된 비중까지 분할 매수를 적극적으로 실행하세요.",
        "cash_guide": "권장 비중: 주식 70~75% · 현금/대기자금 25~30%",
        "trigger_to_watch": "미국 CPI 물가가 예상보다 다시 튀어 오르면 '고금리 버티기 차별화' 시나리오로 속도 조절",
    },
    "ai_capex_narrow_lead": {
        "name": "AI·데이터센터 설비투자 주도 소수 핵심주 독주",
        "tone": "positive",
        "horizon": "향후 1~3개월",
        "summary": "거시경제 전체는 평범하지만 글로벌 빅테크의 AI 인프라 투자가 멈추지 않으면서 반도체·클라우드·전력 핵심 공급망 기업들이 시장 수익률을 이끌어가는 시나리오입니다.",
        "market_impact": "지수 대비 AI·반도체 주도주의 뚜렷한 초과 수익 · 비주도 업종은 횡보",
        "beneficiaries": "HBM·AI 반도체, 클라우드 빅테크, 데이터센터 전력·인프라",
        "vulnerable": "성장 동력이 약한 전통 구경제·내수 정체 기업",
        "action_plan": "어중간한 소외주를 값싸다고 사기보다 확실한 실적 성장이 공시로 확인되는 주도 업종 핵심주를 조정 시 모아가는 전략이 유리합니다.",
        "cash_guide": "권장 비중: 주도 우량주 60~65% · 현금 35~40%",
        "trigger_to_watch": "주요 클라우드 기업의 분기 설비투자(CAPEX) 축소 발언이 나오는지 실적 발표에서 점검",
    },
    "sticky_inflation_stagflation": {
        "name": "끈적한 물가와 경기 둔화가 겹치는 박스권 방어 장세",
        "tone": "negative",
        "horizon": "향후 1~3개월",
        "summary": "물가·유가는 쉽게 안 떨어지는데 경기와 소비는 서서히 식으면서 기업들의 이익률(마진)이 압박받아 증시가 답답한 박스권이나 약세를 보이는 시나리오입니다.",
        "market_impact": "지수 상단 제한 및 변동성 반복 · 실적 미달 종목의 큰 주가 하락",
        "beneficiaries": "방산, 에너지·원자재, 가격 전가력이 높은 필수소비·헬스케어, 현금·단기채",
        "vulnerable": "소비 경기 민감주, 고밸류 성장주, 원가 부담이 큰 제조·유통업",
        "action_plan": "신규 매수 기준을 평소보다 엄격하게 높이고, 보유 종목 중 매출·이익이 꺾이는 종목은 반등 시 비중을 줄여 현금을 늘리세요.",
        "cash_guide": "권장 비중: 방어·우량주 40~45% · 현금/안전대기자금 55~60%",
        "trigger_to_watch": "물가 지표(CPI) 둔화 또는 유가 안정이 확인될 때까지 보수적 비중 유지",
    },
    "growth_scare_defensive": {
        "name": "고용·경기 냉각 우려 확산에 따른 보수적 방어 전환",
        "tone": "negative",
        "horizon": "향후 1~3개월",
        "summary": "그동안 버텨주던 고용과 소비 지표가 빠르게 식으면서 '금리 인하 기대'보다 '기업 실적 악화 걱정'이 더 커져 위험자산 전반이 조정을 받는 시나리오입니다.",
        "market_impact": "금리는 하락하지만 경기 우려로 주가 조정 동반 · 변동성 지수(VIX) 상승",
        "beneficiaries": "현금, 우량 국채, 경기 방어주(필수소비·헬스케어·통신)",
        "vulnerable": "경기민감 수출주, 반도체 사이클주, 레버리지·고베타 주식",
        "action_plan": "손절·무효화 기준을 칼같이 지키고, 바닥을 섣불리 예단해 물타기하지 말고 고용·신용 지표가 진정될 때까지 현금을 지키세요.",
        "cash_guide": "권장 비중: 핵심 우량주 35~40% · 현금/안전자산 60~65%",
        "trigger_to_watch": "미국 실업률 급등 여부와 기업들의 다음 분기 매출 가이던스 하향 폭 확인",
    },
    "dollar_easing_kr_catchup": {
        "name": "달러·금리 진정에 따른 한국 증시·소외주 순환 반등",
        "tone": "positive",
        "horizon": "향후 1~3개월",
        "summary": "강달러와 금리 상승 압력이 꺾이면서 신흥국과 한국 증시로 외국인 수급이 되돌아오고, 그동안 저평가받던 국내 우량주들이 키 맞추기 반등을 펼치는 시나리오입니다.",
        "market_impact": "원/달러 환율 하향 안정 · 코스피 및 국내 대형주의 상대적 탄력 회복",
        "beneficiaries": "한국 반도체·플랫폼·금융·자동차 등 저PBR/저PER 대표 우량주",
        "vulnerable": "달러 강세에만 의존하던 단기 환차익 포지션",
        "action_plan": "환율 하향 안정이 확인될 때 국내 대표 저평가 우량주의 분할 매수 비중을 점진적으로 높여볼 수 있습니다.",
        "cash_guide": "권장 비중: 주식 65% · 현금 35%",
        "trigger_to_watch": "원/달러 환율의 추세적 하락과 외국인 순매수 기조 유입 확인",
    },
    "event_flush_reset": {
        "name": "주요 일정(물가·실적) 전후 단기 출렁임 뒤 추세 재개",
        "tone": "caution",
        "horizon": "향후 2~6주",
        "summary": "다가오는 경제지표 발표나 분기 실적 시즌을 앞두고 경계 매물로 일시적 흔들림이 나온 뒤, 불확실성이 해소되면서 실적 확인 종목부터 반등하는 시나리오입니다.",
        "market_impact": "발표 전후 1~2주 변동성 확대 후 실적 우량주 중심 빠른 회복",
        "beneficiaries": "어닝 서프라이즈(깜짝 실적) 가능성이 높은 업종 1등주",
        "vulnerable": "실적 발표 직전 기대감만으로 급등한 종목",
        "action_plan": "중요 발표 3일 전에는 무리한 신규 진입을 멈추고, 발표 숫자를 직접 눈으로 확인한 뒤 대응해도 절대 늦지 않습니다.",
        "cash_guide": "권장 비중: 주식 55% · 이벤트 대응용 현금 45%",
        "trigger_to_watch": "향후 2주 내 예정된 미국 CPI·고용 발표 및 주요 관심기업 분기 실적 발표",
    },
    "credit_liquidity_shock": {
        "name": "신용 경색·변동성 급등에 따른 급락 쇼크 (돌발 꼬리위험)",
        "tone": "negative",
        "horizon": "상시 대비용 비상 시나리오",
        "summary": "예상치 못한 금융·지정학 충격으로 회사채 신용스프레드와 공포지수(VIX)가 동시에 치솟으며 모든 주식이 일시적으로 동반 급락하는 비상 시나리오입니다.",
        "market_impact": "글로벌 증시 급락 · VIX 30 이상 급등 · 안전자산(달러·현금) 쏠림",
        "beneficiaries": "현금(KRW/USD), 단기 국채",
        "vulnerable": "신용융자(빚투) 계좌, 고변동성 기술주·코인 관련주, 고부채 기업",
        "action_plan": "빚을 내서 투자(레버리지)하지 않고 평소 손실예산과 현금 비중을 지켜 두면, 남들이 공포에 던질 때 우량주를 싸게 살 최고의 기회가 됩니다.",
        "cash_guide": "비상 방어 비중: 현금 70% 이상 확보 및 손절 원칙 엄수",
        "trigger_to_watch": "하이일드 신용스프레드 5.0% 돌파 + 공포지수(VIX) 28 돌파 동시 발생 시 즉시 방어 발동",
    },
}


def _classify_micro_path(states: tuple[int, int, int, int, int, int]) -> tuple[str, float]:
    """
    Map one of the 729 micro-paths (rates, inflation, growth, liquidity, sentiment, fx)
    where each state is in {-1, 0, +1} to a scenario archetype + economic coherence multiplier.
    """
    rates, infl, growth, liq, sent, fx = states

    # Coherence coupling: penalize economically contradictory extremes, reward coherent macro clusters
    coherence = 1.0
    if infl == -1 and rates == 1:
        coherence *= 0.55  # High inflation rarely coexists with deeply falling rate pressure unless recession
    if liq == -1 and sent == 1:
        coherence *= 0.60  # Credit stress rarely coexists with euphoric calm VIX
    if growth == 1 and liq == 1:
        coherence *= 1.15
    if rates == -1 and infl <= 0 and growth >= 0 and liq >= 0:
        coherence *= 1.25  # Classic Higher-for-Longer resilience regime

    # Classification rules across the 6D state space
    if liq == -1 and sent == -1 and growth == -1:
        return "credit_liquidity_shock", coherence
    if liq == -1 and sent == -1:
        return "credit_liquidity_shock", coherence * 0.9
    if growth == -1 and infl == -1:
        return "sticky_inflation_stagflation", coherence
    if growth == -1 and (liq <= 0 or sent <= 0):
        return "growth_scare_defensive", coherence
    if infl == -1 and rates == -1 and growth == 0 and sent <= 0:
        return "sticky_inflation_stagflation", coherence

    if rates >= 0 and infl >= 0 and growth >= 0 and liq >= 0 and sent >= 0:
        if fx == 1:
            return "dollar_easing_kr_catchup", coherence
        return "soft_landing_broad_rally", coherence

    if fx == 1 and rates >= 0 and liq >= 0:
        return "dollar_easing_kr_catchup", coherence

    if rates == -1 and growth >= 0 and liq >= 0:
        if sent == -1:
            return "rate_valuation_digestion", coherence
        if fx == -1 and sent == 0:
            return "strong_dollar_us_export", coherence
        if sent == 1 and growth == 1:
            return "ai_capex_narrow_lead", coherence
        return "higher_longer_quality", coherence

    if fx == -1 and growth >= 0 and liq >= 0:
        return "strong_dollar_us_export", coherence

    if sent == 1 and growth >= 0 and liq >= 0:
        return "ai_capex_narrow_lead", coherence

    if rates == -1 or (sent == -1 and liq >= 0):
        return "rate_valuation_digestion", coherence

    if infl == -1 and growth == 0:
        return "sticky_inflation_stagflation", coherence

    return "event_flush_reset", coherence


# Pairwise macro cross-driver coupling matrix J_(i, j) over axes:
# 0:rates, 1:inflation, 2:growth, 3:liquidity, 4:sentiment, 5:fx
# Positive J rewards co-movement (+1/+1 or -1/-1), modeling macro contagion & correlation.
PAIRWISE_MACRO_COUPLING: dict[tuple[int, int], float] = {
    (0, 1): 0.36,  # Sticky inflation <-> High interest rate gravity
    (0, 5): 0.30,  # US rate pressure <-> Strong USD / KRW weakness
    (3, 4): 0.44,  # Credit spread tightening/widening <-> VIX calm/panic contagion
    (2, 3): 0.28,  # Real growth slowdown <-> Corporate credit stress
    (2, 4): 0.24,  # Growth momentum <-> Risk appetite
    (3, 5): 0.24,  # Dollar liquidity stress <-> EM/KRW FX pressure
    (1, 5): 0.18,  # Oil/inflation shock <-> Korea import FX burden
}


def _correlated_joint_weight(
    combo: tuple[int, int, int, int, int, int],
    prob_axes: list[dict[int, float]],
) -> float:
    """
    Compute correlation-adjusted joint path weight via Boltzmann/Markov random field coupling
    plus compound tail-stress contagion amplification when 3+ macro drivers enter stress (-1).
    """
    base_p = 1.0
    for idx, st in enumerate(combo):
        base_p *= prob_axes[idx][st]

    interaction = 0.0
    for (i, j), j_val in PAIRWISE_MACRO_COUPLING.items():
        interaction += j_val * (combo[i] * combo[j])

    # Dampen correlation multiplier mildly around 1.0 while preserving fat tails
    coupled = base_p * math.exp(interaction * 0.42)
    stress_axes = sum(1 for st in combo if st == -1)
    if stress_axes >= 4:
        coupled *= 1.38  # Fat-tail systemic contagion boost
    elif stress_axes == 3 and combo[3] == -1:
        coupled *= 1.22  # Credit-linked multi-factor stress boost
    return coupled


def simulate_scenarios(drivers: list[dict[str, Any]], analysis: dict[str, Any]) -> dict[str, Any]:
    prob_axes = [d["probs"] for d in drivers]
    driver_by_id = {d["id"]: d for d in drivers}

    bucket_mass: dict[str, float] = {key: 0.0 for key in SCENARIO_CATALOG}
    indep_tail_mass = 0.0
    indep_total_mass = 0.0
    total_paths = 0

    for combo in itertools.product((-1, 0, 1), repeat=6):
        total_paths += 1
        indep_p = 1.0
        for idx, st in enumerate(combo):
            indep_p *= prob_axes[idx][st]
        coupled_p = _correlated_joint_weight(combo, prob_axes)
        archetype, coherence = _classify_micro_path(combo)
        bucket_mass[archetype] += coupled_p * coherence
        indep_total_mass += indep_p * coherence
        if archetype == "credit_liquidity_shock":
            indep_tail_mass += indep_p * coherence

    # Factor in upcoming high-impact scheduled events (if CPI/Earnings within 5 days, slightly lift event_flush_reset)
    upcoming_urgent = sum(
        1
        for ev in (analysis.get("research_desk") or {}).get("event_radar", [])
        if isinstance(ev.get("sort_days"), int) and 0 <= ev["sort_days"] <= 5
    )
    if upcoming_urgent >= 2:
        bucket_mass["event_flush_reset"] *= 1.25

    mass_sum = sum(bucket_mass.values()) or 1.0
    normalized = {k: round(v / mass_sum * 100, 1) for k, v in bucket_mass.items()}
    # Ensure exact 100.0% sum after rounding
    diff = round(100.0 - sum(normalized.values()), 1)
    top_key = max(normalized, key=lambda k: normalized[k])
    normalized[top_key] = round(normalized[top_key] + diff, 1)

    def build_why_likely(key: str) -> str:
        r = driver_by_id.get("rates", {})
        i = driver_by_id.get("inflation", {})
        g = driver_by_id.get("growth", {})
        l = driver_by_id.get("liquidity", {})
        s = driver_by_id.get("sentiment", {})
        f = driver_by_id.get("fx", {})
        tail_prob = normalized.get("credit_liquidity_shock", 0.0)
        if tail_prob >= 20.0:
            tail_why = (
                f"금리·물가·신용·변동성 지표가 동시에 악화되어 복합 신용·유동성 경색 모형 비중({tail_prob:.1f}% · {l.get('key_figure')})이 최상위 경계 구간으로 치솟았습니다. "
                "현금 비중 확대와 손절 기준 준수를 최우선으로 두어야 합니다."
            )
        elif tail_prob >= 10.0:
            tail_why = (
                f"신용·변동성({l.get('key_figure')}) 긴장도가 평소보다 높아져 복합 유동성 충격 비중({tail_prob:.1f}%)이 유의미하게 상승했습니다. "
                "레버리지를 피하고 현금 완충력을 점검해야 합니다."
            )
        else:
            tail_why = f"현재 신용·변동성({l.get('key_figure')}) 기준 모형 상대 비중({tail_prob:.1f}%)은 낮지만, 돌발 충격 시 계좌 생존을 위해 항상 대비해야 할 꼬리위험입니다."

        reasons = {
            "higher_longer_quality": f"현재 금리·물가({r.get('key_figure')})는 부담스럽지만, 신용·자금 여건({l.get('key_figure')})과 경기 체력이 안정적이어서 폭락보다 우량 실적주 선별 장세가 나타날 조건이 가장 강합니다.",
            "rate_valuation_digestion": f"금리 압력({r.get('key_figure')}) 대비 주요 지수와 기술주 가격 부담이 누적되어 단기 숨고르기가 나타날 개연성이 높습니다.",
            "strong_dollar_us_export": f"환율 여건({f.get('key_figure')})과 한·미 금리 환경이 달러 자산 및 국내 핵심 수출 대기업에 상대적으로 유리하게 작동하고 있습니다.",
            "soft_landing_broad_rally": f"자금·신용 안전판({l.get('key_figure')})과 시장 추세({s.get('key_figure')})가 우호적이어서 금리 부담만 진정되면 상승 폭이 넓어질 기반이 있습니다.",
            "ai_capex_narrow_lead": f"시장 추세({s.get('key_figure')})와 AI·반도체 중심의 실적 모멘텀이 살아 있어 소수 핵심 주도주가 시장을 이끄는 흐름이 유력합니다.",
            "sticky_inflation_stagflation": f"물가 압력({i.get('key_figure')})이 남아 있는 상태에서 성장 탄력이 둔화될 경우 기업 마진 압박이 커질 수 있습니다.",
            "growth_scare_defensive": f"고용·실물 경기({g.get('key_figure')})가 예상보다 빠르게 식을 경우 시장의 관심이 금리보다 실적 둔화 우려로 옮겨갈 수 있습니다.",
            "dollar_easing_kr_catchup": f"달러 강세가 진정({f.get('key_figure')})될 경우 상대적으로 덜 오른 한국 우량주로 수급이 유입될 여지가 있습니다.",
            "event_flush_reset": "주요 경제지표 및 실적 발표 일정과 뉴스 경계감이 맞물려 단기 변동성 소화 후 방향을 잡을 가능성을 반영했습니다.",
            "credit_liquidity_shock": tail_why,
        }
        return reasons.get(key, "6대 거시·수급·심리 축의 상태 점수 분포에서 도출된 시나리오입니다.")

    ranked_keys = sorted(normalized.keys(), key=lambda k: (-normalized[k], k))
    all_rows = []
    for idx, key in enumerate(ranked_keys):
        meta = SCENARIO_CATALOG[key]
        all_rows.append(
            {
                "id": key,
                "rank": idx + 1,
                "rank_label": f"{idx + 1}순위 유력" if idx == 0 else f"{idx + 1}순위 시나리오",
                "probability": normalized[key],
                "why_likely": build_why_likely(key),
                **meta,
            }
        )

    # Unified ranking: never hide credit_liquidity_shock when crisis inputs push it into Top 4!
    top_scenarios = all_rows[:4]
    for idx, row in enumerate(top_scenarios):
        row["rank_label"] = "1순위 · 가장 높은 모형 가중 시나리오" if idx == 0 else f"{idx + 1}순위 시나리오"

    tail_row = next((row for row in all_rows if row["id"] == "credit_liquidity_shock"), all_rows[-1])
    tail_in_top = any(row["id"] == "credit_liquidity_shock" for row in top_scenarios)
    indep_tail_pct = round(indep_tail_mass / max(1e-9, indep_total_mass) * 100.0, 1)
    return {
        "evaluated_combinations": total_paths,
        "archetype_count": len(SCENARIO_CATALOG),
        "weight_terminology": "모형 상대 가중치(6축 휴리스틱 상태 분포 기반, 통계적 실측 확률 아님)",
        "correlation_model": "6×6 거시 동조화 커널(금리·물가·환율·신용·VIX 연쇄 반응) + 복합 위기 꼬리 가중 보정(휴리스틱 시나리오 모형)",
        "independent_tail_pct": indep_tail_pct,
        "correlated_tail_pct": tail_row["probability"],
        "top_scenarios": top_scenarios,
        "tail_risk": tail_row,
        "tail_in_top_scenarios": tail_in_top,
        "all_scenarios": all_rows,
    }


def build_stock_outlooks(analysis: dict[str, Any], drivers: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    desk = analysis.get("research_desk") or {}
    rows = desk.get("equity_research") or []
    lookup = _regime_map(analysis.get("market_regime", {}))
    usdkrw_live = _usable_val(lookup, "USD/KRW")
    driver_map = {d["id"]: d for d in drivers}
    rates_score = driver_map.get("rates", {}).get("score", 50.0)

    outlooks: dict[str, dict[str, Any]] = {}
    for row in rows:
        ticker = str(row.get("ticker") or "")
        deep = row.get("deep_data") or {}
        filing = row.get("regulatory_data") or {}
        tech = deep.get("technicals") or {}
        raw_sc = _num(row.get("score"), 50.0)
        score = float(raw_sc) if raw_sc is not None else 50.0
        price = _num(deep.get("price"))
        currency = str(deep.get("currency") or ("KRW" if ticker.endswith((".KS", ".KQ")) else "USD"))

        rev_yoy = _num(filing.get("revenue_yoy"))
        if rev_yoy is None:
            rev_yoy = _num(deep.get("revenue_growth"))
        op_margin = _num(filing.get("operating_margin"))
        if op_margin is None:
            op_margin = _num(deep.get("operating_margin"))
        q_op_margin = _num(filing.get("recent_quarter_op_margin"))
        margin_mom = _num(filing.get("margin_momentum_pp"))
        debt_ratio = _num(filing.get("debt_ratio"))
        raw_r1m = _num(tech.get("return_1m"), 0.0)
        ret_1m = float(raw_r1m) if raw_r1m is not None else 0.0
        dist_200 = _num(tech.get("distance_sma200"))
        raw_vol20 = _num(tech.get("volatility_20d"), 28.0)
        vol_20d = float(raw_vol20) if raw_vol20 is not None else 28.0
        f_pe = _num(deep.get("forward_pe"))

        # 1. Human-readable causal meaning (replacing robotic score strings!)
        parts = []
        if rev_yoy is not None and op_margin is not None:
            if rev_yoy >= 15 and op_margin >= 15:
                parts.append(f"실제 공시 매출이 전년 대비 +{rev_yoy:.1f}% 늘고 영업이익률이 {op_margin:.1f}%에 달해 본업 돈을 버는 힘이 매우 강력합니다.")
            elif rev_yoy >= 5:
                parts.append(f"공시 매출이 +{rev_yoy:.1f}% 성장하고 영업이익률 {op_margin:.1f}%를 기록하며 안정적인 이익 체력을 유지 중입니다.")
            elif rev_yoy < 0:
                parts.append(f"최근 공시 매출이 {rev_yoy:.1f}% 감소해 본업 성장세 회복을 다음 실적에서 꼭 확인해야 합니다.")
            else:
                parts.append(f"공시 영업이익률은 {op_margin:.1f}% 수준이며 완만한 실적 흐름을 보이고 있습니다.")
        elif op_margin is not None:
            parts.append(f"본업 영업이익률이 {op_margin:.1f}% 수준으로 확인됩니다.")

        if margin_mom is not None and q_op_margin is not None:
            margin_basis_lbl = (
                "전년 동기 대비"
                if str(filing.get("margin_momentum_basis") or "") in {"yoy_quarter", "yoy_annual"}
                else "올해 누적 평균 대비"
            )
            if margin_mom >= 1.5:
                parts.append(f"특히 가장 최근 분기(3개월 단독) 영업이익률이 {q_op_margin:.1f}%로 {margin_basis_lbl} {margin_mom:+.1f}%p 높아져 분기 이익 모멘텀이 개선 중입니다.")
            elif margin_mom <= -2.0:
                parts.append(f"최근 분기(3개월 단독) 영업이익률({q_op_margin:.1f}%)이 {margin_basis_lbl} {margin_mom:+.1f}%p 낮아져 단기 마진 둔화 여부를 다음 실적에서 점검해야 합니다.")

        if dist_200 is not None:
            if dist_200 > 22:
                parts.append(f"현재 주가가 1년 평균선(200일선)보다 +{dist_200:.1f}% 높아 단기 이격도 부담이 커진 구간입니다.")
            elif dist_200 >= 0:
                parts.append(f"주가가 200일 장기 평균선 위(+{dist_200:.1f}%)에서 건전한 상승 추세를 유지하고 있습니다.")
            else:
                parts.append(f"주가가 200일 평균선 아래({dist_200:.1f}%)로 조정을 받은 상태라 가격 부담은 줄었으나 추세 반등 확인이 필요합니다.")

        is_kr_export = ticker in {"005930.KS", "000660.KS", "005380.KS", "000270.KS", "042700.KS", "012450.KS", "267260.KS", "009540.KS"}
        kis_supply = deep.get("kis_supply") or {}
        supply_score = _num(kis_supply.get("supply_score"))
        if kis_supply.get("summary_ko"):
            parts.append(str(kis_supply["summary_ko"]))
        elif is_kr_export and usdkrw_live is not None and usdkrw_live >= 1400:
            parts.append("현재 고환율(원화 약세) 환경은 달러 매출 비중이 큰 이 기업의 원화 환산 실적에 긍정적 방어막이 됩니다.")
        elif rates_score < 45 and f_pe is not None and f_pe >= 32:
            parts.append(f"예상 PER({f_pe:.1f}배)이 높은 편이라 금리 상승 시 밸류에이션 변동성이 커질 수 있는 구간입니다.")
        elif debt_ratio is not None and debt_ratio <= 35:
            parts.append(f"자산 대비 부채비율이 {debt_ratio:.1f}%로 낮아 고금리 환경에서도 재무 안전성이 뛰어납니다.")

        plain_meaning = " ".join(parts) or "시세와 공시 재무를 결합해 장기 보유 매력과 진입 타이밍을 점검하는 관심 기업입니다."

        # 2. Expected 1-month normal volatility band (1-sigma monthly = annual_vol / sqrt(12))
        monthly_sigma_pct = round(max(3.5, min(25.0, vol_20d / math.sqrt(12))), 1)
        band_text = f"±{monthly_sigma_pct}%"
        if price and price > 0:
            lo_p = price * (1 - monthly_sigma_pct / 100)
            hi_p = price * (1 + monthly_sigma_pct / 100)
            if currency == "KRW":
                band_text = f"{lo_p:,.0f}원 ~ {hi_p:,.0f}원 (±{monthly_sigma_pct}%)"
            else:
                band_text = f"${lo_p:,.2f} ~ ${hi_p:,.2f} (±{monthly_sigma_pct}%)"

        # 3. 3-Path Stock Scenario Probabilities (Bull / Base / Caution = 100%), tilting by institutional supply when present
        supply_tilt = ((supply_score - 50.0) * 0.22) if supply_score is not None else 0.0
        bull_raw = _clamp(18.0 + (score - 45.0) * 0.95 + supply_tilt - max(0.0, (dist_200 or 0.0) - 22.0) * 0.6, 12.0, 58.0)
        bear_raw = _clamp(20.0 + (62.0 - score) * 0.85 - supply_tilt * 0.8 + max(0.0, (dist_200 or 0.0) - 20.0) * 0.5, 13.0, 56.0)
        base_raw = max(24.0, 100.0 - bull_raw - bear_raw)
        s_tot = bull_raw + base_raw + bear_raw
        p_bull = round(bull_raw / s_tot * 100)
        p_bear = round(bear_raw / s_tot * 100)
        p_base = 100 - p_bull - p_bear

        stock_scenarios = [
            {
                "base_type": "박스권·확인",
                "type": "박스권·확인",
                "tone": "caution",
                "name": "실적 확인하며 박스권·완만한 흐름",
                "prob": p_base,
                "desc": f"단기 급등락보다 {band_text} 범위 내에서 매물을 소화하며 다음 분기 실적을 확인하는 흐름",
            },
            {
                "base_type": "긍정 돌파",
                "type": "긍정 돌파",
                "tone": "positive",
                "name": "실적·수급 호조로 전고점 상승 시도",
                "prob": p_bull,
                "desc": "업황 수요 강세와 금리 안정이 맞물리며 기관·외국인 매수세로 추세가 한 단계 레벨업되는 흐름",
            },
            {
                "base_type": "하방 주의",
                "type": "하방 주의",
                "tone": "negative",
                "name": "거시 역풍·차익실현에 따른 가격 조정",
                "prob": p_bear,
                "desc": "금리 부담이나 실적 기대치 미달로 주요 지지선 부근까지 지지력을 테스트하러 내려오는 흐름",
            },
        ]
        stock_scenarios.sort(key=lambda x: (-x["prob"], x["base_type"]))
        stock_scenarios[0]["type"] = f"1순위 · {stock_scenarios[0]['base_type']}"

        outlooks[ticker] = {
            "plain_meaning": plain_meaning,
            "monthly_band": band_text,
            "monthly_sigma_pct": monthly_sigma_pct,
            "scenarios": stock_scenarios,
            "top_scenario": stock_scenarios[0],
        }
    return outlooks


def build_forecast_report(analysis: dict[str, Any]) -> dict[str, Any]:
    drivers = build_core_drivers(analysis)
    simulation = simulate_scenarios(drivers, analysis)
    stock_outlooks = build_stock_outlooks(analysis, drivers)

    top1 = simulation["top_scenarios"][0]
    top2 = simulation["top_scenarios"][1] if len(simulation["top_scenarios"]) > 1 else top1
    decision_center = analysis.get("decision_center") or {}
    decision_status = str(decision_center.get("status") or "").strip()
    is_hold_gate = decision_status not in {"의사결정 보조 사용 가능", "제한적 사용"}
    market = analysis.get("market")
    raw_m_score = getattr(market, "score", None)
    m_score = float(raw_m_score) if raw_m_score not in (None, "") else 50.0

    strongest = max(drivers, key=lambda d: d["score"])
    weakest = min(drivers, key=lambda d: d["score"])

    if is_hold_gate:
        headline_title = "[판단 보류 · 데이터 갱신 필요] 최신 유효 지표 확보 전 신규 매수·비중 확대를 중단합니다"
        headline_meaning = (
            f"{decision_center.get('guidance') or '데이터 수집 공백이나 기한 만료가 감지되어 투자 비중 권고를 보류했습니다.'} "
            f"직전 수집본 참고 시나리오는 「{top1['name']}」(모형 비중 {top1['probability']}%)이나, [전체 정보 새로고침]으로 최신 지표를 확인한 뒤 판단하세요."
        )
        effective_cash_guide = "판단 보류 — 데이터 갱신 및 원문 확인 전 신규 비중 조정 보류"
        quick_3lines = [
            f"① 현재 운용 판단: {effective_cash_guide}",
            "② 우선 확인 조치: 상단 [전체 정보 새로고침] 실행 및 4번 탭 데이터 수집·API 연결 상태를 먼저 복구하세요.",
            "③ 오늘 피할 행동: 지연·누락된 지표를 근거로 한 신규 매수나 종목 추격 진입을 삼가세요.",
        ]
        action_takeaway = {
            "badge": "실전 행동 결론",
            "tone": "negative",
            "title": effective_cash_guide,
            "meaning": "데이터 수집·유효성 기준이 충족될 때까지 기존 보유 현황과 공식 공시 원문 점검만 허용됩니다.",
        }
    else:
        headline_title = f"현재 모형 가중 1순위 흐름은 「{top1['name']}」 (비중 {top1['probability']}%) 입니다"
        headline_meaning = (
            f"지금 시장은 '{strongest['title'][2:]}'({strongest['score']}점)이 버팀목이 되는 반면, "
            f"'{weakest['title'][2:]}'({weakest['score']}점)이 발목을 잡는 구조입니다. "
            f"따라서 1순위 시나리오(모형 비중 {top1['probability']}%)와 2순위 '{top2['name']}'({top2['probability']}%)를 함께 염두에 두고 대응하는 것이 가장 현명합니다."
        )
        effective_cash_guide = top1["cash_guide"]
        sectors = analysis.get("sector_analysis") or []
        lead_sectors = [s.get("name") for s in sectors[:2] if s.get("name")]
        screener_items = ((analysis.get("screener") or {}).get("items") or [])
        lead_picks = [f"{r.get('name')}(타이밍 {r.get('discovery_score')}점)" for r in screener_items if r.get("signal_tone") == "positive"][:3]
        quick_3lines = [
            f"① 자산 배분 원칙: {effective_cash_guide}",
            f"② 우선 주목 대상: {', '.join(lead_sectors) if lead_sectors else '실적 우량 대장주'}" + (f" · 발굴 상위 {', '.join(lead_picks)}" if lead_picks else ""),
            "③ 오늘 피할 행동: " + (
                "급등한 종목의 추격 매수와 한 번에 몰빵 진입을 피하고 2~3회 분할 가격대를 지켜 대응하세요."
                if m_score >= 48
                else "바닥 예단 물타기와 레버리지(빚투)를 삼가고 현금과 손절 기준선을 최우선으로 지키세요."
            ),
        ]
        action_takeaway = {
            "badge": "실전 행동 결론",
            "tone": "caution" if m_score < 60 else "positive",
            "title": effective_cash_guide,
            "meaning": f"{top1['action_plan']}" + (f" (현재 상대 우위 업종: {', '.join(lead_sectors)})" if lead_sectors else ""),
        }

    takeaways = [
        {
            "badge": "핵심 버팀목",
            "tone": "positive",
            "title": f"{strongest['title'][2:]} ({strongest['key_figure']})",
            "meaning": strongest["meaning"],
        },
        {
            "badge": "가장 큰 걸림돌",
            "tone": "negative" if weakest["score"] < 48 else "caution",
            "title": f"{weakest['title'][2:]} ({weakest['key_figure']})",
            "meaning": weakest["meaning"],
        },
        action_takeaway,
    ]

    return {
        "headline": {
            "title": headline_title,
            "meaning": headline_meaning,
            "cash_guide": effective_cash_guide,
            "primary_scenario_name": top1["name"],
            "primary_probability": top1["probability"],
            "quick_3lines": quick_3lines,
            "decision_gated": is_hold_gate,
        },
        "takeaways": takeaways,
        "drivers": drivers,
        "scenarios": simulation,
        "stock_outlooks": stock_outlooks,
    }
