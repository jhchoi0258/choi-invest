from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from app_settings import get_api_key, load_settings, update_api_keys


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
ALERT_HISTORY_PATH = DATA_DIR / "alert_history.json"
SHARED_ALERT_DEDUP_PATH = DATA_DIR / "alert_dedup_state.json"


def _hash_alert_key(key: str) -> str:
    return hashlib.sha256(f"inv-dash-alert-v1:{key}".encode("utf-8")).hexdigest()[:20]


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _mask_token(text: str, token: str) -> str:
    cleaned = str(text or "")
    if token:
        cleaned = cleaned.replace(token, "[보호됨]")
    return re.sub(r"\d{7,12}:[A-Za-z0-9_-]{25,}", "[보호됨]", cleaned)[:260]


def _load_history() -> dict[str, float]:
    merged: dict[str, float] = {}
    for path in (SHARED_ALERT_DEDUP_PATH, ALERT_HISTORY_PATH):
        if not path.exists():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    ts = float(v)
                    sk = str(k)
                    if ts > merged.get(sk, 0.0):
                        merged[sk] = ts
        except (OSError, ValueError, json.JSONDecodeError):
            continue
    return merged


def _save_history(history: dict[str, float]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    cutoff = time.time() - 7 * 86400
    pruned = {k: v for k, v in history.items() if v >= cutoff}
    ALERT_HISTORY_PATH.write_text(json.dumps(pruned, indent=2, ensure_ascii=False), encoding="utf-8")
    # Save privacy-safe hashed dedup state (zero plain tickers/secrets) for Cloud GitHub persistence
    hashed_state: dict[str, float] = {}
    for k, v in pruned.items():
        hk = k if re.fullmatch(r"[0-9a-f]{20}", k) else _hash_alert_key(k)
        rounded = round(float(v), 1)
        if rounded > hashed_state.get(hk, 0.0):
            hashed_state[hk] = rounded
    SHARED_ALERT_DEDUP_PATH.write_text(json.dumps(hashed_state, indent=2, ensure_ascii=False), encoding="utf-8")


def discover_telegram_chat_id(bot_token: str) -> str:
    """Auto-discover numeric chat_id from recent /start message sent to the user's Telegram bot."""
    if not bot_token:
        return ""
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{bot_token.strip()}/getUpdates?limit=5",
        headers={"User-Agent": "InvestmentDirectionDashboard/2027"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        for item in reversed(payload.get("result") or []):
            msg = item.get("message") or item.get("channel_post") or {}
            chat = msg.get("chat") or {}
            cid = str(chat.get("id") or "").strip()
            if cid:
                try:
                    update_api_keys(telegram_chat_id=cid)
                except Exception:
                    pass
                return cid
    except Exception:
        return ""
    return ""


def send_telegram_message(html_text: str) -> dict[str, Any]:
    token = get_api_key("telegram_bot_token").strip()
    chat_id = get_api_key("telegram_chat_id").strip()
    if not token:
        return {"ok": False, "status": "미설정", "message": "텔레그램 봇 토큰이 저장되지 않았습니다."}
    if not chat_id:
        chat_id = discover_telegram_chat_id(token)
    if not chat_id:
        return {
            "ok": False,
            "status": "채팅 ID 필요",
            "message": "텔레그램 앱에서 생성한 봇에게 먼저 '/start' 메시지를 한 번 보낸 뒤 다시 시도하거나 채팅 ID를 입력하세요.",
        }

    body = json.dumps(
        {
            "chat_id": chat_id,
            "text": html_text[:3900],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "InvestmentDirectionDashboard/2027"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if payload.get("ok"):
            return {"ok": True, "status": "발송 완료", "message": "스마트폰 텔레그램으로 알림을 전송했습니다."}
        return {"ok": False, "status": "발송 실패", "message": _mask_token(str(payload.get("description", "")), token)}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return {"ok": False, "status": f"HTTP {exc.code}", "message": _mask_token(detail, token)}
    except Exception as exc:
        return {"ok": False, "status": "연결 오류", "message": _mask_token(str(exc), token)}


def _extract_stop_price(invalidation_text: str) -> float | None:
    if not invalidation_text:
        return None
    # Match explicit stop price numbers like "손절 72,000원" or "420달러" or "72000 이하"
    m = re.search(r"(?:손절|이탈|하회|무효화|기준)[^0-9]{0,10}([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{2,7}(?:\.[0-9]+)?)", invalidation_text)
    if not m:
        return None
    try:
        val = float(m.group(1).replace(",", ""))
        return val if val > 0 else None
    except ValueError:
        return None


def evaluate_alerts(analysis: dict[str, Any], *, include_briefing: bool = False) -> list[tuple[str, int, str]]:
    """
    Return list of (dedup_key, cooldown_seconds, html_message) for active alerts.
    """
    settings = load_settings()
    alert_cfg = settings.get("alerts", {})
    crisis_th = float(alert_cfg.get("crisis_threshold", 48.0) or 48.0)
    stop_pct_th = float(alert_cfg.get("holding_stop_loss_pct", -7.0) or -7.0)
    want_briefing = bool(alert_cfg.get("telegram_briefing", True))

    market = analysis.get("market")
    m_score = float(getattr(market, "score", 50.0) or 50.0)
    m_label = str(getattr(market, "label", "-"))
    center = analysis.get("decision_center") or {}
    forecast = analysis.get("forecast") or {}
    scen = forecast.get("scenarios") or {}
    top1 = (scen.get("top_scenarios") or [{}])[0]
    tail = scen.get("tail_risk") or {}

    messages: list[tuple[str, int, str]] = []
    today_key = datetime.now().strftime("%Y-%m-%d")

    # 1. Urgent Market Crisis / Defense Zone Alert (6h cooldown)
    if m_score < crisis_th:
        msg = (
            f"🚨 <b>[시장 방어 경보] 시장 온도 {m_score:.1f}점 ({_esc(m_label)})</b>\n"
            f"시장 온도가 방어 기준({crisis_th:.0f}점) 아래로 내려왔습니다.\n"
            f"• 1순위 시나리오: {_esc(top1.get('name'))} ({top1.get('probability')}%)\n"
            f"• 권장 대응: {_esc(top1.get('cash_guide'))}\n"
            f"• 추격 매수를 멈추고 현금 비중과 손절 기준을 점검하세요."
        )
        messages.append((f"crisis_score_{today_key}", 21600, msg))

    if float(tail.get("probability") or 0.0) >= 15.0:
        msg = (
            f"⚠️ <b>[복합 꼬리위험 경보] 비상 시나리오 확률 {tail.get('probability')}%</b>\n"
            f"신용스프레드·변동성 연쇄 위험이 평소보다 높아졌습니다.\n"
            f"• 점검 신호: {_esc(tail.get('trigger_to_watch'))}"
        )
        messages.append((f"tail_risk_{today_key}", 21600, msg))

    # 2. Portfolio Holding Stop-Loss / Drawdown Alert (6h cooldown per ticker)
    holdings = (analysis.get("portfolio_analysis") or {}).get("holdings") or []
    for h in holdings:
        tkr = str(h.get("ticker") or "")
        name = str(h.get("name") or tkr)
        ret_pct = float(h.get("return_pct") or 0.0)
        cur_p = float(h.get("current_price") or 0.0)
        cur_ccy = str(h.get("currency") or "")
        stop_p = _extract_stop_price(str(h.get("invalidation") or ""))

        if stop_p and cur_p > 0 and cur_p <= stop_p:
            msg = (
                f"🛑 <b>[지정 손절선 도달] {_esc(name)} ({_esc(tkr)})</b>\n"
                f"현재가 <b>{cur_p:,.2f} {_esc(cur_ccy)}</b>가 설정하신 기준가({stop_p:,.2f}) 이하로 내려왔습니다.\n"
                f"• 현재 수익률: {ret_pct:+.2f}%\n"
                f"• 메모 기준: {_esc(h.get('invalidation'))}"
            )
            messages.append((f"stop_price_{tkr}_{today_key}", 21600, msg))
        elif ret_pct <= stop_pct_th:
            msg = (
                f"📉 <b>[보유종목 손실 한도 경보] {_esc(name)} ({_esc(tkr)}) {ret_pct:+.2f}%</b>\n"
                f"평균 매입단가 대비 손실률이 경보 기준({stop_pct_th:.1f}%)을 넘었습니다.\n"
                f"• 현재가: {cur_p:,.2f} {_esc(cur_ccy)} · 비중 {h.get('weight', 0)}%\n"
                f"• 투자 근거 유효 여부를 공시와 시나리오에서 재점검하세요."
            )
            messages.append((f"drawdown_{tkr}_{today_key}", 21600, msg))

    # 3. Scheduled Comprehensive Briefing Card
    if include_briefing and want_briefing:
        screener_top = ((analysis.get("screener") or {}).get("items") or [])[:3]
        top_picks_str = ", ".join(f"{r.get('name')}({r.get('discovery_score')}점)" for r in screener_top) or "스캔 대기"
        synth = analysis.get("news_synthesis") or {}
        port = analysis.get("portfolio_analysis") or {}
        port_line = ""
        if holdings:
            port_line = f"\n💼 <b>내 포트폴리오:</b> {float(port.get('total_value') or 0):,.0f}원 ({float(port.get('return_pct') or 0):+.2f}%)"
        slot_stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        brief_msg = (
            f"🔭 <b>[투자 전망판 정기 브리핑 · {slot_stamp}]</b>\n"
            f"• 운용 판단: <b>{_esc(center.get('status'))}</b> (신뢰도 {center.get('quality_score')}점)\n"
            f"• 시장 온도: <b>{m_score:.1f}점</b> ({_esc(m_label)})\n"
            f"• 1순위 시나리오: <b>{_esc(top1.get('name'))} ({top1.get('probability')}%)</b>\n"
            f"• 권장 비중: {_esc(top1.get('cash_guide'))}\n"
            f"• 발굴 레이더 TOP 3: {_esc(top_picks_str)}"
            f"{port_line}\n"
            f"📰 <b>뉴스 총평:</b> {_esc(str(synth.get('overall_title') or '')[:110])}"
        )
        hour_bucket = datetime.now().strftime("%Y-%m-%d_%H")
        messages.append((f"briefing_{hour_bucket}", 3000, brief_msg))

    return messages


def dispatch_alerts(analysis: dict[str, Any], *, include_briefing: bool = False) -> dict[str, Any]:
    token = get_api_key("telegram_bot_token").strip()
    if not token:
        return {"status": "미설정", "sent": 0}
    candidates = evaluate_alerts(analysis, include_briefing=include_briefing)
    if not candidates:
        return {"status": "발송 대상 없음", "sent": 0}

    history = _load_history()
    now_ts = time.time()
    sent = 0
    last_resp: dict[str, Any] = {}
    for key, cooldown, html_msg in candidates:
        hkey = _hash_alert_key(key)
        last_sent = max(history.get(key, 0.0), history.get(hkey, 0.0))
        if last_sent > 0 and (now_ts - last_sent) < cooldown:
            continue
        resp = send_telegram_message(html_msg)
        last_resp = resp
        if resp.get("ok"):
            history[key] = now_ts
            history[hkey] = now_ts
            sent += 1
    _save_history(history)
    return {"status": "완료" if sent > 0 else last_resp.get("status", "쿨다운 유지"), "sent": sent, "detail": last_resp.get("message", "")}


def send_test_alert(analysis: dict[str, Any]) -> dict[str, Any]:
    market = analysis.get("market")
    m_score = float(getattr(market, "score", 50.0) or 50.0)
    top1 = (((analysis.get("forecast") or {}).get("scenarios") or {}).get("top_scenarios") or [{}])[0]
    test_html = (
        f"✅ <b>[연결 성공] 장기 투자 전망 &amp; 시나리오 점검판</b>\n"
        f"스마트폰 텔레그램 경보 연결이 정상 확인되었습니다!\n"
        f"• 현재 시장 온도: <b>{m_score:.1f}점</b>\n"
        f"• 1순위 시나리오: <b>{_esc(top1.get('name', '-'))} ({top1.get('probability', '-')}%)</b>\n"
        f"앞으로 시장 방어 구간 진입·보유종목 손절선 이탈·하루 6회 한·미 골든타임 정기 브리핑을 즉시 알려드립니다."
    )
    return send_telegram_message(test_html)
