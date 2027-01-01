from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from app_settings import get_api_key, load_settings
from data_connectors import data_go_kr_stock_latest, fred_latest, krx_kospi_latest


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DIAGNOSTICS_PATH = DATA_DIR / "api_diagnostics.json"
AI_ANALYSIS_PATH = DATA_DIR / "ai_analysis.json"


INTEGRATIONS: list[dict[str, Any]] = [
    {
        "id": "fred", "name": "FRED", "keys": ["fred"], "priority": "필수 권장",
        "purpose": "미국 금리·물가·신용·순유동성",
        "source_url": "https://fred.stlouisfed.org/docs/api/api_key.html",
        "fix": "FRED 계정에서 새 32자리 키를 발급한 뒤 기존 키 삭제 → 새 키 저장 → 다시 진단하세요.",
    },
    {
        "id": "opendart", "name": "OpenDART", "keys": ["opendart"], "priority": "필수 권장",
        "purpose": "한국 기업 공시·원문 재무",
        "source_url": "https://opendart.fss.or.kr/uss/umt/EgovMberInsertView.do",
        "fix": "OpenDART 인증키 관리에서 키 상태와 허용 IP를 확인하고, 정지·만료 키면 재발급하세요.",
    },
    {
        "id": "ecos", "name": "한국은행 ECOS", "keys": ["ecos"], "priority": "필수 권장",
        "purpose": "한국 금리·통화·경기 통계",
        "source_url": "https://ecos.bok.or.kr/api/",
        "fix": "ECOS Open API 인증키를 다시 복사해 저장하세요. 앞뒤 공백과 만료 여부도 확인하세요.",
    },
    {
        "id": "naver", "name": "네이버 뉴스 검색", "keys": ["naver_client_id", "naver_client_secret"], "priority": "필수 권장",
        "purpose": "한국 경제·기업 뉴스 보강",
        "source_url": "https://developers.naver.com/docs/serviceapi/search/news/news.md",
        "fix": "내 애플리케이션의 사용 API에서 '검색'을 추가하고 Client ID와 Client Secret을 한 쌍으로 다시 저장하세요.",
    },
    {
        "id": "newsapi", "name": "NewsAPI", "keys": ["newsapi"], "priority": "선택",
        "purpose": "글로벌 영문 경제뉴스 검색",
        "source_url": "https://newsapi.org/account",
        "fix": "NewsAPI 계정의 키 상태·일일 한도·개발용 이용 조건을 확인한 뒤 새 키로 교체하세요.",
    },
    {
        "id": "finnhub", "name": "Finnhub", "keys": ["finnhub"], "priority": "선택",
        "purpose": "미국 시세·기업 프로필·실적 일정 보조",
        "source_url": "https://finnhub.io/dashboard",
        "fix": "Finnhub Dashboard의 API Key를 다시 저장하고 무료 요금제에서 허용되는 엔드포인트인지 확인하세요.",
    },
    {
        "id": "alpha_vantage", "name": "Alpha Vantage", "keys": ["alpha_vantage"], "priority": "예비 경로",
        "purpose": "미국 시세 예비 공급자",
        "source_url": "https://www.alphavantage.co/support/#api-key",
        "fix": "키를 재발급하거나 호출 한도 초기화를 기다리세요. 무료 Quote는 실시간이 아닐 수 있습니다.",
    },
    {
        "id": "gemini", "name": "Google Gemini (추천)", "keys": ["gemini"], "priority": "선택 (무료 티어 지원)",
        "purpose": "뉴스 분류별 심층 종합의견 및 한국어 투자 브리핑",
        "source_url": "https://aistudio.google.com/apikey",
        "fix": "Google AI Studio(aistudio.google.com/apikey)에서 구글 계정으로 무료 API 키를 발급받아 저장하세요.",
    },
    {
        "id": "openai", "name": "OpenAI (보조 선택)", "keys": ["openai"], "priority": "선택",
        "purpose": "수집 원자료의 한국어 종합 설명 (Gemini 미사용 시 대체)",
        "source_url": "https://platform.openai.com/settings/organization/billing/overview",
        "fix": "OpenAI는 별도 API 크레딧 충전이 필요합니다. 무료 사용을 원하시면 위 Google Gemini API 키를 연결하세요.",
    },
    {
        "id": "krx", "name": "KRX Open API", "keys": ["krx"], "priority": "공식 교차검증",
        "purpose": "한국거래소 KOSPI 공식 종가",
        "source_url": "https://openapi.krx.co.kr/contents/OPP/MAIN/main/index.cmd",
        "fix": "키 발급만으로는 부족합니다. 마이페이지에서 'KOSPI 시리즈 일별시세정보' 이용 신청·승인 여부를 확인하세요.",
    },
    {
        "id": "data_go_kr", "name": "공공데이터포털", "keys": ["data_go_kr"], "priority": "공식 교차검증",
        "purpose": "금융위원회 한국 종목 일별 종가",
        "source_url": "https://www.data.go.kr/data/15094808/openapi.do",
        "fix": "해당 API 활용신청 승인을 확인하고 일반 인증키(Encoding 또는 Decoding 중 하나)를 다시 저장하세요.",
    },
    {
        "id": "kis", "name": "한국투자증권 Open API", "keys": ["kis_app_key", "kis_app_secret"], "priority": "실시간 시세 선택",
        "purpose": "개인용 국내·미국 주식 시세·수급·읽기전용 잔고 연동",
        "source_url": "https://apiportal.koreainvestment.com/",
        "fix": "계좌의 Open API 서비스 신청 상태와 실전/모의 App Key·Secret 조합을 확인하세요. 이 진단은 주문을 전송하지 않습니다.",
    },
    {
        "id": "telegram", "name": "텔레그램 스마트폰 경보 봇", "keys": ["telegram_bot_token"], "priority": "모바일 알림 선택",
        "purpose": "시장 방어 전환·손절선 이탈·정기 브리핑 스마트폰 푸시 알림",
        "source_url": "https://t.me/BotFather",
        "fix": "텔레그램 @BotFather에서 '/newbot'으로 무료 봇 토큰을 발급받아 저장한 뒤, 만든 봇에게 '/start'를 한 번 보내세요.",
    },
]


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def _sanitize(message: Any, secrets: list[str]) -> str:
    text = str(message or "").replace("\r", " ").replace("\n", " ")
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[보호됨]")
            text = text.replace(urllib.parse.quote(secret, safe=""), "[보호됨]")
    text = re.sub(r"sk-[A-Za-z0-9_-]{12,}", "[보호됨]", text)
    text = re.sub(r"AIza[A-Za-z0-9_-]{20,}", "[보호됨]", text)
    text = re.sub(r"\d{7,12}:[A-Za-z0-9_-]{25,}", "[보호됨]", text)
    return " ".join(text.split())[:260]


