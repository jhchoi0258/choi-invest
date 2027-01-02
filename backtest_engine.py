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


def _fetch_daily_bars(symbol: str, years: str = "10y") -> dict[str, dict[str, float | None]]:
    """
    Fetch daily OHLC bars directly and map each bar to its native exchange trading date.
    Missing opens remain `None` (never silently substituted with same-day close).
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
    out: dict[str, dict[str, float | None]] = {}
    for idx, ts in enumerate(timestamps):
        if idx >= len(closes) or closes[idx] is None:
            continue
        c_val = float(closes[idx])
        if math.isnan(c_val) or c_val <= 0:
            continue
        o_val: float | None = None
        if idx < len(opens) and opens[idx] is not None:
            cand_o = float(opens[idx])
            if not math.isnan(cand_o) and cand_o > 0:
                o_val = cand_o
        if symbol == "^TNX":
            if c_val > 15.0:
                c_val = c_val / 10.0
            if o_val is not None and o_val > 15.0:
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
    raw_daily: dict[str, dict[str, dict[str, float | None]]],
    max_ffill_days: int = MAX_HOLIDAY_FFILL_DAYS,
) -> tuple[list[dict[str, Any]], list[int]]:
    """
    Build a unified daily *observation* table across all 6 market series with bounded holiday
    forward-fill (<= max_ffill_days calendar days) of closing observations ONLY for regime scoring.
    Execution prices are NEVER read from forward-filled rows; see `find_next_market_execution`.
    """
    equity_days = sorted(set(raw_daily["sp500"].keys()) | set(raw_daily["kospi"].keys()))
    daily_rows: list[dict[str, Any]] = []
    last_seen: dict[str, tuple[date, float]] = {}

    for day_k in equity_days:
        try:
            cur_dt = date.fromisoformat(day_k)
        except ValueError:
            continue
        if cur_dt.weekday() > 4:
            continue
        cur_closes: dict[str, float] = {}
        obs_dates: dict[str, str] = {}
        ok = True
        for key in SERIES_SPECS:
            bar = raw_daily[key].get(day_k)
            if bar is not None and bar.get("close") is not None:
                c_val = float(bar["close"])
                cur_closes[key] = c_val
                obs_dates[key] = day_k
                last_seen[key] = (cur_dt, c_val)
            elif key in last_seen and (cur_dt - last_seen[key][0]).days <= max_ffill_days:
                cur_closes[key] = last_seen[key][1]
                obs_dates[key] = last_seen[key][0].isoformat()
            else:
                ok = False
                break
        if not ok:
            continue
        daily_rows.append(
            {
                "date": day_k,
                "iso_week": f"{cur_dt.isocalendar()[0]:04d}-W{cur_dt.isocalendar()[1]:02d}",
                "sp500": cur_closes["sp500"],
                "kospi": cur_closes["kospi"],
                "us10y": cur_closes["us10y"],
                "vix": cur_closes["vix"],
                "hyg": cur_closes["hyg"],
                "usdkrw": cur_closes["usdkrw"],
                "obs_dates": obs_dates,
            }
        )

    week_to_last_idx: dict[str, int] = {}
    for idx, row in enumerate(daily_rows):
        week_to_last_idx[row["iso_week"]] = idx
    week_end_indices = [week_to_last_idx[wk] for wk in sorted(week_to_last_idx)]
    return daily_rows, week_end_indices


def find_next_market_execution(
    market_bars: dict[str, dict[str, float | None]],
    after_date: str,
    max_delay_days: int = 14,
    sorted_dates: list[str] | None = None,
) -> dict[str, Any] | None:
    """
    Locate the next actual trading day strictly after `after_date` in a single market
    and return its genuine opening price. Holiday carries and missing-open bars are NEVER
    used as fill prices.
    """
    from bisect import bisect_right

    dates_list = sorted_dates if sorted_dates is not None else sorted(market_bars.keys())
    start_pos = bisect_right(dates_list, after_date)
    try:
        anchor_dt = date.fromisoformat(after_date)
    except ValueError:
        return None
    skipped_missing_open = 0
    for pos in range(start_pos, len(dates_list)):
        d_key = dates_list[pos]
        try:
            d_dt = date.fromisoformat(d_key)
        except ValueError:
            continue
        if (d_dt - anchor_dt).days > max_delay_days:
            return None
        bar = market_bars.get(d_key)
        if not bar:
            continue
        o_val = bar.get("open")
        if o_val is not None and not math.isnan(float(o_val)) and float(o_val) > 0:
            return {
                "date": d_key,
                "price": float(o_val),
                "basis": "open",
                "skipped_missing_open": skipped_missing_open,
            }
        skipped_missing_open += 1
    return None


def simulate_three_sleeve_week(
    target_eq_w: float,
    r_sp: float,
    r_ks: float,
    rf_weekly: float,
    tx_cost_rate: float,
    drifted_sleeves: tuple[float, float] | None,
) -> dict[str, Any]:
    """
    Simulate one weekly holding step for a 3-sleeve portfolio (50% S&P 500 of equity,
    50% KOSPI of equity, remainder Cash), charging `tx_cost_rate` on actual traded notional
    across BOTH sleeves (`|target_sp - prev_sp| + |target_ks - prev_ks|`).
    """
    target_sp = 0.5 * target_eq_w
    target_ks = 0.5 * target_eq_w
    target_cash = 1.0 - target_eq_w
    if drifted_sleeves is None:
        prev_sp, prev_ks = 0.0, 0.0
    else:
        prev_sp, prev_ks = drifted_sleeves
    turnover = abs(target_sp - prev_sp) + abs(target_ks - prev_ks)
    fee_drag = turnover * tx_cost_rate
    gross = target_sp * (1.0 + r_sp) + target_ks * (1.0 + r_ks) + target_cash * (1.0 + rf_weekly)
    net_ret = (gross - 1.0) - fee_drag
    if gross > 0:
        next_drifted = (target_sp * (1.0 + r_sp) / gross, target_ks * (1.0 + r_ks) / gross)
    else:
        next_drifted = (target_sp, target_ks)
    return {
        "turnover": turnover,
        "fee_drag": fee_drag,
        "gross": gross,
        "net_ret": net_ret,
        "next_drifted": next_drifted,
    }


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

    # Per-market actual tradable execution lookup strictly after week i's Friday signal date:
    # US executes on US's next real trading day open; Korea executes on Korea's next real trading day open.
    sp_sorted_dates = sorted(raw_daily["sp500"].keys())
    ks_sorted_dates = sorted(raw_daily["kospi"].keys())
    week_executions: list[dict[str, Any] | None] = []
    missing_open_skips_total = 0
    for i in range(n):
        sig_date = aligned_dates[i]
        us_ex = find_next_market_execution(raw_daily["sp500"], sig_date, sorted_dates=sp_sorted_dates)
        kr_ex = find_next_market_execution(raw_daily["kospi"], sig_date, sorted_dates=ks_sorted_dates)
        if us_ex is None or kr_ex is None:
            week_executions.append(None)
        else:
            missing_open_skips_total += int(us_ex.get("skipped_missing_open", 0)) + int(kr_ex.get("skipped_missing_open", 0))
            week_executions.append(
                {
                    "sp500_date": us_ex["date"],
                    "sp500_open": float(us_ex["price"]),
                    "sp500_basis": us_ex["basis"],
                    "kospi_date": kr_ex["date"],
                    "kospi_open": float(kr_ex["price"]),
                    "kospi_basis": kr_ex["basis"],
                }
            )

    def _exec_prices(week_pos: int) -> tuple[float, float] | None:
        ex = week_executions[week_pos]
        if ex is None:
            return None
        return float(ex["sp500_open"]), float(ex["kospi_open"])

    # 1. Regime Bucket Forward Return Analysis (4W = 1M, 13W = 3M, executed from per-market next real trading open!)
    bucket_defs = [
        ("bull", "우호 구간 (60점 이상)", 60.0, 101.0, "모형 가정: 주식 75% · 현금 25%"),
        ("neutral", "중립·선별 구간 (48~59점)", 48.0, 60.0, "모형 가정: 주식 55% · 현금 45%"),
        ("defensive", "방어·경계 구간 (48점 미만)", 0.0, 48.0, "모형 가정: 주식 30% · 현금 70%"),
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

    # 2. Walk-Forward Strategy Simulation (3-sleeve: 50% S&P 500 of equity + 50% KOSPI of equity + Cash)
    # Identical 3-sleeve turnover cost (including cross-index drift rebalancing) applied to all 3 portfolios!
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
    fixed55_fee_pct = 0.0
    bh_fee_pct = 0.0
    drifted_strat: tuple[float, float] | None = None
    drifted_fixed: tuple[float, float] | None = None
    drifted_bh: tuple[float, float] | None = None
    prev_target_eq_w: float | None = None

    sim_start_date = ""
    sim_end_date = ""
    exec_start_us = ""
    exec_start_kr = ""
    exec_end_us = ""
    exec_end_kr = ""
    holiday_split_exec_weeks = 0
    for i in range(warmup, n - 1):
        ex_enter = week_executions[i]
        ex_exit = week_executions[i + 1]
        if ex_enter is None or ex_exit is None:
            continue
        if not sim_start_date:
            exec_start_us = str(ex_enter["sp500_date"])
            exec_start_kr = str(ex_enter["kospi_date"])
            sim_start_date = f"US:{exec_start_us}/KR:{exec_start_kr}"
        exec_end_us = str(ex_exit["sp500_date"])
        exec_end_kr = str(ex_exit["kospi_date"])
        sim_end_date = f"US:{exec_end_us}/KR:{exec_end_kr}"
        if ex_enter["sp500_date"] != ex_enter["kospi_date"]:
            holiday_split_exec_weeks += 1

        r_sp = float(ex_exit["sp500_open"]) / float(ex_enter["sp500_open"]) - 1.0
        r_ks = float(ex_exit["kospi_open"]) / float(ex_enter["kospi_open"]) - 1.0
        r_mkt = 0.5 * r_sp + 0.5 * r_ks

        sc = scores[i]
        if sc >= 60.0:
            eq_w = 0.75
        elif sc >= 48.0:
            eq_w = 0.55
        else:
            eq_w = 0.30
        eq_weights_used.append(eq_w)
        if prev_target_eq_w is not None and abs(eq_w - prev_target_eq_w) >= 0.05:
            rebalance_count += 1
        prev_target_eq_w = eq_w

        strat_step = simulate_three_sleeve_week(eq_w, r_sp, r_ks, rf_weekly, tx_cost_rate, drifted_strat)
        drifted_strat = strat_step["next_drifted"]
        r_strat = float(strat_step["net_ret"])
        cumulative_fee_pct += float(strat_step["fee_drag"]) * 100.0

        fixed_step = simulate_three_sleeve_week(0.55, r_sp, r_ks, rf_weekly, tx_cost_rate, drifted_fixed)
        drifted_fixed = fixed_step["next_drifted"]
        r_fixed = float(fixed_step["net_ret"])
        fixed55_fee_pct += float(fixed_step["fee_drag"]) * 100.0

        bh_step = simulate_three_sleeve_week(1.00, r_sp, r_ks, rf_weekly, tx_cost_rate, drifted_bh)
        drifted_bh = bh_step["next_drifted"]
        r_bh = float(bh_step["net_ret"])
        bh_fee_pct += float(bh_step["fee_drag"]) * 100.0

        bh_rets.append(r_bh)
        fixed55_rets.append(r_fixed)
        strat_rets.append(r_strat)
        bh_curve.append(bh_curve[-1] * (1.0 + r_bh))
        fixed55_curve.append(fixed55_curve[-1] * (1.0 + r_fixed))
        strat_curve.append(strat_curve[-1] * (1.0 + r_strat))

        if r_mkt < -0.015:
            crisis_total_weeks += 1
            if sc < 48.0:
                crisis_defense_weeks += 1
                crisis_avoided_loss_sum += (r_strat - r_bh) * 100.0
            else:
                crisis_missed_weeks += 1
        elif sc < 48.0 and r_mkt > 0.015:
            defensive_up_weeks += 1

    bh_stats = _annualized_stats(bh_rets, bh_curve)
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
        f"최근 약 10년(신호 관측 기간 {aligned_dates[warmup]} ~ {aligned_dates[-1]} · 실제 시가 체결 기간 US {exec_start_us}~{exec_end_us} / KR {exec_start_kr}~{exec_end_kr}, 주간 체결 시뮬레이션 {len(bh_rets)}주 · 3개월 선행 수익률 확정 표본 {forward_sample_weeks}주, "
        f"최근 {unsettled_weeks}주는 3개월 미도래 제외) 한·미 거래소 현지 일자 기준으로 정렬한 6종 시장 대용치(금리·신용·추세·VIX·환율)를 사용해 "
        f"금요일 글로벌 마감까지의 관측 종가로 신호 산출 → 각 시장의 다음 실거래일 시가 독립 체결(단독 휴장 시 개장 시장 먼저 체결·휴장 시장 익영업일 시가 체결 {holiday_split_exec_weeks}주 반영), "
        f"한·미 지수 간 비중 재조정을 포함한 편도 거래비용 0.15%(국면 전환 {rebalance_count}회 · 전략 누적 비용 {cumulative_fee_pct:.2f}%p / 고정 주식 55% {fixed55_fee_pct:.2f}%p / 100% 리밸런싱 {bh_fee_pct:.2f}%p 동일 기준 차감) 및 현금 이자(연 2.4%)로 검증했습니다. "
        f"주식 100%(50:50 주간 리밸런싱) 대비 최대낙폭(MDD)을 {bh_stats['mdd_pct']}% → {strat_stats['mdd_pct']}%({mdd_reduction_pct:+.1f}%p 완화), "
        f"동일 중립 비중 고정(고정 주식 55%·현금 45%, MDD {fixed55_stats['mdd_pct']}% · 연복리 {fixed55_stats['cagr_pct']}% · 샤프 {fixed55_stats['sharpe']}) 대비 MDD {mdd_reduction_vs_fixed_pct:+.1f}%p 차이로 "
        f"연복리 {strat_stats['cagr_pct']}% · 샤프 {strat_stats['sharpe']} · 칼마 {strat_stats['calmar']}(평균 주식 비중 {avg_equity_weight_pct}%)를 기록했습니다. "
        f"(주간 -1.5% 초과 하락 {crisis_total_weeks}주 중 방어 비중(30%) 적용 {crisis_defense_weeks}주 · 중립/우호 비중 유지 {crisis_missed_weeks}주 · 방어 비중 구간 중 +1.5% 초과 상승 {defensive_up_weeks}주. "
        f"한계 고지: 본 검증은 10년 일간 이력이 존재하는 시장 가격 6종 대용치 모형이며 실제 호가 스프레드·슬리피지·배당·세금·원달러 환헤지 비용 및 거시지표 사후 수정분은 반영되지 않은 시뮬레이션 가정입니다.)"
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
            "hyg": round(hyg[i], 2),
            "fx": round(fx[i], 1),
            "obs_dates": daily_rows[week_end_indices[i]]["obs_dates"],
            "exec_dates": (
                {
                    "sp500": week_executions[i]["sp500_date"],  # type: ignore[index]
                    "kospi": week_executions[i]["kospi_date"],  # type: ignore[index]
                    "sp500_basis": week_executions[i]["sp500_basis"],  # type: ignore[index]
                    "kospi_basis": week_executions[i]["kospi_basis"],  # type: ignore[index]
                }
                if week_executions[i] is not None
                else None
            ),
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
                "hyg": round(d_hyg[i], 2),
                "fx": round(d_fx[i], 1),
                "obs_dates": daily_rows[i]["obs_dates"],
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
        "execution_start_us": exec_start_us,
        "execution_start_kr": exec_start_kr,
        "execution_end_us": exec_end_us,
        "execution_end_kr": exec_end_kr,
        "evaluated_weeks": len(bh_rets),
        "forward_sample_weeks": forward_sample_weeks,
        "holiday_split_exec_weeks": holiday_split_exec_weeks,
        "missing_open_skips_total": missing_open_skips_total,
        "avg_equity_weight_pct": avg_equity_weight_pct,
        "transaction_cost_bps": 15,
        "cash_yield_pct": 2.4,
        "rebalance_count": rebalance_count,
        "cumulative_fee_pct": round(cumulative_fee_pct, 2),
        "fixed_55_45_fee_pct": round(fixed55_fee_pct, 2),
        "buy_and_hold_fee_pct": round(bh_fee_pct, 2),
        "methodology": (
            "10년 거래소 현지 일자 일간 종가 → 금요일 마감 시점 관측값 산출 → 한·미 각 시장 다음 실거래일 시가 독립 집행 · "
            "지수 간 비중 변화를 포함한 3슬리브 매매비용(편도 0.15%) 동일 차감 · 현금 연 2.4% 가정(6종 가격 대용치, 호가 슬리피지·배당·세금·환노출 별도)"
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
