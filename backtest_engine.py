from __future__ import annotations

import json
import math
import statistics
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
BACKTEST_PATH = DATA_DIR / "backtest_report.json"

SERIES_SPECS = {
    "sp500": "^GSPC",
    "kospi": "^KS11",
    "us10y": "^TNX",
    "vix": "^VIX",
    "hyg": "HYG",
    "usdkrw": "KRW=X",
}

MAX_HOLIDAY_FFILL_DAYS = 5


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _to_exchange_date(timestamp: int, symbol: str, meta_tz: str = "") -> str:
    if ZoneInfo is not None and meta_tz:
        try:
            return datetime.fromtimestamp(int(timestamp), tz=ZoneInfo(meta_tz)).strftime("%Y-%m-%d")
        except Exception:
            pass
    dt_utc = datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
    sym_up = symbol.upper()
    if sym_up in {"^KS11", "^KQ11"} or sym_up.endswith((".KS", ".KQ")) or "Seoul" in meta_tz:
        return (dt_utc + timedelta(hours=9)).strftime("%Y-%m-%d")
    if sym_up == "KRW=X" or "London" in meta_tz:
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


def _fetch_daily_bars(symbol: str, years: str = "10y") -> dict[str, dict[str, float]]:
    """
    Fetch daily OHLC bars directly and map each bar to its native exchange trading date.
    Weekly points are resampled from these daily closes (<= Friday), completely eliminating
    Yahoo Finance `interval=1wk` week-start timestamp shifts (+1 week look-ahead).
    """
    encoded = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range={years}&interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "InvestmentDirectionDashboard/2027"})
    with urllib.request.urlopen(req, timeout=16) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    result = (payload.get("chart", {}).get("result") or [{}])[0]
    meta_tz = str((result.get("meta") or {}).get("exchangeTimezoneName") or "")
    timestamps = result.get("timestamp") or []
    quote = (result.get("indicators", {}).get("quote") or [{}])[0]
    closes = quote.get("close") or []
    opens = quote.get("open") or []
    out: dict[str, dict[str, float]] = {}
    for idx, ts in enumerate(timestamps):
        if idx >= len(closes) or closes[idx] is None:
            continue
        c_val = float(closes[idx])
        if math.isnan(c_val) or c_val <= 0:
            continue
        o_raw = opens[idx] if idx < len(opens) and opens[idx] is not None else c_val
        o_val = float(o_raw) if (o_raw is not None and not math.isnan(float(o_raw)) and float(o_raw) > 0) else c_val
        if symbol == "^TNX":
            if c_val > 15.0:
                c_val = c_val / 10.0
            if o_val > 15.0:
                o_val = o_val / 10.0
        day_key = _to_exchange_date(int(ts), symbol, meta_tz)
        out[day_key] = {"open": o_val, "close": c_val}
    return out


