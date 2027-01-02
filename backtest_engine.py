from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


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


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _fetch_weekly_series(symbol: str, years: str = "10y") -> dict[str, float]:
    encoded = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range={years}&interval=1wk"
    req = urllib.request.Request(url, headers={"User-Agent": "InvestmentDirectionDashboard/2027"})
    with urllib.request.urlopen(req, timeout=14) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    result = (payload.get("chart", {}).get("result") or [{}])[0]
    timestamps = result.get("timestamp") or []
    closes = ((result.get("indicators", {}).get("quote") or [{}])[0]).get("close") or []
    out: dict[str, float] = {}
    for idx, ts in enumerate(timestamps):
        if idx >= len(closes) or closes[idx] is None:
            continue
        val = float(closes[idx])
        if math.isnan(val) or val <= 0:
            continue
        # CBOE ^TNX quotes 10x yield% (e.g. 45.2 = 4.52%)
        if symbol == "^TNX" and val > 15.0:
            val = val / 10.0
        dt = datetime.fromtimestamp(int(ts), tz=timezone.utc)
        iso_y, iso_w, _ = dt.isocalendar()
        week_key = f"{iso_y:04d}-W{iso_w:02d}"
        out[week_key] = val
    return out


def _fetch_daily_series(symbol: str, years: str = "2y") -> dict[str, float]:
    encoded = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range={years}&interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "InvestmentDirectionDashboard/2027"})
    with urllib.request.urlopen(req, timeout=14) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    result = (payload.get("chart", {}).get("result") or [{}])[0]
    timestamps = result.get("timestamp") or []
    closes = ((result.get("indicators", {}).get("quote") or [{}])[0]).get("close") or []
    out: dict[str, float] = {}
    for idx, ts in enumerate(timestamps):
        if idx >= len(closes) or closes[idx] is None:
            continue
        val = float(closes[idx])
        if math.isnan(val) or val <= 0:
            continue
        if symbol == "^TNX" and val > 15.0:
            val = val / 10.0
        day_key = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
        out[day_key] = val
    return out


def _week_key_to_date(week_key: str) -> str:
    try:
        y_str, w_str = week_key.split("-W")
        dt = datetime.fromisocalendar(int(y_str), int(w_str), 5)
        today_str = datetime.now().strftime("%Y-%m-%d")
        d_str = dt.strftime("%Y-%m-%d")
        return today_str if d_str > today_str else d_str
    except Exception:
        return week_key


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
    Strictly point-in-time (zero look-ahead) historical Market Temperature Score (0..100)
    using only observations [0 .. idx], mirroring the 6-driver live regime logic.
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

    # 3. Trend & Breadth (S&P 500 + KOSPI 40W trend, penalizing extreme >18% overheating slightly)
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

    # Composite weighted score aligned with config.json market weights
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


def _annualized_stats(weekly_returns: list[float], equity_curve: list[float]) -> dict[str, float]:
    n = len(weekly_returns)
    if n < 10:
        return {"total_return_pct": 0.0, "cagr_pct": 0.0, "volatility_pct": 0.0, "mdd_pct": 0.0, "sharpe": 0.0, "calmar": 0.0}
    years = n / 52.0
    total_mult = equity_curve[-1] / equity_curve[0]
    cagr = (total_mult ** (1.0 / max(0.25, years)) - 1.0) * 100.0
    mean_w = sum(weekly_returns) / n
    var_w = sum((r - mean_w) ** 2 for r in weekly_returns) / max(1, n - 1)
    vol_ann = math.sqrt(var_w) * math.sqrt(52.0) * 100.0
    rf_ann = 2.4
    sharpe = (cagr - rf_ann) / vol_ann if vol_ann > 0 else 0.0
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


