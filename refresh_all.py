from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from alert_notifier import dispatch_alerts
from cloud_sync import sync_public_pwa_to_cloud
from daily_collector import run_once as collect_daily
from data_connectors import build_external_snapshot
from deep_research import collect_deep_research
from regulatory_data import collect_regulatory_data
from ai_analyzer import collect_ai_analysis
from api_diagnostics import run_api_diagnostics
from backtest_engine import load_backtest_report, run_historical_backtest
from investment_engine import load_analysis, save_history_snapshot
from excel_report import generate_excel_report
from mobile_exporter import export_mobile_bundle
from open_source_integrations import export_open_source_data
from portfolio import sync_portfolio_prices
from stock_screener import run_stock_screener


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
REFRESH_STATUS_PATH = DATA_DIR / "last_refresh.json"
QUICK_STATUS_PATH = DATA_DIR / "last_quick_refresh.json"


def k(value: str) -> str:
    return value.encode("ascii").decode("unicode_escape")


def _save_status(status: dict[str, Any]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    tmp = REFRESH_STATUS_PATH.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(status, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(REFRESH_STATUS_PATH)


def run_quick_quote_sync() -> dict[str, Any]:
    """
    Fast ~5-8s lightweight market, KIS foreign/institution supply, portfolio quote,
    and 36-leader auto-discovery screener parallel refresh.
    Uses ZERO NewsAPI / Alpha Vantage / Gemini quota so it can run every 15-30 minutes safely.
    """
    from concurrent.futures import ThreadPoolExecutor

    started_ts = time.perf_counter()
    started_at = datetime.now().astimezone().isoformat(timespec="seconds")
    errors: list[str] = []
    counts: dict[str, int] = {"market": 0, "watchlist": 0, "portfolio": 0, "screener": 0}

    prior_sectors: list[dict[str, Any]] | None = None
    try:
        prior_sectors = load_analysis().get("sector_analysis")
    except Exception:
        prior_sectors = None

    with ThreadPoolExecutor(max_workers=4) as executor:
        fut_ext = executor.submit(build_external_snapshot, True)
        fut_port = executor.submit(sync_portfolio_prices)
        fut_deep = executor.submit(collect_deep_research, 20, True)
        fut_scr = executor.submit(run_stock_screener, prior_sectors)

        for key, fut, extractor in (
            ("market", fut_ext, lambda v: int(v.get("live_item_count", len(v.get("items", []))))),
            ("portfolio", fut_port, lambda v: int(v.get("updated", 0))),
            ("watchlist", fut_deep, lambda v: len(v.get("items", []))),
            ("screener", fut_scr, lambda v: int(v.get("scanned_count", len(v.get("items", []))))),
        ):
            try:
                res = fut.result()
                counts[key] = extractor(res) if isinstance(res, dict) else 0
            except Exception as exc:
                errors.append(f"{key}: {exc}")

    analysis = load_analysis()
    try:
        save_history_snapshot(analysis)
    except Exception:
        pass
    try:
        dispatch_alerts(analysis, include_briefing=False)
    except Exception:
        pass
    try:
        export_mobile_bundle()
    except Exception:
        pass

    elapsed_ms = round((time.perf_counter() - started_ts) * 1000)
    payload = {
        "status": "고속 동기화 완료" if not errors else "일부 확인 필요",
        "started_at": started_at,
        "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "duration_ms": elapsed_ms,
        "counts": counts,
        "market_score": getattr(analysis.get("market"), "score", None),
        "errors": errors,
    }
    DATA_DIR.mkdir(exist_ok=True)
    tmp_q = QUICK_STATUS_PATH.with_suffix(f".{os.getpid()}.tmp")
    tmp_q.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_q.replace(QUICK_STATUS_PATH)
    return payload


def read_quick_status() -> dict[str, Any]:
    if not QUICK_STATUS_PATH.exists():
        return {"status": "대기", "finished_at": None, "duration_ms": 0}
    try:
        return json.loads(QUICK_STATUS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"status": "대기", "finished_at": None, "duration_ms": 0}


def _ensure_fresh_backtest() -> dict[str, Any]:
    existing = load_backtest_report()
    gen = str(existing.get("generated_at") or "")
    today_prefix = datetime.now().strftime("%Y-%m-%d")
    if (
        existing.get("status") == "검증 완료"
        and gen.startswith(today_prefix)
        and existing.get("weekly_series")
        and existing.get("daily_series")
    ):
        return existing
    return run_historical_backtest()


def run_refresh_all() -> dict[str, Any]:
    started_at = datetime.now().astimezone().isoformat(timespec="seconds")
    total_steps = 12
    status: dict[str, Any] = {
        "status": "진행 중",
        "started_at": started_at,
        "finished_at": None,
        "current_step": "준비",
        "progress": 0,
        "steps": [],
        "errors": [],
    }
    _save_status(status)

    def execute(name: str, operation: Any, counter: Any) -> Any:
        status["current_step"] = name
        _save_status(status)
        result: Any = None
        step_started = time.perf_counter()
        try:
            result = operation()
            count = int(counter(result))
            step_warnings: list[str] = []
            if isinstance(result, dict):
                step_warnings.extend(str(item) for item in result.get("errors", []) if item)
                result_status = str(result.get("status") or "")
                single_error = str(result.get("error") or "").strip()
                if single_error and result_status in {"실패", "오류", "부분 실패"}:
                    step_warnings.append(f"{name}: {single_error[:500]}")
            step_status = "확인 필요" if step_warnings else "완료"
            status["steps"].append({"name": name, "status": step_status, "count": count})
            status["errors"].extend(step_warnings)
        except Exception as exc:
            status["steps"].append({"name": name, "status": "실패", "count": 0, "error": str(exc)})
            status["errors"].append(f"{name}: {exc}")
        status["steps"][-1]["duration_ms"] = round((time.perf_counter() - step_started) * 1000)
        status["progress"] = round(len(status["steps"]) / total_steps * 100)
        _save_status(status)
        return result

    execute("API 연결 진단", run_api_diagnostics, lambda value: value.get("usable_count", 0))
    execute("뉴스·공시 고속 수집", collect_daily, lambda value: value.get("summary", {}).get("usable_item_count", value.get("summary", {}).get("item_count", 0)))
    execute("시장·거시·유동성 갱신", build_external_snapshot, lambda value: value.get("live_item_count", len(value.get("items", []))))
    execute("보유 포트폴리오 시세 동기화", sync_portfolio_prices, lambda value: value.get("updated", 0))
    execute("SEC·OpenDART 원문 재무", collect_regulatory_data, lambda value: len(value.get("items", [])))
    execute("관심종목 심층·수급 데이터", collect_deep_research, lambda value: len(value.get("items", [])))
    execute(
        "한·미 36대 주도주 스크리너",
        lambda: run_stock_screener(load_analysis().get("sector_analysis")),
        lambda value: value.get("scanned_count", 0),
    )
    execute("10년 과거 데이터 백테스트", _ensure_fresh_backtest, lambda value: value.get("evaluated_weeks", 0))
    execute("Gemini AI 종합 분석", collect_ai_analysis, lambda value: 1 if value.get("status") == "완료" else 0)

    analysis = execute("점수·품질·이력 계산", load_analysis, lambda value: len(value.get("risk_alerts", [])))
    if analysis:
        try:
            save_history_snapshot(analysis)
            status["decision_status"] = analysis.get("decision_center", {}).get("status", "미평가")
            status["data_quality"] = analysis.get("decision_center", {}).get("quality_score", 0)
        except Exception as exc:
            status["errors"].append(f"점수 이력 저장: {exc}")
            _save_status(status)

    execute("한글 엑셀 리포트", generate_excel_report, lambda value: 1 if value.get("status") == "완료" else 0)
    execute("오픈소스 호환 파일", export_open_source_data, lambda value: len(value.get("files", [])))
    try:
        export_mobile_bundle()
    except Exception as exc:
        status["errors"].append(f"모바일 웹앱 생성: {exc}")
    if analysis:
        try:
            dispatch_alerts(analysis, include_briefing=True)
        except Exception:
            pass
    try:
        cloud_res = sync_public_pwa_to_cloud("pc-refresh")
        status["cloud_sync"] = cloud_res.get("status", "")
    except Exception:
        pass
    status["finished_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    status["current_step"] = "완료"
    status["progress"] = 100
    failed_steps = sum(1 for step in status["steps"] if step.get("status") == "실패")
    status["warning_count"] = len(status["errors"])
    status["status"] = "완료" if not failed_steps and not status["errors"] else "완료: 일부 자료 확인 필요"
    _save_status(status)
    return status


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="투자 전망판 전체 또는 경량 고속 데이터 동기화")
    parser.add_argument("--quick", action="store_true", help="시세·수급·36대 주도주 스크리너 경량 고속 동기화만 실행")
    args = parser.parse_args()
    result = run_quick_quote_sync() if args.quick else run_refresh_all()
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