def _request_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: int = 15,
) -> tuple[int, Any]:
    request_headers = {"User-Agent": "InvestmentDirectionDashboard/2026.08", **(headers or {})}
    data = None
    method = "GET"
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json; charset=utf-8")
        method = "POST"
    request = urllib.request.Request(url, headers=request_headers, data=data, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"message": raw[:500] or str(exc)}
        return exc.code, payload


def _result(status: str, usable: bool, message: str, *, category: str = "") -> dict[str, Any]:
    return {"status": status, "usable": usable, "message": message, "category": category or status}


def _test_fred(keys: dict[str, str]) -> dict[str, Any]:
    row = fred_latest("DGS10", keys["fred"])
    return _result("정상", True, f"인증 성공 · DGS10 최근 관측 {row.get('date', '-')}")


def _test_opendart(keys: dict[str, str]) -> dict[str, Any]:
    params = urllib.parse.urlencode({
        "crtfc_key": keys["opendart"], "corp_code": "00126380",
        "bgn_de": (datetime.now() - timedelta(days=120)).strftime("%Y%m%d"), "page_count": 1,
    })
    code, payload = _request_json(f"https://opendart.fss.or.kr/api/list.json?{params}")
    status = str(payload.get("status", ""))
    if code == 200 and status in {"000", "013"}:
        return _result("정상", True, "인증 성공 · 공시 목록 조회 가능")
    messages = {"010": "등록되지 않은 키", "011": "사용 정지 키", "012": "허용되지 않은 IP", "020": "일일 한도 초과", "901": "개인정보 보유기간 만료"}
    if status == "020":
        return _result("한도 초과", False, messages[status])
    return _result("키·권한 오류", False, messages.get(status) or payload.get("message") or f"HTTP {code}")