def _point_in_time_score(
    idx: int,
    sp: list[float],
    ks: list[float],
    tnx: list[float],
    vix: list[float],
    hyg: list[float],
    fx: list[float],
    *,
    ma_window: int = 40,
    mom_window: int = 12,
) -> float:
    """
    Strictly point-in-time (zero look-ahead) historical Market Temperature Proxy Score (0..100)
    using only market observations [0 .. idx].
    """
    w40 = max(0, idx - (ma_window - 1))
    w12 = max(0, idx - mom_window)

    sp_ma40 = sum(sp[w40 : idx + 1]) / (idx - w40 + 1)
    ks_ma40 = sum(ks[w40 : idx + 1]) / (idx - w40 + 1)
    hyg_ma40 = sum(hyg[w40 : idx + 1]) / (idx - w40 + 1)
    fx_ma40 = sum(fx[w40 : idx + 1]) / (idx - w40 + 1)
    tnx_ma40 = sum(tnx[w40 : idx + 1]) / (idx - w40 + 1)

    # 1. Rates pressure (US 10Y level + 3M rate shock)
    y_now = tnx[idx]
    y_chg_3m = y_now - tnx[w12]
    rates_sc = _clamp(66.0 - max(0.0, y_now - 3.0) * 6.5 - y_chg_3m * 14.0 - (y_now - tnx_ma40) * 7.0, 18.0, 86.0)

    # 2. Credit & Liquidity safety net (HYG relative to 40W MA + 12W momentum)
    hyg_ratio = hyg[idx] / hyg_ma40 if hyg_ma40 else 1.0
    hyg_12w = (hyg[idx] / hyg[w12] - 1.0) * 100.0 if hyg[w12] else 0.0
    liq_sc = _clamp(54.0 + (hyg_ratio - 1.0) * 320.0 + hyg_12w * 2.4, 15.0, 88.0)

    # 3. Trend & Breadth (S&P 500 + KOSPI 40W trend, penalizing extreme >16% overheating slightly)
    sp_dist = (sp[idx] / sp_ma40 - 1.0) * 100.0 if sp_ma40 else 0.0
    ks_dist = (ks[idx] / ks_ma40 - 1.0) * 100.0 if ks_ma40 else 0.0
    trend_sc = _clamp(53.0 + sp_dist * 1.45 + ks_dist * 0.75 - max(0.0, sp_dist - 16.0) * 0.9, 18.0, 88.0)

    # 4. Sentiment & Volatility (VIX regime)
    v_now = vix[idx]
    if v_now <= 16.0:
        sent_sc = 72.0
    elif v_now <= 21.0:
        sent_sc = 58.0 - (v_now - 16.0) * 2.2
    elif v_now <= 29.0:
        sent_sc = 47.0 - (v_now - 21.0) * 2.4
    else:
        sent_sc = _clamp(28.0 - (v_now - 29.0) * 0.8, 14.0, 28.0)

    # 5. FX stability (USD/KRW surge vs 40W average)
    fx_dist = (fx[idx] / fx_ma40 - 1.0) * 100.0 if fx_ma40 else 0.0
    fx_sc = _clamp(55.0 - fx_dist * 2.5, 20.0, 82.0)

    composite = (
        rates_sc * 0.22
        + liq_sc * 0.26
        + trend_sc * 0.24
        + sent_sc * 0.16
        + fx_sc * 0.12
    )
    return round(_clamp(composite, 15.0, 90.0), 1)


def _max_drawdown_pct(equity_curve: list[float]) -> float:
    peak = equity_curve[0] if equity_curve else 1.0
    mdd = 0.0
    for val in equity_curve:
        if val > peak:
            peak = val
        dd = (val / peak - 1.0) * 100.0
        if dd < mdd:
            mdd = dd
    return round(mdd, 1)


def _annualized_stats(weekly_returns: list[float], equity_curve: list[float], rf_ann_pct: float = 2.4) -> dict[str, float]:
    n = len(weekly_returns)
    if n < 10:
        return {
            "total_return_pct": 0.0,
            "cagr_pct": 0.0,
            "volatility_pct": 0.0,
            "mdd_pct": 0.0,
            "sharpe": 0.0,
            "calmar": 0.0,
        }
    years = n / 52.0
    total_mult = equity_curve[-1] / equity_curve[0]
    cagr = (total_mult ** (1.0 / max(0.25, years)) - 1.0) * 100.0
    rf_weekly = (rf_ann_pct / 100.0) / 52.0
    excess_w = [r - rf_weekly for r in weekly_returns]
    mean_ex = sum(excess_w) / n
    var_ex = sum((x - mean_ex) ** 2 for x in excess_w) / max(1, n - 1)
    std_ex = math.sqrt(var_ex)
    vol_ann = std_ex * math.sqrt(52.0) * 100.0
    # Standard arithmetic weekly excess-return Sharpe annualized by sqrt(52)
    sharpe = (mean_ex / std_ex) * math.sqrt(52.0) if std_ex > 1e-12 else 0.0
    mdd = _max_drawdown_pct(equity_curve)
    calmar = cagr / abs(mdd) if mdd < 0 else 0.0
    return {
        "total_return_pct": round((total_mult - 1.0) * 100.0, 1),
        "cagr_pct": round(cagr, 1),
        "volatility_pct": round(vol_ann, 1),
        "mdd_pct": mdd,
        "sharpe": round(sharpe, 2),
        "calmar": round(calmar, 2),
    }


