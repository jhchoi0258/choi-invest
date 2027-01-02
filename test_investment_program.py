from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import app
import scheduler_manager
from app_settings import public_settings
from data_connectors import fred_release_calendar
from daily_collector import sanitize_public_url, score_text
from investment_engine import (
    DirectionResult,
    annotate_market_regime,
    apply_decision_gate,
    build_data_quality,
    build_decision_center,
    build_historical_portfolio_risk,
    build_portfolio_analysis,
    sector_item_matches,
    sector_keyword_matches,
)
from regulatory_data import dart_account, latest_and_comparable


class InvestmentProgramTests(unittest.TestCase):
    def test_public_news_url_removes_api_credentials(self) -> None:
        url = "https://example.test/news?category=market&apiKey=secret-value&token=another-secret&page=2"
        cleaned = sanitize_public_url(url)
        self.assertEqual(cleaned, "https://example.test/news?category=market&page=2")
        self.assertNotIn("secret", cleaned)

    def test_scheduler_query_failure_preserves_verified_registration_record(self) -> None:
        saved = {
            "status": "등록 완료",
            "state": "준비",
            "next_run": "2026-08-05 오전 7:30:00",
            "task_name": "InvestmentDirectionDailyRefresh",
        }
        failed = type("Result", (), {"returncode": 1, "stderr": "cannot find the path specified", "stdout": ""})()
        with patch("scheduler_manager._saved_status", return_value=saved), patch(
            "scheduler_manager.subprocess.run", return_value=failed
        ), patch("scheduler_manager.save_status"):
            result = scheduler_manager.query_daily_task(force=True)
        self.assertEqual(result["status"], "등록 완료")
        self.assertEqual(result["state"], "준비")
        self.assertEqual(result["next_run"], saved["next_run"])

    def test_integer_formatter_keeps_trailing_zeroes(self) -> None:
        self.assertEqual(app.fmt(50, 0), "50")
        self.assertEqual(app.fmt(70, 0), "70")

    def test_watchlist_uses_final_research_score(self) -> None:
        html = app.render_watchlist(
            {
                "stocks": [{"ticker": "NVDA", "score": 10}],
                "research_desk": {
                    "equity_research": [
                        {
                            "ticker": "NVDA",
                            "name": "NVIDIA",
                            "market": "US",
                            "score": 66.5,
                            "opinion": "선별 매수 후보",
                            "valuation": 54,
                            "quality": 73,
                            "trend": 85,
                            "risk": 42,
                            "thesis": "최종 분석 근거",
                        }
                    ]
                },
            }
        )
        self.assertIn("66.5", html)
        self.assertIn("선별 매수 후보", html)
        self.assertNotIn(">10<", html)

    def test_old_market_value_is_excluded(self) -> None:
        old_date = (datetime.now() - timedelta(days=40)).isoformat()
        groups = {
            "macro": [
                {
                    "name": "USD/KRW",
                    "value": 1500,
                    "score": 25,
                    "last_updated": old_date,
                    "data_status": "최신",
                }
            ]
        }
        row = annotate_market_regime(groups)["macro"][0]
        self.assertFalse(row["usable"])
        self.assertEqual(row["freshness"], "오래됨")

    def test_sample_market_value_is_excluded(self) -> None:
        groups = {
            "macro": [
                {
                    "name": "US 10Y Yield",
                    "value": 4.2,
                    "score": 45,
                    "last_updated": datetime.now().isoformat(),
                    "data_status": "샘플",
                }
            ]
        }
        row = annotate_market_regime(groups)["macro"][0]
        self.assertFalse(row["usable"])
        self.assertEqual(row["freshness"], "샘플")

    def test_news_direction_is_not_credibility_bias(self) -> None:
        config = {
            "keywords": {
                "risk_on": ["상향", "surge"],
                "risk_off": ["하향", "plunge"],
                "long_term_positive": ["투자"],
            }
        }
        _, positive, _ = score_text("실적 전망 상향과 투자 확대", config, 5)
        _, negative, _ = score_text("수요 전망 하향과 가격 plunge", config, 5)
        _, neutral, _ = score_text("정기 주주총회 개최", config, 5)
        self.assertEqual(positive, "우호")
        self.assertEqual(negative, "주의")
        self.assertEqual(neutral, "중립")

    def test_short_sector_keywords_use_word_boundaries(self) -> None:
        self.assertFalse(sector_keyword_matches("Monthly Energy Review", "ev"))
        self.assertFalse(sector_keyword_matches("service reliability improves", "ai"))
        self.assertTrue(sector_keyword_matches("EV battery demand improves", "ev"))
        self.assertTrue(sector_keyword_matches("AI data center investment", "ai"))

    def test_sector_matching_uses_direct_title_context(self) -> None:
        finance_keywords = ["jpmorgan", "broker-dealer", "증권사"]
        self.assertTrue(sector_item_matches({"title": "JPMorgan 실적 개선", "summary": ""}, finance_keywords))
        self.assertFalse(
            sector_item_matches(
                {"title": "코인 규제 논의", "summary": "자산운용사와 증권사 관계자가 참석"},
                finance_keywords,
            )
        )
        self.assertFalse(sector_item_matches({"title": "현대차증권 최대주주 변경", "summary": ""}, ["현대차"]))

    def test_quality_gate_blocks_buy_language(self) -> None:
        market = DirectionResult("중립", 53, "혼재", 90, 95, 19, 20)
        quality = {"score": 55, "decision_ready": False, "blockers": ["상세 데이터 부족"]}
        center = build_decision_center(quality, market)
        result = {
            "decision_center": center,
            "sector_analysis": [{"action": "비중 확대", "action_reason": "기존 문구"}],
            "stocks": [{"direction": "매수 검토"}],
            "reference_indicators": {"x": [{"direction": "매수", "view": "긍정"}]},
            "research_desk": {
                "brief": {"stance": "공격", "summary": "매수"},
                "equity_research": [
                    {"opinion": "매수", "entry_plan": {"action": "신규매수", "entry": "즉시"}}
                ],
            },
        }
        apply_decision_gate(result)
        self.assertEqual(result["decision_center"]["status"], "판단 보류")
        self.assertEqual(result["sector_analysis"][0]["action"], "판단 보류")
        self.assertEqual(result["research_desk"]["equity_research"][0]["entry_plan"]["action"], "신규매수 판단 보류")

    @patch("investment_engine.load_portfolio")
    def test_portfolio_profit_and_target_gap(self, mocked_load) -> None:
        mocked_load.return_value = [
            {
                "ticker": "MSFT",
                "name": "Microsoft",
                "market": "US",
                "sector": "빅테크/클라우드",
                "currency": "USD",
                "quantity": "2",
                "average_cost": "400",
                "current_price": "500",
                "target_weight": "80",
                "thesis": "현금흐름 성장",
                "invalidation": "성장률 둔화",
            },
            {
                "ticker": "AAPL",
                "name": "Apple",
                "market": "US",
                "sector": "빅테크/클라우드",
                "currency": "USD",
                "quantity": "1",
                "average_cost": "200",
                "current_price": "250",
                "target_weight": "20",
                "thesis": "서비스 매출",
                "invalidation": "마진 훼손",
            },
        ]
        result = build_portfolio_analysis()
        self.assertEqual(result["total_cost"], 1000)
        self.assertEqual(result["total_value"], 1250)
        self.assertEqual(result["unrealized_pnl"], 250)
        self.assertEqual(result["return_pct"], 25)
        self.assertEqual(result["holdings"][0]["weight"], 80)
        self.assertEqual(result["holdings"][0]["target_gap"], 0)

    @patch("investment_engine.load_portfolio")
    def test_portfolio_converts_mixed_currency_to_krw(self, mocked_load) -> None:
        mocked_load.return_value = [
            {"ticker": "005930.KS", "currency": "KRW", "quantity": 1, "average_cost": 90000, "current_price": 100000},
            {"ticker": "AAPL", "currency": "USD", "quantity": 1, "average_cost": 90, "current_price": 100},
        ]
        regime = {"macro": [{"name": "USD/KRW", "value": 1500, "usable": True}]}
        result = build_portfolio_analysis(regime)
        self.assertEqual(result["base_currency"], "KRW")
        self.assertEqual(result["total_value"], 250000)
        self.assertEqual(result["total_cost"], 225000)
        self.assertTrue(result["fx_complete"])

    def test_historical_portfolio_risk_has_tail_and_drawdown_metrics(self) -> None:
        history_a = []
        history_b = []
        price_a, price_b = 100.0, 80.0
        for day in range(70):
            price_a *= 1 + (0.012 if day % 5 else -0.018)
            price_b *= 1 + (0.008 if day % 7 else -0.014)
            date = f"2026-01-{day + 1:02d}"
            history_a.append({"date": date, "close": price_a})
            history_b.append({"date": date, "close": price_b})
        holdings = [{"ticker": "A", "value": 600}, {"ticker": "B", "value": 400}]
        deep = {
            "A": {"technicals": {"price_history": history_a}},
            "B": {"technicals": {"price_history": history_b}},
        }
        risk = build_historical_portfolio_risk(holdings, deep, 1000)
        self.assertEqual(risk["coverage"], 100)
        self.assertGreaterEqual(risk["days"], 40)
        self.assertGreaterEqual(risk["cvar_95"], risk["var_95"])
        self.assertLessEqual(risk["max_drawdown"], 0)

    def test_public_settings_and_dashboard_do_not_expose_api_keys(self) -> None:
        settings = public_settings()
        self.assertNotIn("api_keys", settings)
        html = app.render_dashboard()
        self.assertIn('data-help=', html)
        self.assertIn("API 실제 연결 진단", html)
        self.assertNotIn("api_keys_encrypted", html)

    def test_data_quality_requires_real_research(self) -> None:
        now = datetime.now().isoformat()
        market_row = {
            "name": "US 10Y Yield",
            "value": 4.2,
            "score": 45,
            "usable": True,
            "last_updated": now,
        }
        analysis = {
            "stocks": [{"ticker": "MSFT"}, {"ticker": "005930.KS"}],
            "market_regime": {group: [market_row] for group in ["macro", "liquidity", "crypto", "breadth", "risk"]},
            "external_snapshot": {"generated_at": now, "live_item_count": 10, "errors": []},
            "daily_digest": {"summary": {"generated_at": now, "usable_item_count": 40, "source_coverage": 80, "collection_errors": []}},
            "deep_research": {"generated_at": now, "items": [], "errors": []},
            "regulatory_snapshot": {"generated_at": now, "items": [], "errors": []},
            "ai_analysis": {"status": "API 키 필요"},
        }
        quality = build_data_quality(analysis)
        self.assertFalse(quality["decision_ready"])
        self.assertTrue(any("상세 데이터" in item for item in quality["blockers"]))
        self.assertTrue(any("원문 재무" in item for item in quality["blockers"]))

    def test_sec_comparison_uses_same_period_length(self) -> None:
        rows = [
            {"start": "2025-01-01", "end": "2025-06-30", "fp": "Q2", "form": "10-Q", "filed": "2025-07-20", "val": 270},
            {"start": "2025-04-01", "end": "2025-06-30", "fp": "Q2", "form": "10-Q", "frame": "CY2025Q2", "filed": "2025-07-20", "val": 90},
            {"start": "2026-04-01", "end": "2026-06-30", "fp": "Q2", "form": "10-Q", "frame": "CY2026Q2", "filed": "2026-07-20", "val": 100},
        ]
        latest, prior = latest_and_comparable(rows)
        self.assertEqual(latest["val"], 100)
        self.assertEqual(prior["val"], 90)

    def test_dart_account_prefers_exact_id_over_partial_name(self) -> None:
        rows = [
            {"sj_div": "BS", "account_id": "ifrs-full_EquityAndLiabilities", "account_nm": "자본및부채총계", "thstrm_amount": "1000"},
            {"sj_div": "BS", "account_id": "ifrs-full_Liabilities", "account_nm": "부채총계", "thstrm_amount": "350"},
            {"sj_div": "CIS", "account_id": "ifrs-full_BasicEarningsLossPerShare", "account_nm": "기본주당분기순이익", "thstrm_add_amount": "57175"},
            {"sj_div": "CIS", "account_id": "ifrs-full_ProfitLoss", "account_nm": "분기순이익", "thstrm_add_amount": "40345909000000"},
        ]
        liabilities = dart_account(rows, ["ifrs-full_Liabilities"], ["부채총계"])
        net_income = dart_account(rows, ["ifrs-full_ProfitLoss"], ["분기순이익"])
        self.assertEqual(liabilities["value"], 350)
        self.assertEqual(net_income["value"], 40345909000000)

    @patch("data_connectors.fetch_json")
    def test_economic_calendar_keeps_only_major_scheduled_releases(self, mocked_fetch) -> None:
        future_d1 = (datetime.now().date() + timedelta(days=5)).isoformat()
        future_d2 = (datetime.now().date() + timedelta(days=15)).isoformat()
        past_d = (datetime.now().date() - timedelta(days=10)).isoformat()
        mocked_fetch.return_value = {
            "release_dates": [
                {"date": past_d, "release_name": "Consumer Price Index", "release_id": 10},
                {"date": future_d1, "release_name": "Consumer Price Index", "release_id": 10},
                {"date": future_d1, "release_name": "Research Consumer Price Index", "release_id": 11},
                {"date": future_d1, "release_name": "FOMC Press Release", "release_id": 12},
                {"date": future_d2, "release_name": "Job Openings and Labor Turnover Survey", "release_id": 192},
            ]
        }
        events = fred_release_calendar("test-key")
        self.assertEqual([event["name"] for event in events], ["미국 소비자물가지수(CPI)", "미국 구인·이직보고서(JOLTS)"])
        self.assertTrue(all(event["date"] >= datetime.now().date().isoformat() for event in events))
        self.assertTrue(all("source_name" in event for event in events))

    def test_korean_dashboard_renders_core_workflow(self) -> None:
        html = app.render_dashboard()
        for text in [
            "현재 운용 판단",
            "전체 정보 새로고침",
            "시장·거시 모니터",
            "섹터별 종합 판단",
            "포트폴리오 위험 점검",
            "API 키 저장",
            "1. 핵심 전망 &amp; 시나리오",
            "2. 유망 산업 &amp; 종목 전망",
            "3. 실전 대응 &amp; 계산기",
            "4. 핵심 뉴스 &amp; 설정",
            "앞으로 모형 가중치가 가장 높은 미래 시나리오 TOP 4",
            "전망을 좌우하는 6대 핵심 동력과 진짜 의미",
            "3단계 분할매수 자동 플래너",
            "선택한 종목 나란히 비교하기",
            "초보자를 위한 쉬운 투자 용어 사전",
        ]:
            self.assertIn(text, html)
        self.assertNotIn("공시 재무 ", html)

    def test_forecast_engine_729_scenarios_and_stock_meanings(self) -> None:
        from investment_engine import load_analysis

        analysis = load_analysis()
        forecast = analysis.get("forecast", {})
        scen = forecast.get("scenarios", {})
        self.assertEqual(scen.get("evaluated_combinations"), 729)
        all_probs = [row["probability"] for row in scen.get("all_scenarios", [])]
        self.assertEqual(len(all_probs), 10)
        self.assertAlmostEqual(sum(all_probs), 100.0, places=1)
        self.assertEqual(len(forecast.get("drivers", [])), 6)
        for stock in analysis["research_desk"]["equity_research"]:
            self.assertNotIn("가중 반영했습니다", stock["thesis"])
            outlook = stock.get("outlook", {})
            self.assertEqual(sum(s["prob"] for s in outlook.get("scenarios", [])), 100)

    def test_csrf_local_request_guard(self) -> None:
        self.assertTrue(app.is_trusted_local_request({"Host": "127.0.0.1:8765", "Origin": "http://127.0.0.1:8765"}))
        self.assertTrue(app.is_trusted_local_request({"Host": "localhost:8765"}))
        self.assertTrue(
            app.is_trusted_local_request(
                {"Host": "127.0.0.1:8765", "Origin": "null", "Sec-Fetch-Site": "same-origin"}
            )
        )
        self.assertFalse(
            app.is_trusted_local_request(
                {"Host": "127.0.0.1:8765", "Origin": "null", "Sec-Fetch-Site": "cross-site"}
            )
        )
        self.assertFalse(app.is_trusted_local_request({"Host": "127.0.0.1:8765", "Origin": "https://attacker.example"}))
        self.assertFalse(app.is_trusted_local_request({"Host": "127.0.0.1:8765", "Origin": "null"}))
        self.assertFalse(app.is_trusted_local_request({"Host": "evil.example:8765"}))

    def test_opendart_candidates_include_prior_year_quarters(self) -> None:
        from regulatory_data import latest_report_candidates

        candidates = latest_report_candidates()
        prior_year = datetime.now().date().year - 1
        self.assertIn((prior_year, "11014"), candidates)
        self.assertIn((prior_year, "11012"), candidates)

    def test_thematic_news_synthesizer_clusters_duplicates_and_builds_opinions(self) -> None:
        from news_synthesizer import build_thematic_news_synthesis

        sample_digest = {
            "items": [
                {"title": "뉴욕 증시 쿠바 공습·반도체 수출 규제 우려에 일제히 하락", "summary": "S&P500과 나스닥이 반도체 규제와 지정학 긴장에 하락 마감했다.", "source": "매체A", "stance": "주의", "impact_score": 80, "url": "https://a.test/1"},
                {"title": "[뉴욕 브리핑] 쿠바 공습·반도체 수출 규제에 미 증시 하락", "summary": "S&P500 지수와 나스닥 지수가 반도체 수출 규제 우려로 하락했다.", "source": "매체B", "stance": "주의", "impact_score": 76, "url": "https://b.test/2"},
                {"title": "삼성전자·SK하이닉스 HBM 서버 메모리 수주 확대 전망", "summary": "AI 데이터센터 투자로 HBM과 기업용 SSD 실적이 급증하고 있다.", "source": "매체C", "stance": "우호", "impact_score": 82, "url": "https://c.test/3"},
            ]
        }
        res = build_thematic_news_synthesis(sample_digest)
        self.assertEqual(res["total_articles"], 3)
        self.assertEqual(res["unique_issues"], 2)
        self.assertEqual(res["duplicate_collapsed"], 1)
        self.assertGreaterEqual(len(res["themes"]), 2)
        self.assertTrue(all("종합 판단" in t["opinion_conclusion"] for t in res["themes"]))

    def test_gemini_integration_registered_in_settings_and_diagnostics(self) -> None:
        import api_diagnostics
        from app_settings import DEFAULT_SETTINGS

        self.assertIn("gemini", DEFAULT_SETTINGS["api_keys"])
        ids = [item["id"] for item in api_diagnostics.INTEGRATIONS]
        self.assertIn("gemini", ids)
        html = app.render_dashboard()
        self.assertIn("분야별 뉴스·공시 분류 &amp; 종합의견 브리핑", html)
        self.assertIn("Google Gemini API Key", html)

    def test_svg_sparkline_and_dday_helpers(self) -> None:
        svg = app.svg_sparkline([100, 104, 102, 110, 108], "#0f766e", "test")
        self.assertIn("<svg", svg)
        self.assertIn("polyline", svg)
        today_str = datetime.now().date().isoformat()
        self.assertIn("오늘", app.dday_badge(today_str))

    @patch("data_connectors.fetch_json")
    def test_cftc_supports_multiple_contract_patterns(self, mocked_fetch) -> None:
        from data_connectors import cftc_positioning

        mocked_fetch.return_value = [
            {
                "market_and_exchange_names": "USD INDEX - ICE FUTURES U.S.",
                "report_date_as_yyyy_mm_dd": "2026-12-22T00:00:00.000",
                "asset_mgr_positions_long": "25000",
                "asset_mgr_positions_short": "10000",
                "lev_money_positions_long": "12000",
                "lev_money_positions_short": "8000",
                "open_interest_all": "50000",
            }
        ]
        res = cftc_positioning(("USD INDEX", "U.S. DOLLAR INDEX"))
        self.assertEqual(res["date"], "2026-12-22")
        self.assertIn("USD INDEX", res["contract"])

    def test_benchmark_visuals_and_mobile_pwa_elements(self) -> None:
        dial_svg = app.svg_speedometer_dial(68.4, [{"market_score": 63.0}, {"market_score": 68.4}])
        self.assertIn("<svg", dial_svg)
        self.assertIn("+5.4점", dial_svg)

        radar_svg = app.svg_snowflake_radar(
            [
                {"name": "사업 품질", "score": 78},
                {"name": "성장성", "score": 72},
                {"name": "재무 건전성", "score": 80},
                {"name": "밸류에이션", "score": 61},
                {"name": "가격 추세", "score": 74},
            ]
        )
        self.assertIn("<svg", radar_svg)
        self.assertIn("수익성", radar_svg)
        self.assertIn("재무안전", radar_svg)

        html = app.render_dashboard()
        self.assertIn("speedometer-box", html)
        self.assertIn("heat-tile", html)
        self.assertIn("snowflake-split", html)
        self.assertIn("mobile-bottom-nav", html)
        self.assertIn("핸드폰으로 보기", html)

    def test_mobile_exporter_creates_secret_free_standalone_and_cloud_pwa(self) -> None:
        from pathlib import Path
        from mobile_exporter import export_mobile_bundle

        info = export_mobile_bundle()
        self.assertEqual(info["status"], "완료")
        single_path = Path(info["single_file"])
        docs_dir = Path(info["docs_dir"])
        self.assertTrue(single_path.exists())
        self.assertTrue((docs_dir / "index.html").exists())
        self.assertTrue((docs_dir / "industry.html").exists())
        self.assertTrue((docs_dir / "manifest.webmanifest").exists())

        single_html = single_path.read_text(encoding="utf-8")
        self.assertIn('data-standalone="1"', single_html)
        self.assertNotIn('action="/settings/api"', single_html)
        self.assertNotIn("dpapi:", single_html)
        self.assertNotIn("api_keys_encrypted", single_html)

    def test_gemini_fallback_models_and_auto_upgrade(self) -> None:
        import ai_analyzer
        import api_diagnostics
        from app_settings import DEFAULT_SETTINGS

        self.assertEqual(DEFAULT_SETTINGS["analysis"]["gemini_model"], "gemini-3.5-flash-lite")
        self.assertIn("gemini-3.5-flash-lite", api_diagnostics.GEMINI_FALLBACK_MODELS)
        self.assertIn("gemini-3.5-flash-lite", ai_analyzer.GEMINI_FALLBACK_MODELS)

    def test_correlated_scenario_coupling_and_zero_lookahead_backtest(self) -> None:
        import backtest_engine
        import forecast_engine

        uniform_axes = [{-1: 1 / 3, 0: 1 / 3, 1: 1 / 3} for _ in range(6)]
        coherent_stress = forecast_engine._correlated_joint_weight((-1, -1, -1, -1, -1, -1), uniform_axes)
        contradictory = forecast_engine._correlated_joint_weight((-1, 1, 1, -1, 1, 1), uniform_axes)
        self.assertGreater(coherent_stress, contradictory * 1.5)

        # Prove strictly zero look-ahead bias in historical walk-forward backtest score
        sp = [4000.0 + i * 12.0 for i in range(60)]
        ks = [2500.0 + i * 4.0 for i in range(60)]
        tnx = [4.1] * 60
        vix = [17.5] * 60
        hyg = [77.0] * 60
        fx = [1360.0] * 60
        score_before = backtest_engine._point_in_time_score(45, sp, ks, tnx, vix, hyg, fx)
        # Mutate future weeks [46..59] drastically
        for future_i in range(46, 60):
            sp[future_i] = 900.0
            vix[future_i] = 80.0
        score_after = backtest_engine._point_in_time_score(45, sp, ks, tnx, vix, hyg, fx)
        self.assertEqual(score_before, score_after)

    def test_reversal_and_clickbait_context_news_scoring(self) -> None:
        config = {
            "keywords": {
                "risk_on": ["상승", "호조"],
                "risk_off": ["우려", "하락"],
                "long_term_positive": ["투자"],
            }
        }
        _, stance_bull_rev, _ = score_text("관세 우려에도 실적 호조로 주가 5.2% 상승", config, 4)
        _, stance_bear_rev, _ = score_text("실적 호재에도 차익실현 매물에 하락", config, 4)
        imp_clickbait, _, _ = score_text("충격! 경악! 초비상!", config, 3)
        imp_quant, _, _ = score_text("영업이익 15.4% 상승 전망", config, 3)
        self.assertEqual(stance_bull_rev, "우호")
        self.assertEqual(stance_bear_rev, "주의")
        self.assertGreater(imp_quant, imp_clickbait)

    def test_kis_supply_integration_and_24_stock_discovery_universe(self) -> None:
        from investment_engine import deep_metric_score
        from stock_screener import DISCOVERY_UNIVERSE

        self.assertEqual(len(DISCOVERY_UNIVERSE), 36)
        kr_cnt = sum(1 for x in DISCOVERY_UNIVERSE if x["market"] == "Korea")
        us_cnt = sum(1 for x in DISCOVERY_UNIVERSE if x["market"] == "US")
        self.assertEqual((kr_cnt, us_cnt), (18, 18))

        _, pos, risks, _ = deep_metric_score(
            {
                "forward_pe": 14.0,
                "price_to_book": 1.4,
                "profit_margin": 18.0,
                "revenue_growth": 20.0,
                "kis_supply": {"supply_score": 76.0, "major_20d_eok": 1850.0, "credit_loan_rate_pct": 0.45},
            }
        )
        self.assertTrue(any("외인·기관 20일 순매수" in p for p in pos))
        self.assertFalse(any("신용융자" in r for r in risks))

    def test_multi_timezone_schedule_and_quick_refresh_ui(self) -> None:
        from pathlib import Path
        from app_settings import normalize_schedule_times
        from daily_collector import _active_tracked_stocks
        from scheduler_manager import _build_multi_trigger_task_xml

        slots = normalize_schedule_times("07:30, 22:00, 16:10, 12:15, 07:30")
        self.assertEqual(slots, ["07:30", "12:15", "16:10", "22:00"])

        xml = _build_multi_trigger_task_xml(Path("C:/test/refresh_all_data.bat"), slots)
        self.assertEqual(xml.count("<CalendarTrigger>"), 4)
        self.assertIn("<StartWhenAvailable>true</StartWhenAvailable>", xml)

        tracked = _active_tracked_stocks()
        self.assertGreaterEqual(len(tracked), 3)
        self.assertTrue(all("ko_name" in row for row in tracked))

        html = app.render_dashboard()
        self.assertIn("시세·수급 5초 갱신", html)
        self.assertIn("멀티 자동 수집 등록·저장", html)

    def test_telegram_alert_engine_and_kis_account_parser(self) -> None:
        import alert_notifier
        import kis_connector
        from investment_engine import DirectionResult

        self.assertEqual(kis_connector.parse_kis_account_no("12345678-01"), ("12345678", "01"))
        self.assertEqual(kis_connector.parse_kis_account_no("8765432101"), ("87654321", "01"))
        self.assertEqual(kis_connector.parse_kis_account_no("87654321"), ("87654321", "01"))

        masked = alert_notifier._mask_token("Error at 123456789:ABCdefGHIjklMNOpqrSTUvwxYZ123456", "")
        self.assertNotIn("ABCdefGHI", masked)
        self.assertIn("[보호됨]", masked)

        sample_analysis = {
            "market": DirectionResult("방어적 대응", 43.5, "방어", 90, 95, 19, 20),
            "decision_center": {"status": "의사결정 보조 사용 가능", "quality_score": 91.5},
            "forecast": {
                "scenarios": {
                    "top_scenarios": [{"name": "방어 전환", "probability": 32.0, "cash_guide": "현금 60%"}],
                    "tail_risk": {"probability": 16.5, "trigger_to_watch": "VIX 28 돌파"},
                }
            },
            "portfolio_analysis": {
                "total_value": 25000000,
                "return_pct": -8.2,
                "holdings": [
                    {
                        "ticker": "005930.KS",
                        "name": "삼성전자",
                        "current_price": 71000,
                        "currency": "KRW",
                        "return_pct": -8.5,
                        "weight": 22.0,
                        "invalidation": "손절 72,000원 이탈 시 점검",
                    }
                ],
            },
            "screener": {"items": [{"name": "기아", "discovery_score": 59.8}]},
            "news_synthesis": {"overall_title": "금리 경계 속 선별 대응"},
        }
        alerts = alert_notifier.evaluate_alerts(sample_analysis, include_briefing=True)
        keys = [a[0] for a in alerts]
        self.assertTrue(any(k.startswith("crisis_score_") for k in keys))
        self.assertTrue(any(k.startswith("tail_risk_") for k in keys))
        self.assertTrue(any(k.startswith("stop_price_005930.KS_") for k in keys))
        self.assertTrue(any(k.startswith("briefing_") for k in keys))

    def test_naver_news_inline_tag_cleaning_recency_and_stock_relevance(self) -> None:
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch
        import daily_collector as dc

        raw_title = '유진투자증권 &quot;<b>네이버</b>·두나무&quot; <b>엔비디아</b>에 공급, <b>미국 증시</b>,'
        self.assertEqual(dc.clean_text(raw_title), '유진투자증권 "네이버·두나무" 엔비디아에 공급, 미국 증시,')

        now = datetime.now(timezone.utc)
        fresh_rfc = (now - timedelta(hours=4)).strftime("%a, %d %b %Y %H:%M:%S +0000")
        stale_rfc = (now - timedelta(days=24)).strftime("%a, %d %b %Y %H:%M:%S +0000")

        fake_payload = {
            "items": [
                {
                    "title": "<b>마이크로소프트</b>, AI 클라우드 매출 22% 급증",
                    "description": "<b>마이크로소프트</b> 분기 실적 호조",
                    "originallink": "https://example.com/msft-fresh",
                    "pubDate": fresh_rfc,
                },
                {
                    "title": "세일즈포스, 실적 전망 실망에 시간외 급락",
                    "description": "경쟁사 <b>마이크로소프트</b> 언급",
                    "originallink": "https://example.com/crm-offtarget",
                    "pubDate": fresh_rfc,
                },
                {
                    "title": "<b>마이크로소프트</b> 4% 상승…한 달 전 기사",
                    "description": "과거 기사",
                    "originallink": "https://example.com/msft-stale",
                    "pubDate": stale_rfc,
                },
            ]
        }
        cfg = {
            "settings": {"lookback_days": 5, "max_items_per_source": 20, "user_agent": "test", "request_timeout_seconds": 5},
            "keywords": {"risk_on": ["상승", "호조", "급증"], "risk_off": ["급락"], "long_term_positive": ["AI", "클라우드"]},
            "naver_news": {
                "enabled": True,
                "display": 20,
                "queries": [{"name": "미국 증시", "category": "global", "credibility": 4, "query": "뉴욕증시 나스닥", "enabled": True}],
            },
        }
        stock = {"ticker": "MSFT", "name": "Microsoft", "ko_name": "마이크로소프트", "market": "US"}
        with patch.object(dc, "get_api_key", return_value="dummy"), patch.object(dc, "parse_json_url", return_value=fake_payload) as mock_fetch:
            w_items = dc.collect_watchlist_naver_one(stock, cfg)
            called_url = mock_fetch.call_args[0][0]
            self.assertIn("sort=date", called_url)
            self.assertEqual(len(w_items), 1)
            self.assertEqual(w_items[0].title, "마이크로소프트, AI 클라우드 매출 22% 급증")

            m_items = dc.collect_naver_news(cfg)
            self.assertEqual(len(m_items), 2)
            self.assertTrue(all("한 달 전 기사" not in it.title for it in m_items))

    def test_market_temperature_historical_trend_chart_rendering(self) -> None:
        html = app.render_dashboard()
        self.assertIn('id="temp-trend"', html)
        self.assertIn('id="market-temp-json"', html)
        self.assertIn('data-temp-period="1M"', html)
        self.assertIn('data-temp-period="10Y"', html)
        self.assertIn('data-temp-overlay="ks"', html)
        self.assertIn("시장 온도 과거 추세", html)

    def test_golden_time_6slots_cloud_dedup_screener_quick_and_freshness_banner(self) -> None:
        from pathlib import Path
        from unittest.mock import patch
        import alert_notifier
        import refresh_all
        from app_settings import GOLDEN_TIME_SLOTS, normalize_schedule_times
        from scheduler_manager import _build_multi_trigger_task_xml

        # 1. 6x KR/US Golden-Time schedule defaults & 6 CalendarTrigger XML
        self.assertEqual(GOLDEN_TIME_SLOTS, ["00:30", "03:30", "07:30", "09:25", "12:15", "16:10"])
        self.assertEqual(normalize_schedule_times(None), GOLDEN_TIME_SLOTS)
        xml = _build_multi_trigger_task_xml(Path("C:/test/refresh_all_data.bat"), GOLDEN_TIME_SLOTS)
        self.assertEqual(xml.count("<CalendarTrigger>"), 6)

        # 2. Privacy-safe SHA-256 hashed alert dedup key (zero plain ticker exposure)
        raw_key = "stop_price_005930.KS_2027-01-02"
        hashed = alert_notifier._hash_alert_key(raw_key)
        self.assertEqual(len(hashed), 20)
        self.assertNotIn("005930", hashed)

        # 3. Parallel 24-stock screener inside run_quick_quote_sync
        import tempfile

        with tempfile.TemporaryDirectory() as tmp_d:
            with (
                patch.object(refresh_all, "build_external_snapshot", return_value={"live_item_count": 29}),
                patch.object(refresh_all, "sync_portfolio_prices", return_value={"updated": 2}),
                patch.object(refresh_all, "collect_deep_research", return_value={"items": [1, 2, 3, 4]}),
                patch.object(refresh_all, "run_stock_screener", return_value={"scanned_count": 24}) as mock_scr,
                patch.object(refresh_all, "save_history_snapshot"),
                patch.object(refresh_all, "dispatch_alerts"),
                patch.object(refresh_all, "export_mobile_bundle"),
                patch.object(refresh_all, "QUICK_STATUS_PATH", Path(tmp_d) / "quick.json"),
            ):
                q_res = refresh_all.run_quick_quote_sync()
                mock_scr.assert_called_once()
                self.assertEqual(q_res["counts"]["screener"], 24)
                self.assertEqual(q_res["counts"]["market"], 29)

        # 4. Live elapsed-time badge, version stamp, and new-data one-touch banner
        stamp_meta = app.latest_data_stamp()
        self.assertIn("stamp", stamp_meta)
        self.assertIn("updated_hm", stamp_meta)
        html = app.render_dashboard()
        self.assertIn('id="js-elapsed-age"', html)
        self.assertIn('id="new-data-banner"', html)
        self.assertIn('id="new-data-reload-btn"', html)
        self.assertIn("data-stamp=", html)

    def test_rss_iso_date_parsing_web_menu_blocking_and_dart_cashflow(self) -> None:
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch
        import daily_collector as dc
        import regulatory_data as rd
        from investment_engine import deep_metric_score

        # 1. ISO-8601 + RFC-2822 + GDELT compact date parsing & RSS retention
        now_utc = datetime.now(timezone.utc)
        iso_str = (now_utc - timedelta(hours=3)).isoformat()
        self.assertIsNotNone(dc.parse_datetime(iso_str))
        self.assertIsNotNone(dc.parse_datetime("20270101T153000Z"))

        rss_xml = f"""<?xml version="1.0"?><rss version="2.0"><channel><item>
            <title>FOMC Minutes Signal Measured Rate Outlook</title>
            <link>https://www.federalreserve.gov/newsevents/pressreleases/monetary20270101a.htm</link>
            <pubDate>{(now_utc - timedelta(hours=5)).strftime("%a, %d %b %Y %H:%M:%S +0000")}</pubDate>
            <description>Federal Reserve policy update</description>
        </item></channel></rss>"""
        rss_cfg = {
            "settings": {"lookback_days": 3, "max_items_per_source": 10, "user_agent": "t", "request_timeout_seconds": 5},
            "keywords": {"risk_on": [], "risk_off": [], "long_term_positive": []},
            "rss_sources": [{"name": "Fed", "category": "macro", "credibility": 5, "url": "https://example.com/rss", "enabled": True}],
        }
        with patch.object(dc, "fetch_text", return_value=rss_xml):
            rss_items = dc.collect_rss(rss_cfg)
            self.assertEqual(len(rss_items), 1)
            self.assertIn("FOMC Minutes", rss_items[0].title)

        # 2. Web page scraper blocks menu links (list.do / contents.do) and keeps real view.do articles
        fake_html = """
        <a href="/fss/bbs/B0000219/list.do?menuNo=200206">금융회사 길라잡이 안내 메뉴</a>
        <a href="/fss/bbs/B0000188/view.do?nttId=250723&menuNo=200218">금융 분야 AI 에이전트의 안전한 도입을 위한 실증 추진 발표</a>
        """
        web_cfg = {
            **rss_cfg,
            "web_page_sources": [{
                "name": "FSS", "category": "policy", "credibility": 5,
                "url": "https://www.fss.or.kr/fss/bbs/B0000188/list.do?menuNo=200218",
                "url_patterns": ["/bbs/B0000188/view.do"],
                "include_keywords": ["금융", "발표"], "exclude_keywords": [], "enabled": True,
            }],
        }
        with patch.object(dc, "fetch_text", return_value=fake_html):
            w_items = dc.collect_web_pages(web_cfg)
            self.assertEqual(len(w_items), 1)
            self.assertIn("AI 에이전트", w_items[0].title)

        # 3. OpenDART Cash Flow (CF) extraction & typo-free drawdown / true net margin
        sample_dart_rows = [
            {"sj_div": "CF", "account_id": "ifrs-full_CashFlowsFromUsedInOperatingActivities", "account_nm": "영업활동현금흐름", "thstrm_amount": "240000000000"},
            {"sj_div": "CF", "account_id": "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", "account_nm": "유형자산의 취득", "thstrm_amount": "60000000000"},
        ]
        op_cf = rd.dart_account(sample_dart_rows, ["ifrs-full_CashFlowsFromUsedInOperatingActivities"], ["영업활동현금흐름"], {"CF"})
        self.assertEqual(op_cf["value"], 240000000000.0)

        _, pos, risks, _ = deep_metric_score(
            {"technicals": {"drawdown_52w": -35.0}},
            {"revenue": 1000.0, "net_income": 250.0, "operating_margin": 40.0, "revenue_yoy": 20.0},
        )
        self.assertTrue(any("52주 고점 대비 낙폭" in r for r in risks))
        self.assertFalse(any("냙폭" in r for r in risks))
        self.assertTrue(any("순이익률: 25.0%" in p for p in pos))

    def test_deep_formula_parameter_and_threshold_calibration(self) -> None:
        from datetime import datetime, timedelta
        from unittest.mock import patch
        import data_connectors as dconn
        import stock_screener as sscr
        import ticker_lookup as tlook
        from investment_engine import (
            SECTOR_MACRO_PROFILES,
            build_data_quality,
            build_reference_indicators,
            build_risk_alerts,
            market_score,
            sector_macro_score,
            sector_news_score,
        )

        # 1. sector_news_score must NOT penalize high article volume (110 articles vs 10 articles)
        ten_articles = [{"title": f"AI 반도체 호조 {i}", "stance": "우호", "impact_score": 60, "credibility": 4} for i in range(10)]
        hundred_ten_articles = [{"title": f"AI 반도체 호조 {i}", "stance": "우호", "impact_score": 60, "credibility": 4} for i in range(110)]
        sc_10, _ = sector_news_score(ten_articles)
        sc_110, _ = sector_news_score(hundred_ten_articles)
        self.assertAlmostEqual(sc_10, sc_110, places=2)
        self.assertGreater(sc_110, 75.0)

        # 2. sector_macro_score normalized around profile["base"] on neutral (50.0) inputs
        for sec_name, prof in SECTOR_MACRO_PROFILES.items():
            m_sc, _ = sector_macro_score(sec_name, {}, 50.0)
            self.assertAlmostEqual(m_sc, float(prof["base"]), places=1)

        # 3. Domain-specific macro trend scorers (lower oil = inflation relief, higher bond = rate relief)
        oil_contained_sc, _ = dconn.score_oil_trend(0.91)
        oil_spike_sc, _ = dconn.score_oil_trend(1.18)
        self.assertGreater(oil_contained_sc, oil_spike_sc)
        bond_up_sc, _ = dconn.score_bond_trend(1.04)
        bond_down_sc, _ = dconn.score_bond_trend(0.87)
        self.assertGreater(bond_up_sc, bond_down_sc)

        # 4. _source_item preserves official name even when payload has its own "name" key
        fsc_item = dconn._source_item(
            "공공데이터포털",
            "005930 Official Close",
            {"symbol": "005930", "name": "삼성전자", "value": 74500, "date": "2027-01-02"},
            None,
            "KRW",
            "교차 검증",
            "https://www.data.go.kr/",
        )
        self.assertEqual(fsc_item["name"], "005930 Official Close")
        self.assertEqual(fsc_item["item_label"], "삼성전자")

        # 5. CFTC positioning isolates primary liquid contract instead of mixing sub-contracts
        cftc_rows = [
            {
                "market_and_exchange_names": "E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE",
                "report_date_as_yyyy_mm_dd": "2026-12-29T00:00:00.000",
                "asset_mgr_positions_long": "1000",
                "asset_mgr_positions_short": "500",
                "lev_money_positions_long": "200",
                "lev_money_positions_short": "200",
                "open_interest_all": "2000",
            },
            {
                "market_and_exchange_names": "MICRO E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE",
                "report_date_as_yyyy_mm_dd": "2026-12-29T00:00:00.000",
                "asset_mgr_positions_long": "10",
                "asset_mgr_positions_short": "90",
                "lev_money_positions_long": "0",
                "lev_money_positions_short": "0",
                "open_interest_all": "200",
            },
            {
                "market_and_exchange_names": "E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE",
                "report_date_as_yyyy_mm_dd": "2026-12-22T00:00:00.000",
                "asset_mgr_positions_long": "1200",
                "asset_mgr_positions_short": "400",
                "lev_money_positions_long": "200",
                "lev_money_positions_short": "200",
                "open_interest_all": "2000",
            },
        ]
        with patch.object(dconn, "fetch_json", return_value=cftc_rows):
            c_res = dconn.cftc_positioning("E-MINI S&P 500")
            self.assertEqual(c_res["contract"], "E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE")
            self.assertEqual(c_res["percentile"], 50.0)

        # 6. Unified 48 / 60 Market Temperature thresholds
        neutral_data = {"market_regime": {"macro": [{"name": "US 10Y Yield", "score": 49.1, "usable": True, "official": True}]}}
        res_49 = market_score(neutral_data, {"macro": 1.0})
        self.assertIn("중립", res_49.label)
        bull_data = {"market_regime": {"macro": [{"name": "US 10Y Yield", "score": 61.0, "usable": True, "official": True}]}}
        res_61 = market_score(bull_data, {"macro": 1.0})
        self.assertIn("우호", res_61.label)

        # 7. Screener sector alias resolution covers all discovery categories
        engine_sec_map = {
            "반도체/AI": 66.0,
            "빅테크/클라우드": 63.0,
            "플랫폼/인터넷": 59.0,
            "방산/우주": 61.0,
            "자동차/2차전지": 55.0,
            "금융": 58.0,
            "헬스케어/바이오": 57.0,
            "에너지/원자재": 49.0,
            "소비/유통": 54.0,
            "코인/블록체인": 45.0,
        }
        for cand in sscr.DISCOVERY_UNIVERSE:
            resolved = sscr._resolve_sector_score(cand["sector"], engine_sec_map, -1.0)
            self.assertGreater(resolved, 0.0)

        # 8. Crumb-free Yahoo v8 chart quote lookup
        fake_chart = {
            "chart": {
                "result": [
                    {
                        "meta": {
                            "symbol": "MSFT",
                            "longName": "Microsoft Corporation",
                            "currency": "USD",
                            "fullExchangeName": "NasdaqGS",
                            "regularMarketPrice": 448.25,
                            "chartPreviousClose": 444.10,
                        },
                        "indicators": {"quote": [{"close": [444.10, 448.25]}]},
                    }
                ]
            }
        }
        with patch.object(tlook, "fetch_json", return_value=fake_chart):
            yq = tlook.yahoo_quote("MSFT")
            self.assertEqual(yq["price"], 448.25)
            self.assertEqual(yq["currency"], "USD")

        # 9. Typo-free risk alerts, dynamic USD/KRW band label, and <24h fresh cache silence
        now_iso = datetime.now().isoformat(timespec="seconds")
        seed = {
            "market": res_49,
            "stocks": [{"ticker": "MSFT", "risk": 62}],
            "market_regime": {
                "macro": [
                    {"name": "US 10Y Yield", "value": 5.05, "score": 28, "usable": True},
                    {"name": "USD/KRW", "value": 1326.8, "score": 60, "usable": True},
                ],
                "cross_asset": [
                    {"name": "Gold 200D Trend", "value": 0.90, "score": 38, "usable": True},
                ],
            },
            "daily_digest": {"summary": {"supportive_count": 5, "caution_count": 3}, "items": []},
        }
        alerts = build_risk_alerts(seed)
        self.assertTrue(all("봄니다" not in a["message"] for a in alerts))
        self.assertTrue(all("Gold 200D Trend" not in a["source"] for a in alerts))
        self.assertTrue(any("미 10년물 금리" in a["source"] for a in alerts))

        refs = build_reference_indicators(seed)
        self.assertEqual(refs["fx_sensitivity"][0]["name"], "원/달러 환율 (1300원대)")

        fresh_cache_analysis = {
            "stocks": [{"ticker": "MSFT"}],
            "market_regime": {g: [{"name": "X", "value": 1, "score": 55, "usable": True, "last_updated": now_iso}] for g in ["macro", "liquidity", "crypto", "breadth", "risk"]},
            "external_snapshot": {"generated_at": now_iso, "live_item_count": 12, "errors": []},
            "daily_digest": {"summary": {"generated_at": now_iso, "usable_item_count": 40, "source_coverage": 95, "collection_errors": []}},
            "deep_research": {
                "generated_at": now_iso,
                "items": [{
                    "ticker": "MSFT", "price": 448.0, "forward_pe": 29.0, "profit_margin": 35.0,
                    "technicals": {"distance_sma200": 4.0},
                    "cached_fields": ["forward_pe"],
                    "cached_fields_as_of": (datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds"),
                }],
                "errors": [],
            },
            "regulatory_snapshot": {"generated_at": now_iso, "items": [{"ticker": "MSFT", "revenue": 1000}], "errors": []},
            "ai_analysis": {"status": "완료"},
        }
        dq = build_data_quality(fresh_cache_analysis)
        self.assertEqual(dq["warnings"], [])

    def test_five_production_refinements_fred_kr_indicators_top4_alerts_kis_cash_and_cloud_safety(self) -> None:
        from unittest.mock import patch
        import cloud_sync
        import data_connectors as dconn
        from investment_engine import build_portfolio_analysis, build_risk_alerts

        # 1. ECOS cycle normalizer & Korean indigenous macro scorers
        self.assertEqual(dconn._normalize_ecos_cycle("20261231"), "2026-12-31")
        self.assertEqual(dconn._normalize_ecos_cycle("202611"), "2026-11-30")
        self.assertEqual(dconn._normalize_ecos_cycle("2026Q3"), "2026-09-30")
        self.assertGreater(dconn.score_korea_leading_index(103.4)[0], dconn.score_korea_leading_index(98.5)[0])
        self.assertGreater(dconn.score_korea_export_growth(3.1)[0], dconn.score_korea_export_growth(-2.0)[0])

        # 2. FRED payrolls (PAYEMS) eliminates unauthenticated BLS quota dependency when FRED key exists
        fake_payems = [{"date": "2026-12-01", "value": 159250.0}, {"date": "2026-11-01", "value": 159100.0}]
        with patch.object(dconn, "fred_history", return_value=fake_payems):
            pr_item = dconn._fred_payroll_item("dummy-fred-key")
            self.assertEqual(pr_item["name"], "US Payroll 1M Change")
            self.assertEqual(pr_item["value"], 150.0)
            self.assertEqual(pr_item["score"], 64)

        # 3. 12+ noisy indicator alerts compress cleanly into <= 4 thematic TOP 4 clusters
        many_weak_regime = {
            "macro": [
                {"name": "US 10Y Yield", "score": 28, "usable": True},
                {"name": "US Real Yield", "score": 32, "usable": True},
                {"name": "Korea 3Y Treasury Yield", "score": 40, "usable": True},
                {"name": "US CPI Trend", "score": 35, "usable": True},
                {"name": "US Payroll 1M Change", "score": 30, "usable": True},
            ],
            "liquidity": [
                {"name": "US HY OAS", "score": 38, "usable": True},
                {"name": "US Net Liquidity 4W", "score": 36, "usable": True},
            ],
            "breadth": [
                {"name": "S&P 500 200D Trend", "score": 42, "usable": True},
                {"name": "Russell 2000 200D Trend", "score": 35, "usable": True},
                {"name": "KOSPI 200D Trend", "score": 35, "usable": True},
                {"name": "KOSDAQ 200D Trend", "score": 35, "usable": True},
            ],
            "positioning": [
                {"name": "CFTC Dollar Asset Manager Positioning", "score": 38, "usable": True},
                {"name": "US Trade Weighted Dollar 4W", "score": 42, "usable": True},
            ],
        }
        compressed = build_risk_alerts({"market_regime": many_weak_regime, "stocks": [], "daily_digest": {"summary": {"supportive_count": 2, "caution_count": 9}}})
        self.assertLessEqual(len(compressed), 4)
        self.assertGreaterEqual(compressed[0]["raw_total_count"], 13)
        self.assertTrue(any(a["grouped_count"] >= 3 for a in compressed))

        # 4. KIS cash balance auto-integrates into portfolio total_assets_krw & public_cloud scrubs personal cash/holdings
        with patch("investment_engine.load_portfolio", return_value=[]), patch(
            "investment_engine.load_account_cash",
            return_value={"account_masked": "1234****-01", "cash_krw": 8500000.0, "cash_usd": 1000.0, "has_kis_cash": True},
        ):
            pa = build_portfolio_analysis({"macro": [{"name": "USD/KRW", "value": 1350.0, "usable": True}]})
            self.assertEqual(pa["account_cash"]["total_cash_krw"], 9850000.0)
            self.assertEqual(pa["account_cash"]["total_assets_krw"], 9850000.0)
            self.assertEqual(pa["account_cash"]["cash_weight_pct"], 100.0)

            pub_html = app.render_dashboard(mobile_standalone=True, pwa_relative=True, public_cloud=True)
            self.assertNotIn("9,850,000", pub_html)
            self.assertIn("공개 클라우드에서는 개인 잔고 비공개", pub_html)

        # 5. Cloud sync safety validator strictly blocks private files
        violations = cloud_sync.validate_public_bundle_safety(["data/app_settings.json", "data/account_cash.json"])
        self.assertEqual(len(violations), 2)

    def test_empirical_beta_screener_true_undervaluation_news_stopwords_and_24stock_sector_map(self) -> None:
        from unittest.mock import patch
        import deep_research as dr
        import news_synthesizer as ns
        import stock_screener as sscr
        from investment_engine import SECTOR_DEFINITIONS, stock_sector_name

        # 1. Empirical 1-year Beta computation (~1.5x sensitivity to benchmark returns)
        bench_hist = []
        stock_hist = []
        b_px, s_px = 100.0, 100.0
        for i in range(90):
            r_b = 0.01 if (i % 2 == 0) else -0.008
            r_s = r_b * 1.5
            b_px *= 1.0 + r_b
            s_px *= 1.0 + r_s
            dt = f"2026-06-{(i % 28) + 1:02d}-{i:02d}"
            bench_hist.append({"date": dt, "close": b_px})
            stock_hist.append({"date": dt, "close": s_px})
        beta_est = dr.compute_empirical_beta(stock_hist, dr._daily_returns_by_date(bench_hist))
        self.assertIsNotNone(beta_est)
        self.assertAlmostEqual(float(beta_est or 0), 1.5, places=1)

        # 2. Screener never labels high-PBR / missing-PER stock (e.g. PBR 4.22, PER None) as "💎 저평가"
        fake_chart = {
            "price": 380000.0,
            "return_1m": 4.2,
            "return_3m": 2.0,
            "distance_sma200": -1.5,
            "range_position_52w": 55.0,
            "price_history": [
                {"close": 360000.0 + i * 220.0 + (-520.0 if i % 3 == 0 else 0.0), "volume": 200000}
                for i in range(40)
            ],
        }
        cand_high_pbr = {"ticker": "373220.KS", "name": "LG에너지솔루션", "market": "Korea", "sector": "2차전지/전력", "theme": "배터리"}
        with patch("deep_research.chart_metrics", return_value=fake_chart), patch(
            "kis_connector.domestic_quote", return_value={"price": 380000.0, "per": None, "pbr": 4.22}
        ), patch("kis_connector.domestic_investor_flow", return_value={"supply_score": 55.0, "supply_label": "수급 유입", "foreign_20d_eok": 300.0, "inst_20d_eok": 200.0}):
            high_pbr_res = sscr._scan_one(cand_high_pbr, True, {"자동차/2차전지": 52.0})
            self.assertNotIn("저평가", high_pbr_res["signal_tag"])

        # Truly low-PER / low-PBR stock DOES qualify for "💎 저평가·수급 유입 포착"
        cand_low_per = {"ticker": "000270.KS", "name": "기아", "market": "Korea", "sector": "자동차/모빌리티", "theme": "저PER"}
        with patch("deep_research.chart_metrics", return_value=fake_chart), patch(
            "kis_connector.domestic_quote", return_value={"price": 98000.0, "per": 5.8, "pbr": 0.78}
        ), patch("kis_connector.domestic_investor_flow", return_value={"supply_score": 54.0, "supply_label": "수급 유입", "foreign_20d_eok": 200.0, "inst_20d_eok": 150.0}):
            low_per_res = sscr._scan_one(cand_low_per, True, {"자동차/2차전지": 52.0})
            self.assertIn("저평가", low_per_res["signal_tag"])

        # 3. News synthesizer strips English function words & agency names (#how, #but, #reuters, #따르면) and classifies themes cleanly
        sample_news = {
            "items": [
                {"title": "How Reuters says Fed rate cut and Treasury yields move after CPI", "summary": "But about how the Federal Reserve views inflation", "category": "macro", "stance": "중립", "impact_score": 70, "source": "Reuters"},
                {"title": "금융위에 따르면 코스피 외국인 순매수 전환 밝혔다", "summary": "기관 수급 유입", "category": "korea", "stance": "우호", "impact_score": 72, "source": "연합뉴스"},
            ]
        }
        syn = ns.build_thematic_news_synthesis(sample_news)
        all_kw = [kw for th in syn["themes"] for kw in th["keywords"]]
        for banned in ("how", "but", "about", "reuters", "has", "따르면", "밝혔다"):
            self.assertNotIn(banned, all_kw)
        theme_ids = {th["id"] for th in syn["themes"]}
        self.assertIn("rates_macro", theme_ids)
        self.assertIn("korea_market", theme_ids)

        # 4. Every stock in the 36-stock discovery universe resolves to a real sector (zero "미분류")
        for cand in sscr.DISCOVERY_UNIVERSE:
            sec_nm = stock_sector_name({"ticker": cand["ticker"], "name": cand["name"]}, SECTOR_DEFINITIONS)
            self.assertNotEqual(sec_nm, "미분류", f"{cand['ticker']} mapped to 미분류")

    def test_quarterly_margin_inflection_dart_current_ratio_and_3line_summary(self) -> None:
        import regulatory_data as rd
        from deep_research import enrich_from_regulatory_filing
        from investment_engine import load_analysis, regulatory_metric_score

        # 1. OpenDART single-quarter vs cumulative operating margin acceleration & current_ratio extraction
        sample_rows = [
            {"sj_div": "CIS", "account_id": "ifrs-full_Revenue", "account_nm": "매출액", "thstrm_amount": "400", "thstrm_add_amount": "1000", "frmtrm_add_amount": "800"},
            {"sj_div": "CIS", "account_id": "dart_OperatingIncomeLoss", "account_nm": "영업이익", "thstrm_amount": "120", "thstrm_add_amount": "200", "frmtrm_add_amount": "140"},
            {"sj_div": "BS", "account_id": "ifrs-full_CurrentAssets", "account_nm": "유동자산", "thstrm_amount": "500"},
            {"sj_div": "BS", "account_id": "ifrs-full_CurrentLiabilities", "account_nm": "유동부채", "thstrm_amount": "200"},
        ]
        rev = rd.dart_account(sample_rows, ["ifrs-full_Revenue"], ["매출액"])
        op = rd.dart_account(sample_rows, ["dart_OperatingIncomeLoss"], ["영업이익"])
        ca = rd.dart_account(sample_rows, ["ifrs-full_CurrentAssets"], ["유동자산"], {"BS"})
        cl = rd.dart_account(sample_rows, ["ifrs-full_CurrentLiabilities"], ["유동부채"], {"BS"})
        self.assertEqual((rev["value"], rev["q_value"]), (1000.0, 400.0))
        self.assertEqual((op["value"], op["q_value"]), (200.0, 120.0))
        self.assertEqual(round(ca["value"] / cl["value"], 2), 2.5)

        sc_acc, pos_acc, _, _ = regulatory_metric_score(
            {"revenue_yoy": 25.0, "operating_margin": 20.0, "margin_momentum_pp": 8.0, "debt_ratio": 30.0, "free_cashflow": 100.0}
        )
        sc_dec, _, risk_dec, _ = regulatory_metric_score(
            {"revenue_yoy": 25.0, "operating_margin": 20.0, "margin_momentum_pp": -5.0, "debt_ratio": 30.0, "free_cashflow": 100.0}
        )
        self.assertGreater(sc_acc, sc_dec)
        self.assertTrue(any("단독 마진 가속" in p for p in pos_acc))
        self.assertTrue(any("단독 마진 둔화" in r for r in risk_dec))

        # 2. Korean stock missing current_ratio & earnings_date reaches 100% field_coverage after regulatory enrichment
        enriched = enrich_from_regulatory_filing(
            {
                "ticker": "005930.KS", "price": 176500.0, "forward_pe": 26.8, "price_to_book": 2.7,
                "debt_to_equity": 28.9, "beta": 1.29,
            },
            {"revenue": 1000, "net_income": 250, "operating_margin": 25.0, "revenue_yoy": 20.0, "roe": 22.0, "current_ratio": 2.45},
        )
        self.assertEqual(enriched["current_ratio"], 2.45)
        self.assertTrue(bool(enriched["earnings_date"]))
        self.assertEqual(enriched["field_coverage"], 100)

        # 3. Top-of-page 3-line beginner summary exists
        analysis = load_analysis()
        q3 = analysis["forecast"]["headline"].get("quick_3lines", [])
        self.assertEqual(len(q3), 3)

    def test_round2_screener_supply_consistency_aliases_ciks_and_event_transparency(self) -> None:
        from unittest.mock import patch
        import news_synthesizer as ns
        import regulatory_data as rd
        import stock_screener as sscr
        from app import STOCK_KO_NAMES
        from daily_collector import TRACKED_NAVER_SPEC
        from investment_engine import STOCK_NEWS_ALIASES, build_event_radar

        fake_chart = {
            "price": 100.0,
            "return_1m": 3.2,
            "return_3m": 7.5,
            "distance_sma200": 4.0,
            "range_position_52w": 55.0,
            "price_history": [{"date": f"2026-01-{i:02d}", "close": 95.0 + i * 0.18 + (-0.65 if i % 3 == 0 else 0.0), "volume": 1000} for i in range(1, 41)],
        }

        # 1. Low-PER stock with heavy net selling (supply_score=15.3) must NOT claim "수급 유입 포착"
        cand_selling = {"ticker": "259960.KS", "name": "크래프톤", "market": "Korea", "sector": "플랫폼/인터넷", "theme": "게임 IP"}
        with patch("deep_research.chart_metrics", return_value=fake_chart), patch(
            "kis_connector.domestic_quote", return_value={"price": 310000.0, "per": 13.5, "pbr": 1.32}
        ), patch(
            "kis_connector.domestic_investor_flow",
            return_value={"supply_score": 15.3, "supply_label": "수급 이탈", "foreign_20d_eok": -578.0, "inst_20d_eok": -374.0},
        ):
            res_sell = sscr._scan_one(cand_selling, True, {"플랫폼/인터넷": 52.0})
            self.assertNotIn("수급 유입 포착", res_sell["signal_tag"])
            self.assertIn("저평가", res_sell["signal_tag"])

        # 2. High-PBR US stock (PER=18.0, PBR=8.74) must NOT be tagged "저평가"
        cand_high_pbr = {"ticker": "NFLX", "name": "넷플릭스", "market": "US", "sector": "플랫폼/인터넷", "theme": "스트리밍"}
        with patch("deep_research.chart_metrics", return_value=fake_chart), patch(
            "kis_connector.overseas_price_detail", return_value={"price": 920.0, "per": 18.01, "pbr": 8.74}
        ):
            res_hi_pbr = sscr._scan_one(cand_high_pbr, True, {"플랫폼/인터넷": 55.0})
            self.assertNotIn("저평가", res_hi_pbr["signal_tag"])

        # 3. OpenDART row without thstrm_add_amount must keep q_value=None to prevent 3M-vs-9M ratio distortion
        no_cum_rows = [{"sj_div": "CIS", "account_id": "dart_OperatingIncomeLoss", "account_nm": "영업이익", "thstrm_amount": "900"}]
        parsed_no_cum = rd.dart_account(no_cum_rows, ["dart_OperatingIncomeLoss"], ["영업이익"])
        self.assertEqual(parsed_no_cum["value"], 900.0)
        self.assertIsNone(parsed_no_cum["q_value"])

        # 4. 100% 36-leader coverage across Korean names, news aliases, Naver specs, and US SEC CIKs
        for cand in sscr.DISCOVERY_UNIVERSE:
            tkr = cand["ticker"]
            self.assertIn(tkr, STOCK_KO_NAMES)
            self.assertIn(tkr, STOCK_NEWS_ALIASES)
            self.assertIn(tkr, TRACKED_NAVER_SPEC)
            if cand["market"] == "US":
                self.assertIn(tkr, rd.KNOWN_SEC_CIKS)

        # 5. Estimated Korean statutory earnings window is labeled transparently in event_radar
        ev_rows = build_event_radar(
            {
                "stocks": [{"ticker": "005930.KS", "name": "삼성전자"}],
                "deep_research": {"items": [{"ticker": "005930.KS", "earnings_date": "2099-01-29", "earnings_estimated": True}]},
                "regulatory_snapshot": {"items": []},
                "external_snapshot": {"economic_calendar": []},
            }
        )
        self.assertTrue(any(r.get("type") == "정기 실적 시즌(예정)" for r in ev_rows))

        # 6. Bilingual duplicate keywords ("trump" & "트럼프") collapse into a single canonical Korean chip
        bilingual_syn = ns.build_thematic_news_synthesis(
            {
                "items": [
                    {"title": "트럼프 관세 정책과 이란 지정학 긴장", "summary": "Trump tariff warning and Iran crude oil", "category": "global", "stance": "주의", "impact_score": 78, "source": "연합뉴스"},
                    {"title": "Trump tariff threat shakes global trade amid Iran tension", "summary": "트럼프 관세 우려", "category": "global", "stance": "주의", "impact_score": 76, "source": "CNBC"},
                ]
            }
        )
        kws = bilingual_syn["themes"][0]["keywords"]
        self.assertIn("트럼프", kws)
        self.assertNotIn("trump", kws)
        self.assertNotIn("iran", kws)

    def test_muse_audit_refinements_invalidation_labels_ranking_and_public_cloud(self) -> None:
        from app import render_dashboard
        from investment_engine import build_entry_plan, deep_metric_score, load_analysis

        # 1. Below-200D SMA stock must use forward-looking support-low invalidation, not "already below 200D SMA"
        plan_below = build_entry_plan(
            66.0,
            {
                "ticker": "005930.KS",
                "currency": "KRW",
                "price": 176500.0,
                "technicals": {
                    "distance_sma200": -27.2,
                    "price_history": [{"close": 168000.0}, {"close": 172000.0}, {"close": 176500.0}],
                },
            },
            85.0,
            30,
        )
        self.assertIn("지지 저점(168,000원)", plan_below["invalidation"])
        self.assertNotIn("아래에서 연속 약세", plan_below["invalidation"])

        plan_above = build_entry_plan(
            71.0,
            {
                "ticker": "MSFT",
                "currency": "USD",
                "price": 457.0,
                "technicals": {"distance_sma200": 3.5, "price_history": [{"close": 440.0}, {"close": 457.0}]},
            },
            85.0,
            30,
        )
        self.assertIn("200일 장기 평균선", plan_above["invalidation"])

        # 2. Missing target price & missing analyst/supply data sets analyst_score=None instead of fake 50.0
        _, _, _, dm = deep_metric_score(
            {"forward_pe": 22.0, "price_to_book": 4.0, "profit_margin": 18.0, "revenue_growth": 14.0, "technicals": {"distance_sma200": 2.0}}
        )
        self.assertIsNone(dm["analyst_score"])

        # 3. Sector scores use '점' (never '%')
        analysis = load_analysis()
        for sec in analysis["sector_analysis"]:
            self.assertTrue(str(sec["percentile"]).endswith("점"))

        # 4. Public cloud HTML omits all dead POST forms, operational settings, and past 2026-12-23 macro events
        cloud_html = render_dashboard(mobile_standalone=True, industry_href="industry.html", pwa_relative=True, public_cloud=True)
        self.assertNotIn('method="post"', cloud_html.lower())
        self.assertNotIn("2026-12-23 · 거시 발표", cloud_html)
        self.assertNotIn("API 실제 연결 진단", cloud_html)
        self.assertNotIn("종목 삭제 관리", cloud_html)
        self.assertNotIn("Gemini/API", cloud_html)
        self.assertIn("기업 체력 점수", cloud_html)
        self.assertIn("타이밍", cloud_html)

    def test_codex_forensic_audit_p0_and_p1_regressions(self) -> None:
        import json
        import subprocess
        import sys
        from datetime import datetime, timedelta
        from pathlib import Path
        from unittest.mock import patch

        import backtest_engine as bte
        import data_connectors as dconn
        import deep_research as dr
        import forecast_engine as fe
        import mobile_exporter as mex
        import news_synthesizer as ns
        import regulatory_data as rd
        import stock_screener as sscr
        from investment_engine import (
            DirectionResult,
            annotate_market_regime,
            build_historical_portfolio_risk,
            deep_metric_score,
            sanitize_analysis_for_public,
        )

        # P0-1: Daily->Weekly resampling has zero +1 week shift & bounded 5-day holiday forward-fill
        synthetic_daily: dict[str, dict[str, dict[str, float]]] = {k: {} for k in bte.SERIES_SPECS}
        cur_dt = datetime(2025, 1, 2).date()
        px = 5000.0
        for step in range(380):
            if cur_dt.weekday() <= 4:
                d_str = cur_dt.isoformat()
                px += 5.0
                for k_sym, mult in (("sp500", 1.0), ("kospi", 0.5), ("us10y", 0.0008), ("vix", 0.003), ("hyg", 0.015), ("usdkrw", 0.28)):
                    val = round(px * mult, 3)
                    synthetic_daily[k_sym][d_str] = {"open": val - 0.5 * mult, "close": val}
            cur_dt += timedelta(days=1)
        daily_rows, week_end_indices = bte.align_daily_and_weekly_series(synthetic_daily)
        daily_by_date = {r["date"]: r for r in daily_rows}
        self.assertGreater(len(week_end_indices), 45)
        for w_idx in week_end_indices:
            w_row = daily_rows[w_idx]
            d_row = daily_by_date[w_row["date"]]
            self.assertEqual(w_row["sp500"], d_row["sp500"])
            self.assertEqual(w_row["kospi"], d_row["kospi"])
            self.assertEqual(w_row["vix"], d_row["vix"])
            self.assertLessEqual(datetime.fromisoformat(w_row["date"]).weekday(), 4)

        # P0-2: SEC PaymentsToAcquireProductiveAssets + strict period/duration match + no OCF->FCF fallback
        fake_companyfacts_nvda = {
            "entityName": "NVIDIA CORP",
            "facts": {
                "us-gaap": {
                    "RevenueFromContractWithCustomerExcludingAssessedTax": {
                        "units": {
                            "USD": [
                                {"start": "2025-07-28", "end": "2025-10-26", "val": 35082000000, "form": "10-Q", "fp": "Q3", "frame": "CY2025Q3", "filed": "2025-11-20"},
                                {"start": "2026-07-27", "end": "2026-10-25", "val": 57006000000, "form": "10-Q", "fp": "Q3", "frame": "CY2026Q3", "filed": "2026-11-19"},
                            ]
                        }
                    },
                    "OperatingIncomeLoss": {
                        "units": {
                            "USD": [
                                {"start": "2025-07-28", "end": "2025-10-26", "val": 21869000000, "form": "10-Q", "fp": "Q3", "frame": "CY2025Q3", "filed": "2025-11-20"},
                                {"start": "2026-07-27", "end": "2026-10-25", "val": 36010000000, "form": "10-Q", "fp": "Q3", "frame": "CY2026Q3", "filed": "2026-11-19"},
                            ]
                        }
                    },
                    "NetIncomeLoss": {
                        "units": {
                            "USD": [
                                {"start": "2026-07-27", "end": "2026-10-25", "val": 31910000000, "form": "10-Q", "fp": "Q3", "frame": "CY2026Q3", "filed": "2026-11-19"},
                            ]
                        }
                    },
                    "Assets": {"units": {"USD": [{"end": "2026-10-25", "val": 161148000000, "form": "10-Q", "fp": "Q3", "filed": "2026-11-19"}]}},
                    "Liabilities": {"units": {"USD": [{"end": "2026-10-25", "val": 42251000000, "form": "10-Q", "fp": "Q3", "filed": "2026-11-19"}]}},
                    "StockholdersEquity": {"units": {"USD": [{"end": "2026-10-25", "val": 118897000000, "form": "10-Q", "fp": "Q3", "filed": "2026-11-19"}]}},
                    "NetCashProvidedByUsedInOperatingActivities": {
                        "units": {
                            "USD": [
                                {"start": "2026-01-26", "end": "2026-10-25", "val": 122675000000, "form": "10-Q", "fp": "Q3", "filed": "2026-11-19"},
                            ]
                        }
                    },
                    # Stale 2020 tag must NEVER be subtracted from 2026 OCF!
                    "PaymentsToAcquirePropertyPlantAndEquipment": {
                        "units": {
                            "USD": [
                                {"start": "2020-01-27", "end": "2020-07-26", "val": 372000000, "form": "10-Q", "fp": "Q2", "filed": "2020-08-21"},
                            ]
                        }
                    },
                    "PaymentsToAcquireProductiveAssets": {
                        "units": {
                            "USD": [
                                {"start": "2026-01-26", "end": "2026-10-25", "val": 8856000000, "form": "10-Q", "fp": "Q3", "filed": "2026-11-19"},
                            ]
                        }
                    },
                }
            },
        }
        with patch.object(rd, "fetch_json", side_effect=[fake_companyfacts_nvda, {"cik": "1045810", "filings": {"recent": {}}}]):
            nvda_sec = rd.collect_sec_company("NVDA", "0001045810")
            self.assertEqual(nvda_sec["free_cashflow"], 113819000000.0)
            self.assertEqual(nvda_sec["period_basis"], "최근 분기(3개월)")
            self.assertEqual(nvda_sec["cashflow_period_basis"], "3분기 누적(9개월)")
            self.assertEqual(nvda_sec["margin_momentum_basis"], "yoy_quarter")

        # Missing CapEx leaves free_cashflow=None instead of copying operating_cashflow
        no_capex_facts = json.loads(json.dumps(fake_companyfacts_nvda))
        del no_capex_facts["facts"]["us-gaap"]["PaymentsToAcquireProductiveAssets"]
        with patch.object(rd, "fetch_json", side_effect=[no_capex_facts, {"cik": "1045810", "filings": {"recent": {}}}]):
            no_capex_sec = rd.collect_sec_company("NVDA", "0001045810")
            self.assertIsNone(no_capex_sec["free_cashflow"])

        # OpenDART frmtrm_q_amount 3M YoY & comparison_period
        dart_q_rows = [
            {
                "sj_div": "CIS",
                "account_id": "ifrs-full_Revenue",
                "account_nm": "매출액",
                "thstrm_nm": "제 58 기 3분기",
                "thstrm_add_nm": "제 58 기 3분기 누적",
                "frmtrm_add_nm": "제 57 기 3분기 누적",
                "frmtrm_q_nm": "제 57 기 3분기",
                "thstrm_amount": "195000000000000",
                "frmtrm_q_amount": "86000000000000",
                "thstrm_add_amount": "500000000000000",
                "frmtrm_add_amount": "240000000000000",
            }
        ]
        d_acc = rd.dart_account(dart_q_rows, ["ifrs-full_Revenue"], ["매출액"])
        self.assertEqual(d_acc["q_value"], 195000000000000.0)
        self.assertEqual(d_acc["q_prior"], 86000000000000.0)
        self.assertEqual(d_acc["comparison_period"], "제 57 기 3분기 누적")
        self.assertAlmostEqual(rd.pct_change(d_acc["q_value"], d_acc["q_prior"]) or 0, 126.74, places=1)

        # P0-3: Future date rejected + 0.0 market score preserved + '판단 보류' suppresses allocation weights & picks
        ann_future = annotate_market_regime(
            {"macro": [{"name": "US 10Y Yield", "value": 4.2, "score": 65, "last_updated": "2099-01-01T00:00:00", "data_status": "공식"}]}
        )
        self.assertFalse(ann_future["macro"][0]["usable"])
        self.assertEqual(ann_future["macro"][0]["freshness"], "관측일 오류")

        gated_forecast = fe.build_forecast_report(
            {
                "market": DirectionResult("판단 보류", 0.0, "수집 부족"),
                "decision_center": {"status": "판단 보류", "guidance": "수집 공백 확인"},
                "market_regime": {},
                "daily_digest": {"summary": {}},
                "sector_analysis": [{"name": "반도체/AI", "score": 65.0}],
                "screener": {"items": [{"name": "삼성전자", "discovery_score": 62.0, "signal_tone": "positive"}]},
                "research_desk": {"equity_research": []},
            }
        )
        self.assertTrue(gated_forecast["headline"]["decision_gated"])
        self.assertIn("판단 보류", gated_forecast["headline"]["cash_guide"])
        self.assertNotIn("삼성전자", " ".join(gated_forecast["headline"]["quick_3lines"]))

        # P0-4: Crisis scenario rank unification (all 6 axes = 33 -> credit_liquidity_shock is #1 in top_scenarios!)
        crisis_drivers = [
            {
                "id": ax_id,
                "title": f"🚨 {ax_id}",
                "score": 33.0,
                "probs": fe._state_probabilities(33.0),
                "key_figure": "경색",
                "meaning": "악화",
                "tone": "negative",
                "state_label": "역풍",
            }
            for ax_id in ("rates", "inflation", "growth", "liquidity", "sentiment", "fx")
        ]
        crisis_sim = fe.simulate_scenarios(crisis_drivers, {"research_desk": {"event_radar": []}})
        self.assertEqual(crisis_sim["top_scenarios"][0]["id"], "credit_liquidity_shock")
        self.assertEqual(crisis_sim["top_scenarios"][0]["rank"], 1)
        self.assertTrue(crisis_sim["tail_in_top_scenarios"])

        # P0-6: Synthetic canary personal data leak test across sanitize_analysis_for_public & render_dashboard(public_cloud=True)
        canary_holding_note = "CANARY_PRIVATE_THESIS_998877"
        canary_journal_note = "CANARY_PRIVATE_JOURNAL_554433"
        canary_account_mask = "9876****-01"
        base_analysis = app.load_analysis()
        dirty_analysis = {
            **base_analysis,
            "portfolio_analysis": {
                "holdings": [{"ticker": "NVDA", "name": "NVIDIA", "quantity": 777, "value": 777123456.0, "thesis": canary_holding_note}],
                "total_value": 777123456.0,
                "total_cost": 555000000.0,
                "unrealized_pnl": 222123456.0,
                "return_pct": 40.02,
                "account_cash": {"account_masked": canary_account_mask, "cash_krw": 88812345.0, "total_cash_krw": 88812345.0, "total_assets_krw": 865935801.0, "has_kis_cash": True},
            },
            "trade_journal": [{"id": "j1", "ticker": "NVDA", "lesson": canary_journal_note}],
            "history": [{"date": "2027-01-01", "market_score": 49.4, "portfolio_value": 777123456.0}],
            "research_desk": {
                **dict(base_analysis.get("research_desk") or {}),
                "portfolio_manager": {
                    "score": 88.8,
                    "actions": [canary_holding_note],
                    "stress": [{"name": "주식시장 10% 조정", "estimate": "CANARY_STRESS_-17.9%", "impact": "개인 베타 노출"}],
                    "historical_risk": {"annualized_volatility": 33.7, "var_95": 4.91, "var_amount": 38156761},
                },
                "journal_coach": {"summary": canary_journal_note, "stats": ["계획 미준수: 99건"], "coaching": [canary_journal_note]},
            },
        }
        pub_rendered = app.render_dashboard(result=dirty_analysis, mobile_standalone=True, industry_href="industry.html", pwa_relative=True, public_cloud=True)
        for forbidden_tok in (canary_holding_note, canary_journal_note, canary_account_mask, "CANARY_STRESS_-17.9%", "777,123,456", "88,812,345", "계획 미준수: 99건"):
            self.assertNotIn(forbidden_tok, pub_rendered)
        mex.assert_no_private_leak(pub_rendered, [canary_holding_note, canary_journal_note, canary_account_mask])
        self.assertNotIn('href="/download/mobile"', pub_rendered)
        self.assertNotIn("user-scalable=no", pub_rendered)
        self.assertIn("data-stale-expired", pub_rendered)

        # P1: Exact N-trading-day return (closes[-days - 1]), RSI14 edge cases, negative PER penalty, duplicate portfolio ticker aggregation
        self.assertEqual(sscr._compute_rsi14([100.0] * 15), 50.0)
        self.assertEqual(sscr._compute_rsi14([100.0 + i for i in range(15)]), 100.0)
        self.assertEqual(sscr._compute_rsi14([100.0 - i for i in range(15)]), 0.0)
        neg_pe_sc, _, _, neg_pe_m = deep_metric_score({"trailing_pe": -12.0, "price_to_book": 2.0, "technicals": {}})
        pos_pe_sc, _, _, pos_pe_m = deep_metric_score({"trailing_pe": 12.0, "price_to_book": 2.0, "technicals": {}})
        self.assertLess(neg_pe_m["valuation_score"], pos_pe_m["valuation_score"])

        # previous_value rejects short series (< min_span_days) instead of silently faking 4W change
        short_fred = [{"date": "2026-12-30", "value": 100.0}, {"date": "2026-12-23", "value": 95.0}]
        self.assertIsNone(dconn.previous_value(short_fred, 28, min_span_days=21))

        # Duplicate portfolio ticker aggregation in build_historical_portfolio_risk
        dup_hist = {"MSFT": {"technicals": {"price_history": [{"date": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}", "close": 400.0 + (i % 7)} for i in range(60)]}}}
        dup_holdings = [
            {"ticker": "MSFT", "currency": "USD", "value": 6000000.0},
            {"ticker": "MSFT", "currency": "USD", "value": 4000000.0},
        ]
        dup_risk = build_historical_portfolio_risk(dup_holdings, dup_hist, 10000000.0)
        self.assertEqual(dup_risk["coverage"], 100.0)
        self.assertEqual(dup_risk["risk_burdens"][0]["weight"], 100.0)

        # P1: PYTHONHASHSEED determinism check across distinct subprocess seeds (explicit UTF-8 child I/O)
        py_cmd = [
            sys.executable,
            "-X",
            "utf8",
            "-c",
            (
                "import json, news_synthesizer as ns; "
                "d = json.loads(open('data/daily_digest.json', encoding='utf-8').read()) if __import__('os').path.exists('data/daily_digest.json') else {'items': []}; "
                "s = ns.build_thematic_news_synthesis(d); "
                "print(json.dumps({'u': s['unique_issues'], 'k': [t['keywords'] for t in s['themes']]}, ensure_ascii=False))"
            ),
        ]
        base_utf8_env = {**__import__("os").environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        env1 = {**base_utf8_env, "PYTHONHASHSEED": "1"}
        env2 = {**base_utf8_env, "PYTHONHASHSEED": "42"}
        out1 = subprocess.check_output(py_cmd, cwd=str(Path(__file__).resolve().parent), env=env1, text=True, encoding="utf-8").strip()
        out2 = subprocess.check_output(py_cmd, cwd=str(Path(__file__).resolve().parent), env=env2, text=True, encoding="utf-8").strip()
        self.assertEqual(out1, out2)

        # P0-5: Node.js execution of actual dashboard.js calculator functions against all forensic edge cases
        node_str = self._find_node_binary()
        if not node_str:
            print("[SKIP NOTICE] Node.js binary not found on PATH or NODE_BINARY; JS calculator test skipped.", flush=True)
        else:
            js_harness = r"""
const fs = require('fs');
const src = fs.readFileSync('dashboard.js', 'utf8');
const startIdx = src.indexOf('// Calculators (Position Size');
const endIdx = src.indexOf('["split-budget", "split-price"');
const calcCode = src.slice(startIdx, endIdx);
const els = {};
function mk(id, val='') { els[id] = { value: String(val), textContent: '', innerHTML: '', disabled: false, style: {}, title: '', addEventListener: () => {} }; }
['calc-account','calc-risk-pct','calc-entry','calc-stop','calc-fx','calc-max-weight','calc-currency','calc-qty','calc-position','calc-loss','calc-constraint',
 'split-budget','split-price','split-gap','split-mode','split-currency','split-fx','split-plan-body','split-plan-summary'].forEach(id => mk(id));
const document = { getElementById: (id) => els[id] || null, querySelectorAll: () => [] };
eval(calcCode);

// Case 1: Empty stop loss must be rejected ('-')
els['calc-account'].value = '30000000'; els['calc-risk-pct'].value = '0.5'; els['calc-max-weight'].value = '15';
els['calc-currency'].value = 'KRW'; els['calc-fx'].value = '1400'; els['calc-entry'].value = '80000'; els['calc-stop'].value = '';
calculatePosition();
if (els['calc-qty'].textContent !== '-') throw new Error('Empty stop not rejected: ' + els['calc-qty'].textContent);
if (!els['calc-fx'].disabled) throw new Error('KRW FX input not disabled');

// Case 2: riskPct > 100 or exponential 1e309 rejected
els['calc-stop'].value = '74000'; els['calc-risk-pct'].value = '200';
calculatePosition();
if (els['calc-qty'].textContent !== '-') throw new Error('200% risk not rejected');
els['calc-risk-pct'].value = '0.5'; els['calc-entry'].value = '1e309';
calculatePosition();
if (els['calc-qty'].textContent !== '-') throw new Error('1e309 not rejected');

// Case 3: Float precision ($10.30 vs $10.20, fx=1000, 10,000,000원, 0.1%) -> exact 100주!
els['calc-currency'].value = 'USD'; els['calc-fx'].value = '1000';
els['calc-account'].value = '10000000'; els['calc-risk-pct'].value = '0.1'; els['calc-max-weight'].value = '15';
els['calc-entry'].value = '10.30'; els['calc-stop'].value = '10.20';
calculatePosition();
if (els['calc-qty'].textContent !== '100주') throw new Error('Expected 100주, got ' + els['calc-qty'].textContent);
if (els['calc-position'].textContent !== '1,030,000원') throw new Error('Expected 1,030,000원, got ' + els['calc-position'].textContent);
if (els['calc-loss'].textContent !== '10,000원') throw new Error('Expected 10,000원, got ' + els['calc-loss'].textContent);

// Case 4: Split plan 1,001원 tick normalization (951원 * 1,041주 = 989,991원)
els['split-budget'].value = '3000000'; els['split-price'].value = '1001'; els['split-gap'].value = '5';
els['split-mode'].value = 'equal'; els['split-currency'].value = 'KRW'; els['split-fx'].value = '1400';
calculateSplitPlan();
if (!els['split-plan-body'].innerHTML.includes('951 KRW') || !els['split-plan-body'].innerHTML.includes('989,991원')) {
  throw new Error('Tick normalization mismatch: ' + els['split-plan-body'].innerHTML);
}

// Case 5: Muse benchmark (10,000,000원, 100,000원, 5%, equal -> 104주 · 9,870,000원 · 미사용 130,000원)
els['split-budget'].value = '10000000'; els['split-price'].value = '100000'; els['split-gap'].value = '5';
calculateSplitPlan();
if (!els['split-plan-summary'].innerHTML.includes('104주') || !els['split-plan-summary'].innerHTML.includes('9,870,000원') || !els['split-plan-summary'].innerHTML.includes('130,000원')) {
  throw new Error('Muse benchmark failed: ' + els['split-plan-summary'].innerHTML);
}

// Case 6: Per-tranche budget shortage (100,000원 vs 75,000원)
els['split-budget'].value = '100000'; els['split-price'].value = '75000';
calculateSplitPlan();
if (!els['split-plan-summary'].textContent.includes('회차별 배정 예산')) {
  throw new Error('Per-tranche message missing: ' + els['split-plan-summary'].textContent);
}
console.log('CALC_OK');
"""
            node_out = subprocess.check_output(
                [node_str, "-e", js_harness],
                cwd=str(Path(__file__).resolve().parent),
                text=True,
                encoding="utf-8",
            ).strip()
            self.assertEqual(node_out, "CALC_OK")

    @staticmethod
    def _find_node_binary() -> str | None:
        import os
        import shutil
        from pathlib import Path

        env_node = os.environ.get("NODE_BINARY", "").strip()
        if env_node and Path(env_node).exists():
            return env_node
        which_node = shutil.which("node")
        if which_node:
            return which_node
        # Generic user-agnostic local cache fallback via Path.home() (zero hardcoded username)
        candidate = Path.home() / ".cache" / "codex-runtimes" / "codex-primary-runtime" / "dependencies" / "node" / "bin" / ("node.exe" if os.name == "nt" else "node")
        if candidate.exists():
            return str(candidate)
        return None

    def test_v16_recheck_regressions(self) -> None:
        import json
        import os
        import random
        import re
        import subprocess
        import sys
        import tempfile
        from datetime import datetime, timedelta
        from html.parser import HTMLParser
        from pathlib import Path
        from unittest.mock import patch

        import backtest_engine as bte
        import cloud_sync as csync
        import data_connectors as dconn
        import mobile_exporter as mex
        import news_synthesizer as ns
        from investment_engine import annotate_market_regime, sanitize_analysis_for_public

        base_dir = Path(__file__).resolve().parent

        # ------------------------------------------------------------------
        # P0-1: Fail-closed recommendation visibility across ALL views
        # (No-JS static HTML, >84h expiry, missing/invalid/future timestamp,
        #  84h boundary, compare-table re-render, and industry.html#5)
        # ------------------------------------------------------------------
        pub_html = app.render_dashboard(
            mobile_standalone=True,
            industry_href="industry.html",
            pwa_relative=True,
            public_cloud=True,
        )
        # 1) Static HTML must default to fail-closed (no data-rec-valid="1" on <html>, no "방금 갱신", no active "보조 사용 가능")
        self.assertTrue('html:not([data-rec-valid="1"]) .live-rec-only' in pub_html, "Missing fail-closed CSS rule")
        self.assertNotIn('data-rec-valid="1"', pub_html.split("<head>")[0], "Static <html> tag must not pre-set data-rec-valid=1")
        self.assertNotRegex(pub_html, r'id="js-elapsed-age"[^>]*>\s*방금 갱신')
        self.assertNotRegex(pub_html, r'class="[^"]*js-decision-short[^"]*"[^>]*>\s*보조 사용 가능')

        # Parse visible text outside <script>/<style> and outside .live-rec-only elements (simulating No-JS / expired CSS!)
        class _FailClosedVisibleTextParser(HTMLParser):
            def __init__(self) -> None:
                super().__init__()
                self.skip_depth = 0
                self.stack: list[tuple[str, bool]] = []
                self.visible_chunks: list[str] = []

            def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
                if tag in {"script", "style", "template"}:
                    self.skip_depth += 1
                    return
                void_tags = {"meta", "link", "img", "input", "br", "hr", "source", "area", "col", "param"}
                attr_map = dict(attrs)
                cls_tokens = set((attr_map.get("class") or "").split())
                is_hidden_rec = ("live-rec-only" in cls_tokens) or ("hidden" in attr_map)
                if tag not in void_tags:
                    parent_hidden = self.stack[-1][1] if self.stack else False
                    self.stack.append((tag, parent_hidden or is_hidden_rec))

            def handle_endtag(self, tag: str) -> None:
                if tag in {"script", "style", "template"}:
                    self.skip_depth = max(0, self.skip_depth - 1)
                    return
                for idx in range(len(self.stack) - 1, -1, -1):
                    if self.stack[idx][0] == tag:
                        del self.stack[idx:]
                        break

            def handle_data(self, data: str) -> None:
                if self.skip_depth > 0:
                    return
                if self.stack and self.stack[-1][1]:
                    return
                txt = data.strip()
                if txt:
                    self.visible_chunks.append(txt)

        parser = _FailClosedVisibleTextParser()
        parser.feed(pub_html)
        no_js_or_expired_visible_text = "\n".join(parser.visible_chunks)
        for leaked_phrase in (
            "권장 비중:",
            "비상 방어 비중:",
            "선별 매수 후보",
            "소규모 탐색 진입",
            "상대 우위, 분할 관심",
            "비중 확대 검토",
            "거래활력·추세 주도주",
            "저평가·수급 유입 포착",
        ):
            self.assertNotIn(
                leaked_phrase,
                no_js_or_expired_visible_text,
                f"Recommendation leaked when fail-closed/expired: {leaked_phrase}",
            )

        # 2) Missing timestamp in result must NOT fabricate datetime.now() in latest_data_stamp(result)
        empty_ts_analysis = {
            **sanitize_analysis_for_public(app.load_analysis()),
            "external_snapshot": {"generated_at": None, "items": []},
            "deep_research": {"generated_at": None, "items": []},
            "regulatory_snapshot": {"generated_at": None, "items": []},
            "daily_digest": {"summary": {"generated_at": None}, "items": []},
            "screener": {"generated_at": None, "items": []},
            "refresh_status": {"finished_at": None, "started_at": None},
        }
        stamp_missing = app.latest_data_stamp(empty_ts_analysis)
        self.assertEqual(stamp_missing["updated_at"], "")

        # ------------------------------------------------------------------
        # P0-2: Per-market actual trading-day fill (never holiday carry or
        # missing-open close fallback) + 3-sleeve cross-index rebalance fee
        # + HYG in weekly/daily series + zero "미래 참조 0%" claims
        # ------------------------------------------------------------------
        # Codex exact synthetic reproduction: Fri 99/100, Mon 101/102 (KR missing), Tue 112/115
        synth_bars: dict[str, dict[str, dict[str, float | None]]] = {
            k: {
                "2026-05-01": {"open": 99.0, "close": 100.0},   # Friday
                "2026-05-04": {"open": 101.0, "close": 102.0},  # Monday
                "2026-05-05": {"open": 112.0, "close": 115.0},  # Tuesday
            }
            for k in bte.SERIES_SPECS
        }
        del synth_bars["kospi"]["2026-05-04"]  # Korea closed on Monday!
        us_fill = bte.find_next_market_execution(synth_bars["sp500"], "2026-05-01")
        kr_fill = bte.find_next_market_execution(synth_bars["kospi"], "2026-05-01")
        self.assertIsNotNone(us_fill)
        self.assertIsNotNone(kr_fill)
        self.assertEqual((us_fill["date"], us_fill["price"]), ("2026-05-04", 101.0))
        self.assertEqual((kr_fill["date"], kr_fill["price"]), ("2026-05-05", 112.0))

        # Reverse holiday: US closed Monday, Korea open Monday
        rev_bars = json.loads(json.dumps(synth_bars))
        rev_bars["kospi"]["2026-05-04"] = {"open": 101.0, "close": 102.0}
        del rev_bars["sp500"]["2026-05-04"]
        self.assertEqual(bte.find_next_market_execution(rev_bars["kospi"], "2026-05-01")["price"], 101.0)
        self.assertEqual(bte.find_next_market_execution(rev_bars["sp500"], "2026-05-01")["price"], 112.0)

        # Multi-day holiday (Mon-Wed closed, Thu open 120.0) & Missing open (Mon open=None, close=102 -> fills Tue 112.0, never 102.0!)
        long_hol = {
            "2026-05-01": {"open": 99.0, "close": 100.0},
            "2026-05-07": {"open": 120.0, "close": 122.0},
        }
        self.assertEqual((bte.find_next_market_execution(long_hol, "2026-05-01")["date"], bte.find_next_market_execution(long_hol, "2026-05-01")["price"]), ("2026-05-07", 120.0))
        missing_open_bars = {
            "2026-05-01": {"open": 99.0, "close": 100.0},
            "2026-05-04": {"open": None, "close": 102.0},
            "2026-05-05": {"open": 112.0, "close": 115.0},
        }
        mo_fill = bte.find_next_market_execution(missing_open_bars, "2026-05-01")
        self.assertEqual((mo_fill["date"], mo_fill["price"]), ("2026-05-05", 112.0))
        # Series end: no tradable bar after 2026-05-05 -> None
        self.assertIsNone(bte.find_next_market_execution(missing_open_bars, "2026-05-05"))

        # 3-Sleeve Cross-Index Rebalance Cost: total equity stays 0.55 while S&P +10% & KOSPI -10%
        step1 = bte.simulate_three_sleeve_week(0.55, 0.10, -0.10, 0.0, 0.0015, None)
        # Initial entry from 100% cash buys 0.275 S&P + 0.275 KOSPI -> turnover 0.55
        self.assertAlmostEqual(step1["turnover"], 0.55, places=8)
        # After S&P +10% / KOSPI -10%, drifted weights are (0.3025, 0.2475), sum = 0.55, so rebalancing back to (0.275, 0.275) trades 0.055!
        step2 = bte.simulate_three_sleeve_week(0.55, 0.0, 0.0, 0.0, 0.0015, step1["next_drifted"])
        self.assertAlmostEqual(step2["turnover"], 0.055, places=8)
        self.assertAlmostEqual(step2["fee_drag"], 0.055 * 0.0015, places=10)

        # Wording & saved 6-series (including HYG + obs/exec dates) check
        for py_file in ("backtest_engine.py", "app.py"):
            self.assertNotIn("미래 참조 0%", (base_dir / py_file).read_text(encoding="utf-8"))
        bt_saved = bte.load_backtest_report()
        if bt_saved.get("weekly_series") and bt_saved.get("daily_series"):
            w_by_d = {r["d"]: r for r in bt_saved["weekly_series"]}
            d_by_d = {r["d"]: r for r in bt_saved["daily_series"]}
            overlap_ds = sorted(set(w_by_d.keys()) & set(d_by_d.keys()))
            self.assertGreater(len(overlap_ds), 50)
            for od in overlap_ds:
                for k6 in ("sp", "ks", "vix", "y10", "hyg", "fx"):
                    self.assertIn(k6, w_by_d[od])
                    self.assertIn(k6, d_by_d[od])
                    self.assertEqual(w_by_d[od][k6], d_by_d[od][k6])
                self.assertIn("obs_dates", w_by_d[od])

        # ------------------------------------------------------------------
        # P0-3 & P0-1 JS Runtime Checks (Calculators + Dynamic Expiry + Industry #5)
        # ------------------------------------------------------------------
        node_str = self._find_node_binary()
        if not node_str:
            print("[SKIP NOTICE] Node.js not found; skipping v16 JS runtime tests.", flush=True)
        else:
            js_v16_test = r"""
const fs = require('fs');
const src = fs.readFileSync('dashboard.js', 'utf8');

// 1) Test direct string-to-BigInt calculators (P0-3)
const calcStart = src.indexOf('// Calculators (Position Size');
const calcEnd = src.indexOf('["split-budget", "split-price"');
if (calcStart < 0 || calcEnd < 0) throw new Error('Calculator block markers missing');
const calcCode = src.slice(calcStart, calcEnd);
const els = {};
function mk(id, val='') { els[id] = { value: String(val), textContent: '', innerHTML: '', disabled: false, style: {}, title: '', addEventListener: () => {} }; }
['calc-account','calc-risk-pct','calc-entry','calc-stop','calc-fx','calc-max-weight','calc-currency','calc-qty','calc-position','calc-loss','calc-constraint',
 'split-budget','split-price','split-gap','split-mode','split-currency','split-fx','split-plan-body','split-plan-summary'].forEach(id => mk(id));
let document = { getElementById: (id) => els[id] || null, querySelectorAll: () => [] };
eval(calcCode);

// Setup Codex P0-3 baseline: account 10,000,000, risk 0.1%, maxWeight 15%, USD, fx 1000
els['calc-account'].value = '10,000,000';
els['calc-risk-pct'].value = '0.1';
els['calc-max-weight'].value = '15';
els['calc-currency'].value = 'USD';
els['calc-fx'].value = '1,000';

// Case A: 10.30 / 10.20 -> 100주
els['calc-entry'].value = '10.30'; els['calc-stop'].value = '10.20';
calculatePosition();
if (els['calc-qty'].textContent !== '100주') throw new Error('Case A failed: ' + els['calc-qty'].textContent);

// Case B: 10.304 / 10.196 -> 92주 (loss 9,936원 <= 10,000원, NEVER 100주!)
els['calc-entry'].value = '10.304'; els['calc-stop'].value = '10.196';
calculatePosition();
if (els['calc-qty'].textContent !== '92주') throw new Error('Case B failed (expected 92주): ' + els['calc-qty'].textContent);
if (els['calc-loss'].textContent !== '9,936원') throw new Error('Case B loss failed: ' + els['calc-loss'].textContent);

// Case B2: Excess decimals (>4 for USD, >0 for KRW) rejected explicitly
els['calc-entry'].value = '10.30456'; els['calc-stop'].value = '10.196';
calculatePosition();
if (els['calc-qty'].textContent !== '-') throw new Error('5-decimal USD not rejected: ' + els['calc-qty'].textContent);

// Case C: Malformed comma grouping '10,30' / '10,20' rejected with comma format error (never 1주!)
els['calc-entry'].value = '10,30'; els['calc-stop'].value = '10,20';
calculatePosition();
if (els['calc-qty'].textContent !== '-') throw new Error('Case C malformed comma not rejected: ' + els['calc-qty'].textContent);
if (!els['calc-constraint'].textContent.includes('쉼표')) throw new Error('Case C missing comma error message: ' + els['calc-constraint'].textContent);

// Case D: Valid 100주 followed immediately by fx = 0.00001 (and 0.0000) -> zero exception & all results cleared to '-'!
els['calc-entry'].value = '10.30'; els['calc-stop'].value = '10.20'; els['calc-fx'].value = '1000';
calculatePosition();
if (els['calc-qty'].textContent !== '100주') throw new Error('Pre-Case D setup failed');
els['calc-fx'].value = '0.00001';
calculatePosition();
if (els['calc-qty'].textContent !== '-' || els['calc-position'].textContent !== '-' || els['calc-loss'].textContent !== '-') {
  throw new Error('Case D fx=0.00001 left stale output: ' + els['calc-qty'].textContent);
}
els['calc-fx'].value = '0.0000';
calculatePosition();
if (els['calc-qty'].textContent !== '-' || els['calc-position'].textContent !== '-' || els['calc-loss'].textContent !== '-') {
  throw new Error('Case D fx=0.0000 left stale output: ' + els['calc-qty'].textContent);
}

// Case E: KRW decimal price rejected & Split-Buy pure BigInt check (zero 1e-7)
if (calcCode.includes('1e-7')) throw new Error('Split-buy still contains floating-point 1e-7 fudge');
els['calc-currency'].value = 'KRW'; els['calc-entry'].value = '80000.5'; els['calc-stop'].value = '75000';
calculatePosition();
if (els['calc-qty'].textContent !== '-') throw new Error('KRW fractional price not rejected');

els['split-budget'].value = '10,00;000'; els['split-price'].value = '100000'; els['split-gap'].value = '5'; els['split-currency'].value = 'KRW';
calculateSplitPlan();
if (els['split-plan-summary'].innerHTML.includes('104주')) throw new Error('Split plan accepted malformed input');
els['split-budget'].value = '10,000,000';
calculateSplitPlan();
if (!els['split-plan-summary'].innerHTML.includes('104주') || !els['split-plan-summary'].innerHTML.includes('130,000원')) {
  throw new Error('Split plan BigInt benchmark mismatch: ' + els['split-plan-summary'].innerHTML);
}

// 2) Test Recommendation Gate helper (84h boundary, missing, invalid, future, hold)
const gateMatch = src.match(/function evaluateRecommendationGateState\([\s\S]*?\n  \}/);
if (!gateMatch) throw new Error('evaluateRecommendationGateState not found in dashboard.js');
eval(gateMatch[0]);
const baseMs = Date.parse('2027-01-02T12:00:00+09:00');
const h84 = 84 * 3600 * 1000;
if (!evaluateRecommendationGateState('2027-01-02T12:00:00+09:00', true, baseMs + h84).valid) throw new Error('Exact 84h boundary should be valid');
if (evaluateRecommendationGateState('2027-01-02T12:00:00+09:00', true, baseMs + h84 + 1).valid) throw new Error('84h + 1ms must be expired');
if (evaluateRecommendationGateState('2027-01-02T12:00:00+09:00', true, Date.parse('2027-02-01T12:00:00+09:00')).valid) throw new Error('2027-02-01 (29d) must be expired');
if (evaluateRecommendationGateState('', true, baseMs).valid) throw new Error('Missing timestamp must fail closed');
if (evaluateRecommendationGateState('not-a-timestamp', true, baseMs).valid) throw new Error('Unparseable timestamp must fail closed');
if (evaluateRecommendationGateState('2027-01-02T13:00:00+09:00', true, baseMs).valid) throw new Error('Future timestamp must fail closed');
if (evaluateRecommendationGateState('2027-01-02T12:00:00+09:00', false, baseMs + 1000).valid) throw new Error('Server hold status must fail closed');

// 3) Test Comparison Table re-rendering when expired (>84h) vs valid (<=84h)
const cmpStart = src.indexOf('const MAX_REC_AGE_MS');
const cmpEnd = src.indexOf('function clearAllCompare');
const cmpCode = src.slice(cmpStart, cmpEnd);
let rootAttrs = { 'data-updated-at': '2027-01-02T12:00:00+09:00', 'data-decision-ready': '1' };
const cmpBox = { hidden: true };
const cmpWrap = { innerHTML: '' };
const chk1 = { checked: true, disabled: false, closest: () => ({ style: {} }), dataset: { stockJson: JSON.stringify({ ko_name: '삼성전자', ticker: '005930.KS', sector: '반도체/AI', score: '66.3', opinion: '선별 매수 후보', tone: 'positive', top_scen: '기본 (52%)', price: '176,500 KRW', ret1m: '+3.1%', ret1m_num: 3.1, band: '±7%', rev_yoy: '+18%', op_margin: '16%', per: '실적 14배', pbr: '1.2배', action: '소규모 탐색 진입' }) } };
const chk2 = { checked: true, disabled: false, closest: () => ({ style: {} }), dataset: { stockJson: JSON.stringify({ ko_name: '엔비디아', ticker: 'NVDA', sector: '반도체/AI', score: '61.8', opinion: '선별 매수 후보', tone: 'positive', top_scen: '기본 (55%)', price: '138.00 USD', ret1m: '+5.2%', ret1m_num: 5.2, band: '±9%', rev_yoy: '+62%', op_margin: '63%', per: 'Fwd 28배', pbr: '28.8배', action: '소규모 탐색 진입' }) } };
document = {
  documentElement: { getAttribute: (k) => rootAttrs[k] || '' },
  body: { dataset: {} },
  getElementById: (id) => (id === 'stock-compare-box' ? cmpBox : id === 'stock-compare-body' ? cmpWrap : null),
  querySelectorAll: (sel) => (sel === '.compare-check' ? [chk1, chk2] : []),
};
const origNow = Date.now;
try {
  Date.now = () => Date.parse('2027-01-02T14:00:00+09:00');
  eval(cmpCode);
  renderComparisonTable();
  if (!cmpWrap.innerHTML.includes('선별 매수 후보') || !cmpWrap.innerHTML.includes('소규모 탐색 진입')) {
    throw new Error('Fresh comparison table failed to show valid opinions');
  }
  // Simulate clock advancing to 2027-02-01 12:00 KST (29 days elapsed > 84h)
  Date.now = () => Date.parse('2027-02-01T12:00:00+09:00');
  renderComparisonTable();
  if (cmpWrap.innerHTML.includes('선별 매수 후보') || cmpWrap.innerHTML.includes('소규모 탐색 진입')) {
    throw new Error('Expired comparison table leaked recommendations: ' + cmpWrap.innerHTML);
  }
  if (!cmpWrap.innerHTML.includes('판단 보류')) {
    throw new Error('Expired comparison table missing 판단 보류');
  }
} finally {
  Date.now = origNow;
}

// 4) Test industry.js #5 scenario cash_guide gating at 2027-02-01 12:00 KST
const indSrc = fs.readFileSync('industry.js', 'utf8');
if (!indSrc.includes('isIndustryRecValid')) throw new Error('isIndustryRecValid missing in industry.js');
const indFnMatch = indSrc.match(/function isIndustryRecValid\([\s\S]*?\n\}/);
eval(indFnMatch[0]);
if (isIndustryRecValid({ updatedAt: '2027-01-02T12:00:00+09:00', decisionReady: true }, Date.parse('2027-02-01T12:00:00+09:00'))) {
  throw new Error('industry.js failed to expire at 2027-02-01');
}
if (isIndustryRecValid({ updatedAt: '', decisionReady: true }, baseMs)) {
  throw new Error('industry.js failed to block missing updatedAt');
}
const briefStart = indSrc.indexOf('function isIndustryRecValid');
const briefEnd = indSrc.indexOf('const linked =');
const briefHelpers = `
let snapshot = {
  updatedAt: '2027-01-02T12:00:00+09:00',
  collected: '2027-01-02T12:00:00+09:00',
  decisionReady: true,
  market: [{ name: '미국 10년물 금리', value: 4.55, unit: '%', date: '2026-12-31', signal: '경계', source: 'FRED', source_url: 'https://fred.stlouisfed.org' }],
  forecastHeadline: { title: '시나리오 점검', meaning: '거시 흐름 요약' },
  topScenarios: [{ probability: 25.0, name: '단기 숨고르기', cash_guide: '권장 비중: 주식 50~55% · 현금 45~50%' }],
  calendar: [],
};
let historyRows = [];
let days = {};
const escapeText = v => String(v ?? '');
const link = (u, l) => String(l ?? '');
const dateLabel = d => d;
const news = () => '';
const matches = () => [];
` + indSrc.slice(briefStart, briefEnd);
try {
  Date.now = () => Date.parse('2027-02-01T12:00:00+09:00');
  let outHtml = '';
  eval(briefHelpers + '\noutHtml = briefing();');
  if (outHtml.includes('권장 비중: 주식 50~55%')) {
    throw new Error('industry.js #5 leaked cash_guide after 84h expiry!');
  }
  if (!outHtml.includes('판단 보류')) {
    throw new Error('industry.js #5 missing 판단 보류 notice');
  }
} finally {
  Date.now = origNow;
}
console.log('V16_JS_OK');
"""
            js_out = subprocess.check_output(
                [node_str, "-e", js_v16_test],
                cwd=str(base_dir),
                text=True,
                encoding="utf-8",
            ).strip()
            self.assertEqual(js_out, "V16_JS_OK")

        # ------------------------------------------------------------------
        # P1-1: Explicit public allowlist + atomic two-file docs/ export
        # ------------------------------------------------------------------
        leaked_input = {
            **app.load_analysis(),
            "unexpected_private_top_key": "SECRET_TOP_LEVEL_TOKEN_111",
            "research_desk": {
                **dict(app.load_analysis().get("research_desk") or {}),
                "unexpected_private_desk_key": "SECRET_DESK_TOKEN_222",
            },
            "history": [
                {
                    "date": "2027-01-02",
                    "market_score": 48.6,
                    "portfolio_value": 99999999.0,
                    "unexpected_private_hist_key": "SECRET_HIST_TOKEN_333",
                }
            ],
        }
        sanitized = sanitize_analysis_for_public(leaked_input)
        self.assertNotIn("unexpected_private_top_key", sanitized)
        self.assertNotIn("unexpected_private_desk_key", sanitized["research_desk"])
        self.assertNotIn("unexpected_private_hist_key", sanitized["history"][0])
        self.assertEqual(sanitized["history"][0]["portfolio_value"], 0.0)

        # Atomic export: if industry.html fails leak check, docs/index.html must NOT be overwritten!
        with tempfile.TemporaryDirectory() as tmp_docs_str:
            tmp_docs = Path(tmp_docs_str) / "docs"
            tmp_exports = Path(tmp_docs_str) / "exports"
            tmp_docs.mkdir(parents=True)
            sentinel_html = "<!-- ORIGINAL_SAFE_INDEX -->"
            (tmp_docs / "index.html").write_text(sentinel_html, encoding="utf-8")
            poisoned_industry = {**app.industry_data(public_cloud=True), "collected": "POISON_TOKEN_987654"}
            with (
                patch.object(mex, "DOCS_DIR", tmp_docs),
                patch.object(mex, "EXPORT_DIR", tmp_exports),
                patch.object(mex, "MOBILE_SINGLE_FILE", tmp_exports / "mobile_dashboard.html"),
                patch.object(app, "industry_data", return_value=poisoned_industry),
                patch.object(mex, "_collect_private_canary_strings", return_value=["POISON_TOKEN_987654"]),
            ):
                with self.assertRaises(RuntimeError):
                    mex.export_mobile_bundle()
            self.assertEqual((tmp_docs / "index.html").read_text(encoding="utf-8"), sentinel_html)

        # cloud_github_upload.ps1 must NOT use `git add -A` and cloud_sync must block any .xlsx / reports/
        ps1_src = (base_dir / "cloud_github_upload.ps1").read_text(encoding="utf-8")
        self.assertNotIn("git add -A", ps1_src)
        self.assertTrue(bool(csync.validate_public_bundle_safety(["investment_direction_report.xlsx"])))
        self.assertTrue(bool(csync.validate_public_bundle_safety(["reports/weekly_report_20270101.html"])))

        # ------------------------------------------------------------------
        # P1-2: FRED Net Liquidity strict WDTGAL series & Wednesday date match
        # ------------------------------------------------------------------
        # 1) When WDTGAL fails, must NOT silently score WTREGEN under US Net Liquidity 4W
        def _mock_fred_no_wdtgal(series_id: str, api_key: str, limit: int = 40):
            if series_id == "WDTGAL":
                raise RuntimeError("WDTGAL HTTP 500")
            return [
                {"date": "2026-12-30", "value": 6800000.0 if series_id == "WALCL" else 700000.0},
                {"date": "2026-12-02", "value": 6780000.0 if series_id == "WALCL" else 710000.0},
            ]

        with patch.object(dconn, "fred_history", side_effect=_mock_fred_no_wdtgal):
            withheld_item = dconn._fred_net_liquidity("dummy-key")
            self.assertIsNone(withheld_item["score"])
            self.assertEqual(withheld_item["data_status"], "보류")

        # 2) When WALCL (2026-12-30) and WDTGAL (2026-12-23) are 7 days apart with no common Wednesday pair, score is withheld
        def _mock_fred_mismatched_dates(series_id: str, api_key: str, limit: int = 40):
            if series_id == "WALCL":
                return [{"date": "2026-12-30", "value": 6850000.0}, {"date": "2026-12-02", "value": 6810000.0}]
            if series_id == "WDTGAL":
                return [{"date": "2026-12-24", "value": 810000.0}, {"date": "2026-11-26", "value": 800000.0}]
            return [{"date": "2026-12-30", "value": 100.0}, {"date": "2026-12-02", "value": 110.0}]

        with patch.object(dconn, "fred_history", side_effect=_mock_fred_mismatched_dates):
            mismatch_item = dconn._fred_net_liquidity("dummy-key")
            self.assertIsNone(mismatch_item["score"])
            self.assertEqual(mismatch_item["data_status"], "보류")
            ann_liq = annotate_market_regime({"liquidity": [{**mismatch_item, "last_updated": "2026-12-30"}]})
            self.assertFalse(ann_liq["liquidity"][0]["usable"])

        # ------------------------------------------------------------------
        # P1-3: Mobile Tab 1 jump links (#risk-radar, #turning-points) & pinch-zoom CSS
        # ------------------------------------------------------------------
        self.assertIn('data-jump-id="risk-radar"', pub_html)
        self.assertIn('data-jump-id="turning-points"', pub_html)
        self.assertIn('id="turning-points"', pub_html)
        for css_name in ("dashboard.css", "industry.css"):
            css_txt = (base_dir / css_name).read_text(encoding="utf-8")
            self.assertIn("touch-action: pan-y pinch-zoom;", css_txt)
            self.assertNotIn("touch-action: pan-y;", css_txt)

        # ------------------------------------------------------------------
        # P1-4: News cluster per-article membership invariant across seeds 1..12 & input shuffles
        # ------------------------------------------------------------------
        seed_check_script = (
            "import json, os, random, news_synthesizer as ns\n"
            "items = json.loads(open('data/daily_digest.json', encoding='utf-8').read()).get('items', []) if os.path.exists('data/daily_digest.json') else []\n"
            "items = list(items[:160])\n"
            "if int(os.environ.get('SHUFFLE_SEED', '0')) > 0:\n"
            "    rng = random.Random(int(os.environ['SHUFFLE_SEED']))\n"
            "    rng.shuffle(items)\n"
            "clusters = ns._cluster_articles(items)\n"
            "membership = {}\n"
            "for cl in clusters:\n"
            "    lead_k = f\"{ns._clean(cl['lead'].get('title'))}|{cl['lead'].get('url','')}\"\n"
            "    for art in cl['articles']:\n"
            "        art_k = f\"{ns._clean(art.get('title'))}|{art.get('url','')}|{art.get('published','')}|{art.get('source','')}\"\n"
            "        membership[art_k] = lead_k\n"
            "print(json.dumps(dict(sorted(membership.items())), ensure_ascii=False))\n"
        )
        baseline_membership = None
        for h_seed in range(1, 13):
            shuf_seed = (h_seed * 7) if h_seed % 2 == 0 else 0
            child_env = {
                **os.environ,
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONHASHSEED": str(h_seed),
                "SHUFFLE_SEED": str(shuf_seed),
            }
            out_json = subprocess.check_output(
                [sys.executable, "-X", "utf8", "-c", seed_check_script],
                cwd=str(base_dir),
                env=child_env,
                text=True,
                encoding="utf-8",
            ).strip()
            if baseline_membership is None:
                baseline_membership = out_json
            else:
                self.assertEqual(out_json, baseline_membership, f"Cluster membership drifted at seed={h_seed}, shuffle={shuf_seed}")

    def test_v17_priority1_strict_decision_modes_and_zero_action_leak_all_views(self) -> None:
        import json
        import subprocess
        from datetime import datetime, timedelta
        from html.parser import HTMLParser
        from pathlib import Path
        from investment_engine import sanitize_analysis_for_public

        base_dir = Path(__file__).resolve().parent

        # 1) Screener-only fresh timestamp or failed refresh `started_at` must NOT extend decision validity when macro is >84h old
        now_dt = datetime.now().astimezone()
        old_macro_iso = (now_dt - timedelta(hours=90)).isoformat(timespec="seconds")
        fresh_now_iso = now_dt.isoformat(timespec="seconds")
        stale_core_analysis = {
            **sanitize_analysis_for_public(app.load_analysis()),
            "external_snapshot": {"generated_at": old_macro_iso, "live_item_count": 20, "items": []},
            "daily_digest": {"summary": {"generated_at": fresh_now_iso, "usable_item_count": 40}, "items": []},
            "deep_research": {"generated_at": fresh_now_iso, "items": [{"ticker": "MSFT", "price": 450}]},
            "regulatory_snapshot": {"generated_at": fresh_now_iso, "items": [{"ticker": "MSFT", "revenue": 100}]},
            "screener": {"generated_at": fresh_now_iso, "items": []},
            "refresh_status": {"status": "실패", "started_at": fresh_now_iso, "finished_at": None},
        }
        stamp_info = app.latest_data_stamp(stale_core_analysis)
        self.assertFalse(stamp_info.get("decision_valid", True), "90h-old macro snapshot must invalidate decision even if screener/started_at is fresh")

        # 2) Unevaluated / unknown / missing decision_center status must fail closed (never allowed just because '보류' is absent)
        for bad_status in ("미평가", "", "알 수 없음"):
            unk_analysis = {
                **sanitize_analysis_for_public(app.load_analysis()),
                "decision_center": {"status": bad_status, "quality_score": 85.0},
            }
            unk_html = app.render_dashboard(result=unk_analysis, mobile_standalone=True, public_cloud=True)
            self.assertIn('data-decision-ready="0"', unk_html.split("<head>")[0], f"Status {bad_status!r} must set data-decision-ready=0")

        # 3) Visible text scan across Outlook/Stocks/News when fail-closed (No-JS or expired): zero behavioral directives
        pub_html = app.render_dashboard(mobile_standalone=True, industry_href="industry.html", pwa_relative=True, public_cloud=True)

        class _TabVisibleParser(HTMLParser):
            def __init__(self) -> None:
                super().__init__()
                self.skip_depth = 0
                self.stack: list[tuple[str, bool, str]] = []
                self.chunks: list[str] = []

            def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
                if tag in {"script", "style", "template", "dialog"}:
                    self.skip_depth += 1
                    return
                void_tags = {"meta", "link", "img", "input", "br", "hr", "source", "area", "col", "param"}
                amap = dict(attrs)
                cls = set((amap.get("class") or "").split())
                el_id = amap.get("id") or ""
                # Skip manual calculator/checklist tab-action tool definitions; inspect header + outlook + stocks + news
                hidden = ("live-rec-only" in cls) or ("hidden" in amap) or (el_id == "tab-action")
                if tag not in void_tags:
                    p_hid = self.stack[-1][1] if self.stack else False
                    self.stack.append((tag, p_hid or hidden, el_id))

            def handle_endtag(self, tag: str) -> None:
                if tag in {"script", "style", "template", "dialog"}:
                    self.skip_depth = max(0, self.skip_depth - 1)
                    return
                for idx in range(len(self.stack) - 1, -1, -1):
                    if self.stack[idx][0] == tag:
                        del self.stack[idx:]
                        break

            def handle_data(self, data: str) -> None:
                if self.skip_depth > 0 or (self.stack and self.stack[-1][1]):
                    return
                t = data.strip()
                if t:
                    self.chunks.append(t)

        vp = _TabVisibleParser()
        vp.feed(pub_html)
        visible_txt = "\n".join(vp.chunks)
        for banned_action in (
            "중립, 분할 진입",
            "위험자산 우호, 선별 접근",
            "진입 속도를 조절하세요",
            "목표 현금 비중을 지키며",
            "성급한 물타기를 자제하세요",
            "분할 접근하세요",
            "분할매수 유리",
            "권장 비중:",
            "선별 매수 후보",
            "소규모 탐색 진입",
        ):
            self.assertNotIn(banned_action, visible_txt, f"Behavioral phrase leaked in fail-closed/expired view: {banned_action}")

        # 4) industry.js must reject missing/null decisionReady AND empty updatedAt even when collected is fresh!
        node_str = self._find_node_binary()
        if node_str:
            js_check = r"""
const fs = require('fs');
const indSrc = fs.readFileSync('industry.js', 'utf8');
const fnMatch = indSrc.match(/function isIndustryRecValid\([\s\S]*?\n\}/);
if (!fnMatch) throw new Error('isIndustryRecValid missing');
eval(fnMatch[0]);
const now = Date.parse('2027-01-02T14:00:00+09:00');
const freshIso = '2027-01-02T12:00:00+09:00';
if (isIndustryRecValid({ updatedAt: freshIso, collected: freshIso }, now)) {
  throw new Error('Missing decisionReady was allowed!');
}
if (isIndustryRecValid({ decisionReady: null, updatedAt: freshIso, collected: freshIso }, now)) {
  throw new Error('Null decisionReady was allowed!');
}
if (isIndustryRecValid({ decisionReady: true, decisionMode: 'full', updatedAt: '', collected: freshIso }, now)) {
  throw new Error('Empty updatedAt fell back to collected!');
}
if (!isIndustryRecValid({ decisionReady: true, decisionMode: 'full', updatedAt: freshIso, expiresAt: '2027-01-06T00:00:00+09:00' }, now)) {
  throw new Error('Valid full decision state rejected!');
}
console.log('IND_GATE_OK');
"""
            out = subprocess.check_output([node_str, "-e", js_check], cwd=str(base_dir), text=True, encoding="utf-8").strip()
            self.assertEqual(out, "IND_GATE_OK")

    def test_v17_priority2_net_liquidity_and_tga_exact_28d_wednesday_and_holiday_rrp(self) -> None:
        from unittest.mock import patch
        import data_connectors as dconn

        # 1) 21-day (2026-12-09) and 35-day (2026-11-25) without exact 28-day (2026-12-02) MUST be withheld ('보류')
        for wrong_prior in ("2026-12-09", "2026-11-25"):
            def _mock_span(series_id: str, api_key: str, limit: int = 40, wp: str = wrong_prior):
                return [
                    {"date": "2026-12-30", "value": 6800000.0 if series_id != "RRPONTSYD" else 100.0},
                    {"date": wp, "value": 6750000.0 if series_id != "RRPONTSYD" else 120.0},
                ]
            with patch.object(dconn, "fred_history", side_effect=_mock_span):
                liq = dconn._fred_net_liquidity("dummy")
                self.assertIsNone(liq["score"], f"Span {wrong_prior} should be withheld in Net Liquidity")
                self.assertEqual(liq["data_status"], "보류")
                tga_items = dconn._fred_tga_items("dummy")
                tga_chg = next(it for it in tga_items if it["name"] == "Treasury Cash 20D Change")
                self.assertIsNone(tga_chg["score"], f"Span {wrong_prior} should be withheld in TGA 4W Change")

        # 2) All-Tuesday dates (2026-12-29 & 2026-12-01, exact 28d apart but Tuesdays!) MUST be withheld
        def _mock_tuesdays(series_id: str, api_key: str, limit: int = 40):
            return [
                {"date": "2026-12-29", "value": 6800000.0 if series_id != "RRPONTSYD" else 100.0},
                {"date": "2026-12-01", "value": 6750000.0 if series_id != "RRPONTSYD" else 120.0},
            ]
        with patch.object(dconn, "fred_history", side_effect=_mock_tuesdays):
            tue_liq = dconn._fred_net_liquidity("dummy")
            self.assertIsNone(tue_liq["score"], "Non-Wednesday series must be withheld")
            self.assertEqual(tue_liq["data_status"], "보류")

        # 3) 1-day-prior RRP (2026-12-29) on a NORMAL non-holiday Wednesday (2026-12-30) MUST be withheld!
        def _mock_non_holiday_rrp_lag(series_id: str, api_key: str, limit: int = 40):
            if series_id == "RRPONTSYD":
                return [{"date": "2026-12-29", "value": 100.0}, {"date": "2026-12-02", "value": 110.0}]
            return [{"date": "2026-12-30", "value": 6800000.0}, {"date": "2026-12-02", "value": 6750000.0}]
        with patch.object(dconn, "fred_history", side_effect=_mock_non_holiday_rrp_lag):
            nh_liq = dconn._fred_net_liquidity("dummy")
            self.assertIsNone(nh_liq["score"], "1-day RRP lag on non-holiday Wednesday 2026-12-30 must be withheld")

        # 4) 1-day-prior RRP (2024-12-24) on a CONFIRMED US Federal Holiday Wednesday (Christmas 2024-12-25, prior 2024-11-27) IS allowed!
        def _mock_christmas_wednesday(series_id: str, api_key: str, limit: int = 40):
            if series_id == "RRPONTSYD":
                return [{"date": "2024-12-24", "value": 100.0}, {"date": "2024-11-27", "value": 110.0}]
            return [{"date": "2024-12-25", "value": 6800000.0}, {"date": "2024-11-27", "value": 6750000.0}]
        with patch.object(dconn, "fred_history", side_effect=_mock_christmas_wednesday):
            hol_liq = dconn._fred_net_liquidity("dummy")
            self.assertIsNotNone(hol_liq["score"], "Confirmed Christmas Wednesday holiday RRP Tuesday close should pass")
            self.assertIn("prior_components_dates", hol_liq)
            self.assertEqual(len(hol_liq["components_dates"]) + len(hol_liq["prior_components_dates"]), 6)

        # 5) Fallback to previous complete Wednesday when latest WALCL Wednesday lacks WDTGAL marks is_prior_complete_week=True
        def _mock_prior_complete_week(series_id: str, api_key: str, limit: int = 40):
            if series_id == "WALCL":
                return [
                    {"date": "2026-12-30", "value": 6820000.0},
                    {"date": "2026-12-23", "value": 6800000.0},
                    {"date": "2026-11-25", "value": 6750000.0},
                ]
            return [
                {"date": "2026-12-23", "value": 800000.0 if series_id == "WDTGAL" else 100.0},
                {"date": "2026-11-25", "value": 790000.0 if series_id == "WDTGAL" else 110.0},
            ]
        with patch.object(dconn, "fred_history", side_effect=_mock_prior_complete_week):
            fb_liq = dconn._fred_net_liquidity("dummy")
            self.assertIsNotNone(fb_liq["score"])
            self.assertTrue(fb_liq.get("is_prior_complete_week"))
            self.assertEqual(fb_liq.get("data_status"), "직전 완결주")

    def test_v17_priority3_temp_chart_preserves_zero_and_excludes_missing(self) -> None:
        import subprocess
        from pathlib import Path
        from investment_engine import DirectionResult, sanitize_analysis_for_public

        base_dir = Path(__file__).resolve().parent
        base = sanitize_analysis_for_public(app.load_analysis())

        # 1) Server-side Python: all-0 scores must render 0.0점 (NEVER 50.0점), and all-None must render '미산출'
        zero_analysis = {
            **base,
            "market": DirectionResult("방어적 대응", 0.0, "극단 경색", 90.0, 90.0, 20, 22),
            "history": [{"date": "2027-01-01", "market_score": 0.0}, {"date": "2027-01-02", "market_score": 0.0}],
            "backtest": {
                "status": "검증 완료",
                "buckets": [],
                "daily_series": [{"d": f"2026-12-{d:02d}", "s": 0.0, "sp": 5900.0, "ks": 2400.0} for d in range(1, 25)],
                "weekly_series": [{"d": f"2026-11-{d:02d}", "s": 0.0, "sp": 5900.0, "ks": 2400.0} for d in (6, 13, 20, 27)],
            },
        }
        zero_sec = app.render_temp_trend_section(zero_analysis)
        self.assertIn("0.0점 ~ 0.0점", zero_sec)
        self.assertIn("10년 평균 0.0점", zero_sec)
        self.assertNotIn("50.0점 ~ 50.0점", zero_sec)

        empty_analysis = {
            **base,
            "market": DirectionResult("판단 보류", None, "수집 전", 0.0, 0.0, 0, 22),  # type: ignore[arg-type]
            "history": [],
            "backtest": {
                "status": "아직 검증 전",
                "buckets": [],
                "daily_series": [{"d": "2026-12-29", "s": None}, {"d": "2026-12-30", "s": None}],
                "weekly_series": [],
            },
        }
        empty_sec = app.render_temp_trend_section(empty_analysis)
        self.assertIn("미산출", empty_sec)

        # 2) Client-side JS: all-0 points -> 0.0점; mixed [0, null, 20] -> avg 10.0점; all-null -> '미산출'
        node_str = self._find_node_binary()
        if node_str:
            js_chart_test = r"""
const fs = require('fs');
const src = fs.readFileSync('dashboard.js', 'utf8');
const start = src.indexOf('function initMarketTempChart()');
const end = src.indexOf('initMarketTempChart();') + 'initMarketTempChart();'.length;
const chartCode = src.slice(start, end);

function runWithPayload(payloadObj) {
  const els = {
    'market-temp-json': { textContent: JSON.stringify(payloadObj) },
    'temp-chart-stage': { innerHTML: '' },
    'temp-chart-inspector': { innerHTML: '', textContent: '' },
    'temp-range-kpi-title': { textContent: '' },
    'temp-range-kpi-val': { textContent: '' },
    'temp-range-kpi-sub': { innerHTML: '', textContent: '' },
    'temp-zone-kpi-title': { textContent: '' },
    'temp-zone-mini-bar': { innerHTML: '' },
    'temp-zone-kpi-sub': { textContent: '' },
    'temp-overlay-legend': { hidden: false, innerHTML: '' },
  };
  const document = {
    getElementById: (id) => els[id] || null,
    querySelectorAll: () => [],
  };
  eval(chartCode);
  return els;
}

// All-zero test
const zEls = runWithPayload({
  daily: [{ d: '2026-12-29', s: 0, sp: 5900 }, { d: '2026-12-30', s: 0, sp: 5910 }, { d: '2026-12-31', s: 0, sp: 5920 }],
  weekly: [{ d: '2026-12-18', s: 0, sp: 5900 }, { d: '2026-12-25', s: 0, sp: 5920 }],
  milestones: [],
});
if (zEls['temp-range-kpi-val'].textContent !== '0.0점 ~ 0.0점') {
  throw new Error('JS zero range converted to 50: ' + zEls['temp-range-kpi-val'].textContent);
}
if (!zEls['temp-range-kpi-sub'].innerHTML.includes('0.0점') || zEls['temp-range-kpi-sub'].innerHTML.includes('50.0점')) {
  throw new Error('JS zero avg converted to 50: ' + zEls['temp-range-kpi-sub'].innerHTML);
}
if (!zEls['temp-chart-inspector'].innerHTML.includes('0.0점')) {
  throw new Error('JS zero inspector converted to 50: ' + zEls['temp-chart-inspector'].innerHTML);
}

// Mixed [0, null, 20] -> null excluded, avg = 10.0, range = 0.0 ~ 20.0
const mEls = runWithPayload({
  daily: [{ d: '2026-12-29', s: 0, sp: 5900 }, { d: '2026-12-30', s: null, sp: 5910 }, { d: '2026-12-31', s: 20, sp: 5920 }],
  weekly: [],
  milestones: [],
});
if (mEls['temp-range-kpi-val'].textContent !== '0.0점 ~ 20.0점') {
  throw new Error('JS mixed range wrong: ' + mEls['temp-range-kpi-val'].textContent);
}
if (!mEls['temp-range-kpi-sub'].innerHTML.includes('10.0점')) {
  throw new Error('JS mixed avg did not exclude null: ' + mEls['temp-range-kpi-sub'].innerHTML);
}

// All-null -> 미산출
const nEls = runWithPayload({
  daily: [{ d: '2026-12-29', s: null }, { d: '2026-12-30', s: undefined }, { d: '2026-12-31', s: '' }],
  weekly: [],
  milestones: [],
});
if (!nEls['temp-range-kpi-val'].textContent.includes('미산출')) {
  throw new Error('JS all-null did not show 미산출: ' + nEls['temp-range-kpi-val'].textContent);
}
console.log('CHART_ZERO_OK');
"""
            out = subprocess.check_output([node_str, "-e", js_chart_test], cwd=str(base_dir), text=True, encoding="utf-8").strip()
            self.assertEqual(out, "CHART_ZERO_OK")

    def test_v17_priority4_atomic_export_mid_swap_rollback_and_strict_allowlist_staging(self) -> None:
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import cloud_sync as csync
        import mobile_exporter as mex

        # 1) Inject failure on 2nd file swap -> ALL files in docs/ must roll back to OLD set & cloud_sync must block!
        with tempfile.TemporaryDirectory() as tmp_root_str:
            tmp_root = Path(tmp_root_str)
            tmp_docs = tmp_root / "docs"
            tmp_exports = tmp_root / "exports"
            tmp_docs.mkdir(parents=True)
            (tmp_docs / "index.html").write_text("OLD_INDEX_V15", encoding="utf-8")
            (tmp_docs / "industry.html").write_text("OLD_INDUSTRY_V15", encoding="utf-8")
            (tmp_docs / "version.json").write_text('{"version":"OLD_V15"}', encoding="utf-8")

            call_counter = {"n": 0}
            real_swap = getattr(mex, "_replace_staged_file", None)

            def _fail_on_second_swap(src: Path, dst: Path) -> None:
                call_counter["n"] += 1
                if call_counter["n"] == 2:
                    raise OSError("Simulated mid-swap disk failure on 2nd file")
                src.replace(dst)

            with (
                patch.object(mex, "DOCS_DIR", tmp_docs),
                patch.object(mex, "EXPORT_DIR", tmp_exports),
                patch.object(mex, "MOBILE_SINGLE_FILE", tmp_exports / "mobile_dashboard.html"),
                patch.object(mex, "_replace_staged_file", side_effect=_fail_on_second_swap, create=True),
            ):
                with self.assertRaises((OSError, RuntimeError)):
                    mex.export_mobile_bundle()

            self.assertEqual((tmp_docs / "index.html").read_text(encoding="utf-8"), "OLD_INDEX_V15")
            self.assertEqual((tmp_docs / "industry.html").read_text(encoding="utf-8"), "OLD_INDUSTRY_V15")
            self.assertEqual((tmp_docs / "version.json").read_text(encoding="utf-8"), '{"version":"OLD_V15"}')

        # 2) Strict allowlist: unapproved path `local-notes.md` MUST be rejected by validate_public_bundle_safety
        notes_violations = csync.validate_public_bundle_safety(["local-notes.md"])
        self.assertTrue(bool(notes_violations), "Unapproved local-notes.md must be flagged as violation")

        # 3) sync_public_pwa_to_cloud must abort WITHOUT altering staging if unapproved files are already staged in Git index
        def _fake_git(git_bin: str, args: list[str], timeout: int = 45):
            class _Res:
                def __init__(self, rc: int = 0, out: str = "") -> None:
                    self.returncode = rc
                    self.stdout = out
                    self.stderr = ""
            if args[:2] == ["remote", "get-url"]:
                return _Res(0, "https://github.com/example/repo.git\n")
            if args[:3] == ["diff", "--cached", "--name-only"]:
                return _Res(0, "local-notes.md\n")
            if args[0] in {"add", "commit", "reset", "push"}:
                raise AssertionError(f"git {args[0]} must NOT run when pre-existing unapproved file is staged!")
            return _Res(0, "")

        with tempfile.TemporaryDirectory() as tmp_status_dir:
            with (
                patch.object(csync, "_run_git", side_effect=_fake_git),
                patch.object(csync, "CLOUD_SYNC_STATUS_PATH", Path(tmp_status_dir) / "status.json"),
                patch.dict("os.environ", {"GITHUB_ACTIONS": "false"}),
            ):
                res = csync.sync_public_pwa_to_cloud("unit-test")
                self.assertFalse(res["pushed"])
                self.assertIn("차단", res["status"])

        # 4) cloud_github_upload.ps1 must NOT use wildcard `*.md` staging
        ps1_txt = (Path(__file__).resolve().parent / "cloud_github_upload.ps1").read_text(encoding="utf-8")
        self.assertNotIn('"*.md"', ps1_txt)

    def test_v17_priority5_calculators_currency_switch_gap_precision_and_backtest_honesty(self) -> None:
        import subprocess
        from pathlib import Path
        import backtest_engine as bte

        base_dir = Path(__file__).resolve().parent
        pub_html = app.render_dashboard(mobile_standalone=True, public_cloud=True)

        # 1) Backtest & Action Table honesty checks
        self.assertNotIn("눌림목 시 분할매수 승률이 가장 높은 구간", pub_html)
        self.assertNotIn("방어 성공", pub_html)
        self.assertIn("방어 비중", pub_html)
        self.assertIn("신호 관측 기간", pub_html)
        self.assertIn("실제 시가 체결 기간", pub_html)
        self.assertIn("고정 주식 55%", pub_html)

        bt_src = (base_dir / "backtest_engine.py").read_text(encoding="utf-8")
        self.assertNotIn("방어 성공", bt_src)

        # 2) JS Calculators: Split-Buy 4-decimal USD (10.3041), currency switch clears stale price (75000 KRW -> USD), and 1.25% gap shown without -1.3% rounding distortion
        node_str = self._find_node_binary()
        if node_str:
            js_p5 = r"""
const fs = require('fs');
const src = fs.readFileSync('dashboard.js', 'utf8');
const calcStart = src.indexOf('// Calculators (Position Size');
const calcEnd = src.indexOf('async function runPanelAction');
const calcCode = src.slice(calcStart, calcEnd);

const listeners = {};
const els = {};
function mk(id, val='') {
  listeners[id] = {};
  els[id] = {
    value: String(val), textContent: '', innerHTML: '', placeholder: '', disabled: false, style: {}, title: '',
    addEventListener: (ev, fn) => { (listeners[id][ev] = listeners[id][ev] || []).push(fn); }
  };
}
['calc-account','calc-risk-pct','calc-entry','calc-stop','calc-fx','calc-max-weight','calc-currency','calc-qty','calc-position','calc-loss','calc-constraint',
 'split-budget','split-price','split-gap','split-mode','split-currency','split-fx','split-plan-body','split-plan-summary'].forEach(id => mk(id));
els['split-budget'].value = '3000000'; els['split-price'].value = '75000'; els['split-gap'].value = '5';
els['split-mode'].value = 'equal'; els['split-currency'].value = 'KRW'; els['split-fx'].value = '1400';
els['calc-account'].value = '10000000'; els['calc-risk-pct'].value = '0.5'; els['calc-max-weight'].value = '15';
els['calc-currency'].value = 'KRW'; els['calc-fx'].value = '1400'; els['calc-entry'].value = '75000'; els['calc-stop'].value = '70000';

const document = { getElementById: (id) => els[id] || null, querySelectorAll: () => [] };
eval(calcCode);

// A) Switching split-currency from KRW (75000) to USD must clear split-price instead of treating 75000 as $75,000!
els['split-currency'].value = 'USD';
(listeners['split-currency']['change'] || []).forEach(fn => fn());
if (els['split-price'].value !== '') {
  throw new Error('Currency switch KRW->USD did not clear split-price: ' + els['split-price'].value);
}
if (els['split-plan-body'].innerHTML.includes('75,000')) {
  throw new Error('75,000 KRW was treated as $75,000 after USD switch!');
}

// B) Split-Buy accepts 4-decimal USD price 10.3041 (unified with Position calculator!)
els['split-price'].value = '10.3041'; els['split-gap'].value = '5';
calculateSplitPlan();
if (!els['split-plan-summary'].innerHTML.includes('주')) {
  throw new Error('Split-Buy rejected 4-decimal USD 10.3041: ' + els['split-plan-summary'].textContent);
}

// C) 1.25% gap shows configured -1.25% AND actual post-rounding drop % separately (never -1.3% distortion!)
els['split-currency'].value = 'KRW';
(listeners['split-currency']['change'] || []).forEach(fn => fn());
els['split-price'].value = '1000'; els['split-gap'].value = '1.25';
calculateSplitPlan();
if (!els['split-plan-body'].innerHTML.includes('1.25%')) {
  throw new Error('Configured 1.25% gap missing or rounded to 1.3%: ' + els['split-plan-body'].innerHTML);
}
if (!els['split-plan-body'].innerHTML.includes('실제')) {
  throw new Error('Post-rounding actual drop % label missing: ' + els['split-plan-body'].innerHTML);
}
console.log('CALC_P5_OK');
"""
            out = subprocess.check_output([node_str, "-e", js_p5], cwd=str(base_dir), text=True, encoding="utf-8").strip()
            self.assertEqual(out, "CALC_P5_OK")

    def test_v17_full_digest_521_articles_hashseed_and_shuffle_invariance(self) -> None:
        import os
        import subprocess
        import sys
        from pathlib import Path

        base_dir = Path(__file__).resolve().parent
        full_seed_script = (
            "import json, os, random, news_synthesizer as ns\n"
            "raw = json.loads(open('data/daily_digest.json', encoding='utf-8').read()).get('items', []) if os.path.exists('data/daily_digest.json') else []\n"
            "tagged = [{**it, '_orig_idx': idx} for idx, it in enumerate(raw) if isinstance(it, dict)]\n"
            "shuf = int(os.environ.get('SHUFFLE_SEED', '0'))\n"
            "if shuf > 0:\n"
            "    random.Random(shuf).shuffle(tagged)\n"
            "clusters = ns._cluster_articles(tagged)\n"
            "out = [(cl['lead']['_orig_idx'], sorted(a['_orig_idx'] for a in cl['articles'])) for cl in clusters]\n"
            "print(json.dumps({'n': len(clusters), 'c': out}))\n"
        )
        baseline = None
        for seed in range(1, 13):
            shuf = 0 if seed == 1 else (seed * 13 + 7)
            env = {
                **os.environ,
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONHASHSEED": str(seed),
                "SHUFFLE_SEED": str(shuf),
            }
            res = subprocess.check_output(
                [sys.executable, "-X", "utf8", "-c", full_seed_script],
                cwd=str(base_dir),
                env=env,
                text=True,
                encoding="utf-8",
            ).strip()
            if baseline is None:
                baseline = res
            else:
                self.assertEqual(res, baseline, f"Full-snapshot cluster membership drifted at seed={seed}, shuf={shuf}")


if __name__ == "__main__":
    unittest.main()