def _test_ecos(keys: dict[str, str]) -> dict[str, Any]:
    key = urllib.parse.quote(keys["ecos"], safe="")
    code, payload = _request_json(f"https://ecos.bok.or.kr/api/KeyStatisticList/{key}/json/kr/1/1")
    block = payload.get("KeyStatisticList", {}) if isinstance(payload, dict) else {}
    error = block.get("RESULT") or payload.get("RESULT", {}) if isinstance(payload, dict) else {}
    if code == 200 and block.get("row"):
        return _result("정상", True, "인증 성공 · 핵심통계 조회 가능")
    return _result("키·권한 오류", False, (error or {}).get("MESSAGE") or f"HTTP {code}")


def _test_naver(keys: dict[str, str]) -> dict[str, Any]:
    query = urllib.parse.urlencode({"query": "경제", "display": 1, "sort": "date"})
    code, payload = _request_json(
        f"https://openapi.naver.com/v1/search/news.json?{query}",
        headers={"X-Naver-Client-Id": keys["naver_client_id"], "X-Naver-Client-Secret": keys["naver_client_secret"]},
    )
    if code == 200 and isinstance(payload.get("items"), list):
        return _result("정상", True, "Client ID·Secret 인증 성공 · 뉴스 검색 가능")
    if code == 403:
        return _result("API 권한 필요", False, payload.get("errorMessage") or "애플리케이션에 검색 API 권한이 없습니다.")
    return _result("키·권한 오류", False, payload.get("errorMessage") or f"HTTP {code}")


def _test_newsapi(keys: dict[str, str]) -> dict[str, Any]:
    code, payload = _request_json("https://newsapi.org/v2/top-headlines?country=us&pageSize=1", headers={"X-Api-Key": keys["newsapi"]})
    if code == 200 and payload.get("status") == "ok":
        return _result("정상", True, "인증 성공 · 뉴스 조회 가능")
    error_code = str(payload.get("code", ""))
    if code == 429 or error_code in {"apiKeyExhausted", "rateLimited"}:
        return _result("한도 초과", False, payload.get("message") or error_code)
    return _result("키·권한 오류", False, payload.get("message") or f"HTTP {code}")


def _test_finnhub(keys: dict[str, str]) -> dict[str, Any]:
    code, payload = _request_json("https://finnhub.io/api/v1/quote?symbol=AAPL", headers={"X-Finnhub-Token": keys["finnhub"]})
    if code == 200 and float(payload.get("c") or 0) > 0:
        return _result("정상", True, "인증 성공 · 미국 주식 Quote 조회 가능")
    if code == 429:
        return _result("한도 초과", False, "호출 한도를 초과했습니다.")
    return _result("키·권한 오류", False, payload.get("error") or f"HTTP {code}")


def _test_alpha_vantage(keys: dict[str, str]) -> dict[str, Any]:
    params = urllib.parse.urlencode({"function": "GLOBAL_QUOTE", "symbol": "IBM", "apikey": keys["alpha_vantage"]})
    code, payload = _request_json(f"https://www.alphavantage.co/query?{params}")
    if code == 200 and (payload.get("Global Quote") or {}).get("05. price"):
        return _result("정상", True, "인증 성공 · Quote 조회 가능(무료 키는 지연·종가일 수 있음)")
    note = payload.get("Note") or payload.get("Information") or payload.get("Error Message") or f"HTTP {code}"
    if "rate" in str(note).lower() or "frequency" in str(note).lower():
        return _result("한도 초과", False, str(note))
    return _result("키·권한 오류", False, str(note))


GEMINI_FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.1-flash-lite",
]


def _test_gemini(keys: dict[str, str]) -> dict[str, Any]:
    from app_settings import update_api_keys

    configured_model = str(load_settings().get("analysis", {}).get("gemini_model") or "gemini-3.5-flash-lite").strip()
    candidates = list(dict.fromkeys([configured_model, *GEMINI_FALLBACK_MODELS]))
    last_code = 0
    last_err = ""
    for candidate in candidates:
        safe_model = urllib.parse.quote(candidate, safe="")
        try:
            code, payload = _request_json(
                f"https://generativelanguage.googleapis.com/v1beta/models/{safe_model}:generateContent",
                headers={"x-goog-api-key": keys["gemini"]},
                body={"contents": [{"parts": [{"text": "Reply OK"}]}]},
                timeout=12,
            )
        except (urllib.error.URLError, TimeoutError) as exc:
            last_err = str(exc)
            continue
        last_code = code
        if code == 200 and isinstance(payload, dict) and payload.get("candidates"):
            if candidate != configured_model:
                try:
                    update_api_keys(gemini_model=candidate)
                except Exception:
                    pass
                return _result("정상", True, f"실생성 검증 성공 · 최신 호환 모델({candidate})로 자동 전환됨")
            return _result("정상", True, f"실생성 검증 성공 · {candidate} 응답 정상")
        if code == 429:
            return _result("한도 초과", False, "분당/일일 무료 호출 한도에 도달했습니다. 잠시 후 다시 시도하세요.")
        err = (payload.get("error") or {}) if isinstance(payload, dict) else {}
        last_err = str(err.get("message") or f"HTTP {code}")
        if code in {401, 403} and "not available" not in last_err.lower():
            break
    return _result("키·권한 오류", False, last_err or f"HTTP {last_code}")