def align_daily_and_weekly_series(
    raw_daily: dict[str, dict[str, dict[str, float]]],
    max_ffill_days: int = MAX_HOLIDAY_FFILL_DAYS,
) -> tuple[list[dict[str, Any]], list[int]]:
    """
    Build a unified daily table across all 6 market series with bounded holiday forward-fill
    (<= max_ffill_days calendar days) and extract each ISO week's last trading day (<= Friday).
    """
    equity_days = sorted(set(raw_daily["sp500"].keys()) | set(raw_daily["kospi"].keys()))
    daily_rows: list[dict[str, Any]] = []
    last_seen: dict[str, tuple[date, dict[str, float]]] = {}

    for day_k in equity_days:
        try:
            cur_dt = date.fromisoformat(day_k)
        except ValueError:
            continue
        if cur_dt.weekday() > 4:
            continue
        cur_vals: dict[str, dict[str, float]] = {}
        ok = True
        for key in SERIES_SPECS:
            bar = raw_daily[key].get(day_k)
            if bar is not None:
                cur_vals[key] = bar
                last_seen[key] = (cur_dt, bar)
            elif key in last_seen and (cur_dt - last_seen[key][0]).days <= max_ffill_days:
                prev_close = last_seen[key][1]["close"]
                cur_vals[key] = {"open": prev_close, "close": prev_close}
            else:
                ok = False
                break
        if not ok:
            continue
        daily_rows.append(
            {
                "date": day_k,
                "iso_week": f"{cur_dt.isocalendar()[0]:04d}-W{cur_dt.isocalendar()[1]:02d}",
                "sp500": cur_vals["sp500"]["close"],
                "sp500_open": cur_vals["sp500"]["open"],
                "kospi": cur_vals["kospi"]["close"],
                "kospi_open": cur_vals["kospi"]["open"],
                "us10y": cur_vals["us10y"]["close"],
                "vix": cur_vals["vix"]["close"],
                "hyg": cur_vals["hyg"]["close"],
                "usdkrw": cur_vals["usdkrw"]["close"],
            }
        )

    week_to_last_idx: dict[str, int] = {}
    for idx, row in enumerate(daily_rows):
        week_to_last_idx[row["iso_week"]] = idx
    week_end_indices = [week_to_last_idx[wk] for wk in sorted(week_to_last_idx)]
    return daily_rows, week_end_indices


