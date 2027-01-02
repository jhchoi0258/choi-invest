from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from app_settings import get_api_key, load_settings


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
AI_ANALYSIS_PATH = DATA_DIR / "ai_analysis.json"


def load_json(path: Path, fallback: Any) -> Any:
    if not path.exists():
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return fallback


def source_payload() -> dict[str, Any]:
    digest = load_json(DATA_DIR / "daily_digest.json", {"summary": {}, "items": []})
    external = load_json(DATA_DIR / "external_snapshot.json", {"items": [], "errors": []})
    deep = load_json(DATA_DIR / "deep_research.json", {"items": [], "errors": []})
    regulatory = load_json(DATA_DIR / "regulatory_snapshot.json", {"items": [], "errors": []})
    news = []
    for item in digest.get("items", [])[:100]:
        if not item.get("title") or "수집 실패" in str(item.get("title")):
            continue
        news.append(
            {
                "source": item.get("source"),
                "title": item.get("title"),
                "summary": str(item.get("summary") or "")[:600],
                "published": item.get("published"),
                "rule_stance": item.get("stance"),
            }
        )
    deep_rows = [
        {
            key: row.get(key)
            for key in (
                "ticker", "name", "price", "forward_pe", "price_to_book",
                "revenue_growth", "profit_margin", "return_on_equity", "earnings_date",
            )
        }
        for row in deep.get("items", [])[:15]
    ]
    regulatory_rows = [
        {
            key: row.get(key)
            for key in (
                "ticker", "name", "period", "revenue_yoy",
                "operating_margin", "net_income_yoy", "debt_ratio",
            )
        }
        for row in regulatory.get("items", [])[:15]
    ]
    market_items = [
        {key: row.get(key) for key in ("name", "value", "unit", "signal", "date")}
        for row in external.get("items", [])[:35]
    ]
    return {
        "digest_summary": digest.get("summary", {}),
        "news": news,
        "market_indicators": market_items,
        "market_fundamentals": deep_rows,
        "regulatory_fundamentals": regulatory_rows,
    }


def parse_json_text(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def validate_analysis(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "market_stance": str(row.get("market_stance") or "중립/확인 필요"),
        "confidence": max(0, min(100, int(float(row.get("confidence") or 0)))),
        "executive_summary": str(row.get("executive_summary") or ""),
        "key_drivers": row.get("key_drivers") if isinstance(row.get("key_drivers"), list) else [],
        "sector_views": row.get("sector_views") if isinstance(row.get("sector_views"), list) else [],
        "news_themes": row.get("news_themes") if isinstance(row.get("news_themes"), list) else [],
        "watch_items": row.get("watch_items") if isinstance(row.get("watch_items"), list) else [],
        "limitations": row.get("limitations") if isinstance(row.get("limitations"), list) else [],
    }


PROMPT_INSTRUCTIONS = (
    "당신은 한국 및 미국 주식을 함께 보는 수석 장기투자 리서치 전략가입니다. "
    "제공된 뉴스 제목·본문 요약, 공시 기반 재무, 시장 지표만 사용해 일반 투자자도 이해하기 쉬운 한국어로 분석하세요. "
    "특히 뉴스 기사를 단순 나열하지 말고, 같은 사건 중복 보도를 묶어 읽은 뒤 news_themes 배열에 6개 주제 분류 "
    "(rates_macro, ai_tech, global_geopolitics, korea_market, fx_crypto, real_economy)를 빠짐없이 모두 포함하여 "
    "각 분류별 핵심 쟁점과 투자자 종합의견을 작성하세요. "
    "매수·매도를 단정하지 말고 반드시 순수 JSON 객체만 출력하세요."
)

SCHEMA_DESCRIPTION = {
    "market_stance": "공격적 확대/선별 분할매수/중립 관망/방어적 대응 중 하나",
    "confidence": "0~100 정수",
    "executive_summary": "시장·뉴스·실적을 종합한 4~6문장 핵심 요약",
    "key_drivers": [
        {"title": "핵심 요인", "direction": "우호/중립/주의", "evidence": "구체 근거", "implication": "투자 의미"}
    ],
    "news_themes": [
        {
            "theme_id": "ai_tech | rates_macro | global_geopolitics | korea_market | fx_crypto | real_economy 중 하나",
            "headline": "이 분류 뉴스들의 핵심 한 줄 제목",
            "opinion": "기사들을 모두 종합해 읽고 내린 3~4문장 심층 종합의견(무슨 일이 있는지 + 긍정/우려 대조 + 투자자 시사점)",
            "stance": "우호 우세 / 중립·혼조 / 주의·경계 중 하나",
        }
    ],
    "sector_views": [
        {
            "sector": "섹터명",
            "opinion": "상대우위/선별관심/중립/비중축소",
            "confidence": 0,
            "rationale": "종합 근거",
            "catalysts": ["촉매"],
            "risks": ["위험"],
        }
    ],
    "watch_items": ["앞으로 확인할 지표·실적·공시"],
    "limitations": ["분석 한계"],
}


GEMINI_FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.1-flash-lite",
]