def _test_openai(keys: dict[str, str]) -> dict[str, Any]:
    configured_model = str(load_settings().get("analysis", {}).get("openai_model") or "gpt-5.6-terra").strip()
    safe_model = urllib.parse.quote(configured_model, safe="")
    code, payload = _request_json(
        f"https://api.openai.com/v1/models/{safe_model}",
        headers={"Authorization": f"Bearer {keys['openai']}"},
    )
    if code not in {200, 429}:
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        return _result("키·권한 오류", False, error.get("message") or f"HTTP {code}")
    last = _read_json(AI_ANALYSIS_PATH, {})
    last_error = str(last.get("error", "")).lower()
    if any(word in last_error for word in ["insufficient_quota", "credit_balance_exhausted", "no credits"]):
        return _result("결제·크레딧 필요", False, "키 인증은 되지만 API 크레딧이 없어 AI 분석이 중단됩니다.")
    if code == 429:
        return _result("한도 초과", False, "키는 인식되지만 현재 호출 한도 또는 크레딧 제한 상태입니다.")
    return _result("정상", True, "API 키 인증 성공 · 선택 모델 접근 가능")


def _test_krx(keys: dict[str, str]) -> dict[str, Any]:
    row = krx_kospi_latest(keys["krx"])
    return _result("정상", True, f"인증·서비스 권한 성공 · KOSPI {row.get('date', '-')}")


def _test_data_go(keys: dict[str, str]) -> dict[str, Any]:
    row = data_go_kr_stock_latest(keys["data_go_kr"], "005930")
    return _result("정상", True, f"활용신청·인증 성공 · 삼성전자 {row.get('date', '-')}")


def _test_kis(keys: dict[str, str]) -> dict[str, Any]:
    import kis_connector

    row = kis_connector.domestic_quote("005930.KS")
    price = row.get("price")
    return _result("정상", True, f"OAuth 토큰 및 읽기전용 시세 확인 완료 · 삼성전자 {price:,.0f}원")


def _test_telegram(keys: dict[str, str]) -> dict[str, Any]:
    from alert_notifier import discover_telegram_chat_id

    tok = keys["telegram_bot_token"].strip()
    code, payload = _request_json(f"https://api.telegram.org/bot{tok}/getMe", timeout=10)
    if code == 200 and isinstance(payload, dict) and payload.get("ok"):
        bot_user = (payload.get("result") or {}).get("username") or "bot"
        cid = get_api_key("telegram_chat_id").strip() or discover_telegram_chat_id(tok)
        if cid:
            return _result("정상", True, f"봇(@{bot_user}) 및 채팅 연결 확인 완료")
        return _result("채팅 시작 필요", False, f"봇(@{bot_user}) 인증 성공 · 텔레그램에서 해당 봇에게 '/start'를 한 번 보내주세요.")
    return _result("키·권한 오류", False, "유효하지 않은 텔레그램 봇 토큰입니다.")


TESTERS: dict[str, Callable[[dict[str, str]], dict[str, Any]]] = {
    "fred": _test_fred,
    "opendart": _test_opendart,
    "ecos": _test_ecos,
    "naver": _test_naver,
    "newsapi": _test_newsapi,
    "finnhub": _test_finnhub,
    "alpha_vantage": _test_alpha_vantage,
    "gemini": _test_gemini,
    "openai": _test_openai,
    "krx": _test_krx,
    "data_go_kr": _test_data_go,
    "kis": _test_kis,
    "telegram": _test_telegram,
}


