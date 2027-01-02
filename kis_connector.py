from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app_settings import get_api_key, protect_secret, unprotect_secret


BASE_DIR = Path(__file__).resolve().parent
TOKEN_PATH = BASE_DIR / "data" / "kis_token.json"
API_BASE = "https://openapi.koreainvestment.com:9443"
_MEMORY_TOKEN: tuple[str, datetime | None] = ("", None)
_TOKEN_LOCK = threading.Lock()


def _request_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: int = 15,
) -> dict[str, Any]:
    request_headers = {"User-Agent": "InvestmentDirectionDashboard/2026.08", **(headers or {})}
    data = None
    method = "GET"
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json; charset=utf-8")
        method = "POST"
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            message = (json.loads(raw).get("msg1") or json.loads(raw).get("error_description") or raw)[:240]
        except (json.JSONDecodeError, AttributeError):
            message = raw[:240] or f"HTTP {exc.code}"
        raise RuntimeError(f"한국투자 API HTTP {exc.code}: {message}") from exc


def _load_token() -> tuple[str, datetime | None]:
    if os.name != "nt":
        return _MEMORY_TOKEN
    try:
        payload = json.loads(TOKEN_PATH.read_text(encoding="utf-8"))
        token = unprotect_secret(str(payload.get("access_token", "")))
        expires = datetime.fromisoformat(str(payload.get("expires_at", "")))
        return token, expires
    except (OSError, json.JSONDecodeError, ValueError):
        return "", None