def run_historical_backtest() -> dict[str, Any]:
    raw_series: dict[str, dict[str, float]] = {}
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {executor.submit(_fetch_weekly_series, sym, "10y"): key for key, sym in SERIES_SPECS.items()}
        for fut in as_completed(futures):
            key = futures[fut]
            try:
                raw_series[key] = fut.result()
            except Exception as exc:
                errors.append(f"{key}: {exc}")

    if len(raw_series) < len(SERIES_SPECS):
        cached = load_backtest_report()
        if cached.get("status") == "검증 완료":
            cached["cache_retained"] = True
            return cached
        return {"status": "데이터 수집 대기", "errors": errors, "buckets": []}

    # Intersect weeks and forward-fill isolated 1-week holiday gaps
    all_weeks = sorted(set(raw_series["sp500"].keys()) & set(raw_series["us10y"].keys()) & set(raw_series["vix"].keys()))
    aligned_weeks: list[str] = []
    sp, ks, tnx, vix, hyg, fx = [], [], [], [], [], []
    last_vals: dict[str, float] = {}
    for wk in all_weeks:
        ok = True
        cur: dict[str, float] = {}
        for k in SERIES_SPECS:
            v = raw_series[k].get(wk) or last_vals.get(k)
            if v is None:
                ok = False
                break
            cur[k] = v
        if not ok:
            continue
        last_vals.update(cur)
        aligned_weeks.append(wk)
        sp.append(cur["sp500"])
        ks.append(cur["kospi"])
        tnx.append(cur["us10y"])
        vix.append(cur["vix"])
        hyg.append(cur["hyg"])
        fx.append(cur["usdkrw"])

    n = len(aligned_weeks)
    if n < 120:
        return {"status": "표본 부족", "errors": ["10년 주간 정렬 표본이 부족합니다."], "buckets": []}

    warmup = 40
    scores: list[float] = [50.0] * n
    for i in range(warmup, n):
        scores[i] = _point_in_time_score(i, sp, ks, tnx, vix, hyg, fx)

    # 1. Regime Bucket Forward Return Analysis (4W = 1M, 13W = 3M)
    bucket_defs = [
        ("bull", "우호 구간 (60점 이상)", 60.0, 101.0, "주식 75% · 현금 25%"),
        ("neutral", "중립·선별 구간 (48~59점)", 48.0, 60.0, "주식 55% · 현금 45%"),
        ("defensive", "방어·경계 구간 (48점 미만)", 0.0, 48.0, "주식 30% · 현금 70%"),
    ]
    buckets_out: list[dict[str, Any]] = []
    for bid, label, lo, hi, alloc_rule in bucket_defs:
        sp_1m, sp_3m, ks_3m, blend_3m = [], [], [], []
        for i in range(warmup, n - 13):
            sc = scores[i]
            if not (lo <= sc < hi):
                continue
            r_sp1 = (sp[i + 4] / sp[i] - 1.0) * 100.0
            r_sp3 = (sp[i + 13] / sp[i] - 1.0) * 100.0
            r_ks3 = (ks[i + 13] / ks[i] - 1.0) * 100.0
            sp_1m.append(r_sp1)
            sp_3m.append(r_sp3)
            ks_3m.append(r_ks3)
            blend_3m.append(0.5 * r_sp3 + 0.5 * r_ks3)
        cnt = len(sp_3m)
        buckets_out.append(
            {
                "id": bid,
                "label": label,
                "alloc_rule": alloc_rule,
                "sample_weeks": cnt,
                "share_pct": round(cnt / max(1, (n - 13 - warmup)) * 100.0, 1),
                "sp500_avg_1m": round(sum(sp_1m) / cnt, 2) if cnt else 0.0,
                "sp500_avg_3m": round(sum(sp_3m) / cnt, 2) if cnt else 0.0,
                "sp500_win_3m": round(sum(1 for x in sp_3m if x > 0) / cnt * 100.0, 1) if cnt else 0.0,
                "kospi_avg_3m": round(sum(ks_3m) / cnt, 2) if cnt else 0.0,
                "kospi_win_3m": round(sum(1 for x in ks_3m if x > 0) / cnt * 100.0, 1) if cnt else 0.0,
                "blend_avg_3m": round(sum(blend_3m) / cnt, 2) if cnt else 0.0,
                "blend_win_3m": round(sum(1 for x in blend_3m if x > 0) / cnt * 100.0, 1) if cnt else 0.0,
                "worst_blend_3m": round(min(blend_3m), 1) if cnt else 0.0,
            }
        )

    # 2. Walk-Forward Strategy Simulation (50% S&P 500 + 50% KOSPI)
    # Signal at week t determines weight for week t -> t+1 (strictly out-of-sample, 0 look-ahead)
    # Realistic transaction cost + slippage + tax/FX spread: 15 bps (0.15%) per one-way weight turnover
    tx_cost_rate = 0.0015
    rf_weekly = 0.024 / 52.0
    bh_curve = [1.0]
    strat_curve = [1.0]
    bh_rets: list[float] = []
    strat_rets: list[float] = []
    crisis_defense_weeks = 0
    crisis_avoided_loss_sum = 0.0
    rebalance_count = 0
    cumulative_fee_pct = 0.0
    prev_eq_w: float | None = None

    for i in range(warmup, n - 1):
        r_mkt = 0.5 * (sp[i + 1] / sp[i] - 1.0) + 0.5 * (ks[i + 1] / ks[i] - 1.0)
        sc = scores[i]
        if sc >= 60.0:
            eq_w = 0.75
        elif sc >= 48.0:
            eq_w = 0.55
        else:
            eq_w = 0.30
        turnover = eq_w if prev_eq_w is None else abs(eq_w - prev_eq_w)
        if prev_eq_w is not None and turnover > 1e-6:
            rebalance_count += 1
        prev_eq_w = eq_w
        fee_drag = turnover * tx_cost_rate
        cumulative_fee_pct += fee_drag * 100.0

        r_strat = (eq_w * r_mkt + (1.0 - eq_w) * rf_weekly) - fee_drag
        bh_rets.append(r_mkt)
        strat_rets.append(r_strat)
        bh_curve.append(bh_curve[-1] * (1.0 + r_mkt))
        strat_curve.append(strat_curve[-1] * (1.0 + r_strat))
        if sc < 48.0 and r_mkt < -0.015:
            crisis_defense_weeks += 1
            crisis_avoided_loss_sum += (r_strat - r_mkt) * 100.0

    # Deduct initial entry 15 bps on Buy & Hold once for apples-to-apples net comparison
    bh_rets[0] -= tx_cost_rate
    bh_curve_net = [1.0]
    for r_b in bh_rets:
        bh_curve_net.append(bh_curve_net[-1] * (1.0 + r_b))

    bh_stats = _annualized_stats(bh_rets, bh_curve_net)
    strat_stats = _annualized_stats(strat_rets, strat_curve)
    mdd_reduction_pct = round(abs(bh_stats["mdd_pct"]) - abs(strat_stats["mdd_pct"]), 1)

    bull_b = next((b for b in buckets_out if b["id"] == "bull"), {})
    def_b = next((b for b in buckets_out if b["id"] == "defensive"), {})
    regime_spread_3m = round(float(bull_b.get("blend_avg_3m", 0.0)) - float(def_b.get("blend_avg_3m", 0.0)), 2)
    win_spread_3m = round(float(bull_b.get("sp500_win_3m", 0.0)) - float(def_b.get("sp500_win_3m", 0.0)), 1)

    forward_sample_weeks = sum(int(b.get("sample_weeks", 0)) for b in buckets_out)
    summary_ko = (
        f"최근 약 10년({aligned_weeks[warmup]} ~ {aligned_weeks[-1]}, 주간 누적 시뮬레이션 {len(bh_rets)}주 · 3개월 선행 수익률 확정 표본 {forward_sample_weeks}주, 최근 12주는 3개월 미도래 제외) "
        f"사후 수정이 없는 한·미 시장 종가 6종을 사용해 거래비용(편도 0.15% · 총 {rebalance_count}회 리밸런싱, 누적 비용 {cumulative_fee_pct:.2f}%p 차감) 및 대기 현금 이자(연 2.4%) 기준으로 검증했습니다. "
        f"이 전략의 핵심 가치는 단순 수익률 예측이 아니라 폭락장 계좌 생존력으로, 단순 100% 보유 대비 10년 최대 계좌 낙폭(MDD)을 "
        f"{bh_stats['mdd_pct']}% → {strat_stats['mdd_pct']}%로 {mdd_reduction_pct}%p 줄이고 위험 대비 효율(샤프 {bh_stats['sharpe']} → {strat_stats['sharpe']}, 칼마 {bh_stats['calmar']} → {strat_stats['calmar']})을 개선했습니다. "
        f"(우호 구간 S&P500 3개월 상승 승률 {bull_b.get('sp500_win_3m', 0):.1f}% vs 방어 구간 {def_b.get('sp500_win_3m', 0):.1f}%, 급락 바닥 반등 구간이 일부 포함되므로 방어 구간의 목적은 변동성·최대낙폭 방어에 있습니다.)"
    )

    weekly_series = [
        {
            "d": _week_key_to_date(aligned_weeks[i]),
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

    # 3. Build 1-Year+ Daily Point-in-Time Market Temperature Series (for 1M / 3M / 6M / 1Y views)
    daily_series: list[dict[str, Any]] = []
    try:
        raw_daily: dict[str, dict[str, float]] = {}
        with ThreadPoolExecutor(max_workers=6) as executor:
            d_futs = {executor.submit(_fetch_daily_series, sym, "2y"): key for key, sym in SERIES_SPECS.items()}
            for fut in as_completed(d_futs):
                k_name = d_futs[fut]
                raw_daily[k_name] = fut.result()
        if len(raw_daily) == len(SERIES_SPECS):
            all_days = sorted(set(raw_daily["sp500"].keys()) | set(raw_daily["kospi"].keys()))
            d_dates: list[str] = []
            d_sp, d_ks, d_tnx, d_vix, d_hyg, d_fx = [], [], [], [], [], []
            d_last: dict[str, float] = {}
            for day_k in all_days:
                ok_d = True
                cur_d: dict[str, float] = {}
                for k_name in SERIES_SPECS:
                    v = raw_daily[k_name].get(day_k) or d_last.get(k_name)
                    if v is None:
                        ok_d = False
                        break
                    cur_d[k_name] = v
                if not ok_d:
                    continue
                d_last.update(cur_d)
                d_dates.append(day_k)
                d_sp.append(cur_d["sp500"])
                d_ks.append(cur_d["kospi"])
                d_tnx.append(cur_d["us10y"])
                d_vix.append(cur_d["vix"])
                d_hyg.append(cur_d["hyg"])
                d_fx.append(cur_d["usdkrw"])
            warmup_d = min(200, max(60, len(d_dates) // 3))
            for i in range(warmup_d, len(d_dates)):
                sc_d = _point_in_time_score(
                    i, d_sp, d_ks, d_tnx, d_vix, d_hyg, d_fx, ma_window=200, mom_window=60
                )
                daily_series.append(
                    {
                        "d": d_dates[i],
                        "s": sc_d,
                        "sp": round(d_sp[i], 1),
                        "ks": round(d_ks[i], 1),
                        "vix": round(d_vix[i], 1),
                        "y10": round(d_tnx[i], 2),
                        "fx": round(d_fx[i], 1),
                    }
                )
    except Exception:
        daily_series = []

    payload = {
        "status": "검증 완료",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "period_start": aligned_weeks[warmup],
        "period_end": aligned_weeks[-1],
        "evaluated_weeks": len(bh_rets),
        "forward_sample_weeks": forward_sample_weeks,
        "transaction_cost_bps": 15,
        "cash_yield_pct": 2.4,
        "rebalance_count": rebalance_count,
        "cumulative_fee_pct": round(cumulative_fee_pct, 2),
        "methodology": "주간 워크포워드(사후 수정 없는 시장 종가 6종 · 미래 참조 없음) · 매매비용(편도 0.15%) 차감 · 현금 연 2.4% 반영(지수 가격 기준, 배당·세금 별도)",
        "buckets": buckets_out,
        "buy_and_hold": bh_stats,
        "regime_strategy": strat_stats,
        "mdd_reduction_pct": mdd_reduction_pct,
        "regime_spread_3m_pct": regime_spread_3m,
        "crisis_defense_weeks": crisis_defense_weeks,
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