def _diagnose(integration: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    keys = {name: get_api_key(name) for name in integration["keys"]}
    base = {key: value for key, value in integration.items() if key != "keys"}
    base["stored"] = all(keys.values())
    if not all(keys.values()):
        missing = [name for name, value in keys.items() if not value]
        result = _result("미저장", False, f"필요 항목 미저장: {', '.join(missing)}")
    else:
        try:
            result = TESTERS[integration["id"]](keys)
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and integration["id"] == "krx":
                result = _result("서비스 권한 필요", False, "인증키는 저장됐지만 KOSPI API 이용 승인이 확인되지 않습니다.")
            elif exc.code in {401, 403}:
                result = _result("키·권한 오류", False, f"HTTP {exc.code}")
            elif exc.code == 429:
                result = _result("한도 초과", False, "호출 한도를 초과했습니다.")
            else:
                result = _result("연결 오류", False, f"HTTP {exc.code}")
        except (urllib.error.URLError, TimeoutError) as exc:
            result = _result("연결 오류", False, _sanitize(exc, list(keys.values())))
        except Exception as exc:
            message = _sanitize(exc, list(keys.values()))
            if integration["id"] == "krx" and any(word in message for word in ["401", "Unauthorized"]):
                result = _result("서비스 권한 필요", False, "KOSPI 시리즈 일별시세정보 이용 신청·승인을 확인하세요.")
            else:
                result = _result("키·서비스 오류", False, message)
    base.update(result)
    base["message"] = _sanitize(base.get("message"), list(keys.values()))
    base["fix"] = integration["fix"]
    base["checked_at"] = _now()
    base["latency_ms"] = round((time.perf_counter() - started) * 1000)
    return base


def run_api_diagnostics() -> dict[str, Any]:
    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {executor.submit(_diagnose, item): index for index, item in enumerate(INTEGRATIONS)}
        indexed: dict[int, dict[str, Any]] = {}
        for future in as_completed(futures):
            indexed[futures[future]] = future.result()
        rows = [indexed[index] for index in range(len(INTEGRATIONS))]
    configured = [row for row in rows if row["stored"]]
    usable = [row for row in configured if row["usable"]]
    required = [row for row in rows if row["priority"] == "필수 권장"]
    payload = {
        "generated_at": _now(),
        "status": "점검 완료",
        "running": False,
        "configured_count": len(configured),
        "usable_count": len(usable),
        "required_usable_count": sum(1 for row in required if row["usable"]),
        "required_count": len(required),
        "duration_ms": round((time.perf_counter() - started) * 1000),
        "items": rows,
        "security": "API 키 원문은 진단 결과와 화면에 기록하지 않습니다.",
    }
    DATA_DIR.mkdir(exist_ok=True)
    temporary = DIAGNOSTICS_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(DIAGNOSTICS_PATH)
    return payload


def refresh_diagnostics_for_keys(changed_keys: set[str]) -> dict[str, Any]:
    """Quickly re-diagnose only modified/missing integrations after saving API keys."""
    existing = load_api_diagnostics()
    existing_by_id = {str(row.get("id")): row for row in (existing.get("items") or []) if isinstance(row, dict)}
    if not existing_by_id:
        return run_api_diagnostics()

    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    for item in INTEGRATIONS:
        iid = item["id"]
        needs_check = (iid not in existing_by_id) or bool(set(item["keys"]) & set(changed_keys))
        if needs_check:
            rows.append(_diagnose(item))
        else:
            rows.append(existing_by_id[iid])

    configured = [row for row in rows if row.get("stored")]
    usable = [row for row in configured if row.get("usable")]
    required = [row for row in rows if row.get("priority") == "필수 권장"]
    payload = {
        "generated_at": _now(),
        "status": "점검 완료",
        "running": False,
        "configured_count": len(configured),
        "usable_count": len(usable),
        "required_usable_count": sum(1 for row in required if row.get("usable")),
        "required_count": len(required),
        "duration_ms": round((time.perf_counter() - started) * 1000),
        "items": rows,
        "security": "API 키 원문은 진단 결과와 화면에 기록하지 않습니다.",
    }
    DATA_DIR.mkdir(exist_ok=True)
    temporary = DIAGNOSTICS_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(DIAGNOSTICS_PATH)
    return payload


def load_api_diagnostics() -> dict[str, Any]:
    return _read_json(
        DIAGNOSTICS_PATH,
        {"generated_at": None, "status": "아직 진단 전", "running": False, "items": []},
    )


if __name__ == "__main__":
    print(json.dumps(run_api_diagnostics(), indent=2, ensure_ascii=False))