def _save_token(token: str, expires_at: datetime) -> None:
    global _MEMORY_TOKEN
    _MEMORY_TOKEN = (token, expires_at)
    if os.name != "nt":
        return
    TOKEN_PATH.parent.mkdir(exist_ok=True)
    payload = {
        "access_token": protect_secret(token),
        "expires_at": expires_at.isoformat(timespec="seconds"),
        "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    temporary = TOKEN_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(TOKEN_PATH)


def get_access_token() -> str:
    token, expires_at = _load_token()
    if token and expires_at and datetime.now() < expires_at - timedelta(minutes=10):
        return token
    with _TOKEN_LOCK:
        token, expires_at = _load_token()
        if token and expires_at and datetime.now() < expires_at - timedelta(minutes=10):
            return token
        app_key = get_api_key("kis_app_key")
        app_secret = get_api_key("kis_app_secret")
        if not app_key or not app_secret:
            raise RuntimeError("한국투자 App Key와 App Secret이 필요합니다.")
        payload = _request_json(
            f"{API_BASE}/oauth2/tokenP",
            body={"grant_type": "client_credentials", "appkey": app_key, "appsecret": app_secret},
            timeout=20,
        )
        token = str(payload.get("access_token") or "")
        if not token:
            raise RuntimeError(str(payload.get("error_description") or payload.get("msg1") or "접근 토큰을 받지 못했습니다."))
        expires_at = datetime.now() + timedelta(hours=23)
        raw_expiry = str(payload.get("access_token_token_expired") or "")
        for pattern in ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"]:
            try:
                expires_at = datetime.strptime(raw_expiry, pattern)
                break
            except ValueError:
                continue
        _save_token(token, expires_at)
        return token


def _auth_headers(tr_id: str) -> dict[str, str]:
    app_key = get_api_key("kis_app_key")
    app_secret = get_api_key("kis_app_secret")
    return {
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {get_access_token()}",
        "appKey": app_key,
        "appSecret": app_secret,
        "tr_id": tr_id,
        "custtype": "P",
    }


def _num(val: Any, default: float | None = None) -> float | None:
    if val in (None, ""):
        return default
    try:
        return float(str(val).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def domestic_quote(ticker: str) -> dict[str, Any]:
    code = ticker.upper().replace(".KS", "").replace(".KQ", "")
    params = urllib.parse.urlencode({"fid_cond_mrkt_div_code": "J", "fid_input_iscd": code})
    payload = _request_json(
        f"{API_BASE}/uapi/domestic-stock/v1/quotations/inquire-price?{params}",
        headers=_auth_headers("FHKST01010100"),
    )
    if str(payload.get("rt_cd", "0")) != "0":
        raise RuntimeError(str(payload.get("msg1") or "국내주식 시세 조회 실패"))
    row = payload.get("output") or {}
    price = _num(row.get("stck_prpr"), 0.0) or 0.0
    if price <= 0:
        raise RuntimeError("한국투자 현재가가 없습니다.")
    avls_eok = _num(row.get("hts_avls"))
    per_val = _num(row.get("per"))
    pbr_val = _num(row.get("pbr"))
    return {
        "ticker": ticker.upper(),
        "market": "Korea",
        "exchange": "KOSDAQ" if ticker.upper().endswith(".KQ") else "KRX",
        "currency": "KRW",
        "price": price,
        "previous_close": _num(row.get("stck_sdpr")),
        "day_high": _num(row.get("stck_hgpr")),
        "day_low": _num(row.get("stck_lwpr")),
        "volume": _num(row.get("acml_vol")),
        "per": per_val if (per_val and per_val > 0) else None,
        "pbr": pbr_val if (pbr_val and pbr_val > 0) else None,
        "eps": _num(row.get("eps")),
        "bps": _num(row.get("bps")),
        "market_cap": round(avls_eok * 100_000_000) if avls_eok else None,
        "market_cap_eok": avls_eok,
        "w52_high": _num(row.get("w52_hgpr")),
        "w52_low": _num(row.get("w52_lwpr")),
        "foreign_ownership_pct": _num(row.get("hts_frgn_ehrt")),
        "credit_loan_rate_pct": _num(row.get("whol_loan_rmnd_rate")),
        "program_net_qty": _num(row.get("pgtr_ntby_qty")),
        "turnover_pct": _num(row.get("vol_tnrt")),
        "source": "한국투자증권 Open API",
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _streak_days(values: list[float]) -> int:
    if not values or values[0] == 0:
        return 0
    sign = 1 if values[0] > 0 else -1
    count = 0
    for v in values:
        if (v > 0 and sign > 0) or (v < 0 and sign < 0):
            count += sign
        else:
            break
    return count


def domestic_investor_flow(ticker: str, quote_info: dict[str, Any] | None = None) -> dict[str, Any]:
    """Fetch 20-trading-day Foreign/Institution/Retail net buying & credit health via KIS Open API."""
    code = ticker.upper().replace(".KS", "").replace(".KQ", "")
    params = urllib.parse.urlencode({"fid_cond_mrkt_div_code": "J", "fid_input_iscd": code})
    payload = _request_json(
        f"{API_BASE}/uapi/domestic-stock/v1/quotations/inquire-investor?{params}",
        headers=_auth_headers("FHKST01010900"),
    )
    rows = payload.get("output") or []
    if not isinstance(rows, list) or not rows:
        return {}

    q = quote_info or {}
    mcap_eok = _num(q.get("market_cap_eok")) or 100_000.0
    frgn_pbmn = [(_num(r.get("frgn_ntby_tr_pbmn"), 0.0) or 0.0) / 100.0 for r in rows[:20]]  # 백만원 -> 억원
    orgn_pbmn = [(_num(r.get("orgn_ntby_tr_pbmn"), 0.0) or 0.0) / 100.0 for r in rows[:20]]
    prsn_pbmn = [(_num(r.get("prsn_ntby_tr_pbmn"), 0.0) or 0.0) / 100.0 for r in rows[:20]]

    f_5d = round(sum(frgn_pbmn[:5]), 1)
    i_5d = round(sum(orgn_pbmn[:5]), 1)
    f_20d = round(sum(frgn_pbmn[:20]), 1)
    i_20d = round(sum(orgn_pbmn[:20]), 1)
    p_20d = round(sum(prsn_pbmn[:20]), 1)
    major_20d = round(f_20d + i_20d, 1)
    major_5d = round(f_5d + i_5d, 1)

    f_streak = _streak_days(frgn_pbmn)
    i_streak = _streak_days(orgn_pbmn)

    # Normalize 20D major flow relative to market cap (e.g. +/- 0.8% of mcap is a strong 20D institutional shift)
    flow_pct_mcap = (major_20d / max(5_000.0, mcap_eok)) * 100.0
    recent_pct_mcap = (major_5d / max(5_000.0, mcap_eok)) * 100.0
    credit_rate = _num(q.get("credit_loan_rate_pct"), 0.5) or 0.5
    credit_penalty = max(0.0, (credit_rate - 3.0) * 3.5)

    raw_score = (
        50.0
        + max(-22.0, min(22.0, flow_pct_mcap * 26.0))
        + max(-12.0, min(12.0, recent_pct_mcap * 32.0))
        + max(-8.0, min(8.0, (f_streak + i_streak) * 1.1))
        - credit_penalty
    )
    supply_score = round(max(15.0, min(92.0, raw_score)), 1)

    if f_5d > 0 and i_5d > 0 and major_20d > 0:
        label, tone = "외인·기관 쌍끌이 매수", "positive"
    elif f_20d > 0 and major_20d > 0:
        label, tone = "외국인 주도 매집 유입", "positive"
    elif i_20d > 0 and major_20d > 0:
        label, tone = "기관 방어 매수 유입", "positive"
    elif f_5d < 0 and i_5d < 0 and major_20d < 0:
        label, tone = "외인·기관 동반 매도 주의", "negative"
    elif major_5d > 0 and major_20d < 0:
        label, tone = "단기 수급 유입 전환 탐색", "caution"
    else:
        label, tone = "수급 혼조·중립", "caution"

    frgn_own = _num(q.get("foreign_ownership_pct"))
    own_txt = f", 외국인 지분율 {frgn_own:.1f}%" if frgn_own is not None else ""
    cred_txt = f" (신용융자 {credit_rate:.2f}%로 과열 주의)" if credit_rate >= 3.5 else ""
    summary_ko = (
        f"최근 20거래일 기준 외국인 {f_20d:+,.0f}억 원·기관 {i_20d:+,.0f}억 원(최근 5일 합산 {major_5d:+,.0f}억 원)으로 "
        f"'{label}' 흐름입니다{own_txt}{cred_txt}."
    )

    return {
        "as_of": str(rows[0].get("stck_bsop_date") or ""),
        "foreign_5d_eok": f_5d,
        "inst_5d_eok": i_5d,
        "foreign_20d_eok": f_20d,
        "inst_20d_eok": i_20d,
        "retail_20d_eok": p_20d,
        "major_5d_eok": major_5d,
        "major_20d_eok": major_20d,
        "foreign_streak_days": f_streak,
        "inst_streak_days": i_streak,
        "foreign_ownership_pct": frgn_own,
        "credit_loan_rate_pct": credit_rate,
        "supply_score": supply_score,
        "supply_label": label,
        "supply_tone": tone,
        "summary_ko": summary_ko,
    }


def overseas_price_detail(ticker: str, exchange: str = "") -> dict[str, Any]:
    """Fetch US stock live price + PER/PBR/EPS/MarketCap/52W range via KIS HHDFS76200200."""
    exchange_map = {"NASDAQ": "NAS", "NASD": "NAS", "NYSE": "NYS", "AMEX": "AMS"}
    candidates = [exchange_map.get(exchange.upper(), ""), "NAS", "NYS", "AMS"]
    errors: list[str] = []
    for code in dict.fromkeys(item for item in candidates if item):
        params = urllib.parse.urlencode({"AUTH": "", "EXCD": code, "SYMB": ticker.upper()})
        try:
            payload = _request_json(
                f"{API_BASE}/uapi/overseas-price/v1/quotations/price-detail?{params}",
                headers=_auth_headers("HHDFS76200200"),
            )
            row = payload.get("output") or {}
            price = _num(row.get("last"), 0.0) or 0.0
            if price > 0:
                per_v = _num(row.get("perx"))
                pbr_v = _num(row.get("pbrx"))
                mcap_v = _num(row.get("tomv"))
                return {
                    "ticker": ticker.upper(),
                    "market": "US",
                    "exchange": code,
                    "currency": "USD",
                    "price": price,
                    "previous_close": _num(row.get("base")),
                    "volume": _num(row.get("tvol")),
                    "per": per_v if (per_v and per_v > 0) else None,
                    "pbr": pbr_v if (pbr_v and pbr_v > 0) else None,
                    "eps": _num(row.get("epsx")),
                    "bps": _num(row.get("bpsx")),
                    "market_cap": round(mcap_v) if (mcap_v and mcap_v > 0) else None,
                    "w52_high": _num(row.get("h52p")),
                    "w52_low": _num(row.get("l52p")),
                    "source": "한국투자증권 Open API",
                    "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                }
        except Exception as exc:
            errors.append(f"{code}: {exc}")
    raise RuntimeError(" / ".join(errors[-2:]) or "미국주식 상세시세 조회 실패")


def overseas_quote(ticker: str, exchange: str = "") -> dict[str, Any]:
    try:
        return overseas_price_detail(ticker, exchange)
    except Exception:
        pass
    exchange_map = {"NASDAQ": "NAS", "NASD": "NAS", "NYSE": "NYS", "AMEX": "AMS"}
    candidates = [exchange_map.get(exchange.upper(), ""), "NAS", "NYS", "AMS"]
    errors: list[str] = []
    for code in dict.fromkeys(item for item in candidates if item):
        params = urllib.parse.urlencode({"AUTH": "", "EXCD": code, "SYMB": ticker.upper()})
        try:
            payload = _request_json(
                f"{API_BASE}/uapi/overseas-price/v1/quotations/price?{params}",
                headers=_auth_headers("HHDFS00000300"),
            )
            row = payload.get("output") or {}
            price = float(str(row.get("last") or "0").replace(",", ""))
            if price > 0:
                return {
                    "ticker": ticker.upper(), "market": "US", "exchange": code, "currency": "USD",
                    "price": price, "previous_close": row.get("base"), "day_high": row.get("high"),
                    "day_low": row.get("low"), "volume": row.get("tvol"),
                    "source": "한국투자증권 Open API",
                    "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                }
        except Exception as exc:
            errors.append(f"{code}: {exc}")
    raise RuntimeError(" / ".join(errors[-2:]) or "미국주식 시세 조회 실패")


def quote(ticker: str, exchange: str = "") -> dict[str, Any]:
    return domestic_quote(ticker) if ticker.upper().endswith((".KS", ".KQ")) else overseas_quote(ticker, exchange)


def parse_kis_account_no(raw_account: str) -> tuple[str, str]:
    """Parse '12345678-01' or '1234567801' or '12345678' into (CANO_8, ACNT_PRDT_CD_2)."""
    digits = "".join(ch for ch in str(raw_account or "") if ch.isdigit())
    if len(digits) == 10:
        return digits[:8], digits[8:10]
    if len(digits) == 8:
        return digits, "01"
    raise RuntimeError("한국투자증권 계좌번호 형식(앞 8자리 + 상품코드 2자리, 예: 12345678-01)을 확인해 주세요.")


def fetch_account_holdings() -> dict[str, Any]:
    """
    STRICTLY READ-ONLY inquiry of KIS domestic (KRW, including -01 & -29 personal pension)
    & overseas (USD, including holiday/nighttime CTRP6504R fallback) stock holdings.
    Never places, modifies, or cancels orders.
    """
    raw_acc = get_api_key("kis_account_no")
    if not raw_acc:
        raise RuntimeError("설정 탭에서 '한국투자 계좌번호(예: 12345678-01)'를 먼저 저장해 주세요.")
    cano, prdt_cd = parse_kis_account_no(raw_acc)
    masked_acc = f"{cano[:4]}****-{prdt_cd}"

    holdings: list[dict[str, Any]] = []
    api_errors: list[str] = []
    cash_krw: float | None = None
    cash_usd: float | None = None
    any_endpoint_succeeded = False

    # 1-A. If suffix is '29' (연금저축), try dedicated KIS Pension Balance TR_ID (TTTC2208R) first
    if prdt_cd == "29":
        pen_params = urllib.parse.urlencode(
            {
                "CANO": cano,
                "ACNT_PRDT_CD": prdt_cd,
                "ACCA_DVSN_CD": "00",
                "INQR_DVSN": "00",
                "CTX_AREA_FK100": "",
                "CTX_AREA_NK100": "",
            }
        )
        try:
            pl_pen = _request_json(
                f"{API_BASE}/uapi/domestic-stock/v1/trading/pension/inquire-balance?{pen_params}",
                headers=_auth_headers("TTTC2208R"),
            )
            if str(pl_pen.get("rt_cd", "1")) == "0":
                any_endpoint_succeeded = True
                for row in pl_pen.get("output1") or []:
                    qty = _num(row.get("hldg_qty") or row.get("cblc_qty"), 0.0) or 0.0
                    if qty <= 0:
                        continue
                    pdno = str(row.get("pdno") or "").strip()
                    if not pdno:
                        continue
                    avg_p = _num(row.get("pchs_avg_pric"), 0.0) or 0.0
                    cur_p = _num(row.get("prpr"), avg_p) or avg_p
                    holdings.append(
                        {
                            "ticker": f"{pdno}.KS",
                            "name": str(row.get("prdt_name") or pdno).strip(),
                            "market": "Korea",
                            "exchange": "KRX",
                            "currency": "KRW",
                            "quantity": int(qty) if qty == int(qty) else qty,
                            "average_cost": round(avg_p, 0),
                            "current_price": round(cur_p, 0),
                        }
                    )
                out2_pen = (pl_pen.get("output2") or [{}])[0] if isinstance(pl_pen.get("output2"), list) and pl_pen.get("output2") else {}
                cash_krw = _num(out2_pen.get("dnca_tot_amt"))
            else:
                api_errors.append(f"{pl_pen.get('msg_cd', '')}: {pl_pen.get('msg1', '')}")
        except Exception as exc:
            api_errors.append(str(exc))

    # 1-B. Standard Domestic KRX Stock Balance (TTTC8434R)
    if not holdings:
        dom_params = urllib.parse.urlencode(
            {
                "CANO": cano,
                "ACNT_PRDT_CD": prdt_cd,
                "AFHR_FLPR_YN": "N",
                "OFL_YN": "",
                "INQR_DVSN": "02",
                "UNPR_DVSN": "01",
                "FUND_STTL_ICLD_YN": "N",
                "FNCG_AMT_AUTO_RDPT_YN": "N",
                "PRCS_DVSN": "00",
                "CTX_AREA_FK100": "",
                "CTX_AREA_NK100": "",
            }
        )
        try:
            pl = _request_json(
                f"{API_BASE}/uapi/domestic-stock/v1/trading/inquire-balance?{dom_params}",
                headers=_auth_headers("TTTC8434R"),
            )
            if str(pl.get("rt_cd", "1")) == "0":
                any_endpoint_succeeded = True
                for row in pl.get("output1") or []:
                    qty = _num(row.get("hldg_qty"), 0.0) or 0.0
                    if qty <= 0:
                        continue
                    pdno = str(row.get("pdno") or "").strip()
                    if not pdno:
                        continue
                    avg_p = _num(row.get("pchs_avg_pric"), 0.0) or 0.0
                    cur_p = _num(row.get("prpr"), avg_p) or avg_p
                    holdings.append(
                        {
                            "ticker": f"{pdno}.KS",
                            "name": str(row.get("prdt_name") or pdno).strip(),
                            "market": "Korea",
                            "exchange": "KRX",
                            "currency": "KRW",
                            "quantity": int(qty) if qty == int(qty) else qty,
                            "average_cost": round(avg_p, 0),
                            "current_price": round(cur_p, 0),
                        }
                    )
                out2 = (pl.get("output2") or [{}])[0] if isinstance(pl.get("output2"), list) and pl.get("output2") else {}
                dnca = _num(out2.get("dnca_tot_amt"))
                prvs = _num(out2.get("prvs_rcdl_excc_amt"))
                nxdy = _num(out2.get("nxdy_excc_amt"))
                krw_candidates = [v for v in (dnca, prvs, nxdy) if v is not None and v >= 0]
                if krw_candidates:
                    # Prefer D+2 settled / orderable deposit if positive, otherwise dnca_tot_amt
                    pos_krw = [v for v in (prvs, dnca, nxdy) if v is not None and v > 0]
                    cash_krw = pos_krw[0] if pos_krw else krw_candidates[0]
            else:
                api_errors.append(f"{pl.get('msg_cd', '')}: {pl.get('msg1', '')}")
        except Exception as exc:
            api_errors.append(str(exc))

    # 1-C. Orderable KRW Cash Cross-Check (TTTC8908R) when cash_krw is None or 0
    if prdt_cd != "29" and (cash_krw is None or cash_krw <= 0):
        psbl_params = urllib.parse.urlencode(
            {
                "CANO": cano,
                "ACNT_PRDT_CD": prdt_cd,
                "PDNO": "005930",
                "ORD_UNPR": "0",
                "ORD_DVSN": "01",
                "CMA_EVLU_AMT_ICLD_YN": "Y",
                "OVRS_ICLD_YN": "Y",
            }
        )
        try:
            pl_psbl = _request_json(
                f"{API_BASE}/uapi/domestic-stock/v1/trading/inquire-psbl-order?{psbl_params}",
                headers=_auth_headers("TTTC8908R"),
            )
            if str(pl_psbl.get("rt_cd", "1")) == "0":
                any_endpoint_succeeded = True
                out_p = pl_psbl.get("output") or {}
                ord_cash = _num(out_p.get("ord_psbl_cash") or out_p.get("nrcvb_buy_amt"))
                if ord_cash is not None and ord_cash >= 0:
                    cash_krw = max(cash_krw or 0.0, ord_cash)
        except Exception:
            pass

    # 2-A. Overseas US Stock Balance across NASD / NYSE / AMEX (TTTS3012R)
    seen_us: set[str] = set()
    for excg in ("NASD", "NYSE", "AMEX"):
        ov_params = urllib.parse.urlencode(
            {
                "CANO": cano,
                "ACNT_PRDT_CD": prdt_cd,
                "OVRS_EXCG_CD": excg,
                "TR_CRCY_CD": "USD",
                "CTX_AREA_FK200": "",
                "CTX_AREA_NK200": "",
            }
        )
        try:
            pl = _request_json(
                f"{API_BASE}/uapi/overseas-stock/v1/trading/inquire-balance?{ov_params}",
                headers=_auth_headers("TTTS3012R"),
            )
            if str(pl.get("rt_cd", "1")) == "0":
                any_endpoint_succeeded = True
                for row in pl.get("output1") or []:
                    qty = _num(row.get("ovrs_cblc_qty") or row.get("ord_psbl_qty"), 0.0) or 0.0
                    if qty <= 0:
                        continue
                    sym = str(row.get("ovrs_pdno") or "").strip().upper()
                    if not sym or sym in seen_us:
                        continue
                    seen_us.add(sym)
                    avg_p = _num(row.get("pchs_avg_pric"), 0.0) or 0.0
                    cur_p = _num(row.get("now_pric2"), avg_p) or avg_p
                    holdings.append(
                        {
                            "ticker": sym,
                            "name": str(row.get("ovrs_item_name") or sym).strip(),
                            "market": "US",
                            "exchange": excg,
                            "currency": "USD",
                            "quantity": int(qty) if qty == int(qty) else round(qty, 4),
                            "average_cost": round(avg_p, 2),
                            "current_price": round(cur_p, 2),
                        }
                    )
            else:
                api_errors.append(f"{pl.get('msg_cd', '')}: {pl.get('msg1', '')}")
        except Exception:
            pass

    # 2-B. Overseas Present Balance & Foreign Currency USD Deposit (CTRP6504R 체결기준현재잔고)
    ct_params = urllib.parse.urlencode(
        {
            "CANO": cano,
            "ACNT_PRDT_CD": prdt_cd,
            "WCRC_FRCR_DVSN_CD": "02",
            "NATN_CD": "840",
            "TR_MKET_CD": "00",
            "INQR_DVSN_CD": "00",
        }
    )
    try:
        pl_ct = _request_json(
            f"{API_BASE}/uapi/overseas-stock/v1/trading/inquire-present-balance?{ct_params}",
            headers=_auth_headers("CTRP6504R"),
        )
        if str(pl_ct.get("rt_cd", "1")) == "0":
            any_endpoint_succeeded = True
            if not seen_us:
                for row in pl_ct.get("output1") or []:
                    qty = _num(row.get("ccld_qty_smtl1") or row.get("ovrs_cblc_qty"), 0.0) or 0.0
                    if qty <= 0:
                        continue
                    sym = str(row.get("pdno") or "").strip().upper()
                    if not sym or sym in seen_us:
                        continue
                    seen_us.add(sym)
                    avg_p = _num(row.get("pchs_avg_pric") or row.get("frcr_pchs_amt"), 0.0) or 0.0
                    cur_p = _num(row.get("ovrs_now_pric1") or row.get("now_pric2"), avg_p) or avg_p
                    holdings.append(
                        {
                            "ticker": sym,
                            "name": str(row.get("prdt_name") or sym).strip(),
                            "market": "US",
                            "exchange": "US",
                            "currency": "USD",
                            "quantity": int(qty) if qty == int(qty) else round(qty, 4),
                            "average_cost": round(avg_p, 2),
                            "current_price": round(cur_p, 2),
                        }
                    )
            out2_list = pl_ct.get("output2") or []
            if isinstance(out2_list, dict):
                out2_list = [out2_list]
            usd_sum = 0.0
            found_usd = False
            for r2 in out2_list:
                crcy = str(r2.get("crcy_cd") or "USD").upper()
                if crcy == "USD":
                    val_u = _num(r2.get("frcr_drwg_psbl_amt_1") or r2.get("frcr_dncl_amt_2"))
                    if val_u is not None and val_u >= 0:
                        usd_sum += val_u
                        found_usd = True
            out3 = pl_ct.get("output3") or {}
            if not found_usd and isinstance(out3, dict):
                val_u3 = _num(out3.get("frcr_use_psbl_amt") or out3.get("ustl_sll_amt_smtl"))
                if val_u3 is not None and val_u3 >= 0:
                    usd_sum = val_u3
                    found_usd = True
            if found_usd:
                cash_usd = round(usd_sum, 2)
    except Exception:
        pass

    if not any_endpoint_succeeded and api_errors:
        joined_err = " / ".join(api_errors)
        if "INVALID_CHECK_ACNO" in joined_err or "OPSQ2000" in joined_err:
            suffix_hint = " (특히 -29 퇴직연금/IRP는 한투 Open API 조회 미지원 대상이거나 별도 앱키 신청이 필요합니다)" if prdt_cd == "29" else ""
            raise RuntimeError(
                f"입력하신 계좌({masked_acc})가 현재 저장된 한투 App Key를 발급받을 때 연결한 계좌와 다릅니다(OPSQ2000). "
                f"한투 앱/홈페이지 [Open API 서비스 신청 내역]에 등록된 계좌번호(예: 일반 종합위탁 XXXXXXXX-01)를 입력해 주세요{suffix_hint}."
            )
        raise RuntimeError(f"한투 잔고 조회 거부: {api_errors[0][:120]}")

    return {
        "account_masked": masked_acc,
        "holdings": holdings,
        "cash_krw": cash_krw,
        "cash_usd": cash_usd,
        "count": len(holdings),
        "warnings": api_errors[:2],
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