def call_gemini(payload: dict[str, Any], api_key: str, model: str) -> tuple[dict[str, Any], dict[str, Any], str]:
    prompt_text = (
        f"{PROMPT_INSTRUCTIONS}\n\n"
        f"출력 JSON 스키마:\n{json.dumps(SCHEMA_DESCRIPTION, ensure_ascii=False)}\n\n"
        f"분석할 원자료:\n{json.dumps(payload, ensure_ascii=False, default=str)}"
    )
    body = {
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": {
            "temperature": 0.25,
            "responseMimeType": "application/json",
        },
    }
    candidates_to_try = list(dict.fromkeys([model.strip() or "gemini-3.5-flash-lite", *GEMINI_FALLBACK_MODELS]))
    errors: list[str] = []
    for candidate_model in candidates_to_try:
        safe_model = urllib.parse.quote(candidate_model, safe="")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{safe_model}:generateContent"
        request = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "x-goog-api-key": api_key.strip(),
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:320]
            errors.append(f"{candidate_model} HTTP {exc.code}: {detail}")
            if exc.code in {404, 400, 503}:
                continue
            raise RuntimeError(f"Gemini API HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            errors.append(f"{candidate_model} 타임아웃/연결오류: {exc}")
            continue

        candidates = raw.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text = "\n".join(str(p.get("text", "")) for p in parts if p.get("text")).strip()
        if not text:
            errors.append(f"{candidate_model}: 빈 응답")
            continue
        return validate_analysis(parse_json_text(text)), raw.get("usageMetadata", {}), candidate_model

    raise RuntimeError(" / ".join(errors[-2:]) or "사용 가능한 Gemini 모델을 찾지 못했습니다.")


def extract_openai_text(response: dict[str, Any]) -> str:
    chunks: list[str] = []
    for item in response.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "output_text" and content.get("text"):
                chunks.append(str(content["text"]))
    return "\n".join(chunks).strip()


def call_openai(payload: dict[str, Any], api_key: str, model: str) -> tuple[dict[str, Any], dict[str, Any]]:
    request_body = {
        "model": model,
        "reasoning": {"effort": "medium"},
        "instructions": PROMPT_INSTRUCTIONS,
        "input": (
            f"출력 구조:\n{json.dumps(SCHEMA_DESCRIPTION, ensure_ascii=False)}\n"
            f"입력 데이터:\n{json.dumps(payload, ensure_ascii=False, default=str)}"
        ),
        "store": False,
    }
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(request_body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            raw = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"OpenAI API HTTP {exc.code}: {detail}") from exc
    text = extract_openai_text(raw)
    if not text:
        raise RuntimeError("OpenAI 응답에서 분석 텍스트를 찾지 못했습니다.")
    return validate_analysis(parse_json_text(text)), raw.get("usage", {})


def collect_ai_analysis() -> dict[str, Any]:
    settings = load_settings()
    analysis_cfg = settings.get("analysis", {})
    provider_pref = str(analysis_cfg.get("ai_provider") or "auto").lower()
    gemini_model = str(analysis_cfg.get("gemini_model") or "gemini-3.5-flash-lite")
    openai_model = str(analysis_cfg.get("openai_model") or "gpt-5.6-terra")
    gemini_key = get_api_key("gemini")
    openai_key = get_api_key("openai")

    result: dict[str, Any] = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "provider": "",
        "model": "",
        "status": "내장 종합엔진 사용",
        "analysis": {},
        "usage": {},
        "error": "",
    }

    attempts: list[tuple[str, str, str]] = []
    if provider_pref == "gemini":
        if gemini_key:
            attempts.append(("gemini", gemini_key, gemini_model))
    elif provider_pref == "openai":
        if openai_key:
            attempts.append(("openai", openai_key, openai_model))
    else:
        if gemini_key:
            attempts.append(("gemini", gemini_key, gemini_model))
        if openai_key:
            attempts.append(("openai", openai_key, openai_model))

    if not attempts:
        if AI_ANALYSIS_PATH.exists():
            try:
                prev_ai = json.loads(AI_ANALYSIS_PATH.read_text(encoding="utf-8"))
                if prev_ai.get("status") == "완료" and prev_ai.get("analysis"):
                    prev_ai["cache_retained"] = True
                    return prev_ai
            except (OSError, json.JSONDecodeError):
                pass
        result["status"] = "내장 종합엔진 사용 (Gemini 키 미입력)"
        DATA_DIR.mkdir(exist_ok=True)
        AI_ANALYSIS_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        return result

    payload = source_payload()
    errors: list[str] = []
    for provider, key, model in attempts:
        try:
            if provider == "gemini":
                parsed, usage, used_model = call_gemini(payload, key, model)
                result.update({"provider": "Google Gemini", "model": used_model, "status": "완료", "analysis": parsed, "usage": usage, "error": ""})
            else:
                parsed, usage = call_openai(payload, key, model)
                result.update({"provider": "OpenAI", "model": model, "status": "완료", "analysis": parsed, "usage": usage, "error": ""})
            break
        except Exception as exc:
            errors.append(f"{provider}: {exc}")

    if result["status"] != "완료":
        joined = " / ".join(errors)
        if not gemini_key and "credit_balance_exhausted" in joined:
            result["status"] = "내장 종합엔진 사용 (OpenAI 크레딧 소진 · 무료 Gemini 키 연결 권장)"
            result["error"] = ""
        else:
            result.update({"status": "확인 필요", "error": joined[:500]})

    DATA_DIR.mkdir(exist_ok=True)
    AI_ANALYSIS_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def load_ai_analysis() -> dict[str, Any]:
    return load_json(
        AI_ANALYSIS_PATH,
        {"generated_at": None, "provider": "", "model": "", "status": "아직 분석 전", "analysis": {}, "usage": {}, "error": ""},
    )


if __name__ == "__main__":
    print(json.dumps(collect_ai_analysis(), indent=2, ensure_ascii=False))