def run_historical_backtest() -> dict[str, Any]:
    raw_daily: dict[str, dict[str, dict[str, float]]] = {}
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {executor.submit(_fetch_daily_bars, sym, "10y"): key for key, sym in SERIES_SPECS.items()}
        for fut in as_completed(futures):
            key = futures[fut]
            try:
                raw_daily[key] = fut.result()
            except Exception as exc:
                errors.append(f"{key}: {exc}")

    if len(raw_daily) < len(SERIES_SPECS):
        cached = load_backtest_report()
        if cached.get("status") == "검증 완료":
            cached["cache_retained"] = True
            return cached
        return {"status": "데이터 수집 대기", "errors": errors, "buckets": []}

    daily_rows, week_end_indices = align_daily_and_weekly_series(raw_daily)
    n = len(week_end_indices)
    if n < 120:
        return {"status": "표본 부족", "errors": ["10년 일간→주간 정렬 표본이 부족합니다."], "buckets": []}

    aligned_weeks = [daily_rows[idx]["iso_week"] for idx in week_end_indices]
    aligned_dates = [daily_rows[idx]["date"] for idx in week_end_indices]
    sp = [float(daily_rows[idx]["sp500"]) for idx in week_end_indices]
    ks = [float(daily_rows[idx]["kospi"]) for idx in week_end_indices]
    tnx = [float(daily_rows[idx]["us10y"]) for idx in week_end_indices]
    vix = [float(daily_rows[idx]["vix"]) for idx in week_end_indices]
    hyg = [float(daily_rows[idx]["hyg"]) for idx in week_end_indices]
    fx = [float(daily_rows[idx]["usdkrw"]) for idx in week_end_indices]

    warmup = 40
    scores: list[float] = [50.0] * n
    for i in range(warmup, n):
        scores[i] = _point_in_time_score(i, sp, ks, tnx, vix, hyg, fx, ma_window=40, mom_window=12)

    # Tradable execution index for signal computed after week i's Friday global close:
    # next week's first trading day open (strictly after both Korea & US Friday closes!).
    exec_indices: list[int | None] = [
        (w_idx + 1) if (w_idx + 1) < len(daily_rows) else None
        for w_idx in week_end_indices
    ]

    def _exec_prices(week_pos: int) -> tuple[float, float] | None:
        e_idx = exec_indices[week_pos]
        if e_idx is None:
            return None
        row = daily_rows[e_idx]
        return float(row["sp500_open"]), float(row["kospi_open"])

    # 1. Regime Bucket Forward Return Analysis (4W = 1M, 13W = 3M, executed from next-week open!)
    bucket_defs = [
        ("bull", "우호 구간 (60점 이상)", 60.0, 101.0, "주식 75% · 현금 25%"),
        ("neutral", "중립·선별 구간 (48~59점)", 48.0, 60.0, "주식 55% · 현금 45%"),
        ("defensive", "방어·경계 구간 (48점 미만)", 0.0, 48.0, "주식 30% · 현금 70%"),
    ]
    buckets_out: list[dict[str, Any]] = []
    forward_eligible_total = 0
    for i in range(warmup, n - 13):
        if _exec_prices(i) is not None and _exec_prices(i + 13) is not None:
            forward_eligible_total += 1

    for bid, label, lo, hi, alloc_rule in bucket_defs:
        sp_1m, sp_3m, ks_3m, blend_3m = [], [], [], []
        non_overlap_blend_3m: list[float] = []
        last_non_overlap_i = -999
        for i in range(warmup, n - 13):
            sc = scores[i]
            if not (lo <= sc < hi):
                continue
            p0 = _exec_prices(i)
            p4 = _exec_prices(i + 4)
            p13 = _exec_prices(i + 13)
            if p0 is None or p4 is None or p13 is None:
                continue
            r_sp1 = (p4[0] / p0[0] - 1.0) * 100.0
            r_sp3 = (p13[0] / p0[0] - 1.0) * 100.0
            r_ks3 = (p13[1] / p0[1] - 1.0) * 100.0
            b3 = 0.5 * r_sp3 + 0.5 * r_ks3
            sp_1m.append(r_sp1)
            sp_3m.append(r_sp3)
            ks_3m.append(r_ks3)
            blend_3m.append(b3)
            if i - last_non_overlap_i >= 13:
                non_overlap_blend_3m.append(b3)
                last_non_overlap_i = i
        cnt = len(sp_3m)
        buckets_out.append(
            {
                "id": bid,
                "label": label,
                "alloc_rule": alloc_rule,
                "sample_weeks": cnt,
                "independent_3m_samples": len(non_overlap_blend_3m),
                "share_pct": round(cnt / max(1, forward_eligible_total) * 100.0, 1),
                "sp500_avg_1m": round(sum(sp_1m) / cnt, 2) if cnt else 0.0,
                "sp500_avg_3m": round(sum(sp_3m) / cnt, 2) if cnt else 0.0,
                "sp500_win_3m": round(sum(1 for x in sp_3m if x > 0) / cnt * 100.0, 1) if cnt else 0.0,
                "kospi_avg_3m": round(sum(ks_3m) / cnt, 2) if cnt else 0.0,
                "kospi_win_3m": round(sum(1 for x in ks_3m if x > 0) / cnt * 100.0, 1) if cnt else 0.0,
                "blend_avg_3m": round(sum(blend_3m) / cnt, 2) if cnt else 0.0,
                "blend_median_3m": round(statistics.median(blend_3m), 2) if cnt else 0.0,
                "blend_win_3m": round(sum(1 for x in blend_3m if x > 0) / cnt * 100.0, 1) if cnt else 0.0,
                "non_overlap_win_3m": (
                    round(sum(1 for x in non_overlap_blend_3m if x > 0) / len(non_overlap_blend_3m) * 100.0, 1)
                    if non_overlap_blend_3m
                    else 0.0
                ),
                "worst_blend_3m": round(min(blend_3m), 1) if cnt else 0.0,
            }
        )

    # 2. Walk-Forward Strategy Simulation (50% S&P 500 + 50% KOSPI, local-currency equal sleeve)
    # Signal at week t Friday close -> executed at week t+1 Monday open -> held until week t+2 Monday open.
    tx_cost_rate = 0.0015
    rf_weekly = 0.024 / 52.0
    bh_curve = [1.0]
    fixed55_curve = [1.0]
    strat_curve = [1.0]
    bh_rets: list[float] = []
    fixed55_rets: list[float] = []
    strat_rets: list[float] = []
    eq_weights_used: list[float] = []

    crisis_total_weeks = 0
    crisis_defense_weeks = 0
    crisis_missed_weeks = 0
    defensive_up_weeks = 0
    crisis_avoided_loss_sum = 0.0
    rebalance_count = 0
    cumulative_fee_pct = 0.0
    drifted_eq_w: float | None = None
    drifted_fixed_w: float | None = None

    sim_start_date = ""
    sim_end_date = ""
    for i in range(warmup, n - 1):
        p_enter = _exec_prices(i)
        p_exit = _exec_prices(i + 1)
        if p_enter is None or p_exit is None:
            continue
        if not sim_start_date:
            sim_start_date = daily_rows[exec_indices[i]]["date"]  # type: ignore[index]
        sim_end_date = daily_rows[exec_indices[i + 1]]["date"]  # type: ignore[index]

        r_sp = p_exit[0] / p_enter[0] - 1.0
        r_ks = p_exit[1] / p_enter[1] - 1.0
        r_mkt = 0.5 * r_sp + 0.5 * r_ks

        sc = scores[i]
        if sc >= 60.0:
            eq_w = 0.75
        elif sc >= 48.0:
            eq_w = 0.55
        else:
            eq_w = 0.30
        eq_weights_used.append(eq_w)

        turnover = eq_w if drifted_eq_w is None else abs(eq_w - drifted_eq_w)
        if drifted_eq_w is not None and abs(eq_w - round(drifted_eq_w, 2)) >= 0.05:
            rebalance_count += 1
        fee_drag = turnover * tx_cost_rate
        cumulative_fee_pct += fee_drag * 100.0

        gross_strat = 1.0 + eq_w * r_mkt + (1.0 - eq_w) * rf_weekly
        r_strat = (gross_strat - 1.0) - fee_drag
        drifted_eq_w = (eq_w * (1.0 + r_mkt)) / gross_strat if gross_strat > 0 else eq_w

        # Fixed 55% Equity / 45% Cash benchmark (same neutral exposure, drift-rebalanced weekly with same tx cost)
        fixed_target = 0.55
        fixed_turn = fixed_target if drifted_fixed_w is None else abs(fixed_target - drifted_fixed_w)
        gross_fixed = 1.0 + fixed_target * r_mkt + (1.0 - fixed_target) * rf_weekly
        r_fixed = (gross_fixed - 1.0) - fixed_turn * tx_cost_rate
        drifted_fixed_w = (fixed_target * (1.0 + r_mkt)) / gross_fixed if gross_fixed > 0 else fixed_target

        bh_rets.append(r_mkt)
        fixed55_rets.append(r_fixed)
        strat_rets.append(r_strat)
        bh_curve.append(bh_curve[-1] * (1.0 + r_mkt))
        fixed55_curve.append(fixed55_curve[-1] * (1.0 + r_fixed))
        strat_curve.append(strat_curve[-1] * (1.0 + r_strat))

        if r_mkt < -0.015:
            crisis_total_weeks += 1
            if sc < 48.0:
                crisis_defense_weeks += 1
                crisis_avoided_loss_sum += (r_strat - r_mkt) * 100.0
            else:
                crisis_missed_weeks += 1
        elif sc < 48.0 and r_mkt > 0.015:
            defensive_up_weeks += 1

    if bh_rets:
        bh_rets[0] -= tx_cost_rate
    bh_curve_net = [1.0]
    for r_b in bh_rets:
        bh_curve_net.append(bh_curve_net[-1] * (1.0 + r_b))

    bh_stats = _annualized_stats(bh_rets, bh_curve_net)
    fixed55_stats = _annualized_stats(fixed55_rets, fixed55_curve)
    strat_stats = _annualized_stats(strat_rets, strat_curve)
    avg_equity_weight_pct = round(sum(eq_weights_used) / max(1, len(eq_weights_used)) * 100.0, 1)
    mdd_reduction_pct = round(abs(bh_stats["mdd_pct"]) - abs(strat_stats["mdd_pct"]), 1)
    mdd_reduction_vs_fixed_pct = round(abs(fixed55_stats["mdd_pct"]) - abs(strat_stats["mdd_pct"]), 1)

    bull_b = next((b for b in buckets_out if b["id"] == "bull"), {})
    def_b = next((b for b in buckets_out if b["id"] == "defensive"), {})
    regime_spread_3m = round(float(bull_b.get("blend_avg_3m", 0.0)) - float(def_b.get("blend_avg_3m", 0.0)), 2)

    forward_sample_weeks = sum(int(b.get("sample_weeks", 0)) for b in buckets_out)
    unsettled_weeks = max(0, len(bh_rets) - forward_sample_weeks)
    summary_ko = (
        f"최근 약 10년({aligned_dates[warmup]} ~ {aligned_dates[-1]}, 주간 체결 시뮬레이션 {len(bh_rets)}주 · 3개월 선행 수익률 확정 표본 {forward_sample_weeks}주, "
        f"최근 {unsettled_weeks}주는 3개월 미도래 제외) 한·미 거래소 현지 일자 기준으로 정렬한 6종 시장 대용치(금리·신용·추세·VIX·환율)를 사용해 "
        f"금요일 글로벌 마감 후 신호 산출 → 다음 주 첫 거래일 시가 리밸런싱(시간대 미래 참조 0%), 편도 거래비용 0.15%(국면 전환 {rebalance_count}회 · 누적 드리프트 비용 {cumulative_fee_pct:.2f}%p 차감) 및 현금 이자(연 2.4%) 기준으로 검증했습니다. "
        f"주식 100%(50:50 지수) 대비 최대낙폭(MDD)을 {bh_stats['mdd_pct']}% → {strat_stats['mdd_pct']}%({mdd_reduction_pct:+.1f}%p 완화), "
        f"동일 중립 비중 고정(주식 55%·현금 45%, MDD {fixed55_stats['mdd_pct']}% · 연복리 {fixed55_stats['cagr_pct']}%) 대비로도 MDD를 {mdd_reduction_vs_fixed_pct:+.1f}%p 낮추고 "
        f"연복리 {strat_stats['cagr_pct']}% · 샤프 {strat_stats['sharpe']} · 칼마 {strat_stats['calmar']}(평균 주식 비중 {avg_equity_weight_pct}%)를 기록했습니다. "
        f"(주간 -1.5% 이상 급락 {crisis_total_weeks}주 중 {crisis_defense_weeks}주 방어 성공 · {crisis_missed_weeks}주 중립/우호 구간 발생 · 방어 구간 중 +1.5% 반등 {defensive_up_weeks}주. "
        f"본 검증은 현재 실시간 26개 거시·유동성 모델 중 10년 일간 이력이 존재하는 시장 가격 6종 대용치(Historical Proxy) 검증이며 가격 지수 기준 배당·세금·원달러 환헤지 비용은 별도입니다.)"
    )

    weekly_series = [
        {
            "d": aligned_dates[i],
            "w": aligned_weeks[i],
            "s": scores[i],
            "sp": round(sp[i], 1),
            "ks": round(ks[i], 1),
            "vix": round(vix[i], 1),
            "y10": round(tnx[i], 2),
            "fx": round(fx[i], 1),
        }
        for i in range(warmup, n)
    ]

    # 3. 1.5-Year Daily Point-in-Time Market Temperature Proxy Series from the EXACT same aligned daily table
    daily_series: list[dict[str, Any]] = []
    d_sp = [float(r["sp500"]) for r in daily_rows]
    d_ks = [float(r["kospi"]) for r in daily_rows]
    d_tnx = [float(r["us10y"]) for r in daily_rows]
    d_vix = [float(r["vix"]) for r in daily_rows]
    d_hyg = [float(r["hyg"]) for r in daily_rows]
    d_fx = [float(r["usdkrw"]) for r in daily_rows]
    start_daily_idx = max(200, len(daily_rows) - 400)
    for i in range(start_daily_idx, len(daily_rows)):
        sc_d = _point_in_time_score(
            i, d_sp, d_ks, d_tnx, d_vix, d_hyg, d_fx, ma_window=200, mom_window=60
        )
        daily_series.append(
            {
                "d": daily_rows[i]["date"],
                "s": sc_d,
                "sp": round(d_sp[i], 1),
                "ks": round(d_ks[i], 1),
                "vix": round(d_vix[i], 1),
                "y10": round(d_tnx[i], 2),
                "fx": round(d_fx[i], 1),
            }
        )

    payload = {
        "status": "검증 완료",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "period_start": aligned_weeks[warmup],
        "period_end": aligned_weeks[-1],
        "date_start": aligned_dates[warmup],
        "date_end": aligned_dates[-1],
        "execution_start": sim_start_date,
        "execution_end": sim_end_date,
        "evaluated_weeks": len(bh_rets),
        "forward_sample_weeks": forward_sample_weeks,
        "avg_equity_weight_pct": avg_equity_weight_pct,
        "transaction_cost_bps": 15,
        "cash_yield_pct": 2.4,
        "rebalance_count": rebalance_count,
        "cumulative_fee_pct": round(cumulative_fee_pct, 2),
        "methodology": (
            "10년 거래소 현지 일자 일간 종가 → 금요일 주간 마감 산출 → 차주 첫 거래일 시가 집행(시간대 미래 참조 0%) · "
            "드리프트 반영 매매비용(편도 0.15%) 차감 · 현금 연 2.4% 반영(6종 시장 대용치 · 가격 지수 기준, 배당·세금·환노출 별도)"
        ),
        "buckets": buckets_out,
        "buy_and_hold": bh_stats,
        "fixed_55_45": fixed55_stats,
        "regime_strategy": strat_stats,
        "mdd_reduction_pct": mdd_reduction_pct,
        "mdd_reduction_vs_fixed_pct": mdd_reduction_vs_fixed_pct,
        "regime_spread_3m_pct": regime_spread_3m,
        "crisis_total_weeks": crisis_total_weeks,
        "crisis_defense_weeks": crisis_defense_weeks,
        "crisis_missed_weeks": crisis_missed_weeks,
        "defensive_up_weeks": defensive_up_weeks,
        "crisis_avoided_loss_pct": round(crisis_avoided_loss_sum, 1),
        "summary_ko": summary_ko,
        "weekly_series": weekly_series,
        "daily_series": daily_series,
    }
    DATA_DIR.mkdir(exist_ok=True)
    tmp = BACKTEST_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(BACKTEST_PATH)
    return payload


def load_backtest_report() -> dict[str, Any]:
    if not BACKTEST_PATH.exists():
        return {"status": "아직 검증 전", "buckets": []}
    try:
        return json.loads(BACKTEST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"status": "아직 검증 전", "buckets": []}


if __name__ == "__main__":
    print(json.dumps(run_historical_backtest(), indent=2, ensure_ascii=False))
