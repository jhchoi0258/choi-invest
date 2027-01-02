from __future__ import annotations

import html
import json
import math
import os
import re
import threading
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from api_diagnostics import load_api_diagnostics, refresh_diagnostics_for_keys, run_api_diagnostics
from app_settings import get_api_key, update_api_keys, update_schedule_time
from cloud_sync import load_cloud_sync_status, sync_public_pwa_to_cloud
from investment_engine import add_watch_stock, load_analysis, remove_watch_stock, sanitize_analysis_for_public
from open_source_integrations import EXPORT_DIR, export_open_source_data, load_export_manifest
from portfolio import (
    add_holding,
    clear_portfolio,
    delete_holding,
    import_kis_account_holdings,
    seed_starter_portfolio,
    sync_portfolio_prices,
)
from scheduler_manager import register_daily_task, unregister_daily_task
from ticker_lookup import enrich_fields, lookup_ticker
from trade_journal import add_trade, delete_trade


HOST = os.environ.get("INVESTMENT_DASHBOARD_HOST", "127.0.0.1")
PORT = int(os.environ.get("INVESTMENT_DASHBOARD_PORT", "8765"))
APP_VERSION = "2027.01.03.1"
MAX_POST_BYTES = 65_536
BASE_DIR = Path(__file__).resolve().parent
REFRESH_STATUS_PATH = BASE_DIR / "data" / "last_refresh.json"
REFRESH_LOCK = threading.Lock()
REFRESH_THREAD: threading.Thread | None = None
QUICK_LOCK = threading.Lock()
QUICK_THREAD: threading.Thread | None = None
LAST_AUTO_TRIGGER_TS: float = 0.0
LAST_AUTO_QUICK_TS: float = 0.0


STOCK_KO_NAMES = {
    "005930.KS": "삼성전자",
    "000660.KS": "SK하이닉스",
    "035420.KS": "네이버",
    "035720.KS": "카카오",
    "005380.KS": "현대차",
    "000270.KS": "기아",
    "373220.KS": "LG에너지솔루션",
    "207940.KS": "삼성바이오로직스",
    "068270.KS": "셀트리온",
    "105560.KS": "KB금융",
    "042700.KS": "한미반도체",
    "267260.KS": "HD현대일렉트릭",
    "012450.KS": "한화에어로스페이스",
    "009540.KS": "HD한국조선해양",
    "TSM": "TSMC",
    "ETN": "이튼",
    "ANET": "아리스타 네트웍스",
    "LLY": "일라이 릴리",
    "AVGO": "브로드컴",
    "JPM": "JP모건 체이스",
    "055550.KS": "신한지주",
    "064350.KS": "현대로템",
    "259960.KS": "크래프톤",
    "005490.KS": "POSCO홀딩스",
    "003230.KS": "삼양식품",
    "NFLX": "넷플릭스",
    "LMT": "록히드마틴",
    "XOM": "엑슨모빌",
    "COST": "코스트코",
    "COIN": "코인베이스",
    "012450.KS": "한화에어로스페이스",
    "MSFT": "마이크로소프트",
    "NVDA": "엔비디아",
    "AAPL": "애플",
    "GOOGL": "알파벳(구글)",
    "AMZN": "아마존",
    "META": "메타",
    "TSLA": "테슬라",
    "AVGO": "브로드컴",
    "AMD": "AMD",
    "JPM": "JP모건",
}

GROUP_LABELS = {
    "macro": "거시경제 (금리·물가·고용·환율)",
    "liquidity": "유동성·신용 (시중 자금 흐름)",
    "crypto": "디지털자산 위험선호",
    "breadth": "시장 참여도 추세",
    "risk": "변동성·채권 위험",
    "positioning": "선물 포지셔닝 (쏠림 확인)",
    "cross_asset": "교차자산 (원자재·재정)",
    "indices": "한국·미국 대표 지수",
}

INDICATOR_LABELS = {
    "US 10Y Yield": "미국 10년물 금리",
    "US Real Yield": "미국 10년 실질금리",
    "US Yield Curve": "미국 10년-2년 금리차",
    "US CPI Trend": "미국 소비자물가(CPI)",
    "US Unemployment Rate": "미국 실업률",
    "US Payroll 1M Change": "미국 비농업 고용 증감",
    "Korea Base Rate": "한국 기준금리",
    "Korea 3Y Treasury Yield": "한국 국고채 3년물 금리",
    "Korea Leading Index": "한국 경기선행지수 순환변동치",
    "Korea Export Growth": "한국 실질 수출 증감률",
    "USD/KRW": "원/달러 환율",
    "US Net Liquidity 4W": "미국 순유동성 4주 변화",
    "US HY OAS": "미국 하이일드 신용스프레드",
    "US Financial Conditions": "미국 금융여건지수",
    "Treasury Cash 20D Change": "미 재무부 현금(TGA) 4주 변화",
    "US Trade Weighted Dollar 4W": "무역가중 달러 4주 변화",
    "Bitcoin 200D Trend": "비트코인 200일선 추세",
    "Stablecoin Supply Trend": "스테이블코인 30일 공급 변화",
    "S&P 500 200D Trend": "S&P 500 200일선 추세",
    "Russell 2000 200D Trend": "러셀 2000 200일선 추세",
    "Semiconductor 200D Trend": "반도체 ETF 200일선 추세",
    "KOSPI 200D Trend": "코스피 200일선 추세",
    "KOSDAQ 200D Trend": "코스닥 200일선 추세 (중소형 시장폭)",
    "VIX": "VIX 공포·변동성지수",
    "High Yield ETF 200D Trend": "하이일드 채권 ETF 추세",
    "Long Treasury 200D Trend": "미 장기국채 ETF 추세",
    "CFTC S&P Asset Manager Positioning": "CFTC S&P 기관 선물 포지션",
    "CFTC Dollar Asset Manager Positioning": "CFTC 달러 기관 선물 포지션",
    "Copper 200D Trend": "구리 200일선 추세",
    "Gold 200D Trend": "금 200일선 추세",
    "Oil 200D Trend": "원유 200일선 추세",
    "Treasury Cash Balance": "미 재무부 일반계정 잔액",
    "S&P 500 Index": "미국 S&P 500 지수",
    "KOSPI Index": "한국 코스피(KOSPI) 지수",
    "KOSDAQ Index": "한국 코스닥(KOSDAQ) 지수",
}

INDICATOR_DESCRIPTIONS = {
    "US 10Y Yield": "전 세계 자산 가격의 기준 금리입니다. 높을수록 고평가 기술주 주가에 부담이 됩니다.",
    "US Real Yield": "물가를 뺀 실질 금리입니다. 높을수록 채권 대비 주식의 상대 매력이 낮아집니다.",
    "US Yield Curve": "10년물과 2년물 금리 차이입니다. 역전 해소는 금융환경 전환을 시사합니다.",
    "US CPI Trend": "미국 소비자물가 상승률입니다. 높을수록 금리 인하 시점이 늦어집니다.",
    "US Unemployment Rate": "실업률 급등 시 경기 침체 위험을 경계해야 합니다.",
    "US Payroll 1M Change": "한 달간 새로 늘어난 미국 일자리 수로 소비 체력을 보여줍니다.",
    "Korea Base Rate": "국내 대출 이자와 내수·증시 유동성을 좌우하는 기준금리입니다.",
    "Korea 3Y Treasury Yield": "한국 채권시장의 대표 기준금리인 국고채 3년물 수익률로 국내 기업 조달·할인율 부담을 보여줍니다.",
    "Korea Leading Index": "100 이상이면 국내 경기 확장 국면, 100 미만이면 경기 둔화·수축 국면을 시사하는 한국은행 공식 선행지표입니다.",
    "Korea Export Growth": "반도체·자동차 중심인 한국 상장사 이익과 직결되는 실질 재화 수출 전기대비 증감률입니다.",
    "USD/KRW": "오르면 원화 약세(고환율)로 수출 대기업엔 일부 유리하나 외국인 수급엔 부담입니다.",
    "US Net Liquidity 4W": "연준이 시중에 공급하는 순자금의 4주 변화량입니다.",
    "US HY OAS": "회사채 가산금리입니다. 급등하면 기업 부도·신용 경색 경보음으로 해석합니다.",
    "US Financial Conditions": "마이너스(-)일수록 시장에 돈이 잘 도는 완화적 환경입니다.",
    "Treasury Cash 20D Change": "미 정부 통장(TGA) 증가 시 시중 유동성 흡수, 감소 시 유동성 공급 효과입니다.",
    "US Trade Weighted Dollar 4W": "주요국 대비 달러 강세 변화율입니다.",
    "Bitcoin 200D Trend": "1.0 이상이면 장기 상승 추세로 위험자산 선호 심리를 뜻합니다.",
    "Stablecoin Supply Trend": "디지털자산 대기 자금의 30일 증감률입니다.",
    "S&P 500 200D Trend": "1.0 이상이면 미국 대형주 장기 상승 추세 유지를 뜻합니다.",
    "Russell 2000 200D Trend": "미국 중소형주의 장기 추세 참여도를 봅니다.",
    "Semiconductor 200D Trend": "글로벌 반도체 업종의 장기 추세 온도계입니다.",
    "KOSPI 200D Trend": "1.0 이상이면 한국 대형주(코스피)의 장기 상승 추세 유지를 뜻합니다.",
    "KOSDAQ 200D Trend": "한국 중소형·성장주(코스닥)의 장기 추세와 국내 개인·성장주 체감 시장폭을 보여줍니다.",
    "VIX": "시장 기대 변동성(공포지수)입니다. 15 이하 평온, 25 이상 경계 구간입니다.",
    "High Yield ETF 200D Trend": "회사채 가격 추세로 신용 안전성을 교차 확인합니다.",
    "Long Treasury 200D Trend": "미 장기국채 가격 추세입니다.",
    "CFTC S&P Asset Manager Positioning": "기관의 S&P 선물 쏠림 정도입니다.",
    "CFTC Dollar Asset Manager Positioning": "기관의 달러 선물 쏠림 정도입니다.",
    "Copper 200D Trend": "제조업 실물 경기에 민감한 구리 가격의 장기 추세입니다.",
    "Gold 200D Trend": "안전자산 금의 장기 가격 추세입니다.",
    "Oil 200D Trend": "국제 유가 추세로 물가와 에너지 원가 부담을 봅니다.",
    "Treasury Cash Balance": "미 재무부 일반계정 현금 잔액입니다.",
    "S&P 500 Index": "미국 대형주 500개 대표 지수입니다.",
    "KOSPI Index": "한국 유가증권시장 대표 지수입니다.",
    "KOSDAQ Index": "한국 기술·중소형 성장주 대표 지수입니다.",
}

SIGNAL_LABELS = {
    "Discount-rate relief": "금리 부담 완화",
    "Manageable": "무난한 수준",
    "Rate pressure": "금리 상승 부담",
    "Valuation pressure": "밸류에이션 부담",
    "High real-yield pressure": "높은 실질금리 부담",
    "Severe rate pressure": "높은 금리 경계",
    "Positive curve": "정상 금리차",
    "Normalizing": "금리차 정상화 중",
    "Mild inversion": "완만한 장단기 역전",
    "Deep inversion": "깊은 장단기 역전",
    "Credit calm": "신용시장 매우 안정",
    "Credit caution": "신용시장 경계",
    "Credit stress": "신용 스트레스 위험",
    "Low volatility": "변동성 낮음(평온)",
    "Normal volatility": "보통 변동성",
    "Elevated volatility": "변동성 확대 주의",
    "Risk-off volatility": "위험회피 장세",
    "Volatility stress": "극심한 변동성 경계",
    "Loose financial conditions": "자금여건 매우 완화적",
    "Supportive conditions": "우호적 금융여건",
    "Tightening conditions": "금융여건 긴축 중",
    "Restrictive conditions": "빡빡한 금융여건",
    "Net liquidity expanding": "시중 유동성 확대",
    "Net liquidity stable": "시중 유동성 안정",
    "Net liquidity contracting": "시중 유동성 축소",
    "Sharp liquidity contraction": "유동성 급감 주의",
    "Liquidity release": "시중 자금 공급 방향",
    "Liquidity drain": "시중 자금 흡수 방향",
    "Liquidity inflow": "유동성 유입",
    "Strong liquidity drain": "강한 유동성 흡수",
    "Neutral": "중립 수준",
    "Dollar pressure easing": "달러 강세 완화",
    "Dollar broadly stable": "달러 대체로 안정",
    "Dollar firming": "달러 강세 확대",
    "Dollar surge": "달러 급등 부담",
    "Labor market stable": "고용시장 안정",
    "Labor cooling": "고용 완만한 둔화",
    "Labor stress": "고용 둔화 스트레스",
    "Job growth solid": "일자리 증가 견조",
    "Job growth cooling": "일자리 증가 둔화",
    "Job growth weak": "일자리 증가 미약",
    "Payroll contraction": "일자리 감소 경고",
    "Risk appetite positive": "위험선호 심리 양호",
    "Risk appetite weak": "위험선호 심리 위축",
    "Uptrend intact": "장기 상승 추세 유지",
    "Trend neutral": "장기 추세선 부근 중립",
    "Below long-term trend": "200일선 소폭 하회",
    "Downtrend caution": "장기 추세 약화 주의",
    "Oil cost contained": "유가 원가 부담 안정",
    "Oil cost firming": "유가 원가 완만한 상승",
    "Oil inflation shock": "유가 급등·물가 부담",
    "Demand slowdown watch": "유가 급락·수요 둔화 관찰",
    "Safe-haven neutral": "안전자산 선호 중립",
    "Safe-haven bid": "안전자산 선호 유입",
    "Safe-haven crowding": "안전자산 과열 쏠림",
    "Safe-haven calm": "안전자산 쏠림 완화",
    "Duration supportive": "장기채 강세·금리 완화",
    "Rate pressure moderate": "장기채 중립·금리 보통",
    "Long-bond pressure": "장기채 약세·금리 부담",
    "Long-bond selloff": "장기채 급락·고금리 압박",
    "Korea cycle expanding": "국내 경기 확장 국면",
    "Korea cycle steady": "국내 경기 완만한 회복",
    "Korea cycle cooling": "국내 경기 둔화",
    "Korea cycle contracting": "국내 경기 수축 경계",
    "Korea exports solid": "한국 수출 호조",
    "Korea exports steady": "한국 수출 완만",
    "Korea exports cooling": "한국 수출 둔화",
    "Korea exports contracting": "한국 수출 위축 경계",
    "Positioning balanced": "포지션 균형",
    "Crowded long": "매수 포지션 과열",
    "Crowded short": "매도 포지션 과열",
    "Positioning extended": "포지션 한쪽 쏠림",
    "Improving": "개선 흐름",
    "Slightly improving": "소폭 개선",
    "Slightly weakening": "소폭 둔화",
    "Weakening": "약화 흐름",
    "Contained": "안정 범위",
    "Neutral-tight": "중립·다소 긴축",
    "Cooling slowly": "물가 완만한 둔화",
    "Restrictive": "긴축 부담 구간",
    "KRW pressure": "원화 약세(고환율) 부담",
    "Firm dollar": "달러 강세",
    "Mixed": "신호 혼재",
    "Healthy": "양호",
    "Index level updated": "최신 종가 반영",
    "수준 확인": "수준 참고용",
    "미수집": "미수집",
}

HELP_TOPICS = {
    "decision": "데이터 최신성과 수집·유효성을 먼저 확인해 실제 판단 참고에 써도 되는지 알려줍니다. '판단 보류' 또는 84시간 이상 미갱신일 때는 비중·매수 권고가 자동 차단됩니다.",
    "scenarios": "금리·물가·경기·유동성·투자심리·환율 6대 축의 3단계 상태(3^6 = 729가지 세부 경로) 점수 분포에 거시 동조화 커널을 결합한 '모형 상대 가중치'이며, 과거 빈도로 검정된 실측 확률이 아닙니다.",
    "drivers": "핵심 한·미 거시·유동성·심리 지표를 투자 전망에 핵심적인 6가지 동력으로 압축해 현재 의미와 방향을 설명합니다.",
    "quality_score": "예측 적중률이 아니라, 시장·뉴스·종목 시세·원문 공시가 빠짐없이 유효 기한 내에 수집되었는지 나타내는 0~100점 데이터 수집·유효성 점수입니다.",
    "market_score": "5대 핵심 그룹(거시 30% · 유동성 30% · 시장폭 15% · 위험 15% · 가상자산 10%, 총 26개 핵심 지표)을 가중 합산한 0~100점 현재 시장 온도입니다(50점 중립).",
    "news_flow": "수집된 뉴스·공시의 제목과 요약문에서 호재(우호)와 악재(주의) 보도의 균형을 계산합니다.",
    "sector_rank": "추적 중인 10개 주요 산업 간 상대 매력도 점수(뉴스 40% + 거시 35% + 대장주 모멘텀 15% + 시장온도 10%에 완만한 순위 앵커 반영)입니다.",
    "research": "공시 실적의 진짜 의미, 1년 주가 위치, 거시 궁합, 향후 3대 시나리오 모형 비중을 한 카드에서 보여줍니다.",
    "research_score": "밸류에이션(15%)·사업품질(16%)·성장성(15%)·재무건전성(12%)·가격추세(12%)·수급/컨센서스(7%)·뉴스/섹터/시장환경(23%)을 종합한 100점 만점 기업 체력 점수입니다.",
    "research_confidence": "시세·재무·공시 원문이 얼마나 충실히 확보되었는지 나타내는 데이터 충족도입니다.",
    "events": "미국 물가·고용 발표나 기업 실적 발표처럼 시나리오를 바꿀 수 있는 주요 분기점 일정입니다.",
    "portfolio": "보유한 한국·미국 주식을 원화로 환산해 쏠림과 과거 변동성 기반 위험도를 점검합니다.",
    "historical_risk": "현재 보유 비중 그대로 지난 1년간 보유했을 때의 변동성·예상 손실폭(VaR/CVaR)·최대낙폭입니다.",
    "position_size": "내 계좌 손실 한도와 손절가를 기준으로 안전한 최대 매수 수량을 계산합니다.",
    "split_buy": "한 번에 사지 않고 3번에 나누어 살 때 회차별 매수 가격·수량·최종 평단가를 계산합니다.",
    "watchlist": "지속 추적할 관심 종목을 추가·삭제합니다.",
    "journal": "매매 이유와 손절가, 계획 준수 여부를 기록해 실수를 줄이는 복기 도구입니다.",
    "api_diagnostics": "키 원문을 노출하지 않고 실제 서버에 인증 요청을 보내 정상 작동 여부를 확인합니다.",
    "scheduler": "Windows 작업 스케줄러로 매일 정해진 시각에 자동 수집합니다.",
    "encrypted_keys": "입력한 API 키는 이 PC 전용 Windows DPAPI로 암호화 저장되며 외부로 노출되지 않습니다.",
    "fx_conversion": "달러(USD) 자산은 최신 원/달러 환율로 원화(KRW) 환산합니다.",
    "completeness": "목표 항목 중 정상 수집된 비율입니다.",
    "news_importance": "출처 신뢰도와 핵심 키워드를 반영한 기사 우선순위 점수입니다.",
}

GLOSSARY_ITEMS = [
    ("미래 시나리오 모형 비중 (%)", "미래를 100% 예언하는 실측 확률이 아니라, 금리·물가·고용·신용·심리·환율 6가지 축의 현재 데이터 조합(729개 상태 경로)에서 산출한 모형 상대 가중치입니다."),
    ("시장 온도 점수 (0~100점)", "50점은 평범한 중립, 65점 이상은 맑음(위험자산 우호), 50점 아래는 흐림(현금 확보·방어 우선)을 뜻합니다."),
    ("분할매수 (나누어 사기)", "사고 싶은 주식을 한 번에 다 사지 않고 2~3번에 나누어 시간·가격 간격을 두고 매수해 고점에 물릴 위험을 줄이는 방법입니다."),
    ("무효화 조건 (생각을 바꿀 기준)", "'내가 산 이유가 틀렸구나'라고 인정하고 비중을 줄이거나 손절할 사전 기준입니다(예: 영업이익 적자 전환, 200일선 연속 이탈)."),
    ("미국 10년물 금리 & 실질금리", "전 세계 자산 가격을 누르는 '중력'입니다. 4.5~5% 이상으로 높으면 고평가 기술주가 부담을 받고 현금을 잘 버는 기업만 살아남습니다."),
    ("하이일드 신용스프레드 (HY OAS)", "신용도가 낮은 기업이 국채보다 더 내는 가산금리입니다. 3%대는 평온, 5% 이상 치솟으면 기업 자금경색 위험 신호입니다."),
    ("미국 순유동성 (Net Liquidity)", "미 연준이 시중에 실제로 풀고 있는 자금 흐름입니다. 늘어날수록 주식 등 위험자산에 순풍이 됩니다."),
    ("VIX (공포·변동성지수)", "향후 한 달간 시장이 얼마나 출렁일지 보여주는 심리 지표입니다. 15 이하 평온, 25 이상이면 불안 장세입니다."),
    ("PER / PBR", "PER은 연간 순이익 대비 주가 배수, PBR은 순자산(자본) 대비 주가 배수입니다. 낮을수록 이익·자산 대비 주가가 저렴하다는 뜻입니다."),
    ("200일선 (1년 평균 주가)", "최근 약 200거래일(1년) 평균 가격입니다. 현재 주가가 이 위에 있으면 장기 상승 추세, 너무 멀리 위(+25% 이상)에 있으면 단기 과열로 봅니다."),
    ("1일 VaR / CVaR 95%", "과거 통계상 나쁜 날(상위 5% 하락일) 하루에 빠질 수 있는 예상 손실폭(VaR)과 최악 구간의 평균 손실폭(CVaR)입니다."),
    ("집중도 HHI", "내 자산이 특정 종목에 얼마나 몰빵되어 있는지 보여줍니다. 낮을수록 여러 종목에 고르게 분산된 안전한 구조입니다."),
]


def esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def stock_ko_label(ticker: Any, fallback_name: Any = "") -> str:
    symbol = str(ticker or "").strip().upper()
    return STOCK_KO_NAMES.get(symbol, str(fallback_name or symbol))


def help_button(topic: str, label: str = "도움말") -> str:
    description = HELP_TOPICS.get(topic, topic)
    return f'<button class="info" type="button" title="{esc(description)}" data-help="{esc(description)}" aria-label="{esc(label)}">?</button>'


def section_heading(section_id: str, title: str, description: str, topic: str, extra_html: str = "") -> str:
    return f"""
    <div class="partition-head" id="{esc(section_id)}">
      <div>
        <h2>{esc(title)} {help_button(topic, title + " 설명")}</h2>
        <p>{esc(description)}</p>
      </div>
      {extra_html}
    </div>
    """


def fmt(value: Any, digits: int = 2) -> str:
    if value in (None, ""):
        return "미수집"
    try:
        number = float(value)
        text = f"{number:,.{digits}f}"
        return text.rstrip("0").rstrip(".") if digits > 0 else text
    except (TypeError, ValueError):
        return esc(value)


def fmt_signed_pct(value: Any, digits: int = 1) -> str:
    if value in (None, ""):
        return "미수집"
    try:
        number = float(value)
        return f"{'+' if number > 0 else ''}{fmt(number, digits)}%"
    except (TypeError, ValueError):
        return esc(value)


def fmt_amount(value: Any, currency: str = "") -> str:
    if value in (None, ""):
        return "미수집"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return esc(value)
    if currency.upper() == "KRW" and abs(number) >= 1_000_000_000_000:
        return f"{number / 1_000_000_000_000:,.2f}조원"
    if currency.upper() == "KRW" and abs(number) >= 100_000_000:
        return f"{number / 100_000_000:,.0f}억원"
    if currency.upper() == "USD" and abs(number) >= 1_000_000_000:
        return f"{number / 1_000_000_000:,.2f}십억 달러"
    return f"{number:,.0f} {currency}".strip()


def fmt_duration(value: Any) -> str:
    try:
        milliseconds = int(value or 0)
    except (TypeError, ValueError):
        return ""
    return f" · {milliseconds / 1000:.1f}초" if milliseconds >= 1000 else (f" · {milliseconds}ms" if milliseconds else "")


def tone_class(value: Any) -> str:
    text = str(value or "")
    if any(word in text for word in ["가능", "양호", "우호", "순풍", "확대", "상대 우위", "정상", "내장", "설치됨", "매수 후보", "완화", "안정", "평온", "견조", "긍정"]):
        return "positive"
    if any(word in text for word in ["보류", "위험", "역풍", "축소", "실패", "오래됨", "미수집", "오류", "미저장", "스트레스", "급감", "경고", "높음", "하방"]):
        return "negative"
    if any(word in text for word in ["제한", "주의", "지연", "관찰", "확인", "필요", "한도", "크레딧", "부담", "둔화", "중간", "중립", "기본"]):
        return "caution"
    return "neutral"


def score_tone(score: Any) -> str:
    try:
        val = float(score)
    except (TypeError, ValueError):
        return "neutral"
    return "positive" if val >= 60 else ("negative" if val < 48 else "caution")


def dday_badge(date_text: Any) -> str:
    raw = str(date_text or "").strip()[:10]
    if len(raw) != 10:
        return ""
    try:
        target = date.fromisoformat(raw)
    except ValueError:
        return ""
    delta = (target - datetime.now().date()).days
    if delta == 0:
        return f'<b class="tag negative" data-dday-date="{esc(raw)}">오늘(D-Day)</b>'
    if 0 < delta <= 3:
        return f'<b class="tag negative" data-dday-date="{esc(raw)}">D-{delta} 임박</b>'
    if 3 < delta <= 14:
        return f'<b class="tag caution" data-dday-date="{esc(raw)}">D-{delta}</b>'
    if delta > 14:
        return f'<b class="tag" data-dday-date="{esc(raw)}">D-{delta}</b>'
    if -7 <= delta < 0:
        return f'<b class="tag" data-dday-date="{esc(raw)}">{abs(delta)}일 전</b>'
    return f'<b class="tag" data-dday-date="{esc(raw)}">종료</b>'


def svg_sparkline(points: list[float], stroke_color: str = "#0f766e", uid: str = "sp") -> str:
    clean = [float(p) for p in points if p is not None]
    if len(clean) < 3:
        return '<div style="height:62px;display:grid;place-items:center;color:var(--muted);font-size:0.82rem">1년 주가 이력 수집 전</div>'
    if len(clean) > 90:
        step = max(1, len(clean) // 75)
        sampled = clean[::step]
        if sampled[-1] != clean[-1]:
            sampled.append(clean[-1])
        clean = sampled
    w, h, pad = 280.0, 62.0, 6.0
    lo, hi = min(clean), max(clean)
    span = (hi - lo) or 1.0
    coords = []
    for idx, val in enumerate(clean):
        x = pad + (w - 2 * pad) * idx / max(1, len(clean) - 1)
        y = h - pad - (h - 2 * pad) * ((val - lo) / span)
        coords.append((round(x, 1), round(y, 1)))
    poly = " ".join(f"{x},{y}" for x, y in coords)
    area = f"{coords[0][0]},{h - 2} {poly} {coords[-1][0]},{h - 2}"
    last_x, last_y = coords[-1]
    return f"""
    <svg class="sparkline-svg" viewBox="0 0 {int(w)} {int(h)}" preserveAspectRatio="none" aria-label="1년 가격 추이">
      <defs>
        <linearGradient id="grad-{esc(uid)}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="{stroke_color}" stop-opacity="0.26"/>
          <stop offset="100%" stop-color="{stroke_color}" stop-opacity="0.01"/>
        </linearGradient>
      </defs>
      <polygon points="{area}" fill="url(#grad-{esc(uid)})"/>
      <polyline points="{poly}" fill="none" stroke="{stroke_color}" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="{last_x}" cy="{last_y}" r="3.6" fill="{stroke_color}"/>
    </svg>
    """


VALID_DECISION_MODES: dict[str, str] = {
    "의사결정 보조 사용 가능": "full",
    "제한적 사용": "limited",
}


def _opt_score(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(num) or math.isinf(num)) else num


def market_state_only_label(score: Any) -> str:
    sc = _opt_score(score)
    if sc is None:
        return "미산출"
    if sc >= 60.0:
        return "우호 구간"
    if sc >= 48.0:
        return "중립 구간"
    return "방어 구간"


def svg_speedometer_dial(score: float | None, history: list[dict[str, Any]] | None = None) -> str:
    """CNN Fear & Greed inspired 5-zone semi-circular market speedometer gauge."""
    sc_opt = _opt_score(score)
    val = max(0.0, min(100.0, sc_opt if sc_opt is not None else 50.0))
    cx, cy, r = 110.0, 100.0, 74.0

    def pt(v: float, rad: float = r) -> tuple[float, float]:
        ang = math.pi * (1.0 - v / 100.0)
        return round(cx + rad * math.cos(ang), 1), round(cy - rad * math.sin(ang), 1)

    zones = [
        (0, 34, "#fb7185"),
        (35, 47, "#f59e0b"),
        (48, 56, "#eab308"),
        (57, 69, "#14b8a6"),
        (70, 100, "#10b981"),
    ]
    arcs = []
    for a, b, col in zones:
        x1, y1 = pt(a)
        x2, y2 = pt(b)
        arcs.append(f'<path d="M {x1} {y1} A {r} {r} 0 0 1 {x2} {y2}" fill="none" stroke="{col}" stroke-width="15" stroke-linecap="butt"/>')

    nx, ny = pt(val, 58.0)
    delta_html = ""
    valid_hist = [sc for sc in (_opt_score(h.get("market_score")) for h in (history or [])) if sc is not None]
    if sc_opt is not None and len(valid_hist) >= 2:
        prev = valid_hist[-2]
        diff = round(val - prev, 1)
        arrow = "▲ +" if diff > 0 else ("▼ " if diff < 0 else "• ")
        delta_html = f'<span class="speedometer-delta">직전 대비 {arrow}{diff}점</span>'

    score_readout = (
        f'{fmt(val, 1)}<small style="font-size:0.82rem;font-weight:600;color:#cbd5e1"> / 100점</small>'
        if sc_opt is not None
        else '미산출'
    )
    needle_opacity = "1" if sc_opt is not None else "0.35"

    return f"""
    <div class="speedometer-box">
      <svg viewBox="0 0 220 122" style="width:100%;max-width:225px;height:auto;display:block;margin:0 auto" aria-label="시장 온도 계기판">
        {''.join(arcs)}
        <line x1="{cx}" y1="{cy}" x2="{nx}" y2="{ny}" stroke="#ffffff" stroke-opacity="{needle_opacity}" stroke-width="3.6" stroke-linecap="round"/>
        <circle cx="{cx}" cy="{cy}" r="6.5" fill="#ffffff"/>
        <text x="26" y="116" font-size="10" fill="#fda4af" font-weight="bold">방어</text>
        <text x="110" y="16" font-size="10" fill="#fde68a" text-anchor="middle" font-weight="bold">중립 50</text>
        <text x="194" y="116" font-size="10" fill="#6ee7b7" text-anchor="end" font-weight="bold">우호</text>
      </svg>
      <div style="font-size:1.45rem;font-weight:800;color:#ffffff;line-height:1.1;margin-top:-0.15rem">{score_readout}</div>
      {delta_html}
    </div>
    """


def svg_snowflake_radar(components: list[dict[str, Any]]) -> str:
    """Simply Wall St inspired 5-axis fundamental & momentum pentagon snowflake."""
    comp_map: dict[str, float] = {}
    for c in components or []:
        c_sc = _opt_score(c.get("score"))
        if c_sc is not None:
            comp_map[str(c.get("name") or "")] = c_sc
    axes = [
        ("수익성", comp_map.get("사업 품질", 50.0)),
        ("성장성", comp_map.get("성장성", 50.0)),
        ("재무안전", comp_map.get("재무 건전성", 50.0)),
        ("가치매력", comp_map.get("밸류에이션", 50.0)),
        ("주가추세", comp_map.get("가격 추세", 50.0)),
    ]
    cx, cy, max_r = 82.0, 76.0, 46.0

    def vertex(idx: int, ratio: float) -> tuple[float, float]:
        ang = -math.pi / 2 + idx * (2 * math.pi / 5)
        return round(cx + max_r * ratio * math.cos(ang), 1), round(cy + max_r * ratio * math.sin(ang), 1)

    rings = []
    for level in (0.35, 0.68, 1.0):
        pts = " ".join(f"{vertex(i, level)[0]},{vertex(i, level)[1]}" for i in range(5))
        rings.append(f'<polygon points="{pts}" fill="none" stroke="#94a3b8" stroke-opacity="0.32" stroke-width="1"/>')

    spokes = []
    labels = []
    data_pts = []
    dots = []
    for i, (label, sc) in enumerate(axes):
        ox, oy = vertex(i, 1.0)
        spokes.append(f'<line x1="{cx}" y1="{cy}" x2="{ox}" y2="{oy}" stroke="#94a3b8" stroke-opacity="0.28" stroke-width="1"/>')
        lx, ly = vertex(i, 1.33)
        labels.append(f'<text x="{lx}" y="{ly + 3}" font-size="9.5" font-weight="700" fill="currentColor" text-anchor="middle">{esc(label)}</text>')
        px, py = vertex(i, max(0.15, min(1.0, sc / 100.0)))
        data_pts.append(f"{px},{py}")
        dots.append(f'<circle cx="{px}" cy="{py}" r="2.8" fill="#0f766e"/>')

    avg_sc = sum(sc for _, sc in axes) / 5.0
    fill_col = "#047857" if avg_sc >= 62 else ("#d97706" if avg_sc >= 48 else "#be123c")

    return f"""
    <svg viewBox="0 0 164 152" style="width:155px;height:144px;display:block;color:var(--ink-2)" aria-label="5각 기초체력 차트">
      {''.join(rings)}
      {''.join(spokes)}
      <polygon points="{' '.join(data_pts)}" fill="{fill_col}" fill-opacity="0.26" stroke="{fill_col}" stroke-width="2.2"/>
      {''.join(dots)}
      {''.join(labels)}
    </svg>
    """


def svg_history_chart(history: list[dict[str, Any]]) -> str:
    rows = [(r, _opt_score(r.get("market_score"))) for r in history]
    valid_rows = [(r, sc) for r, sc in rows if sc is not None][-14:]
    if len(valid_rows) < 2:
        return '<p style="color:var(--muted);padding:1rem 0">새로고침 기록이 2회 이상 쌓이면 시장 온도 추이 그래프가 표시됩니다.</p>'
    w, h, pad_x, pad_y = 500.0, 140.0, 32.0, 20.0
    scores = [float(sc) for _, sc in valid_rows]
    lo, hi = min(35.0, min(scores) - 4), max(68.0, max(scores) + 4)
    span = (hi - lo) or 1.0
    coords = []
    for i, val in enumerate(scores):
        x = pad_x + (w - 2 * pad_x) * i / max(1, len(scores) - 1)
        y = h - pad_y - (h - 2 * pad_y) * ((val - lo) / span)
        coords.append((round(x, 1), round(y, 1), val, str(valid_rows[i][0].get("date", ""))[5:]))
    y50 = round(h - pad_y - (h - 2 * pad_y) * ((50.0 - lo) / span), 1)
    poly = " ".join(f"{x},{y}" for x, y, _, _ in coords)
    dots = "".join(f'<circle cx="{x}" cy="{y}" r="4" fill="#1d4ed8"><title>{d}: {v}점</title></circle>' for x, y, v, d in coords)
    first_x, _, first_v, first_d = coords[0]
    last_x, last_y, last_v, last_d = coords[-1]
    return f"""
    <svg viewBox="0 0 {int(w)} {int(h)}" style="width:100%;height:145px;display:block" aria-label="시장 온도 추이">
      <line x1="{pad_x}" y1="{y50}" x2="{w - pad_x}" y2="{y50}" stroke="#94a3b8" stroke-dasharray="4 4" stroke-width="1"/>
      <text x="{pad_x}" y="{max(12, y50 - 5)}" font-size="11" fill="#64748b">중립 기준선 (50점)</text>
      <polyline points="{poly}" fill="none" stroke="#1d4ed8" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>
      {dots}
      <text x="{first_x}" y="{h - 4}" font-size="11" fill="#64748b">{esc(first_d)} ({first_v}점)</text>
      <text x="{last_x}" y="{max(14, last_y - 8)}" text-anchor="end" font-size="12" font-weight="bold" fill="#0f766e">최근 {esc(last_d)}: {last_v}점</text>
    </svg>
    """


def _build_initial_temp_svg(series: list[dict[str, Any]]) -> str:
    """Server-side initial 1Y Market Temperature SVG with 3-zone regime bands (hydrated interactively by JS)."""
    window_rows = series[-252:] if len(series) > 252 else series
    valid_pairs = [(r, sc) for r in window_rows if (sc := _opt_score(r.get("s"))) is not None]
    if len(valid_pairs) < 2:
        return '<p style="color:var(--muted);padding:1.2rem 0">시장 온도 미산출 (유효 시계열 데이터 부족)</p>'
    rows = [r for r, _ in valid_pairs]
    row_scores = [float(sc) for _, sc in valid_pairs]
    w, h = 860.0, 276.0
    pad_l, pad_r, pad_t, pad_b = 42.0, 58.0, 20.0, 32.0
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    y_min = 0.0 if min(row_scores) < 15.0 else 15.0
    y_max = max(90.0, float(math.ceil(max(row_scores))))

    def x_of(idx: int) -> float:
        return round(pad_l + plot_w * idx / max(1, len(rows) - 1), 1)

    def y_of(sc: float) -> float:
        clamped = max(y_min, min(y_max, float(sc)))
        return round(pad_t + plot_h * (1.0 - (clamped - y_min) / (y_max - y_min)), 1)

    y60 = y_of(60.0)
    y50 = y_of(50.0)
    y48 = y_of(48.0)
    y_bot = round(pad_t + plot_h, 1)

    pts = [(x_of(i), y_of(row_scores[i]), row_scores[i], str(rows[i].get("d") or "")) for i in range(len(rows))]
    poly = " ".join(f"{px},{py}" for px, py, _, _ in pts)
    area = f"{pts[0][0]},{y_bot} {poly} {pts[-1][0]},{y_bot}"

    # 10-point moving average line
    ma_pts = []
    scores_only = [p[2] for p in pts]
    win = min(10, max(3, len(scores_only) // 12))
    for i in range(len(pts)):
        s_idx = max(0, i - win + 1)
        ma_val = sum(scores_only[s_idx : i + 1]) / (i - s_idx + 1)
        ma_pts.append(f"{pts[i][0]},{y_of(ma_val)}")
    ma_poly = " ".join(ma_pts)

    # Optional S&P 500 normalized dashed line
    sp_vals = [float(r.get("sp") or 0) for r in rows]
    sp_line = ""
    if all(v > 0 for v in sp_vals):
        sp_lo, sp_hi = min(sp_vals), max(sp_vals)
        sp_span = (sp_hi - sp_lo) or 1.0
        sp_coords = []
        for i, v in enumerate(sp_vals):
            sy = round(pad_t + 16 + (plot_h - 32) * (1.0 - (v - sp_lo) / sp_span), 1)
            sp_coords.append(f"{x_of(i)},{sy}")
        sp_line = f'<polyline points="{" ".join(sp_coords)}" fill="none" stroke="#64748b" stroke-opacity="0.55" stroke-width="1.6" stroke-dasharray="4 3"/>'

    # X-axis ticks (5 evenly spaced dates)
    tick_indices = sorted({0, len(rows) // 4, len(rows) // 2, (len(rows) * 3) // 4, len(rows) - 1})
    x_ticks = "".join(
        f'<text x="{pts[ti][0]}" y="{h - 8}" font-size="11" fill="#64748b" text-anchor="{"start" if ti == 0 else ("end" if ti == len(rows) - 1 else "middle")}">{esc(pts[ti][3][2:].replace("-", "."))}</text>'
        for ti in tick_indices
    )
    lx, ly, lv, _ = pts[-1]
    end_col = "#047857" if lv >= 60 else ("#d97706" if lv >= 48 else "#e11d48")

    return f"""
    <svg id="temp-trend-svg" viewBox="0 0 {int(w)} {int(h)}" class="temp-trend-svg" aria-label="시장 온도 과거 추세 차트">
      <defs>
        <linearGradient id="tempAreaGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#0f766e" stop-opacity="0.28"/>
          <stop offset="100%" stop-color="#0f766e" stop-opacity="0.02"/>
        </linearGradient>
      </defs>
      <rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{round(y60 - pad_t, 1)}" fill="#10b981" fill-opacity="0.10"/>
      <rect x="{pad_l}" y="{y60}" width="{plot_w}" height="{round(y48 - y60, 1)}" fill="#f59e0b" fill-opacity="0.10"/>
      <rect x="{pad_l}" y="{y48}" width="{plot_w}" height="{round(y_bot - y48, 1)}" fill="#f43f5e" fill-opacity="0.09"/>
      <line x1="{pad_l}" y1="{y60}" x2="{w - pad_r}" y2="{y60}" stroke="#10b981" stroke-opacity="0.55" stroke-dasharray="4 3" stroke-width="1.1"/>
      <line x1="{pad_l}" y1="{y50}" x2="{w - pad_r}" y2="{y50}" stroke="#94a3b8" stroke-opacity="0.45" stroke-dasharray="2 3" stroke-width="1"/>
      <line x1="{pad_l}" y1="{y48}" x2="{w - pad_r}" y2="{y48}" stroke="#f43f5e" stroke-opacity="0.55" stroke-dasharray="4 3" stroke-width="1.1"/>
      <text x="{pad_l - 6}" y="{pad_t + 9}" font-size="10.5" fill="#64748b" text-anchor="end">{int(y_max)}</text>
      <text x="{pad_l - 6}" y="{y60 + 4}" font-size="10.5" fill="#047857" font-weight="700" text-anchor="end">60</text>
      <text x="{pad_l - 6}" y="{y48 + 4}" font-size="10.5" fill="#be123c" font-weight="700" text-anchor="end">48</text>
      <text x="{pad_l - 6}" y="{y_bot}" font-size="10.5" fill="#64748b" text-anchor="end">{int(y_min)}</text>
      <text x="{w - pad_r + 5}" y="{round((pad_t + y60) / 2 + 4, 1)}" font-size="10.5" font-weight="700" fill="#047857">우호</text>
      <text x="{w - pad_r + 5}" y="{round((y60 + y48) / 2 + 4, 1)}" font-size="10.5" font-weight="700" fill="#b45309">중립</text>
      <text x="{w - pad_r + 5}" y="{round((y48 + y_bot) / 2 + 4, 1)}" font-size="10.5" font-weight="700" fill="#be123c">방어</text>
      {sp_line}
      <polygon points="{area}" fill="url(#tempAreaGrad)"/>
      <polyline points="{ma_poly}" fill="none" stroke="#d97706" stroke-opacity="0.72" stroke-width="1.5"/>
      <polyline points="{poly}" fill="none" stroke="#0f766e" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="{lx}" cy="{ly}" r="7" fill="{end_col}" fill-opacity="0.22"/>
      <circle cx="{lx}" cy="{ly}" r="4.2" fill="{end_col}" stroke="#ffffff" stroke-width="1.5"/>
      {x_ticks}
    </svg>
    """


def render_temp_trend_section(result: dict[str, Any]) -> str:
    """Interactive Historical Market Temperature Trend Chart (1M / 3M / 6M / 1Y Daily + 3Y / 10Y Weekly)."""
    market = result["market"]
    bt = result.get("backtest") or {}
    history_rows = [r for r in (result.get("history") or []) if _opt_score(r.get("market_score")) is not None]

    raw_cur_sc = _opt_score(getattr(market, "score", None))
    cur_score = round(raw_cur_sc, 1) if raw_cur_sc is not None else None
    cur_state_label = market_state_only_label(cur_score)
    cur_full_label = str(getattr(market, "label", "") or cur_state_label)
    cur_sp = round(float(find_regime_row(result, "S&P 500 Index").get("value") or 0), 1)
    cur_ks = round(float(find_regime_row(result, "KOSPI Index").get("value") or 0), 1)
    cur_fx = round(float(find_regime_row(result, "USD/KRW").get("value") or 0), 1)
    cur_vix = round(float(find_regime_row(result, "VIX").get("value") or 0), 1)
    cur_y10 = round(float(find_regime_row(result, "US 10Y Yield").get("value") or 0), 2)
    today_str = datetime.now().strftime("%Y-%m-%d")

    live_map: dict[str, float] = {}
    for r in history_rows:
        d_str = str(r.get("date") or "")
        sc_h = _opt_score(r.get("market_score"))
        if d_str and sc_h is not None:
            live_map[d_str] = round(sc_h, 1)

    daily_series: list[dict[str, Any]] = []
    for row in bt.get("daily_series") or []:
        d_key = str(row.get("d") or "")
        if not d_key:
            continue
        item = dict(row)
        item["s"] = round(sc_item, 1) if (sc_item := _opt_score(item.get("s"))) is not None else None
        if d_key in live_map:
            item["s"] = live_map[d_key]
            item["live"] = 1
        daily_series.append(item)

    if not daily_series:
        for r in history_rows:
            sc_h = _opt_score(r.get("market_score"))
            daily_series.append(
                {
                    "d": str(r.get("date") or today_str),
                    "s": round(sc_h, 1) if sc_h is not None else None,
                    "sp": cur_sp,
                    "ks": cur_ks,
                    "vix": cur_vix,
                    "y10": cur_y10,
                    "fx": cur_fx,
                    "live": 1,
                }
            )

    live_point = {
        "d": today_str,
        "s": cur_score,
        "sp": cur_sp or (daily_series[-1].get("sp", 0) if daily_series else 0),
        "ks": cur_ks or (daily_series[-1].get("ks", 0) if daily_series else 0),
        "vix": cur_vix or (daily_series[-1].get("vix", 0) if daily_series else 0),
        "y10": cur_y10 or (daily_series[-1].get("y10", 0) if daily_series else 0),
        "fx": cur_fx or (daily_series[-1].get("fx", 0) if daily_series else 0),
        "live": 1 if cur_score is not None else 0,
    }
    if cur_score is not None:
        if daily_series and str(daily_series[-1].get("d", "")) >= today_str:
            daily_series[-1] = live_point
        else:
            daily_series.append(live_point)

    weekly_series: list[dict[str, Any]] = []
    for r in bt.get("weekly_series") or []:
        if r.get("d"):
            item_w = dict(r)
            item_w["s"] = round(sc_w, 1) if (sc_w := _opt_score(item_w.get("s"))) is not None else None
            weekly_series.append(item_w)
    if weekly_series:
        if cur_score is not None:
            if str(weekly_series[-1].get("d", "")) >= today_str:
                weekly_series[-1] = {**weekly_series[-1], **live_point}
            else:
                weekly_series.append({**live_point, "w": "현재"})
    else:
        weekly_series = list(daily_series)

    # Compute 10Y percentile & recent momentum strictly over non-null scores (preserving 0.0)
    w_scores = [sc for sc in (_opt_score(r.get("s")) for r in weekly_series) if sc is not None]
    avg_10y: float | None = round(sum(w_scores) / len(w_scores), 1) if w_scores else None
    pct_10y: int | None = (
        round(sum(1 for v in w_scores if v < cur_score) / len(w_scores) * 100)
        if (w_scores and cur_score is not None)
        else None
    )

    valid_daily_scores = [sc for sc in (_opt_score(r.get("s")) for r in daily_series) if sc is not None]

    def delta_n(back_n: int) -> float | None:
        if cur_score is None or not valid_daily_scores:
            return None
        ref_sc = valid_daily_scores[0] if len(valid_daily_scores) <= back_n else valid_daily_scores[-1 - back_n]
        return round(cur_score - ref_sc, 1)

    d_1w = delta_n(5)
    d_1m = delta_n(21)
    d_3m = delta_n(63)
    if d_1m is None or d_1w is None:
        trend_badge, trend_tone = "⏸️ 시계열 미산출", "caution"
        trend_obs = "유효한 시장 온도 시계열 데이터가 확보되면 추세 진단이 표시됩니다."
        trend_advice = ""
    elif d_1m >= 2.5 and d_1w >= -0.5:
        trend_badge, trend_tone = "📈 온기 회복(상승) 추세", "positive"
        trend_obs = "한 달 전보다 시장 온도가 뚜렷이 올라오며 투자 심리와 여건이 개선되는 흐름입니다."
        trend_advice = ""
    elif d_1m <= -2.5 and d_1w <= 0.5:
        trend_badge, trend_tone = "📉 온도 하강(냉각) 추세", "negative"
        trend_obs = "최근 한 달간 금리·변동성 부담 등으로 시장 온도가 하강하는 흐름입니다."
        trend_advice = "추격 매수보다 현금·방어 비중 관리가 유리합니다."
    elif d_1w >= 1.8:
        trend_badge, trend_tone = "🌤️ 단기 반등 시도", "positive"
        trend_obs = "최근 1주일 사이 단기 온기가 되살아나고 있습니다."
        trend_advice = "50~60점 안착 여부를 확인하며 분할 접근하세요."
    elif d_1w <= -1.8:
        trend_badge, trend_tone = "🌥️ 단기 숨고르기(둔화)", "caution"
        trend_obs = "최근 1주일 사이 시장 온도가 빠르게 낮아졌습니다."
        trend_advice = "급하게 비중을 늘리기보다 바닥 진정을 먼저 확인하세요."
    else:
        trend_badge, trend_tone = "➡️ 박스권 탐색 추세", "caution"
        trend_obs = "시장 온도가 큰 추세 이탈 없이 좁은 범위에서 다음 경제지표·실적 분기점을 기다리고 있습니다."
        trend_advice = ""

    one_year_rows = daily_series[-252:]
    oy_scores = [sc for sc in (_opt_score(r.get("s")) for r in one_year_rows) if sc is not None]

    def fmt_signed(v: float | None) -> str:
        if v is None:
            return "미산출"
        return f"+{v:.1f}점" if v > 0 else f"{v:.1f}점"

    if oy_scores:
        oy_min, oy_max = round(min(oy_scores), 1), round(max(oy_scores), 1)
        oy_avg = round(sum(oy_scores) / len(oy_scores), 1)
        oy_n = len(oy_scores)
        bull_pct = round(sum(1 for v in oy_scores if v >= 60.0) / oy_n * 100)
        def_pct = round(sum(1 for v in oy_scores if v < 48.0) / oy_n * 100)
        neu_pct = max(0, 100 - bull_pct - def_pct)
        range_kpi_val_html = f"{oy_min:.1f}점 ~ {oy_max:.1f}점"
        diff_vs_oy = round(cur_score - oy_avg, 1) if cur_score is not None else None
        range_kpi_sub_html = f"기간 평균 <b>{oy_avg:.1f}점</b> · 현재 평균 대비 {fmt_signed(diff_vs_oy)}"
        zone_bar_html = (
            f'<i style="width:{bull_pct}%;background:#10b981" title="우호 {bull_pct}%"></i>'
            f'<i style="width:{neu_pct}%;background:#f59e0b" title="중립 {neu_pct}%"></i>'
            f'<i style="width:{def_pct}%;background:#f43f5e" title="방어 {def_pct}%"></i>'
        )
        zone_sub_html = f"🟢 우호 {bull_pct}% · 🟡 중립 {neu_pct}% · 🔴 방어 {def_pct}%"
    else:
        range_kpi_val_html = "미산출"
        range_kpi_sub_html = "유효 시장 온도 시계열 데이터가 없습니다."
        zone_bar_html = ""
        zone_sub_html = "데이터 미산출"

    cur_score_txt = f"{cur_score:.1f}점" if cur_score is not None else "미산출"
    avg_10y_txt = f"10년 평균 {avg_10y:.1f}점" if avg_10y is not None else "10년 평균 미산출"
    pct_10y_txt = f"과거 10년 중 하위 <b>{pct_10y}%</b> 위치 · {avg_10y_txt}" if pct_10y is not None else avg_10y_txt

    measured_count = sum(1 for r in daily_series if r.get("live") == 1 and _opt_score(r.get("s")) is not None)
    chart_payload = {
        "current": live_point,
        "current_label": cur_state_label,
        "avg_10y": avg_10y,
        "pct_10y": pct_10y,
        "measured_count": measured_count,
        "daily": daily_series,
        "weekly": weekly_series,
        "milestones": [
            {"d": "2018-12-21", "label": "미중 무역분쟁 저점"},
            {"d": "2020-03-20", "label": "코로나19 팬데믹 충격"},
            {"d": "2021-11-05", "label": "유동성 강세장 고점"},
            {"d": "2022-10-14", "label": "고물가·금리인상 바닥"},
            {"d": "2024-08-09", "label": "엔캐리 청산 발작"},
        ],
    }
    safe_json = json.dumps(chart_payload, ensure_ascii=False).replace("</", "<\\/")

    return f"""
    <section class="partition temp-trend-section" id="temp-trend">
      <div class="partition-head" style="margin-bottom:0.85rem">
        <div>
          <span class="eyebrow">🌡️ 과거 시점별 시장 온도 추세 레이더 (6종 시장 대용치 재구성 + 실측 저장 {measured_count}일 연동)</span>
          <h2>시장 온도 과거 추세 &amp; 국면 변화 차트</h2>
          <p>단기(1개월~1년 일별)부터 장기(3년~10년 주간)까지 시장 온도의 흐름을 점검합니다. 수집 개시 이전 구간은 동일 6종 시장 종가 대용치(Historical Proxy)로 각 시점까지의 관측 종가만 사용해 재구성한 값이며, 실제 운용 수집분({measured_count}일)은 실측 온도로 표시됩니다.</p>
        </div>
        <b class="tag {trend_tone}" id="temp-trend-verdict-badge">{trend_badge}</b>
      </div>

      <div class="temp-kpi-grid">
        <div class="temp-kpi-card">
          <span>현재 온도 &amp; 10년 내 위치</span>
          <strong>{cur_score_txt} <small>(<span class="live-rec-only">{esc(cur_full_label)}</span><span class="rec-gated-only">{esc(cur_state_label)}</span>)</small></strong>
          <p>{pct_10y_txt}</p>
        </div>
        <div class="temp-kpi-card">
          <span>최근 온도 변화 속도</span>
          <strong>1주 {fmt_signed(d_1w)} · 1개월 {fmt_signed(d_1m)}</strong>
          <p>3개월 전 대비 <b>{fmt_signed(d_3m)}</b> · {esc(trend_badge.split(' ', 1)[-1])}</p>
        </div>
        <div class="temp-kpi-card">
          <span id="temp-range-kpi-title">최근 1년 온도 범위</span>
          <strong id="temp-range-kpi-val">{range_kpi_val_html}</strong>
          <p id="temp-range-kpi-sub">{range_kpi_sub_html}</p>
        </div>
        <div class="temp-kpi-card">
          <span id="temp-zone-kpi-title">최근 1년 구간별 체류 비중</span>
          <div class="temp-zone-mini-bar" id="temp-zone-mini-bar">
            {zone_bar_html}
          </div>
          <p id="temp-zone-kpi-sub">{zone_sub_html}</p>
        </div>
      </div>

      <div class="temp-controls-bar">
        <div class="temp-period-group" role="group" aria-label="차트 기간 선택">
          <button type="button" class="temp-period-btn" data-temp-period="1M">1개월</button>
          <button type="button" class="temp-period-btn" data-temp-period="3M">3개월</button>
          <button type="button" class="temp-period-btn" data-temp-period="6M">6개월</button>
          <button type="button" class="temp-period-btn active" data-temp-period="1Y">1년</button>
          <button type="button" class="temp-period-btn" data-temp-period="3Y">3년</button>
          <button type="button" class="temp-period-btn" data-temp-period="10Y">10년 전체</button>
        </div>
        <div class="temp-overlay-group" role="group" aria-label="지수 비교선 선택">
          <button type="button" class="temp-overlay-btn active" data-temp-overlay="sp">🇺🇸 S&amp;P500 비교선</button>
          <button type="button" class="temp-overlay-btn" data-temp-overlay="ks">🇰🇷 코스피 비교선</button>
          <button type="button" class="temp-overlay-btn" data-temp-overlay="none">온도만 보기</button>
        </div>
      </div>

      <div class="temp-inspector-bar" id="temp-chart-inspector">
        <span>📍 <strong>현재 ({esc(today_str)})</strong> · 시장 온도 <strong style="color:var(--accent)">{cur_score_txt} (<span class="live-rec-only">{esc(cur_full_label)}</span><span class="rec-gated-only">{esc(cur_state_label)}</span>)</strong></span>
        <span>🇺🇸 S&amp;P500 <b>{fmt(live_point['sp'], 1)}</b> · 🇰🇷 코스피 <b>{fmt(live_point['ks'], 1)}</b> · 미10년금리 <b>{fmt(live_point['y10'], 2)}%</b> · VIX <b>{fmt(live_point['vix'], 1)}</b> · 환율 <b>{fmt(live_point['fx'], 0)}원</b></span>
      </div>

      <div class="temp-chart-stage" id="temp-chart-stage">
        {_build_initial_temp_svg(daily_series)}
      </div>

      <div class="temp-legend-row">
        <span><i class="leg-line main"></i> 시장 온도 (0~100점)</span>
        <span><i class="leg-line ma"></i> 추세 평균선 (단기 노이즈 제거)</span>
        <span id="temp-overlay-legend"><i class="leg-line idx"></i> S&amp;P 500 지수 흐름 (비교용)</span>
        <span>🟢 <b>60점↑</b> 우호 구간<span class="live-rec-only">(분할매수 유리)</span> · 🟡 <b>48~59점</b> 중립 구간<span class="live-rec-only">(선별 대응)</span> · 🔴 <b>48점↓</b> 방어 구간<span class="live-rec-only">(현금 확보)</span></span>
      </div>

      <div class="meaning-callout" style="margin-top:0.75rem">
        <strong>💡 현재 추세 한 줄 해석:</strong> {esc(trend_obs)}{f' <span class="live-rec-only">{esc(trend_advice)}</span>' if trend_advice else ''}
        <span style="color:var(--muted);font-size:0.85rem"> (차트 위를 마우스나 손가락으로 터치하면 해당 날짜의 당시 시장 온도와 지수·금리·환율을 바로 볼 수 있습니다.)</span>
      </div>
      <script type="application/json" id="market-temp-json">{safe_json}</script>
    </section>
    """


def read_refresh_status() -> dict[str, Any]:
    if not REFRESH_STATUS_PATH.exists():
        return {"status": "아직 새로고침 전", "progress": 0, "steps": [], "errors": []}
    try:
        return json.loads(REFRESH_STATUS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"status": "상태 파일 확인 필요", "progress": 0, "steps": [], "errors": []}


def latest_data_stamp(result: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Separate completed file update timestamp from strict 4-core-source decision validity:
    - File updated timestamp uses ONLY completed timestamps (`finished_at` / `generated_at`, NEVER `started_at`).
    - Decision validity (`decision_basis_at`, `decision_expires_at`, `decision_valid`) is computed strictly
      from the 4 required core decision sources (`external_snapshot` 84h, `daily_digest` 84h,
      `deep_research` 84h, `regulatory_snapshot` 168h) and NEVER extended by `screener` or `started_at`.
    """
    data_dir = BASE_DIR / "data"
    now_dt = datetime.now().astimezone()
    file_candidates: list[datetime] = []

    def _parse_iso(val: Any) -> datetime | None:
        if not val:
            return None
        try:
            dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
            return dt.astimezone()
        except ValueError:
            return None

    def _record_file_ts(val: Any) -> None:
        dt = _parse_iso(val)
        if dt is not None and (dt - now_dt).total_seconds() <= 300:
            file_candidates.append(dt)

    def _read_json_dict(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            return obj if isinstance(obj, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    if isinstance(result, dict):
        ref_obj = result.get("refresh_status") if isinstance(result.get("refresh_status"), dict) else {}
        _record_file_ts(ref_obj.get("finished_at"))
        ext_obj = result.get("external_snapshot") if isinstance(result.get("external_snapshot"), dict) else {}
        dg_obj = result.get("daily_digest") if isinstance(result.get("daily_digest"), dict) else {}
        dr_obj = result.get("deep_research") if isinstance(result.get("deep_research"), dict) else {}
        reg_obj = result.get("regulatory_snapshot") if isinstance(result.get("regulatory_snapshot"), dict) else {}
        sc_obj = result.get("screener") if isinstance(result.get("screener"), dict) else {}
    else:
        for fname in ("last_refresh.json", "last_quick_refresh.json"):
            _record_file_ts(_read_json_dict(data_dir / fname).get("finished_at"))
        ext_obj = _read_json_dict(data_dir / "external_snapshot.json")
        dg_obj = _read_json_dict(data_dir / "daily_digest.json")
        dr_obj = _read_json_dict(data_dir / "deep_research.json")
        reg_obj = _read_json_dict(data_dir / "regulatory_snapshot.json")
        sc_obj = _read_json_dict(data_dir / "screener_snapshot.json")

    for sub in (ext_obj, dr_obj, reg_obj, sc_obj):
        _record_file_ts(sub.get("generated_at"))
    dg_summary = dg_obj.get("summary") if isinstance(dg_obj.get("summary"), dict) else {}
    _record_file_ts(dg_summary.get("generated_at"))

    # Strict 4-core-source decision validity check
    core_specs = (
        (
            "external_snapshot",
            ext_obj.get("generated_at"),
            84,
            (int(ext_obj.get("live_item_count") or 0) >= 6 or len(ext_obj.get("items") or []) >= 6),
        ),
        (
            "daily_digest",
            dg_summary.get("generated_at"),
            84,
            (
                int(dg_summary.get("usable_item_count") or dg_summary.get("item_count") or 0) >= 12
                or len(dg_obj.get("items") or []) >= 12
            ),
        ),
        (
            "deep_research",
            dr_obj.get("generated_at"),
            84,
            len(dr_obj.get("items") or []) >= 1,
        ),
        (
            "regulatory_snapshot",
            reg_obj.get("generated_at"),
            168,
            len(reg_obj.get("items") or []) >= 1,
        ),
    )

    core_complete = True
    exp_candidates: list[datetime] = []
    for _, gen_val, max_hours, count_ok in core_specs:
        dt = _parse_iso(gen_val)
        if dt is None or not count_ok or (dt - now_dt).total_seconds() > 300:
            core_complete = False
            break
        exp_candidates.append(dt + timedelta(hours=max_hours))

    if core_complete and len(exp_candidates) == 4:
        earliest_exp_dt = min(exp_candidates)
        effective_basis_dt = earliest_exp_dt - timedelta(hours=84)
        decision_expires_at = earliest_exp_dt.isoformat(timespec="seconds")
        decision_basis_at = effective_basis_dt.isoformat(timespec="seconds")
        decision_valid = now_dt <= earliest_exp_dt
    else:
        decision_expires_at = ""
        decision_basis_at = ""
        decision_valid = False

    if file_candidates:
        best_file_dt = max(file_candidates)
        file_updated_at = best_file_dt.isoformat(timespec="seconds")
        hm_str = best_file_dt.strftime("%m/%d %H:%M")
    else:
        file_updated_at = ""
        hm_str = ""

    m_score: float | None = None
    m_label = ""
    if result and result.get("market") is not None:
        raw_ms = _opt_score(getattr(result["market"], "score", None))
        m_score = round(raw_ms, 1) if raw_ms is not None else None
        m_label = str(getattr(result["market"], "label", "") or "")
    else:
        hist_p = data_dir / "score_history.json"
        if hist_p.exists():
            try:
                hist_rows = json.loads(hist_p.read_text(encoding="utf-8"))
                if isinstance(hist_rows, list) and hist_rows:
                    raw_ms = _opt_score(hist_rows[-1].get("market_score"))
                    m_score = round(raw_ms, 1) if raw_ms is not None else None
                    m_label = str(hist_rows[-1].get("market_label") or "")
            except (OSError, ValueError, json.JSONDecodeError):
                pass

    score_tok = f"{m_score:.1f}" if m_score is not None else "-"
    stamp = f"{file_updated_at or 'missing'}|{score_tok}|{APP_VERSION}"
    return {
        "stamp": stamp,
        "updated_at": decision_basis_at,
        "file_updated_at": file_updated_at,
        "decision_basis_at": decision_basis_at,
        "decision_expires_at": decision_expires_at,
        "decision_valid": decision_valid,
        "updated_hm": hm_str,
        "market_score": m_score,
        "market_label": m_label,
        "version": APP_VERSION,
    }


def refresh_running() -> bool:
    return bool(REFRESH_THREAD and REFRESH_THREAD.is_alive())


def run_refresh_background() -> None:
    global REFRESH_THREAD
    try:
        from refresh_all import run_refresh_all

        run_refresh_all()
    finally:
        with REFRESH_LOCK:
            REFRESH_THREAD = None


def start_refresh() -> bool:
    global REFRESH_THREAD
    with REFRESH_LOCK:
        if refresh_running():
            return False
        REFRESH_THREAD = threading.Thread(target=run_refresh_background, name="investment-refresh", daemon=True)
        REFRESH_THREAD.start()
        return True


def quick_refresh_running() -> bool:
    return bool(QUICK_THREAD and QUICK_THREAD.is_alive())


def _run_quick_background() -> None:
    global QUICK_THREAD
    try:
        from refresh_all import run_quick_quote_sync

        run_quick_quote_sync()
    finally:
        with QUICK_LOCK:
            QUICK_THREAD = None


def start_quick_refresh() -> bool:
    global QUICK_THREAD
    if refresh_running():
        return False
    with QUICK_LOCK:
        if quick_refresh_running():
            return False
        QUICK_THREAD = threading.Thread(target=_run_quick_background, name="quick-quote-sync", daemon=True)
        QUICK_THREAD.start()
        return True


def _parse_iso_local(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            return dt.astimezone().replace(tzinfo=None)
        return dt
    except ValueError:
        return None


def _is_active_market_window(now: datetime) -> bool:
    if now.weekday() >= 5:
        return False
    hm = now.hour * 60 + now.minute
    kr_open = (8 * 60 + 50) <= hm <= (16 * 60)
    us_open = hm >= (22 * 60) or hm <= (5 * 60 + 15)
    return kr_open or us_open


def _auto_scheduler_loop() -> None:
    """
    In-process smart multi-timezone scheduler + missed-slot auto-catchup + lightweight quote sync.
    """
    import time as _time
    from app_settings import load_settings, normalize_schedule_times

    global LAST_AUTO_TRIGGER_TS, LAST_AUTO_QUICK_TS
    _time.sleep(8.0)
    while True:
        try:
            cfg = load_settings().get("scheduler", {})
            slots = normalize_schedule_times(cfg.get("times") or cfg.get("time"))
            auto_catchup = bool(cfg.get("auto_catchup", True))
            max_age_h = float(cfg.get("catchup_max_age_hours", 6) or 6)
            quick_min = int(cfg.get("quick_quote_interval_minutes", 30) or 0)

            now = datetime.now()
            now_ts = _time.time()
            ref = read_refresh_status()
            last_fin = _parse_iso_local(ref.get("finished_at") or ref.get("started_at"))

            # 1. Exact slot trigger or missed-slot / stale auto-catchup (20m cooldown guard)
            if not refresh_running() and (now_ts - LAST_AUTO_TRIGGER_TS) >= 1200:
                cur_hm = now.strftime("%H:%M")
                need_full = False
                if cur_hm in slots and (last_fin is None or (now - last_fin).total_seconds() > 1500):
                    need_full = True
                elif auto_catchup:
                    if last_fin is None or (now - last_fin).total_seconds() > max_age_h * 3600:
                        need_full = True
                    else:
                        for sl in slots:
                            sh, sm = (int(x) for x in sl.split(":"))
                            slot_dt = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
                            if slot_dt <= now and last_fin < slot_dt:
                                need_full = True
                                break
                if need_full:
                    LAST_AUTO_TRIGGER_TS = now_ts
                    start_refresh()

            # 2. Lightweight 5-second market/KIS-supply/portfolio quote sync during KR/US market hours
            if (
                quick_min >= 10
                and not refresh_running()
                and not quick_refresh_running()
                and _is_active_market_window(now)
                and (now_ts - LAST_AUTO_QUICK_TS) >= quick_min * 60
                and (last_fin is None or (now - last_fin).total_seconds() >= 600)
            ):
                LAST_AUTO_QUICK_TS = now_ts
                start_quick_refresh()
        except Exception:
            pass
        _time.sleep(45.0)


def start_auto_scheduler_daemon() -> None:
    threading.Thread(target=_auto_scheduler_loop, name="smart-multi-scheduler", daemon=True).start()


def find_regime_row(result: dict[str, Any], name: str) -> dict[str, Any]:
    for rows in result.get("market_regime", {}).values():
        for row in rows:
            if row.get("name") == name:
                return row
    return {}


# ---------------------------------------------------------------------------
# TAB 1: 핵심 전망 & 미래 시나리오 (Outlook, Meaning & 729-Path Scenarios)
# ---------------------------------------------------------------------------
def render_market_monitor(result: dict[str, Any]) -> str:
    sections = []
    for group, rows in result.get("market_regime", {}).items():
        body = []
        for row in rows:
            name = INDICATOR_LABELS.get(str(row.get("name")), str(row.get("name")))
            description = INDICATOR_DESCRIPTIONS.get(str(row.get("name")), str(row.get("purpose", "")))
            signal = SIGNAL_LABELS.get(str(row.get("signal")), str(row.get("signal", "")))
            score = "점수 제외" if row.get("usable") is False else ("-" if row.get("score") is None else f"{fmt(row.get('score'), 0)}점")
            source = row.get("source") or "출처 미확인"
            source_html = f'<a href="{esc(row.get("source_url"))}" target="_blank" rel="noreferrer">{esc(source)} ↗</a>' if row.get("source_url") else esc(source)
            body.append(
                f"""
                <tr>
                  <td><strong>{esc(name)}</strong> {help_button(description, name + ' 설명')}<span>{esc(description)}</span></td>
                  <td><strong>{fmt(row.get('value'))}</strong> <small style="display:inline">{esc(row.get('unit', ''))}</small></td>
                  <td><b class="tag {tone_class(signal)}">{esc(signal)}</b><span>{score}</span></td>
                  <td class="nowrap-cell"><b class="tag {tone_class(row.get('freshness', ''))}">{esc(row.get('freshness_label') or row.get('freshness', '-'))}</b><span>{esc(str(row.get('last_updated') or '-')[:19])}</span></td>
                  <td>{source_html}</td>
                </tr>
                """
            )
        sections.append(
            f"<h4 style='margin:1rem 0 0.4rem'>{esc(GROUP_LABELS.get(group, group))}</h4><div class='table-wrap'><table><thead><tr><th>지표 및 의미</th><th>현재값</th><th>신호</th><th>최신성</th><th>출처</th></tr></thead><tbody>{''.join(body)}</tbody></table></div>"
        )
    return "".join(sections)


def render_outlook_tab(result: dict[str, Any]) -> str:
    center = result.get("decision_center", {})
    market = result["market"]
    forecast = result.get("forecast", {})
    headline = forecast.get("headline", {})
    takeaways = forecast.get("takeaways", [])
    drivers = forecast.get("drivers", [])
    scen_data = forecast.get("scenarios", {})
    top_scenarios = scen_data.get("top_scenarios", [])
    tail = scen_data.get("tail_risk", {})
    all_scenarios = scen_data.get("all_scenarios", [])

    decision_status = str(center.get("status", "")).strip()
    is_hold_gate = decision_status not in VALID_DECISION_MODES
    m_score_opt = _opt_score(getattr(market, "score", None))
    m_score_val = m_score_opt if m_score_opt is not None else 0.0
    marker_left = max(3.0, min(97.0, m_score_val))

    takeaway_cards = []
    for t in takeaways:
        if str(t.get("badge") or "") == "실전 행동 결론":
            takeaway_cards.append(
                f"""
                <div class="takeaway-card">
                  <span class="tag {esc(t.get('tone', 'caution'))} live-rec-only">{esc(t.get('badge'))}</span>
                  <span class="tag caution rec-gated-only">실전 행동 보류</span>
                  <strong class="live-rec-only">{esc(t.get('title'))}</strong>
                  <strong class="rec-gated-only">판단 보류 — 최신 시각 확인 후 표시</strong>
                  <p class="live-rec-only">{esc(t.get('meaning'))}</p>
                  <p class="rec-gated-only">데이터 유효 기한(84시간) 이내 및 정상 수집 확인 시에만 비중·행동 권고를 제공합니다.</p>
                </div>
                """
            )
        else:
            takeaway_cards.append(
                f"""
                <div class="takeaway-card">
                  <span class="tag {esc(t.get('tone', 'caution'))}">{esc(t.get('badge'))}</span>
                  <strong>{esc(t.get('title'))}</strong>
                  <p>{esc(t.get('meaning'))}</p>
                </div>
                """
            )
    takeaway_html = "".join(takeaway_cards)

    # Probability distribution bar across top scenarios
    palette = ["#0f766e", "#1d4ed8", "#d97706", "#7c3aed", "#64748b"]
    dist_segs = []
    dist_legends = []
    shown_sum = 0.0
    for idx, sc in enumerate(all_scenarios[:4]):
        p = float(sc.get("probability") or 0)
        shown_sum += p
        col = palette[idx]
        dist_segs.append(f'<span style="width:{p}%;background:{col}" title="{esc(sc.get("name"))}: {p}%"></span>')
        dist_legends.append(f'<span><i style="display:inline-block;width:10px;height:10px;border-radius:50%;background:{col};margin-right:4px"></i><b>{idx + 1}순위 {p}%</b> {esc(sc.get("name"))}</span>')
    rem = round(max(0.0, 100.0 - shown_sum), 1)
    if rem > 0:
        dist_segs.append(f'<span style="width:{rem}%;background:#94a3b8" title="기타 6개 시나리오 합산: {rem}%"></span>')
        dist_legends.append(f'<span><i style="display:inline-block;width:10px;height:10px;border-radius:50%;background:#94a3b8;margin-right:4px"></i>기타 6개 경로 합산 {rem}%</span>')

    # Primary Scenario #1 + Alternatives #2~#4
    primary_html = ""
    alt_cards = []
    for idx, sc in enumerate(top_scenarios):
        if idx == 0:
            primary_html = f"""
            <article class="scenario-primary">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.8rem;flex-wrap:wrap">
                <div>
                  <span class="prob-pill top1">🏆 {esc(sc.get('rank_label'))} · 모형 비중 {fmt(sc.get('probability'), 1)}%</span>
                  <h3 style="font-size:1.38rem;margin:0.55rem 0 0.35rem">{esc(sc.get('name'))}</h3>
                </div>
                <b class="tag {esc(sc.get('tone', 'caution'))} live-rec-only">{esc(sc.get('horizon'))} · {'' if is_hold_gate else esc(sc.get('cash_guide'))}</b>
                <b class="tag caution rec-gated-only">{esc(sc.get('horizon'))} · 비중 권고 보류</b>
              </div>
              <p style="font-size:1.02rem;font-weight:600;margin-bottom:0.5rem">{esc(sc.get('summary'))}</p>
              <p style="font-size:0.9rem;color:var(--ink-2)"><strong>데이터 근거:</strong> {esc(sc.get('why_likely'))}</p>
              <div class="scenario-meta-grid">
                <div class="scenario-box"><strong>🟢 이 시나리오에서 유리한 곳</strong>{esc(sc.get('beneficiaries'))}</div>
                <div class="scenario-box"><strong>🔴 이 시나리오에서 조심할 곳</strong>{esc(sc.get('vulnerable'))}</div>
                <div class="scenario-box"><strong>🧭 일반 투자자 행동 지침</strong><span class="live-rec-only">{esc('데이터 갱신 확인 후 행동 지침을 적용하세요.' if is_hold_gate else sc.get('action_plan'))}</span><span class="rec-gated-only">데이터 유효 기한 만료 또는 판단 보류 상태이므로 행동 지침을 표시하지 않습니다.</span></div>
                <div class="scenario-box"><strong>🔄 시나리오가 바뀌는 전환 신호</strong>{esc(sc.get('trigger_to_watch'))}</div>
              </div>
            </article>
            """
        else:
            alt_cards.append(
                f"""
                <article class="scenario-card">
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap">
                    <span class="prob-pill">{idx + 1}순위 · {fmt(sc.get('probability'), 1)}%</span>
                    <b class="tag {esc(sc.get('tone', 'caution'))}">{esc(sc.get('horizon'))}</b>
                  </div>
                  <h3 style="font-size:1.08rem">{esc(sc.get('name'))}</h3>
                  <p style="font-size:0.9rem;color:var(--ink-2)">{esc(sc.get('summary'))}</p>
                  <div class="scenario-box"><strong>왜 가능성이 있나?</strong>{esc(sc.get('why_likely'))}</div>
                  <div class="scenario-box"><strong>유리한 업종 / 행동 전략</strong><b>유리:</b> {esc(sc.get('beneficiaries'))}<br><span class="live-rec-only"><b>대응:</b> {esc(sc.get('action_plan'))}</span><span class="rec-gated-only"><b>대응:</b> 판단 보류 (데이터 최신성 확인 필요)</span></div>
                  <small style="color:var(--muted)"><strong>전환 신호:</strong> {esc(sc.get('trigger_to_watch'))}</small>
                </article>
                """
            )

    tail_html = ""
    if tail and not scen_data.get("tail_in_top_scenarios"):
        tail_prob_num = float(tail.get("probability") or 0.0)
        tail_prefix = (
            "🚨 비중 상승 중인 비상 시나리오"
            if tail_prob_num >= 12.0
            else "🚨 상시 점검할 꼬리위험 시나리오"
        )
        tail_html = f"""
        <div class="tail-banner">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.3rem">
            <strong>{tail_prefix}: {esc(tail.get('name'))} (현재 모형 비중 {fmt(tail.get('probability'), 1)}% · 전체 {tail.get('rank', '-')}위)</strong>
            <span class="tag negative">계좌 생존 안전장치</span>
          </div>
          <p style="font-size:0.9rem;color:var(--ink-2)">{esc(tail.get('summary'))} — <strong>발동 경보 기준:</strong> {esc(tail.get('trigger_to_watch'))}</p>
        </div>
        """

    driver_cards = "".join(
        f"""
        <article class="driver-card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem">
            <strong>{esc(d.get('title'))}</strong>
            <b class="tag {esc(d.get('tone'))}">{esc(d.get('state_label'))}</b>
          </div>
          <div style="font-size:0.95rem;font-weight:700;color:var(--blue)">{esc(d.get('key_figure'))}</div>
          <div class="score-bar-row" style="grid-template-columns:58px 1fr 44px">
            <span style="color:var(--muted);font-size:0.8rem">우호 점수</span>
            <div class="score-track"><div class="score-fill {score_tone(d.get('score'))}" style="width:{max(6, min(100, float(d.get('score') or 50)))}%"></div></div>
            <b style="text-align:right">{fmt(d.get('score'), 0)}점</b>
          </div>
          <p class="driver-meaning"><strong>무슨 의미인가요?</strong><br>{esc(d.get('meaning'))}</p>
        </article>
        """
        for d in drivers
    )

    # Upcoming Turning-Point Schedule (strictly future >= today, deduplicated)
    today_ymd = datetime.now().strftime("%Y-%m-%d")
    econ = result.get("external_snapshot", {}).get("economic_calendar") or []
    events = [
        ev
        for ev in (result.get("research_desk", {}).get("event_radar") or [])
        if ev.get("urgency") in {"임박", "예정"} and str(ev.get("date") or "")[:10] >= today_ymd
    ]
    combined_events = []
    for e in econ:
        e_dt = str(e.get("date", ""))[:10]
        e_nm = str(e.get("name", "")).strip()
        if e_dt and e_dt >= today_ymd and e_nm:
            combined_events.append((e_dt, "거시 발표", e_nm, e.get("source_url", "")))
    for ev in events[:6]:
        tkr = ev.get("ticker", "")
        ev_dt = str(ev.get("date", ""))[:10]
        title = ev.get("name") if tkr == "거시" else f"{stock_ko_label(tkr, ev.get('name'))} {ev.get('type', '실적')}"
        if ev_dt >= today_ymd:
            combined_events.append((ev_dt, str(ev.get("type", "일정")), str(title).strip(), ev.get("url", "")))
    unique_sched = []
    seen_sched = set()
    for item in sorted(combined_events, key=lambda x: x[0] or "9999"):
        norm_title = re.sub(r"\s+", " ", item[2]).lower()
        key = (item[0], norm_title)
        if key not in seen_sched:
            seen_sched.add(key)
            unique_sched.append(item)

    sched_html = "".join(
        f"""
        <div style="padding:0.6rem 0;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:center;gap:0.6rem">
          <div>
            <small style="color:var(--muted)">{esc(dt)} · {esc(kind)}</small>
            <div>{f'<a href="{esc(url)}" target="_blank" rel="noreferrer"><strong>{esc(title)} ↗</strong></a>' if url else f'<strong>{esc(title)}</strong>'}</div>
          </div>
          <div>{dday_badge(dt)}</div>
        </div>
        """
        for dt, kind, title, url in unique_sched[:5]
    ) or '<p style="color:var(--muted)">예정된 주요 분기점 일정이 없습니다.</p>'

    kospi = find_regime_row(result, "KOSPI Index")
    kosdaq = find_regime_row(result, "KOSDAQ Index")
    sp500 = find_regime_row(result, "S&P 500 Index")
    usdkrw = find_regime_row(result, "USD/KRW")
    weighted_groups = ("macro", "liquidity", "breadth", "risk", "crypto")
    weighted_regime_cnt = sum(len(result.get("market_regime", {}).get(g, [])) for g in weighted_groups)
    total_regime_cnt = sum(len(rows) for rows in result.get("market_regime", {}).values())
    ext_total_cnt = len(result.get("external_snapshot", {}).get("items") or [])
    extra_ref_cnt = max(0, ext_total_cnt - weighted_regime_cnt)
    ref_note = f" (+포지셔닝·교차자산·공식대조 {extra_ref_cnt}종 = 총 {ext_total_cnt}종 수집)" if extra_ref_cnt > 0 else ""
    risk_alerts = result.get("risk_alerts") or []
    raw_alert_total = int((risk_alerts[0].get("raw_total_count") if risk_alerts else 0) or len(risk_alerts))
    compressed_alerts_html = ""
    if risk_alerts:
        alert_cards = "".join(
            f"""
            <div class="scenario-box" style="border-left:4px solid {'var(--bad)' if a.get('level') == '높음' else 'var(--warn)'}">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;margin-bottom:0.25rem;flex-wrap:wrap">
                <strong>{esc(a.get('theme') or a.get('source'))}</strong>
                <div style="display:flex;gap:0.3rem;align-items:center">
                  {f'<span class="tag">{a.get("grouped_count")}개 지표 통합</span>' if int(a.get("grouped_count") or 1) > 1 else ''}
                  <b class="tag {'negative' if a.get('level') == '높음' else 'caution'}">위험도 {esc(a.get('level'))}</b>
                </div>
              </div>
              <p style="font-size:0.87rem;color:var(--ink-2);margin:0">{esc(a.get('observation')) + (f' <span class="live-rec-only">{esc(a.get("advice"))}</span>' if a.get('advice') else '') if a.get('observation') else f'<span class="live-rec-only">{esc(a.get("message"))}</span><span class="rec-gated-only">위험 지표 임계치 도달 여부를 확인 중입니다.</span>'}</p>
            </div>
            """
            for a in risk_alerts
        )
        compressed_alerts_html = f"""
        <section class="partition" id="risk-radar">
          <div class="partition-head">
            <div>
              <h2>🚨 지금 가장 주의할 핵심 위험 TOP {len(risk_alerts)} (세부 경고 {raw_alert_total}건 자동 압축)</h2>
              <p>비슷한 경고가 수십 개씩 나열되는 피로감을 없애고, 오늘 계좌에 실질적 부담을 주는 핵심 축만 묶었습니다.</p>
            </div>
          </div>
          <div class="grid-2" style="margin-bottom:0">{alert_cards}</div>
        </section>
        """
    else:
        compressed_alerts_html = """
        <section class="partition" id="risk-radar">
          <div class="partition-head">
            <div>
              <h2>🚨 핵심 위험 경보 점검</h2>
              <p>현재 임계치를 초과한 고위험 집중 경보가 감지되지 않았습니다.</p>
            </div>
          </div>
        </section>
        """

    return f"""
    <nav class="sub-jump-bar" aria-label="핵심 전망 빠른 이동">
      <button type="button" class="chip" data-jump-id="risk-radar">🚨 핵심 위험</button>
      <button type="button" class="chip" data-jump-id="turning-points">📅 주요 일정</button>
      <button type="button" class="chip" data-jump-id="scenarios">🔮 시나리오</button>
      <button type="button" class="chip" data-jump-id="temp-trend">🌡️ 온도 추세</button>
      <button type="button" class="chip" data-jump-id="backtest">📊 10년 검증</button>
    </nav>

    <section class="outlook-hero" id="decision">
      <div class="stale-hold-banner rec-gated-only" role="alert">
        <strong>⚠️ 데이터 유효 기한(84시간) 만료 · 판단 보류 또는 스크립트 미검증 상태:</strong> 오래되거나 시각이 검증되지 않은 투자 비중·종목 매수 권고를 모든 화면에서 자동 숨김 처리했습니다. 과거 수치·설명·수동 계산기는 계속 열람할 수 있으며, 최신 데이터로 새로고침하면 권고가 복원됩니다.
      </div>
      <div class="hero-top-split">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.6rem">
            <span class="hero-eyebrow">🔭 {scen_data.get('evaluated_combinations', 729)}가지 경로 종합 전망 · 데이터 기준일 {esc(result.get('as_of'))} · 운용 판단: <strong class="js-decision-status" style="color:#fde68a">판단 보류 (시각 확인 대기)</strong> {help_button('decision', '운용 판단 설명')}</span>
          </div>
          <h2>{esc(headline.get('title'))}</h2>
          {"".join(f'<div class="live-rec-only" style="background:rgba(15,23,42,0.52);border:1px solid rgba(253,230,138,0.34);border-radius:10px;padding:0.65rem 0.9rem;margin-bottom:0.65rem;display:grid;gap:0.28rem;font-size:0.88rem;color:#f8fafc"><strong style="color:#fde68a;font-size:0.83rem">📌 5초 만에 보는 오늘의 3줄 실전 결론</strong>' + "".join(f"<div>{esc(line)}</div>" for line in (headline.get("quick_3lines") or [])) + "</div>" for _ in [1] if headline.get("quick_3lines"))}
          <p class="hero-meaning" style="margin-bottom:0.65rem">{esc(headline.get('meaning'))}</p>
          <div style="display:flex;gap:0.6rem;flex-wrap:wrap;align-items:center;font-size:0.88rem;color:#cbd5e1">
            <span>🇰🇷 코스피 <strong style="color:#fff">{fmt(kospi.get('value'), 1)}</strong></span> ·
            {f'<span>코스닥 <strong style="color:#fff">{fmt(kosdaq.get("value"), 1)}</strong></span> ·' if kosdaq.get("value") else ''}
            <span>🇺🇸 S&amp;P500 <strong style="color:#fff">{fmt(sp500.get('value'), 1)}</strong></span> ·
            <span>💵 원/달러 <strong style="color:#fff">{fmt(usdkrw.get('value'), 1)}원</strong></span> ·
            <span class="live-rec-only" style="color:#fde68a;font-weight:700">{esc(headline.get('cash_guide'))}</span>
            <span class="rec-gated-only" style="color:#fda4af;font-weight:700">비중·매수 권고 보류 (최신 시각 확인 필요)</span>
          </div>
        </div>
        <div>
          {svg_speedometer_dial(m_score_opt, result.get("history", []))}
          <div style="text-align:center;font-size:0.81rem;color:#e2e8f0;margin-top:0.25rem;font-weight:700"><span class="live-rec-only">{esc(market.label)}</span><span class="rec-gated-only">{esc(market_state_only_label(m_score_opt))}</span> · <small style="font-weight:600;color:#cbd5e1">5대 핵심 그룹({weighted_regime_cnt}개 지표) 가중합산</small> {help_button('market_score', '시장 온도 설명')}</div>
        </div>
      </div>

      <div class="takeaway-grid">{takeaway_html}</div>
    </section>

    {render_temp_trend_section(result)}

    <section class="partition" id="scenarios">
      {section_heading('scenarios-head', f"앞으로 모형 가중치가 가장 높은 미래 시나리오 TOP 4 ({scen_data.get('evaluated_combinations', 729)}개 상태 조합 · 휴리스틱 동조화 모형)", "6대 핵심 동력(금리·물가·경기·신용·심리·환율/국내체감)의 상태 점수에 6×6 거시 동조화 및 복합위기 가중치를 결합해 산출한 모형 상대 비중(합계 100%)입니다.", 'scenarios')}
      <div class="prob-dist-bar">{''.join(dist_segs)}</div>
      <div class="prob-legend">{''.join(dist_legends)}</div>
      {primary_html}
      <div class="grid-3">{''.join(alt_cards)}</div>
      {tail_html}
    </section>

    {render_backtest_section(result)}

    <section class="partition" id="drivers">
      {section_heading('drivers-head', '전망을 좌우하는 6대 핵심 동력과 진짜 의미', f'점수에 직접 반영되는 5대 그룹 {weighted_regime_cnt}개 핵심 지표{ref_note}를 일반인이 이해하기 쉽게 6가지 테마로 묶어 해설합니다.', 'drivers')}
      <div class="grid-3">{driver_cards}</div>

      <details class="drawer" id="market">
        <summary>📋 시장·거시 모니터 원자료 전체 펼쳐보기 (전체 {total_regime_cnt}개 모니터 항목 · 점수 반영 {weighted_regime_cnt}개 · 실제 관측일·공식 출처)</summary>
        <p class="mobile-scroll-hint">↔ 표를 좌우로 밀어 관측일과 출처를 확인하세요</p>
        {render_market_monitor(result)}
      </details>
    </section>

    {compressed_alerts_html}

    <div class="grid-2">
      <section class="partition" id="turning-points" style="margin-bottom:0">
        <div class="partition-head">
          <div>
            <h2>📅 시나리오를 바꿀 다가오는 분기점 일정</h2>
            <p>이 발표 결과에 따라 1순위·2순위 시나리오 확률이 움직입니다.</p>
          </div>
          <button type="button" class="ghost" data-tab-target="news">전체 일정·뉴스 →</button>
        </div>
        {sched_html}
      </section>

      <section class="partition" style="margin-bottom:0">
        <div class="partition-head">
          <div>
            <h2>🧭 시장 온도 3단계 실전 행동 기준표</h2>
            <p>현재 온도({fmt(market.score, 1)}점)에 맞춰 주식과 현금 비중의 큰 원칙을 지킵니다.</p>
          </div>
          <button type="button" class="primary" data-tab-target="stocks">🏆 유망 산업·종목 전망 보기 →</button>
        </div>
        <div class="live-rec-only" style="display:flex;flex-direction:column;gap:0.55rem">
          <div class="scenario-box" style="{'border:2px solid var(--good);background:var(--good-bg)' if float(m_score_opt if m_score_opt is not None else -1) >= 60 else ''}">
            <strong>🟢 우호 구간 (60 ~ 100점) {'· 📍 현재 구간' if float(m_score_opt if m_score_opt is not None else -1) >= 60 else ''}</strong>
            권장 비중: 우량주·주도주 <b>70~75%</b> / 현금 <b>25~30%</b> — 거시·유동성·추세 부담이 완화된 구간이나 손실 한도 내에서 분할 접근합니다.
          </div>
          <div class="scenario-box" style="{'border:2px solid var(--warn);background:var(--warn-bg)' if 48 <= float(m_score_opt if m_score_opt is not None else -1) < 60 else ''}">
            <strong>🟡 중립·선별 구간 (48 ~ 59점) {'· 📍 현재 구간' if 48 <= float(m_score_opt if m_score_opt is not None else -1) < 60 else ''}</strong>
            권장 비중: 실적 우량주 <b>50~55%</b> / 현금·단기채 <b>45~50%</b> — 급등 추격은 피하고 목표가 분할 진입만 허용합니다.
          </div>
          <div class="scenario-box" style="{'border:2px solid var(--bad);background:var(--bad-bg)' if (m_score_opt is not None and m_score_opt < 48) else ''}">
            <strong>🔴 방어·경계 구간 (48점 미만) {'· 📍 현재 구간' if (m_score_opt is not None and m_score_opt < 48) else ''}</strong>
            권장 비중: 핵심 방어주 <b>30~40%</b> / 현금·안전대기자금 <b>60~70%</b> — 계좌 생존을 최우선으로 두고 바닥 다지기를 기다립니다.
          </div>
        </div>
        <div class="scenario-box rec-gated-only">
          <strong>⚠️ 판단 보류 (권장 비중 안내 숨김)</strong>
          데이터 유효 기한(84시간) 경과, 수집 보류 또는 스크립트 차단 상태에서는 구간별 주식·현금 비중 권고를 표시하지 않습니다.
        </div>
      </section>
    </div>
    """


# ---------------------------------------------------------------------------
# TAB 2: 유망 산업 & 종목 전망 (Sectors & Per-Stock Meaning + Scenarios)
# ---------------------------------------------------------------------------
def render_backtest_section(result: dict[str, Any]) -> str:
    bt = result.get("backtest") or {}
    buckets = bt.get("buckets") or []
    read_only = bool(result.get("_read_only"))
    if bt.get("status") != "검증 완료" or not buckets:
        btn_html = (
            ""
            if read_only
            else '<form method="post" action="/backtest/update"><input type="hidden" name="return_tab" value="outlook"><button class="primary" type="submit">📊 10년 백테스트 실행</button></form>'
        )
        return f"""
        <section class="partition" id="backtest">
          <div class="partition-head">
            <div>
              <h2>📊 과거 10년 실제 시장 데이터 백테스트 검증 성적표</h2>
              <p>시장 온도 모형이 과거 실제 상승장·폭락장에서 어떻게 작동했는지 6종 시장 가격 대용치로 검증합니다.</p>
            </div>
            {btn_html}
          </div>
          <p style="color:var(--muted)">아직 백테스트 결과 파일이 없습니다. PC 대시보드에서 전체 새로고침을 실행하면 최근 10년 한·미 주간 데이터로 즉시 검증합니다.</p>
        </section>
        """

    bull_b = next((b for b in buckets if b.get("id") == "bull"), buckets[0])
    def_b = next((b for b in buckets if b.get("id") == "defensive"), buckets[-1])
    bh = bt.get("buy_and_hold") or {}
    fx55 = bt.get("fixed_55_45") or {}
    st = bt.get("regime_strategy") or {}
    fwd_weeks = int(bt.get("forward_sample_weeks") or sum(int(b.get("sample_weeks", 0)) for b in buckets))
    eval_weeks = int(bt.get("evaluated_weeks") or 0)
    unmatured_weeks = max(0, eval_weeks - fwd_weeks)
    recheck_btn = (
        ""
        if read_only
        else '<form method="post" action="/backtest/update"><input type="hidden" name="return_tab" value="outlook"><button class="ghost" type="submit">🔄 백테스트 재검증</button></form>'
    )
    bucket_rows = "".join(
        f"""
        <tr>
          <td><strong>{esc(b.get('label'))}</strong><span>{esc(b.get('alloc_rule'))}</span></td>
          <td class="nowrap-cell">{b.get('sample_weeks', 0)}주 ({fmt(b.get('share_pct'), 1)}%)<span>비중첩 약 {b.get('independent_3m_samples', max(1, round(int(b.get('sample_weeks', 0)) / 13)))}구간</span></td>
          <td class="{'gain' if float(b.get('sp500_avg_3m', 0)) >= 0 else 'loss'}"><strong>{fmt_signed_pct(b.get('sp500_avg_3m'))}</strong> (승률 {fmt(b.get('sp500_win_3m'), 1)}%)</td>
          <td class="{'gain' if float(b.get('kospi_avg_3m', 0)) >= 0 else 'loss'}"><strong>{fmt_signed_pct(b.get('kospi_avg_3m'))}</strong> (승률 {fmt(b.get('kospi_win_3m'), 1)}%)</td>
          <td class="{'gain' if float(b.get('blend_avg_3m', 0)) >= 0 else 'loss'}"><strong>평균 {fmt_signed_pct(b.get('blend_avg_3m'))} · 중앙 {fmt_signed_pct(b.get('blend_median_3m', b.get('blend_avg_3m')))}</strong><span>최악 {fmt_signed_pct(b.get('worst_blend_3m'))}</span></td>
        </tr>
        """
        for b in buckets
    )
    fixed_cmp_note = (
        f" · 고정 주식 55% 기준선 MDD {fmt(fx55.get('mdd_pct'), 1)}%/샤프 {fmt(fx55.get('sharpe'), 2)}"
        if fx55
        else ""
    )
    crisis_tot = int(bt.get("crisis_total_weeks") or 0)
    crisis_def = int(bt.get("crisis_defense_weeks") or 0)
    crisis_miss = int(bt.get("crisis_missed_weeks") or 0)
    crisis_note = (
        f"주간 -1.5%↓ {crisis_tot}주 중 방어 비중(30%) 적용 {crisis_def}주 (중립·우호 유지 {crisis_miss}주)"
        if crisis_tot
        else f"방어 비중(30%) 적용 {crisis_def}주"
    )
    obs_period_txt = f"{bt.get('date_start') or bt.get('period_start')} ~ {bt.get('date_end') or bt.get('period_end')}"
    if bt.get("execution_start_us") and bt.get("execution_end_us"):
        exec_period_txt = (
            f"US {bt.get('execution_start_us')} ~ {bt.get('execution_end_us')} / "
            f"KR {bt.get('execution_start_kr')} ~ {bt.get('execution_end_kr')}"
        )
    else:
        exec_period_txt = f"{bt.get('execution_start') or '-'} ~ {bt.get('execution_end') or '-'}"

    avg_eq_pct = fmt(bt.get("avg_equity_weight_pct"), 1)
    portfolio_cmp_rows = ""
    for p_label, p_eq, p_obj, p_fee in (
        ("주식 100% (한·미 50:50 주간 리밸런싱)", "100.0%", bh, bt.get("buy_and_hold_fee_pct")),
        ("고정 주식 55% · 현금 45% (중립 기준선)", "55.0%", fx55, bt.get("fixed_55_45_fee_pct")),
        ("시장 온도 국면 전략 (30%·55%·75% 비중 조절)", f"{avg_eq_pct}%", st, bt.get("cumulative_fee_pct")),
    ):
        if not p_obj:
            continue
        portfolio_cmp_rows += f"""
        <tr>
          <td><strong>{esc(p_label)}</strong></td>
          <td class="nowrap-cell">{esc(p_eq)}</td>
          <td class="nowrap-cell {'gain' if float(p_obj.get('total_return_pct', 0)) >= 0 else 'loss'}"><strong>{fmt_signed_pct(p_obj.get('total_return_pct'), 1)}</strong></td>
          <td class="nowrap-cell">{fmt_signed_pct(p_obj.get('cagr_pct'), 2)}</td>
          <td class="nowrap-cell">{fmt(p_obj.get('volatility_pct', p_obj.get('vol_pct')), 2)}%</td>
          <td class="nowrap-cell loss"><strong>{fmt(p_obj.get('mdd_pct'), 2)}%</strong></td>
          <td class="nowrap-cell"><strong>{fmt(p_obj.get('sharpe'), 2)}</strong> / {fmt(p_obj.get('calmar'), 2)}</td>
          <td class="nowrap-cell">{fmt(p_fee, 2)}%p</td>
        </tr>
        """

    return f"""
    <section class="partition" id="backtest">
      <div class="partition-head">
        <div>
          <h2>📊 과거 10년 백테스트 검증 — 6종 시장 대용치 기준 '폭락장 계좌 낙폭 및 기준선 비교'</h2>
          <p>{esc(bt.get('methodology'))} · <b>신호 관측 기간</b> {esc(obs_period_txt)} · <b>실제 시가 체결 기간</b> {esc(exec_period_txt)} (주간 체결 {eval_weeks}주 / 3개월 선행 확정 {fwd_weeks}주{f' · 최근 {unmatured_weeks}주 미도래 제외' if unmatured_weeks else ''})</p>
        </div>
        {recheck_btn}
      </div>
      <div class="backtest-banner">
        <p style="font-size:0.93rem;line-height:1.65;color:var(--ink)"><strong>✅ 실증 검증 요약:</strong> {esc(bt.get('summary_ko'))}</p>
      </div>
      <div class="grid-3">
        <div class="kpi-card">
          <span>🛡️ 10년 최대 계좌 낙폭(MDD) 비교</span>
          <strong class="gain">100% 보유 {fmt(bh.get('mdd_pct'), 1)}% → 국면 전략 {fmt(st.get('mdd_pct'), 1)}%</strong>
          <small>샤프 <b>{fmt(bh.get('sharpe'), 2)} → {fmt(st.get('sharpe'), 2)}</b>{fixed_cmp_note} · {crisis_note}</small>
        </div>
        <div class="kpi-card">
          <span>🟢 우호 구간(60점↑) 진입 3개월 후 지수 성과</span>
          <strong class="gain">S&amp;P 승률 {fmt(bull_b.get('sp500_win_3m'), 1)}% (혼합 {fmt_signed_pct(bull_b.get('blend_avg_3m'))})</strong>
          <small>S&amp;P500 {fmt_signed_pct(bull_b.get('sp500_avg_3m'))} · KOSPI {fmt_signed_pct(bull_b.get('kospi_avg_3m'))} ({bull_b.get('sample_weeks', 0)}주 표본)</small>
        </div>
        <div class="kpi-card">
          <span>🟠 방어 구간(48점↓) 주의점 (바닥 반등 혼재)</span>
          <strong>S&amp;P 승률 {fmt(def_b.get('sp500_win_3m'), 1)}% (최악 {fmt_signed_pct(def_b.get('worst_blend_3m'))})</strong>
          <small>급락 바닥 통과 반등으로 3개월 평균({fmt_signed_pct(def_b.get('blend_avg_3m'))})은 양수일 수 있으며 방어 비중은 변동성 완화가 목적입니다.</small>
        </div>
      </div>
      <div class="table-wrap" style="margin-top:0.85rem">
        <table style="min-width:640px">
          <thead><tr><th>10년 검증 포트폴리오 (동일 3슬리브 수수료 기준)</th><th>평균 주식비중</th><th>누적 수익률</th><th>연복리(CAGR)</th><th>연변동성</th><th>최대낙폭(MDD)</th><th>샤프 / 칼마</th><th>누적 거래비용</th></tr></thead>
          <tbody>{portfolio_cmp_rows}</tbody>
        </table>
      </div>
      <details class="drawer">
        <summary>구간별 3개월 실제 수익률·승률·최악 낙폭 및 검증 한계 펼쳐보기</summary>
        <p class="mobile-scroll-hint">↔ 표를 좌우로 밀어 한·미 수익률과 최악 구간을 확인하세요</p>
        <div class="table-wrap">
          <table style="min-width:560px">
            <thead><tr><th>시장 온도 구간 (운용 원칙)</th><th>3개월 확정 표본</th><th>미국 S&amp;P500 3개월 후</th><th>한국 KOSPI 3개월 후</th><th>한·미 50:50 평균 (최악)</th></tr></thead>
            <tbody>{bucket_rows}</tbody>
          </table>
        </div>
        <p style="font-size:0.81rem;color:var(--muted);margin-top:0.55rem;line-height:1.55">
          * <b>검증 기준 및 통계 한계 고지:</b> ① 누적 포트폴리오 비교는 총 {eval_weeks}주(연복리 단순보유 {fmt(bh.get('cagr_pct'), 1)}% vs 비중조절 {fmt(st.get('cagr_pct'), 1)}%)이며, 위 표의 구간 합계({fwd_weeks}주)는 아직 3개월(13주) 뒤 결과가 확정되지 않은 최근 {unmatured_weeks}주를 제외한 수치입니다. ② 주간 단위로 3개월 수익률을 측정하므로 인접 주간 표본끼리 구간이 일부 중첩(Overlapping)됩니다. ③ 비중 변경 시 편도 0.15% 매매비용을 차감하고 현금 보유분에는 연 2.4% 단기금리를 반영했으며, 지수 가격 수익률 기준(배당 재투자 및 개인별 세금 미포함)입니다.
        </p>
      </details>
    </section>
    """


def render_screener_section(result: dict[str, Any]) -> str:
    sc = result.get("screener") or {}
    items = sc.get("items") or []
    read_only = bool(result.get("_read_only"))
    watched_tickers = {str(s.get("ticker") or "").upper() for s in (result.get("stocks") or [])}

    if not items:
        scan_btn = (
            ""
            if read_only
            else '<form method="post" action="/screener/update"><input type="hidden" name="return_tab" value="stocks"><button class="primary" type="submit">🔍 지금 36종목 스캔하기</button></form>'
        )
        return f"""
        <section class="partition" id="screener">
          <div class="partition-head">
            <div>
              <h2>🔍 한·미 36대 대표주 실시간 유망 종목 발굴 레이더 (10대 전 산업 스크리너)</h2>
              <p>고정 관심종목 외에 10대 핵심 산업 전체의 한국·미국 대표 36종목을 전수 스캔해 수급·추세·저평가 유망주를 발굴합니다.</p>
            </div>
            {scan_btn}
          </div>
          <p style="color:var(--muted)">PC 대시보드에서 스캔을 실행하면 한투 실시간 외인·기관 수급과 1년 추세를 분석해 유망 후보를 바로 찾아줍니다.</p>
        </section>
        """

    cards_html = []
    for row in items:
        tkr = str(row.get("ticker") or "")
        is_watched = tkr.upper() in watched_tickers
        cur = str(row.get("currency") or "USD")
        p_str = f"{fmt(row.get('price'), 0)}원" if cur == "KRW" else f"${fmt(row.get('price'), 2)}"
        r1 = row.get("return_1m")
        r3 = row.get("return_3m")
        if is_watched:
            action_btn = '<span class="tag positive">✓ 관심종목 등록됨</span>'
        elif read_only:
            action_btn = '<span class="tag" title="관심종목 추가·제외는 PC 본체 대시보드에서 가능하며 클라우드에 자동 동기화됩니다">💻 PC에서 추가</span>'
        else:
            action_btn = (
                f'<form method="post" action="/watchlist/add" style="margin:0">'
                f'<input type="hidden" name="return_tab" value="stocks">'
                f'<input type="hidden" name="ticker" value="{esc(tkr)}">'
                f'<input type="hidden" name="name" value="{esc(row.get("name"))}">'
                f'<input type="hidden" name="market" value="{esc(row.get("market"))}">'
                f'<button type="submit" class="primary" style="padding:0.28rem 0.7rem;font-size:0.8rem">+ 관심종목 담기</button>'
                f'</form>'
            )
        mkt_flag = "🇰🇷" if row.get("market") == "Korea" else "🇺🇸"
        r1_cls = "gain" if (r1 or 0) >= 0 else "loss"
        cards_html.append(
            f"""
            <article class="screener-card" data-sc-market="{esc(row.get('market'))}" data-sc-cat="{esc(row.get('signal_tag'))}">
              <div>
                <div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;margin-bottom:0.35rem">
                  <span class="tag {esc(row.get('signal_tone', 'caution'))} live-rec-only">{esc(row.get('signal_tag'))}</span>
                  <span class="tag caution rec-gated-only">판단 보류</span>
                  <span title="단기 20일 수급(30%)·주가 추세(32%)·업종 순풍(20%)·밸류 매력(18%)을 결합한 진입 타이밍 점수입니다 (아래 심층 카드의 장기 기업 체력 점수와 역할이 다릅니다)"><small style="font-size:0.74rem;color:var(--muted);font-weight:700">타이밍</small> <strong style="color:var(--blue);font-size:1.05rem">{fmt(row.get('discovery_score'), 1)}점</strong></span>
                </div>
                <div style="display:flex;justify-content:space-between;align-items:baseline;gap:0.4rem">
                  <strong style="font-size:1.08rem">{mkt_flag} #{row.get('rank')} {esc(row.get('name'))}</strong>
                  <small style="color:var(--muted)">{esc(tkr)} · {esc(row.get('sector'))}</small>
                </div>
                <p style="font-size:0.83rem;color:var(--ink-2);margin-top:0.35rem;line-height:1.45">{esc(row.get('reason_ko'))}</p>
              </div>
              <div style="display:flex;justify-content:space-between;align-items:center;padding-top:0.5rem;border-top:1px dashed var(--line);gap:0.4rem;flex-wrap:wrap">
                <div style="font-size:0.83rem">
                  <strong>{p_str}</strong> · <span class="{r1_cls}">1개월 {fmt_signed_pct(r1)}</span> <small style="display:inline;color:var(--muted)">(3개월 {fmt_signed_pct(r3)})</small>
                </div>
                {action_btn}
              </div>
            </article>
            """
        )

    kis_badge = " · 한투 외인·기관 수급 실시간 반영" if sc.get("kis_supply_active") else ""
    univ_cnt = int(sc.get("universe_count") or len(items) or 36)
    kr_sc_cnt = sum(1 for r in items if r.get("market") == "Korea")
    us_sc_cnt = sum(1 for r in items if r.get("market") == "US")
    rescan_form = (
        ""
        if read_only
        else f'<form method="post" action="/screener/update"><input type="hidden" name="return_tab" value="stocks"><button class="ghost" type="submit">🔄 {univ_cnt}종목 다시 스캔</button></form>'
    )
    return f"""
    <section class="partition" id="screener">
      <div class="partition-head">
        <div>
          <h2>🔍 한·미 {univ_cnt}대 대표주 실시간 유망 종목 발굴 레이더 (단기 수급·타이밍 점수순)</h2>
          <p>10대 전 산업 한·미 대표 {sc.get('scanned_count', 0)}/{univ_cnt}종목 스캔 완료{kis_badge} · <b>타이밍 점수</b>(단기 수급·추세) 높은 순으로 #1~#{len(items)} 정렬되며, 아래 관심종목 카드의 <b>기업 체력 점수</b>(장기 실적·재무)와 상호 보완해 봅니다.</p>
        </div>
        {rescan_form}
      </div>
      <div class="filter-bar">
        <div class="chip-group">
          <button type="button" class="chip on" data-screener-filter="ALL">상위 TOP 12</button>
          <button type="button" class="chip" data-screener-filter="FULL">전체 보기 ({univ_cnt})</button>
          <button type="button" class="chip" data-screener-filter="KR">🇰🇷 한국 대표주 ({kr_sc_cnt})</button>
          <button type="button" class="chip" data-screener-filter="US">🇺🇸 미국 대표주 ({us_sc_cnt})</button>
          <button type="button" class="chip" data-screener-filter="LEAD">🔥 수급·추세 주도주</button>
          <button type="button" class="chip" data-screener-filter="VALUE">💎 저평가·눌림목</button>
        </div>
        <small id="screener-visible-count" style="color:var(--muted);font-weight:700"></small>
      </div>
      <div class="screener-grid">{''.join(cards_html)}</div>
    </section>
    """


def render_sector_analysis(result: dict[str, Any]) -> str:
    sectors = result.get("sector_analysis", [])[:10]
    tiles = []
    for idx, s in enumerate(sectors):
        sc = float(s.get("score") or 0)
        heat_cls = "heat-strong" if sc >= 56.5 else ("heat-mild" if sc >= 51.5 else ("heat-neutral" if sc >= 45.5 else "heat-weak"))
        tiles.append(
            f"""
            <article class="heat-tile {heat_cls}" title="{esc(s.get('leaders'))}">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:0.3rem">
                <small style="font-weight:800">{idx + 1}위</small>
                <span class="live-rec-only" style="font-size:0.75rem;font-weight:700">{esc(s.get('action'))}</span>
                <span class="rec-gated-only" style="font-size:0.75rem;font-weight:700">판단 보류</span>
              </div>
              <strong style="font-size:1.03rem">{esc(s.get('name'))}</strong>
              <div class="heat-score">{esc(s.get('percentile'))}</div>
              <div class="heat-meta">거시 {fmt(s.get('macro_score'), 0)}점 · 뉴스 우호 {s.get('supportive_count', 0)}/주의 {s.get('caution_count', 0)}</div>
            </article>
            """
        )

    top3 = sectors[:3]
    lead_cards = "".join(
        f"""
        <article class="scenario-card" style="background:var(--good-bg);border-color:var(--good-line)">
          <div style="display:flex;justify-content:space-between;align-items:center">
            <span class="tag positive">🟢 상위 {idx + 1}위 추진 동력 &amp; 대표주</span>
            <strong>업종 {esc(s.get('percentile'))}</strong>
          </div>
          <h3 style="font-size:1.08rem">{esc(s.get('name'))}</h3>
          <p class="live-rec-only" style="font-size:0.86rem;color:var(--ink-2)">{esc(s.get('summary') or s.get('action_reason'))}</p>
          <p class="rec-gated-only" style="font-size:0.86rem;color:var(--muted)">데이터 유효 시각 확인 전 업종 비중·진입 권고를 보류합니다.</p>
          <small style="color:var(--ink-2)"><strong>핵심 대표주:</strong> {esc(s.get('leaders'))}</small>
        </article>
        """
        for idx, s in enumerate(top3)
    )

    return f"""
    <div style="margin-bottom:0.5rem;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem">
      <small style="color:var(--muted);font-weight:700">🎨 컬러 히트맵 (진초록/연초록=순풍 · 노랑=중립 · 적색=역풍) — 업종 점수는 <b>뉴스(40%) + 금리·환율 거시 민감도(35%) + 대장주 수급·추세(15%) + 시장 온도(10%)</b>를 합산합니다 {help_button('sector_rank', '섹터 순위 설명')}</small>
    </div>
    <div class="heatmap-grid" style="margin-bottom:1.05rem">{''.join(tiles)}</div>
    <div class="grid-3">{lead_cards}</div>
    """


def render_watchlist(result: dict[str, Any]) -> str:
    read_only = bool(result.get("_read_only"))
    research_rows = result.get("research_desk", {}).get("equity_research", [])
    watch_rows = research_rows or result.get("stocks", [])
    mgmt_th = "" if read_only else "<th>관리</th>"
    body = "".join(
        f"""
        <tr>
          <td><strong>{esc(stock_ko_label(row.get('ticker'), row.get('name')))}</strong><span>{esc(row.get('ticker'))} · {esc(row.get('name'))}</span></td>
          <td>{esc(row.get('market'))}</td>
          <td><strong style="color:var(--blue)">{fmt(row.get('score'), 1)}점</strong></td>
          <td><b class="tag {tone_class(row.get('opinion') or row.get('direction', ''))} live-rec-only">{esc(row.get('opinion') or row.get('direction'))}</b><b class="tag caution rec-gated-only">판단 보류</b></td>
          <td>{esc(row.get('thesis') or row.get('explanation'))}</td>
          {'' if read_only else f'<td><form method="post" action="/watchlist/remove"><input type="hidden" name="return_tab" value="stocks"><input type="hidden" name="ticker" value="{esc(row.get("ticker"))}"><button class="link-button" type="submit">제외</button></form></td>'}
        </tr>
        """
        for row in watch_rows
    )
    return f"""
    <p class="mobile-scroll-hint">↔ 표를 좌우로 밀어 전체 내용을 확인하세요</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th>종목</th><th>시장</th><th>기업 체력 점수</th><th>현재 판단</th><th>핵심 의미 요약</th>{mgmt_th}</tr></thead>
        <tbody>{body}</tbody>
      </table>
    </div>
    """


def render_stocks_tab(result: dict[str, Any]) -> str:
    desk = result.get("research_desk", {})
    outlooks = (result.get("forecast") or {}).get("stock_outlooks") or {}
    read_only = bool(result.get("_read_only"))
    cards = []

    equity_rows = desk.get("equity_research", [])[:12]
    can_remove_card = (len(equity_rows) > 1) and (not read_only)
    for idx, row in enumerate(equity_rows):
        ticker = str(row.get("ticker") or "")
        ko_name = stock_ko_label(ticker, row.get("name"))
        plan = row.get("entry_plan") or {}
        deep = row.get("deep_data") or {}
        filing = row.get("regulatory_data") or {}
        technicals = deep.get("technicals") or {}
        currency = str(deep.get("currency") or ("KRW" if ticker.endswith((".KS", ".KQ")) else "USD"))
        outlook = row.get("outlook") or outlooks.get(ticker) or {}
        plain_meaning = outlook.get("plain_meaning") or row.get("thesis") or ""
        stock_scens = outlook.get("scenarios") or []
        band_text = outlook.get("monthly_band") or "변동성 확인"

        history_rows = technicals.get("price_history") or []
        closes = [pt.get("close") for pt in history_rows if isinstance(pt, dict) and pt.get("close") is not None]
        ret1m = technicals.get("return_1m")
        stroke = "#047857" if (closes[-1] >= closes[0] if len(closes) >= 2 else True) else "#be123c"
        pos52 = technicals.get("range_position_52w")
        pos52_num = max(0.0, min(100.0, float(pos52))) if pos52 is not None else None

        scen_rows_html = "".join(
            f"""
            <div class="stock-scen-row">
              <b class="tag {esc(s.get('tone', 'caution'))}">{esc(s.get('type'))}</b>
              <strong>{s.get('prob')}%</strong>
              <span><b>{esc(s.get('name'))}</b> — {esc(s.get('desc'))}</span>
            </div>
            """
            for s in stock_scens
        )

        source_link = f'<a href="{esc(filing.get("source_url"))}" target="_blank" rel="noreferrer">공시 원문 열기 ↗</a>' if filing.get("source_url") else ""
        earn_label = (
            f"{row.get('earnings_date')} (예정)"
            if (row.get("earnings_date") and (row.get("earnings_estimated") or deep.get("earnings_estimated")))
            else (row.get("earnings_date") or "미정")
        )
        stmt_code = str(filing.get("statement_type") or "")
        p_days = int(filing.get("period_days") or 0)
        if stmt_code.startswith("11014"):
            period_tag = "3Q 누적·9개월"
        elif stmt_code.startswith("11012"):
            period_tag = "반기 누적·6개월"
        elif stmt_code.startswith("11013"):
            period_tag = "1Q·3개월"
        elif stmt_code.startswith("11011") or stmt_code == "10-K" or p_days >= 330:
            period_tag = "연간·12개월"
        elif stmt_code == "10-Q" or (60 <= p_days <= 120):
            period_tag = "분기 단독·3개월"
        else:
            period_tag = "최근 공시"

        is_kr_stock = ticker.upper().endswith((".KS", ".KQ"))
        has_fwd_pe = deep.get("forward_pe") not in (None, "")
        has_trl_pe = deep.get("trailing_pe") not in (None, "")
        if has_fwd_pe and not is_kr_stock:
            per_title = "예상 PER(Fwd) / PBR"
            per_display = f"{fmt(deep.get('forward_pe'))}배" + (f" (실적 {fmt(deep.get('trailing_pe'))})" if has_trl_pe else "")
        elif has_trl_pe:
            per_title = "실적 PER / PBR"
            per_display = f"{fmt(deep.get('trailing_pe'))}배" + (f" (예상 {fmt(deep.get('forward_pe'))})" if has_fwd_pe else "")
        elif has_fwd_pe:
            per_title = "예상 PER(Fwd) / PBR"
            per_display = f"{fmt(deep.get('forward_pe'))}배"
        else:
            per_title = "PER / PBR"
            per_display = "미수집"
        dte_val = deep.get("debt_to_equity")
        dr_asset = filing.get("debt_ratio")
        debt_display = (
            f"{fmt(dte_val)}%" + (f" (자산대비 {fmt(dr_asset)}%)" if dr_asset is not None else "")
            if dte_val is not None
            else (f"자산대비 {fmt(dr_asset)}%" if dr_asset is not None else "-")
        )
        q_op_m = filing.get("recent_quarter_op_margin")
        op_m_display = f"{fmt(filing.get('operating_margin'))}%" + (
            f" (단독 {fmt(q_op_m)}%)" if (q_op_m is not None and stmt_code.startswith(("11012", "11014"))) else ""
        )
        q_rev_yoy = filing.get("recent_quarter_revenue_yoy")
        rev_yoy_display = f"{fmt(filing.get('revenue_yoy'))}%" + (
            f" (단독분기 {fmt_signed_pct(q_rev_yoy)})" if (q_rev_yoy is not None and stmt_code.startswith(("11012", "11014"))) else ""
        )
        cf_tag = str(filing.get("cashflow_period_basis") or period_tag)
        fcf_val = filing.get("free_cashflow")
        fcf_display = fmt_amount(fcf_val, currency) if fcf_val is not None else "설비투자 항목 미분리"
        raw_metrics = [
            (f"공시 매출 ({period_tag})", fmt_amount(filing.get("revenue"), currency)),
            (f"매출 성장률 ({period_tag} YoY)", rev_yoy_display),
            (f"영업이익률 ({period_tag})", op_m_display),
            (f"단순 잉여현금흐름 ({cf_tag})", fcf_display),
            ("부채비율 (자본 대비)", debt_display),
            (per_title, f"{per_display} / {fmt(deep.get('price_to_book'))}배"),
            ("다음 실적일", esc(earn_label)),
        ]
        raw_html = "".join(f"<div><span>{esc(k)}</span><strong>{v}</strong></div>" for k, v in raw_metrics)

        top_sc = outlook.get("top_scenario") or {}
        cmp_per_str = (
            f"Fwd {fmt(deep.get('forward_pe'))}배"
            if (has_fwd_pe and not is_kr_stock)
            else (f"실적 {fmt(deep.get('trailing_pe'))}배" if has_trl_pe else (f"Fwd {fmt(deep.get('forward_pe'))}배" if has_fwd_pe else "미수집"))
        )
        compare_payload = json.dumps(
            {
                "ticker": ticker,
                "ko_name": ko_name,
                "sector": row.get("sector", ""),
                "score": fmt(row.get("score"), 1),
                "opinion": row.get("opinion", ""),
                "tone": tone_class(row.get("opinion", "")),
                "top_scen": f"{top_sc.get('name', '-')} ({top_sc.get('prob', '-')}%)",
                "price": f"{fmt(deep.get('price'))} {currency}",
                "ret1m": fmt_signed_pct(ret1m),
                "ret1m_num": float(ret1m) if ret1m is not None else -999999,
                "band": band_text,
                "per": cmp_per_str,
                "pbr": f"{fmt(deep.get('price_to_book'))}배",
                "rev_yoy": f"{rev_yoy_display} ({period_tag})",
                "op_margin": op_m_display,
                "action": str(plan.get("action") or "-"),
            },
            ensure_ascii=False,
        )
        prechecked = "checked" if idx < 2 else ""
        kis_sup = deep.get("kis_supply") or {}
        analyst_dig = deep.get("analyst_digest") or {}
        supply_or_consensus_html = ""
        if kis_sup:
            f20 = float(kis_sup.get("foreign_20d_eok") or 0)
            i20 = float(kis_sup.get("inst_20d_eok") or 0)
            m5 = kis_sup.get("major_5d_eok")
            f_cls = "gain" if f20 >= 0 else "loss"
            i_cls = "gain" if i20 >= 0 else "loss"
            m5_cls = "gain" if (m5 or 0) >= 0 else "loss"
            f_own = kis_sup.get("foreign_ownership_pct")
            cred_pct = kis_sup.get("credit_loan_rate_pct")
            supply_or_consensus_html = f"""
              <div class="supply-box">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;flex-wrap:wrap">
                  <strong style="font-size:0.82rem;color:var(--ink)">🏦 한투 실시간 외국인·기관 수급 &amp; 신용잔고</strong>
                  <b class="tag {esc(kis_sup.get('supply_tone', 'caution'))}">{esc(kis_sup.get('supply_label'))} ({fmt(kis_sup.get('supply_score'), 0)}점)</b>
                </div>
                <div class="supply-grid">
                  <div class="supply-cell"><span>외국인 20일</span><strong class="{f_cls}">{f20:+,.0f}억</strong></div>
                  <div class="supply-cell"><span>기관 20일</span><strong class="{i_cls}">{i20:+,.0f}억</strong></div>
                  <div class="supply-cell"><span>최근 5일 합산</span><strong class="{m5_cls}">{f'{float(m5):+,.0f}억' if m5 is not None else '-'}</strong></div>
                  <div class="supply-cell"><span>외인지분 / 신용</span><strong>{fmt(f_own, 1) + '%' if f_own is not None else '-'} / {fmt(cred_pct, 2) + '%' if cred_pct is not None else '-'}</strong></div>
                </div>
              </div>
            """
        elif analyst_dig:
            up_val = analyst_dig.get("target_upside")
            up_cls = "gain" if (up_val or 0) >= 0 else "loss"
            buy_p = analyst_dig.get("buy_pct")
            t_mean = analyst_dig.get("target_mean_price")
            supply_or_consensus_html = f"""
              <div class="supply-box">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;flex-wrap:wrap">
                  <strong style="font-size:0.82rem;color:var(--ink)">🎯 월가 증권사 컨센서스 &amp; 목표주가 괴리율</strong>
                  <b class="tag {esc(analyst_dig.get('tone', 'caution'))}">{esc(analyst_dig.get('label'))}</b>
                </div>
                <div class="supply-grid">
                  <div class="supply-cell"><span>매수 의견 비율</span><strong class="gain">{fmt(buy_p, 0) + '%' if buy_p is not None else '-'}</strong></div>
                  <div class="supply-cell"><span>참여 애널리스트</span><strong>{analyst_dig.get('total_analysts', 0)}명</strong></div>
                  <div class="supply-cell"><span>평균 목표주가</span><strong>{'$' + fmt(t_mean, 1) if t_mean else '무료API 미제공'}</strong></div>
                  <div class="supply-cell"><span>목표가 여력</span><strong class="{up_cls}">{fmt_signed_pct(up_val) if up_val is not None else '투자의견만 반영'}</strong></div>
                </div>
              </div>
            """

        remove_btn_html = (
            f'<form method="post" action="/watchlist/remove" style="display:inline;margin-left:0.35rem">'
            f'<input type="hidden" name="return_tab" value="stocks">'
            f'<input type="hidden" name="ticker" value="{esc(ticker)}">'
            f'<button type="submit" class="link-button" style="font-size:0.76rem;color:var(--muted)" title="관심종목에서 제외">✕ 제외</button></form>'
            if can_remove_card
            else ""
        )

        ret1m_attr = "" if ret1m is None else str(float(ret1m))
        chart_as_of = str(technicals.get("chart_as_of") or "")
        ret_basis_note = f" ({chart_as_of[5:]} 종가)" if chart_as_of else ""
        cards.append(
            f"""
            <article class="stock-card" data-ticker="{esc(ticker)}" data-market="{esc(row.get('market'))}"
                     data-score="{float(row.get('score') or 0)}" data-ret1m="{esc(ret1m_attr)}"
                     data-search="{esc(f'{ko_name} {ticker} {row.get("name")} {row.get("sector")}')}">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.8rem">
                <div>
                  <div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap">
                    <h3 style="font-size:1.28rem">{esc(ko_name)}</h3>
                    <b class="tag {tone_class(row.get('opinion', ''))} live-rec-only">{esc(row.get('opinion'))}</b>
                    <b class="tag caution rec-gated-only">판단 보류</b>
                  </div>
                  <small style="color:var(--muted)">{esc(ticker)} · {esc(row.get('sector'))} ({'🇰🇷 한국' if row.get('market') == 'Korea' else '🇺🇸 미국'}){remove_btn_html}</small>
                </div>
                <div style="text-align:right">
                  <small style="display:block;font-size:0.74rem;color:var(--muted);font-weight:700">기업 체력 점수</small>
                  <strong style="font-size:1.38rem;color:var(--blue)">{fmt(row.get('score'), 1)}점 {help_button('research_score', '종목 점수 설명')}</strong>
                  <label style="display:block;font-size:0.8rem;color:var(--blue);font-weight:700;cursor:pointer;margin-top:0.2rem">
                    <input type="checkbox" class="compare-check" style="width:auto" {prechecked} data-stock-json="{esc(compare_payload)}"> ⚖️ 비교 담기
                  </label>
                </div>
              </div>

              <div class="meaning-callout">
                <strong style="display:block;font-size:0.82rem;color:var(--blue);margin-bottom:0.2rem">💡 현재 데이터와 실적이 뜻하는 의미</strong>
                {esc(plain_meaning)}
              </div>

              {supply_or_consensus_html}

              <div class="snowflake-split">
                {svg_snowflake_radar(row.get("components", []))}
                <div class="reward-risk-list">
                  <strong style="font-size:0.8rem;color:var(--muted)">5각 체력 요약 (강점 vs 체크 포인트)</strong>
                  {''.join(f'<div class="rr-item"><span class="rr-ok">✔</span><span>{esc(p)}</span></div>' for p in (row.get('positives') or ['우량 핵심 지표 유지'])[:3])}
                  {''.join(f'<div class="rr-item"><span class="rr-warn">⚠</span><span>{esc(rk)}</span></div>' for rk in (row.get('risks') or ['거시 금리·환율 변동 점검'])[:2])}
                </div>
              </div>

              <div class="price-chart-box">
                <div style="display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.35rem">
                  <div>
                    <strong style="font-size:1.2rem">{fmt(deep.get('price'))} {esc(currency)}</strong>
                    <span class="{'gain' if (ret1m or 0) >= 0 else 'loss'}" style="margin-left:0.45rem;font-size:0.9rem">21거래일 {fmt_signed_pct(ret1m)}{esc(ret_basis_note)}</span>
                  </div>
                  <small style="color:var(--muted)">1개월 정상 예상 등락폭: <b>{esc(band_text)}</b></small>
                </div>
                {svg_sparkline(closes, stroke, ticker.replace('.', '_'))}
                {f'''
                <div style="margin-top:0.45rem;font-size:0.78rem;color:var(--muted)">
                  <div style="display:flex;justify-content:space-between"><span>1년 최저</span><span>52주 위치 {fmt(pos52_num, 0)}%</span><span>1년 최고</span></div>
                  <div class="range-track"><span class="range-dot" style="left:{pos52_num}%"></span></div>
                </div>''' if pos52_num is not None else ''}
              </div>

              {f'''
              <div class="stock-scen-list">
                <strong style="font-size:0.83rem;color:var(--ink-2)">🔮 이 종목의 향후 3가지 시나리오 모형 비중</strong>
                {scen_rows_html}
              </div>''' if scen_rows_html else ''}

              <div class="action-plan-grid">
                <div class="plan-box">
                  <div class="live-rec-only">
                    <strong>📌 권장 대응 ({esc(plan.get('action'))})</strong>
                    <p>{esc(plan.get('entry'))}</p>
                  </div>
                  <div class="rec-gated-only">
                    <strong>📌 권장 대응 (판단 보류)</strong>
                    <p>데이터 유효 기한(84시간) 만료 또는 판단 보류 상태이므로 신규 진입·비중 권고를 표시하지 않습니다.</p>
                  </div>
                </div>
                <div class="plan-box stop-box">
                  <strong>🛑 생각을 바꿀 무효화 기준</strong>
                  <p>{esc(plan.get('invalidation'))}</p>
                </div>
              </div>

              <details class="drawer" style="margin-top:0">
                <summary>핵심 실적 수치 6종 및 공시 원문 보기</summary>
                <div class="raw-grid">{raw_html}</div>
                <p style="font-size:0.8rem;color:var(--muted);margin-top:0.55rem">
                  데이터 신뢰도 {fmt(row.get('confidence'), 0)}% · {esc(filing.get('period', ''))} {source_link}
                </p>
              </details>
            </article>
            """
        )

    add_watchlist_form_html = (
        '<div style="background:var(--soft);padding:0.7rem 0.95rem;border-radius:11px;border:1px solid var(--line);margin-bottom:0.9rem;font-size:0.85rem;color:var(--muted)">'
        '💻 <b>스마트폰 열람 전용 안내:</b> 관심종목 추가·제외는 PC 본체 대시보드에서 관리(SEC·OpenDART 원문 재무 및 한투 수급 실시간 검산)되며, 저장 시 스마트폰 클라우드에 자동 동기화됩니다.'
        '</div>'
        if read_only
        else """
      <form class="filter-bar auto-ticker-form" method="post" action="/watchlist/add" style="background:var(--soft);padding:0.85rem 1rem;border-radius:12px;border:1px solid var(--line)">
        <input type="hidden" name="return_tab" value="stocks">
        <div style="display:flex;gap:0.5rem;flex-wrap:wrap;flex:1;min-width:0;align-items:center">
          <div class="lookup" style="min-width:min(210px,100%);flex:1">
            <input name="ticker" data-autofill="ticker" placeholder="새 관심종목 티커 입력 (예: 005380.KS, AAPL)">
            <button class="lookup-button" type="button">자동 조회</button>
          </div>
          <input name="name" data-autofill="name" placeholder="종목명" style="flex:1 1 130px;min-width:0">
          <input name="market" data-autofill="market" placeholder="시장 (Korea/US)" style="flex:0 1 135px;min-width:0">
          <button class="primary" type="submit">+ 관심종목 추가</button>
        </div>
      </form>"""
    )

    ind_href = str(result.get("_industry_href") or "/industry")
    return f"""
    <nav class="sub-jump-bar" aria-label="산업·종목 빠른 이동">
      <button type="button" class="chip" data-jump-id="sectors">🎨 업종 히트맵</button>
      <button type="button" class="chip" data-jump-id="screener">🔍 36종목 탐색</button>
      <button type="button" class="chip" data-jump-id="research">⭐ 내 관심종목 ({len(equity_rows)})</button>
      <button type="button" class="chip" data-jump-id="watchlist">📋 요약표</button>
      <a class="chip" href="{esc(ind_href)}" style="text-decoration:none;color:var(--blue);border-color:var(--blue)">🔬 산업·기업 연구실 ↗</a>
    </nav>

    <section class="partition">
      {section_heading('sectors', '섹터별 종합 판단 — 지금 순풍이 부는 업종 vs 조심할 업종', '뉴스 기류와 금리·환율 민감도를 결합해 어느 산업에 돈과 호재가 모이는지 비교합니다.', 'sector_rank')}
      {render_sector_analysis(result)}
    </section>

    {render_screener_section(result)}

    <section class="partition" id="stock-compare-box">
      <div class="partition-head">
        <div>
          <h2>⚖️ 선택한 종목 나란히 비교하기 (최대 4종목)</h2>
          <p>종목 카드의 '비교 담기'를 2~4개 체크하면 유력 시나리오와 핵심 실적을 나란히 대조합니다.</p>
        </div>
        <button type="button" id="clear-compare" class="ghost">비교 초기화</button>
      </div>
      <div id="stock-compare-body"></div>
    </section>

    <section class="partition">
      {section_heading('research', '내 관심종목 심층 의미 & 종목별 시나리오 전망 (장기 기업 체력 점수)', '공시 실적·재무 건전성·수익성을 종합한 장기 기업 체력 점수와 향후 3대 시나리오 모형 비중을 보여줍니다.', 'research')}

      {add_watchlist_form_html}

      <div id="compare-limit-hint" hidden style="margin-bottom:0.75rem;padding:0.65rem 0.9rem;background:var(--blue-soft);border:1px solid var(--blue);border-radius:10px;display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;font-size:0.86rem">
        <span>⚖️ <strong>비교 최대 4종목이 선택되었습니다.</strong> 다른 종목을 담으려면 기존 체크를 해제하거나 초기화하세요.</span>
        <div style="display:flex;gap:0.4rem">
          <button type="button" class="chip on" data-jump-id="stock-compare-box">비교표 보기 ↑</button>
          <button type="button" class="chip" id="clear-compare-inline">선택 초기화</button>
        </div>
      </div>

      <div class="filter-bar">
        <div class="chip-group">
          <button type="button" class="chip on" data-stock-filter="ALL">전체</button>
          <button type="button" class="chip" data-stock-filter="KR">🇰🇷 한국 주식</button>
          <button type="button" class="chip" data-stock-filter="US">🇺🇸 미국 주식</button>
        </div>
        <div style="display:flex;gap:0.5rem;flex-wrap:wrap;flex:1 1 240px;justify-content:flex-end">
          <input type="search" id="stock-search" aria-label="관심종목 검색" placeholder="종목 검색..." style="flex:1 1 135px;max-width:100%">
          <select id="stock-sort" style="flex:1 1 145px;max-width:100%" aria-label="정렬">
            <option value="score">체력 점수 높은 순</option>
            <option value="ret1m">21거래일 수익률 순</option>
          </select>
        </div>
      </div>

      <div id="stock-empty-guide" hidden class="glossary-item" style="text-align:center;margin-bottom:0.9rem">
        <strong>🔍 조건에 맞는 관심종목이 없습니다.</strong>
        <p style="margin:0.25rem 0 0.55rem">검색어 철자나 한국/미국 필터를 확인하거나 아래 버튼으로 초기화해 보세요.</p>
        <button type="button" class="ghost" id="stock-reset-filter">관심종목 필터 초기화</button>
      </div>

      <div class="stock-grid" id="stock-cards-grid">{''.join(cards)}</div>

      <details class="drawer" id="watchlist">
        <summary>📋 {'관심종목 전체 요약 표' if read_only else '관심종목 전체 요약 표 &amp; 종목 삭제 관리'}</summary>
        {render_watchlist(result)}
      </details>
    </section>
    """


# ---------------------------------------------------------------------------
# TAB 3: 실전 대응 & 계산기 (Checklist, Split-Buy/Loss Calculators, Portfolio)
# ---------------------------------------------------------------------------
def render_allocation_bars(items: list[dict[str, Any]], title: str) -> str:
    if not items:
        return ""
    palette = ["#0f766e", "#1d4ed8", "#d97706", "#7c3aed", "#ec4899", "#64748b"]
    segs, legends = [], []
    for idx, row in enumerate(items[:6]):
        w = max(0.0, float(row.get("weight") or 0))
        if w <= 0:
            continue
        col = palette[idx % len(palette)]
        segs.append(f'<span style="width:{w}%;background:{col}"></span>')
        legends.append(f'<span><i style="display:inline-block;width:9px;height:9px;border-radius:50%;background:{col};margin-right:4px"></i><b>{esc(row.get("name"))}</b> {fmt(w, 1)}%</span>')
    if not segs:
        return ""
    return f"""
    <div style="background:var(--soft);padding:0.85rem 1rem;border-radius:10px;border:1px solid var(--line)">
      <strong style="font-size:0.85rem">{esc(title)}</strong>
      <div class="alloc-bar">{''.join(segs)}</div>
      <div class="alloc-legend">{''.join(legends)}</div>
    </div>
    """


def render_action_tab(result: dict[str, Any]) -> str:
    usdkrw = 1400.0
    row_fx = find_regime_row(result, "USD/KRW")
    if row_fx.get("usable") and row_fx.get("value"):
        usdkrw = float(row_fx["value"])

    portfolio = result.get("portfolio_analysis", {})
    holdings = portfolio.get("holdings", [])
    account_cash = portfolio.get("account_cash") or {}
    has_kis_cash = bool(account_cash.get("has_kis_cash"))
    cash_krw = float(account_cash.get("cash_krw") or 0.0)
    cash_usd = float(account_cash.get("cash_usd") or 0.0)
    total_cash_krw = float(account_cash.get("total_cash_krw") or 0.0)
    total_assets_krw = float(account_cash.get("total_assets_krw") or float(portfolio.get("total_value") or 0.0))
    cash_weight_pct = float(account_cash.get("cash_weight_pct") or 0.0)
    default_calc_account = int(round(total_assets_krw)) if total_assets_krw >= 100_000 else 30_000_000
    default_split_budget = (
        int(min(total_cash_krw, max(200_000, round(total_assets_krw * 0.25, -4))))
        if total_cash_krw >= 100_000
        else 3_000_000
    )
    kis_cash_chip_split = (
        f'<div style="margin-bottom:0.55rem"><button type="button" class="chip on" data-preset-split="{int(round(total_cash_krw))}">🏦 내 한투 예수금 적용 ({fmt(total_cash_krw, 0)}원)</button></div>'
        if (has_kis_cash and total_cash_krw > 0)
        else ""
    )
    kis_cash_chip_account = (
        f'<button type="button" class="chip on" data-preset-account="{int(round(total_assets_krw))}">🏦 내 한투 총자산 ({fmt(total_assets_krw, 0)}원)</button>'
        if (has_kis_cash and total_assets_krw > 0)
        else ""
    )
    cash_sub_note = (
        f"원화 {fmt(cash_krw, 0)}원" + (f" · 외화 ${fmt(cash_usd, 2)}" if cash_usd > 0 else "")
        if has_kis_cash
        else ("🔒 공개 클라우드에서는 개인 잔고 비공개" if portfolio.get("public_redacted") else "한투 잔고 불러오기 시 예수금 자동 연동")
    )
    manager = result.get("research_desk", {}).get("portfolio_manager", {})
    risk = manager.get("historical_risk", {})
    stress_rows = manager.get("stress", [])
    pnl = float(portfolio.get("unrealized_pnl", 0) or 0)
    pnl_cls = "gain" if pnl >= 0 else "loss"

    holdings_body = "".join(
        f"""
        <tr>
          <td><strong>{esc(stock_ko_label(row.get('ticker'), row.get('name')))}</strong><span>{esc(row.get('ticker'))}</span></td>
          <td>{fmt(row.get('quantity'))}주</td>
          <td>{fmt(row.get('average_cost'))} {esc(row.get('currency'))}</td>
          <td>{fmt(row.get('current_price'))} {esc(row.get('currency'))}</td>
          <td><strong>{fmt(row.get('value'), 0)}원</strong></td>
          <td class="{'gain' if float(row.get('unrealized_pnl', 0) or 0) >= 0 else 'loss'}">{fmt(row.get('unrealized_pnl'), 0)}원 ({fmt_signed_pct(row.get('return_pct'), 2)})</td>
          <td>{fmt(row.get('weight'), 1)}%</td>
          <td>
            <form method="post" action="/portfolio/delete">
              <input type="hidden" name="return_tab" value="action">
              <input type="hidden" name="id" value="{esc(row.get('id'))}">
              <button class="link-button" type="submit">삭제</button>
            </form>
          </td>
        </tr>
        """
        for row in holdings
    ) or "<tr><td colspan='8'>보유 종목을 등록하면 원화 환산 수익률, 쏠림 비중, 위기 시나리오 충격을 자동 계산합니다.</td></tr>"

    pos_items = [{"name": stock_ko_label(h.get("ticker"), h.get("name")), "weight": h.get("weight", 0)} for h in holdings]
    alloc_html = (
        f'<div class="grid-3" style="margin:1rem 0">{render_allocation_bars(pos_items, "종목별 비중")}{render_allocation_bars(portfolio.get("by_sector", []), "업종별 비중")}{render_allocation_bars(portfolio.get("by_currency", []), "통화 노출")}</div>'
        if holdings
        else ""
    )

    stress_html = "".join(
        f'<div class="kpi-card"><span>⚡ {esc(s.get("name"))}</span><strong style="font-size:0.98rem">{esc(s.get("estimate"))}</strong><small>{esc(s.get("impact"))}</small></div>'
        for s in stress_rows
    )

    coach = result.get("research_desk", {}).get("journal_coach") or {}
    journal_rows = result.get("trade_journal", [])[-20:]
    journal_body = "".join(
        f"""
        <tr>
          <td>{esc(r.get('date'))}</td>
          <td><strong>{esc(stock_ko_label(r.get('ticker'), r.get('name')))}</strong></td>
          <td>{esc(r.get('side'))}</td>
          <td>{esc(r.get('entry_price'))} × {esc(r.get('quantity'))}</td>
          <td>{esc(r.get('result'))}</td>
          <td>{esc(r.get('lesson') or r.get('reason'))}</td>
          <td><form method="post" action="/journal/delete"><input type="hidden" name="return_tab" value="action"><input type="hidden" name="id" value="{esc(r.get('id'))}"><button class="link-button" type="submit">삭제</button></form></td>
        </tr>
        """
        for r in reversed(journal_rows)
    ) or "<tr><td colspan='7'>아직 작성된 매매일지가 없습니다.</td></tr>"

    read_only = bool(result.get("_read_only"))
    kis_import_btn = (
        '<form method="post" action="/portfolio/import-kis" style="margin:0">'
        '<input type="hidden" name="return_tab" value="action">'
        '<button class="ghost" type="submit" title="주문 기능 없이 안전하게 한투 실계좌 국내·미국 보유주식만 불러옵니다">🏦 한투 실계좌 잔고 불러오기</button>'
        '</form>'
    )
    if read_only:
        port_action_btns = '<span class="tag">🔒 공개 클라우드 개인자산 비공개</span>'
    elif holdings:
        port_action_btns = (
            kis_import_btn
            + '<form method="post" action="/portfolio/sync" style="margin:0"><input type="hidden" name="return_tab" value="action"><button class="primary" type="submit">🔄 보유종목 현재가 실시간 갱신</button></form>'
            + '<form method="post" action="/portfolio/clear" style="margin:0"><input type="hidden" name="return_tab" value="action"><button class="ghost" type="submit">🗑️ 비우기</button></form>'
        )
    else:
        port_action_btns = (
            kis_import_btn
            + '<form method="post" action="/portfolio/seed" style="margin:0"><input type="hidden" name="return_tab" value="action"><button class="primary" type="submit">⚡ 관심종목으로 3,000만원 모의 포트폴리오 채우기</button></form>'
        )

    return f"""
    <section class="partition">
      <div class="partition-head">
        <div>
          <h2>🛡️ 주문 전 5초 안전벨트 체크리스트</h2>
          <p>매수 버튼을 누르기 전 이 5가지만 확인해도 큰 손실의 대부분을 피할 수 있습니다.</p>
        </div>
        <div style="display:flex;align-items:center;gap:0.5rem">
          <span id="checklist-status" class="tag caution">점검 진행 중</span>
          <button type="button" id="checklist-reset" class="ghost" style="padding:0.28rem 0.65rem;font-size:0.82rem">초기화</button>
        </div>
      </div>
      <div class="checklist-grid">
        <label class="check-item"><input type="checkbox" class="sanity-check-input" value="c1"><span><b>운용 판단 확인:</b> 상단 신호등이 '판단 보류'가 아닌가요?</span></label>
        <label class="check-item"><input type="checkbox" class="sanity-check-input" value="c2"><span><b>일정 D-Day:</b> 실적 발표나 미국 물가 발표 3일 전이 아닌가요?</span></label>
        <label class="check-item"><input type="checkbox" class="sanity-check-input" value="c3"><span><b>분할 매수:</b> 한 번에 몰빵하지 않고 3번에 나누어 살 계획인가요?</span></label>
        <label class="check-item"><input type="checkbox" class="sanity-check-input" value="c4"><span><b>무효화 기준:</b> 예상이 틀렸을 때 정리할 손절가를 정했나요?</span></label>
        <label class="check-item"><input type="checkbox" class="sanity-check-input" value="c5"><span><b>비중 제한:</b> 신규 단일 진입은 계좌의 15% 이내, 보유 후에도 단일 종목 25% 경보선을 넘지 않나요?</span></label>
      </div>
    </section>

    <div class="grid-2" id="position-calculator">
      <section class="partition">
        {section_heading('split-buy-calc', '3단계 분할매수 자동 플래너', '예산과 1차 가격만 넣으면 호가 단위를 반영한 1~3차 매수가·수량·최종 평단가를 자동 계산합니다.', 'split_buy')}
        {kis_cash_chip_split}
        <div class="form-section-grid" style="grid-template-columns:repeat(2,minmax(0,1fr))">
          <div class="form-field"><label for="split-budget">이 종목 총 투자 예산 (원, 정수)</label><input id="split-budget" inputmode="decimal" value="{default_split_budget}"></div>
          <div class="form-field"><label for="split-price">1차 매수 기준가 (KRW 정수 · USD 소수 4자리)</label><input id="split-price" inputmode="decimal" value="75000"></div>
          <div class="form-field"><label for="split-gap">추가 매수 하락 간격 (%, 소수 2자리)</label><input id="split-gap" inputmode="decimal" value="5"></div>
          <div class="form-field">
            <label for="split-mode">배분 방식</label>
            <select id="split-mode">
              <option value="equal">균등 (34% · 33% · 33%)</option>
              <option value="pyramid">하락 시 더 사는 피라미드 (20·30·50%)</option>
              <option value="front">선취 비중형 (50% · 30% · 20%)</option>
            </select>
          </div>
          <div class="form-field"><label for="split-currency">통화 (변경 시 가격 재입력)</label><select id="split-currency"><option value="KRW">KRW (원)</option><option value="USD">USD (달러)</option></select></div>
          <div class="form-field"><label for="split-fx">적용 환율 (USD 전용, 소수 4자리)</label><input id="split-fx" inputmode="decimal" value="{fmt(usdkrw, 2)}"></div>
        </div>
        <p id="split-plan-summary" style="margin:0.8rem 0;padding:0.75rem 0.9rem;background:var(--good-bg);border:1px solid var(--good-line);border-radius:10px;font-size:0.89rem"></p>
        <div class="table-wrap">
          <table style="min-width:0">
            <thead><tr><th>회차</th><th>목표 매수가</th><th>수량</th><th>투입금</th><th>누적 평단가</th></tr></thead>
            <tbody id="split-plan-body"></tbody>
          </table>
        </div>
      </section>

      <section class="partition">
        {section_heading('loss-budget-calc', '손실예산 안전 수량 계산기', '손절하더라도 내 계좌 전체에서 정한 비율(예: 0.5%) 이상 잃지 않는 최대 주수를 정밀 정수 연산으로 계산합니다.', 'position_size')}
        <div style="display:flex;gap:0.35rem;flex-wrap:wrap;margin-bottom:0.65rem">
          {kis_cash_chip_account}
          <button type="button" class="chip" data-preset-account="10000000">1,000만원</button>
          <button type="button" class="chip" data-preset-account="30000000">3,000만원</button>
          <button type="button" class="chip" data-preset-account="50000000">5,000만원</button>
          <button type="button" class="chip" data-preset-account="100000000">1억원</button>
        </div>
        <div class="form-section-grid" style="grid-template-columns:repeat(2,minmax(0,1fr))">
          <div class="form-field"><label for="calc-account">내 전체 계좌 평가액 (원, 정수)</label><input id="calc-account" inputmode="decimal" value="{default_calc_account}"></div>
          <div class="form-field"><label for="calc-risk-pct">1회 감당 손실 한도 (%, 소수 4자리)</label><input id="calc-risk-pct" inputmode="decimal" value="0.5"></div>
          <div class="form-field"><label for="calc-entry">매수 진입가 (KRW 정수 · USD 소수 4자리)</label><input id="calc-entry" inputmode="decimal" placeholder="예: 80000"></div>
          <div class="form-field"><label for="calc-stop">예상 손절가 (KRW 정수 · USD 소수 4자리)</label><input id="calc-stop" inputmode="decimal" placeholder="예: 74000"></div>
          <div class="form-field"><label for="calc-currency">통화 (변경 시 가격 재입력)</label><select id="calc-currency"><option value="KRW">KRW</option><option value="USD">USD</option></select></div>
          <div class="form-field"><label for="calc-fx">적용 환율 (USD 전용, 소수 4자리)</label><input id="calc-fx" inputmode="decimal" value="{fmt(usdkrw, 2)}"></div>
          <div class="form-field" style="grid-column:1/-1"><label for="calc-max-weight">신규 단일 진입 최대 허용 비중 (%, 소수 4자리)</label><input id="calc-max-weight" inputmode="decimal" value="15"></div>
        </div>
        <div class="calc-result-grid">
          <div class="calc-stat"><span>권장 최대 수량</span><strong id="calc-qty">-</strong></div>
          <div class="calc-stat"><span>예상 매수 금액</span><strong id="calc-position">-</strong></div>
          <div class="calc-stat"><span>손절 시 계획 손실</span><strong id="calc-loss">-</strong></div>
          <div class="calc-stat"><span>제한 기준 / 상태</span><strong id="calc-constraint">진입가·손절가 입력 대기</strong></div>
        </div>
      </section>
    </div>

    {'<section class="partition" id="portfolio"><div class="glossary-item" style="border-left:4px solid var(--accent)"><strong>🔒 개인 실계좌 잔고 · 포트폴리오 위험 점검 · 매매일지 비공개 보호됨 (공개 클라우드에서는 개인 잔고 비공개)</strong><p>공개 클라우드 열람판에서는 개인 계좌 잔고, 보유 주식 비중, 위기 스트레스 추정치, 매매일지 기록 및 코칭 통계를 원천 제외해 외부 노출을 차단합니다. 개인 자산 관리는 집 PC 개인 서버(<code>127.0.0.1:8765</code>)에서 안전하게 이용하실 수 있습니다.</p></div></section>' if bool(result.get('_public_cloud')) else f"""
    <section class="partition" id="portfolio">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.8rem;flex-wrap:wrap">
        <div style="flex:1;min-width:260px">
          {section_heading('portfolio-head', '포트폴리오 위험 점검 & 위기 시나리오 충격 진단', '보유 주식을 원화로 합산해 쏠림과 시장 충격 시 예상 영향을 점검합니다. ' + str(portfolio.get('return_basis') or ''), 'portfolio')}
        </div>
        <div style="display:flex;gap:0.45rem;flex-wrap:wrap">
          {port_action_btns}
        </div>
      </div>
      <div id="portfolio-notice" hidden style="margin-bottom:0.85rem;padding:0.8rem 1rem;border-radius:11px;font-weight:700"></div>
      <div class="grid-4" style="margin-bottom:1rem">
        <div class="kpi-card"><span>주식 평가액 {help_button('fx_conversion', '환산 설명')}</span><strong>{fmt(portfolio.get('total_value'), 0)}원</strong><small>매입 원금 {fmt(portfolio.get('total_cost'), 0)}원</small></div>
        <div class="kpi-card"><span>보유 예수금 (대기 현금)</span><strong>{fmt(total_cash_krw, 0)}원</strong><small>{esc(cash_sub_note)}</small></div>
        <div class="kpi-card"><span>총 계좌 자산 (주식+현금)</span><strong>{fmt(total_assets_krw, 0)}원</strong><small>{f'현금 비중 {fmt(cash_weight_pct, 1)}%' if total_assets_krw > 0 else '주식+예수금 합산'}</small></div>
        <div class="kpi-card"><span>평가손익 / 위험(VaR) {help_button('historical_risk', '위험 설명')}</span><strong class="{pnl_cls}">{fmt(pnl, 0)}원 ({fmt_signed_pct(portfolio.get('return_pct'), 2)})</strong><small>변동성 {fmt(risk.get('annualized_volatility'), 1)}% · VaR {fmt(risk.get('var_95'))}%</small></div>
      </div>
      {alloc_html}
      <div class="table-wrap"><table style="min-width:600px"><thead><tr><th>종목</th><th>수량</th><th>매입단가</th><th>현재가</th><th>원화 평가액</th><th>손익</th><th>비중</th><th></th></tr></thead><tbody>{holdings_body}</tbody></table></div>
      {f'<div class="grid-3" style="margin-top:1rem">{stress_html}</div>' if stress_html else ''}

      {'' if read_only else f'''<details class="drawer">
        <summary>+ 내 보유 종목 추가하기 (티커 자동 조회 지원)</summary>
        <form class="auto-ticker-form" method="post" action="/portfolio/add">
          <input type="hidden" name="return_tab" value="action">
          <div class="form-section-grid">
            <div class="form-field"><label>티커</label><div class="lookup"><input name="ticker" data-autofill="ticker" placeholder="005930.KS, MSFT" required><button class="lookup-button" type="button">조회</button></div></div>
            <div class="form-field"><label>종목명</label><input name="name" data-autofill="name"></div>
            <div class="form-field"><label>수량</label><input name="quantity" inputmode="decimal" required></div>
            <div class="form-field"><label>평균 매입가</label><input name="average_cost" inputmode="decimal" required></div>
            <div class="form-field"><label>현재가</label><input name="current_price" data-autofill="price" inputmode="decimal"></div>
            <div class="form-field"><label>통화</label><input name="currency" data-autofill="currency" placeholder="KRW / USD"></div>
            <div class="form-field"><label>시장</label><input name="market" data-autofill="market"></div>
            <div class="form-field"><label>섹터</label><input name="sector" data-autofill="sector"></div>
            <div class="form-field" style="grid-column:span 2"><label>보유 이유</label><input name="thesis" placeholder="매수 핵심 근거"></div>
            <div class="form-field" style="grid-column:span 2"><label>무효화·손절 기준</label><input name="invalidation" placeholder="정리 기준"></div>
            <input type="hidden" name="exchange" data-autofill="exchange">
            <input type="hidden" name="target_weight" value="">
            <input type="hidden" name="date" value="{datetime.now().strftime('%Y-%m-%d')}">
            <input type="hidden" name="note" data-autofill-status>
          </div>
          <div style="margin-top:0.75rem;text-align:right"><button class="primary" type="submit">보유 종목 저장</button></div>
        </form>
      </details>'''}
    </section>

    <section class="partition" id="journal">
      {section_heading('journal-head', '매매일지 & 매매습관 코치', coach.get('summary', '진입 이유와 손절가를 기록해 반복되는 실수를 줄이세요.'), 'journal')}
      {'' if read_only else f'''<details class="drawer" style="margin-top:0;margin-bottom:0.9rem">
        <summary>+ 새 매매일지 기록하기</summary>
        <form class="auto-ticker-form" method="post" action="/journal/add">
          <input type="hidden" name="return_tab" value="action">
          <div class="form-section-grid">
            <div class="form-field"><label>일자</label><input name="date" type="date" value="{datetime.now().strftime('%Y-%m-%d')}"></div>
            <div class="form-field"><label>구분</label><select name="side"><option>매수</option><option>매도</option><option>관망</option></select></div>
            <div class="form-field"><label>티커</label><div class="lookup"><input name="ticker" data-autofill="ticker"><button class="lookup-button" type="button">조회</button></div></div>
            <div class="form-field"><label>종목명</label><input name="name" data-autofill="name"></div>
            <div class="form-field"><label>진입가</label><input name="entry_price" data-autofill="price"></div>
            <div class="form-field"><label>수량</label><input name="quantity"></div>
            <div class="form-field"><label>손절가</label><input name="stop_loss"></div>
            <div class="form-field"><label>결과/수익률</label><input name="result"></div>
            <div class="form-field"><label>전략</label><input name="strategy"></div>
            <div class="form-field"><label>계획 준수</label><select name="plan_followed"><option>계획 준수</option><option>계획 미준수</option></select></div>
            <div class="form-field" style="grid-column:span 2"><label>이유 및 복기 교훈</label><input name="lesson" placeholder="왜 매매했고 무엇을 배웠나요?"></div>
            <input type="hidden" name="market" data-autofill="market"><input type="hidden" name="exchange" data-autofill="exchange">
            <input type="hidden" name="sector" data-autofill="sector"><input type="hidden" name="currency" data-autofill="currency">
            <input type="hidden" name="reason" value=""><input type="hidden" name="target_price" value=""><input type="hidden" name="exit_price" value="">
            <input type="hidden" name="fees" value=""><input type="hidden" name="emotion" value=""><input type="hidden" name="mistake" value="">
            <input type="hidden" name="tags" value=""><input type="hidden" name="link" data-autofill-status>
          </div>
          <div style="margin-top:0.75rem;text-align:right"><button class="primary" type="submit">매매일지 저장</button></div>
        </form>
      </details>'''}
      <div class="table-wrap"><table style="min-width:560px"><thead><tr><th>일자</th><th>종목</th><th>구분</th><th>가격·수량</th><th>결과</th><th>복기 교훈</th><th></th></tr></thead><tbody>{journal_body}</tbody></table></div>
    </section>"""}
    """


# ---------------------------------------------------------------------------
# TAB 4: 핵심 뉴스 분류별 종합의견 & 시스템 설정
# ---------------------------------------------------------------------------
def render_news_and_settings_tab(result: dict[str, Any]) -> str:
    synthesis = result.get("news_synthesis") or {}
    themes = synthesis.get("themes") or []
    total_articles = synthesis.get("total_articles", 0)
    unique_issues = synthesis.get("unique_issues", 0)
    dup_collapsed = synthesis.get("duplicate_collapsed", 0)
    ai_provider_used = synthesis.get("ai_provider", "")

    theme_chips = "".join(
        f'<button type="button" class="chip" data-theme-filter="{esc(t.get("id"))}">{esc(t.get("icon"))} {esc(t.get("title", "").split("·")[0].strip())} ({t.get("issue_count", 0)}개 이슈)</button>'
        for t in themes
    )

    theme_cards_html = []
    for t in themes:
        kw_html = "".join(f'<span class="kw-pill">#{esc(kw)}</span>' for kw in t.get("keywords", []))
        top_issues_html = "".join(
            f"""
            <div class="issue-item">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.6rem;flex-wrap:wrap">
                <a href="{esc(iss.get('url'))}" target="_blank" rel="noreferrer"><strong>{esc(iss.get('title'))} ↗</strong></a>
                <div style="display:flex;gap:0.35rem;align-items:center">
                  {f'<span class="tag caution">동일 이슈 집중보도 {iss.get("coverage_count")}건 통합</span>' if int(iss.get("coverage_count") or 1) > 1 else ''}
                  <b class="tag {tone_class(iss.get('stance'))}">{esc(iss.get('stance'))}</b>
                </div>
              </div>
              {f'<p style="font-size:0.86rem;color:var(--muted);margin-top:0.28rem">{esc(iss.get("summary"))}</p>' if iss.get('summary') else ''}
              <small style="color:var(--muted)">{esc(iss.get('source'))} · {esc(iss.get('published'))}</small>
            </div>
            """
            for iss in t.get("top_issues", [])
        )
        more_issues = t.get("more_issues") or []
        more_html = ""
        if more_issues:
            more_rows = []
            for m in more_issues:
                cov = int(m.get("coverage_count") or 1)
                cov_note = f" · 보도 {cov}건" if cov > 1 else ""
                more_rows.append(
                    f"<li style='margin-bottom:0.35rem'><b class='tag {tone_class(m.get('stance'))}' style='font-size:0.73rem;padding:0.1rem 0.45rem'>{esc(m.get('stance'))}</b> <a href='{esc(m.get('url'))}' target='_blank' rel='noreferrer'>{esc(m.get('title'))} ↗</a> <small style='display:inline;color:var(--muted)'>({esc(m.get('source'))}{cov_note})</small></li>"
                )
            more_li = "".join(more_rows)
            more_html = f"<details class='drawer' style='margin-top:0.5rem'><summary>이 분류의 나머지 고유 기사 더보기 ({len(more_issues)}건)</summary><ul style='margin:0;padding-left:1rem;list-style:none'>{more_li}</ul></details>"

        ai_badge = f'<span class="tag positive">✨ {esc(t.get("ai_provider"))} 심층 분석</span>' if t.get("ai_enhanced") else '<span class="tag">전수 판독 종합의견</span>'
        contrast_p = f"<p><strong>⚖️ 긍정 vs 경계 논리:</strong> {esc(t.get('opinion_contrast'))}</p>" if t.get("opinion_contrast") else ""

        theme_cards_html.append(
            f"""
            <article class="theme-card" data-theme-id="{esc(t.get('id'))}">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.8rem;flex-wrap:wrap">
                <div>
                  <div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap">
                    <h3 style="font-size:1.22rem">{esc(t.get('icon'))} {esc(t.get('title'))}</h3>
                    <b class="tag {esc(t.get('tone', 'caution'))}">{esc(t.get('verdict'))}</b>
                    {ai_badge}
                  </div>
                  <p style="font-size:0.85rem;color:var(--muted);margin-top:0.15rem">{esc(t.get('subtitle'))} · 고유 이슈 {t.get('issue_count', 0)}개 (원문 기사 {t.get('article_count', 0)}건 통합 · 우호 {t.get('supportive_count', 0)} / 주의 {t.get('caution_count', 0)})</p>
                </div>
                <div style="display:flex;gap:0.3rem;flex-wrap:wrap">{kw_html}</div>
              </div>

              <div class="theme-opinion-box">
                <strong style="display:block;font-size:0.84rem;color:var(--blue);margin-bottom:0.35rem">📝 이 분야 전체 기사를 읽고 정리한 종합의견</strong>
                <p>{esc(t.get('opinion_overview'))}</p>
                {contrast_p}
                <div class="theme-verdict-line live-rec-only">💡 {esc(t.get('opinion_conclusion'))}</div>
                <div class="theme-verdict-line rec-gated-only">💡 [종합 판단 보류] 데이터 유효 시각 확인 후 분야별 대응 지침이 표시됩니다.</div>
              </div>

              <div>
                <small style="display:block;font-weight:700;color:var(--ink-2);margin-bottom:0.45rem">📌 종합의견의 근거가 된 대표 핵심 보도 ({len(t.get('top_issues', []))}선)</small>
                {top_issues_html}
                {more_html}
              </div>
            </article>
            """
        )

    events = result.get("research_desk", {}).get("event_radar", [])[:12]
    ev_list = []
    for r in events:
        imp_txt = esc(r.get("impact"))
        imp_cell = f'<a href="{esc(r.get("url"))}" target="_blank" rel="noreferrer">{imp_txt} ↗</a>' if r.get("url") else imp_txt
        tkr = r.get("ticker", "")
        who = "🇺🇸 미국 거시" if tkr == "거시" else stock_ko_label(tkr, r.get("name"))
        ev_list.append(
            f"<tr><td class='nowrap-cell'><strong>{esc(r.get('date'))}</strong> {dday_badge(r.get('date'))}</td><td class='nowrap-cell'><strong>{esc(who)}</strong></td><td class='nowrap-cell'><b class='tag {tone_class(r.get('urgency'))}'>{esc(r.get('type'))}</b></td><td>{imp_cell}</td></tr>"
        )
    event_rows = "".join(ev_list) or "<tr><td colspan='4'>예정된 일정이 없습니다.</td></tr>"

    # System & API Settings
    quality = result.get("research_desk", {}).get("data_quality", {})
    refresh = result.get("refresh_status") or read_refresh_status()
    diagnostics = load_api_diagnostics()
    status_keys = result.get("api_key_status", {})
    settings = result.get("settings", {})
    analysis_cfg = settings.get("analysis", {})
    ai_provider_pref = analysis_cfg.get("ai_provider", "auto")
    gemini_model = analysis_cfg.get("gemini_model", "gemini-2.5-flash")
    openai_model = analysis_cfg.get("openai_model", "gpt-5.6-terra")
    sched_cfg = settings.get("scheduler", {})
    sched_slots = sched_cfg.get("times") or [sched_cfg.get("time", "07:30")]
    schedule_time = ", ".join(sched_slots) if isinstance(sched_slots, list) else str(sched_slots)
    auto_catchup_on = bool(sched_cfg.get("auto_catchup", True))
    quick_interval_min = int(sched_cfg.get("quick_quote_interval_minutes", 30) or 30)
    tg_briefing_on = bool(settings.get("alerts", {}).get("telegram_briefing", True))
    scheduler = result.get("scheduler_status", {})
    manifest = load_export_manifest()

    quality_rows = "".join(
        f"<tr><td><strong>{esc(r.get('name'))}</strong></td><td><b class='tag {tone_class(r.get('status'))}'>{esc(r.get('status'))}</b></td><td>{r.get('count', 0)}/{r.get('expected', 0)} ({fmt(r.get('completeness'), 0)}%)</td><td><strong>{fmt(r.get('score'), 1)}점</strong></td><td>{esc(str(r.get('updated_at') or '-')[:19])}</td></tr>"
        for r in quality.get("sources", [])
    )

    diag_rows = "".join(
        f"<tr><td><strong>{esc(r.get('name'))}</strong><span>{esc(r.get('purpose'))}</span></td><td><b class='tag {tone_class(r.get('status'))}'>{esc(r.get('status'))}</b><span>{esc(r.get('message'))}</span></td><td><a href='{esc(r.get('source_url'))}' target='_blank' rel='noreferrer'>관리 사이트 ↗</a><span>{esc(r.get('fix'))}</span></td></tr>"
        for r in diagnostics.get("items", [])
    ) or "<tr><td colspan='3'>'저장된 키 전체 진단' 버튼을 눌러 연결을 확인하세요.</td></tr>"

    fields = [
        ("gemini", "✨ Google Gemini API Key (무료 티어 지원 · 추천)"),
        ("fred", "FRED API Key (미국 금리·물가)"),
        ("opendart", "OpenDART 인증키 (한국 공시)"),
        ("ecos", "한국은행 ECOS Key"),
        ("naver_client_id", "네이버 Client ID"),
        ("naver_client_secret", "네이버 Client Secret"),
        ("finnhub", "Finnhub Key (미국 시세)"),
        ("kis_app_key", "한국투자증권 App Key"),
        ("kis_app_secret", "한국투자증권 App Secret"),
        ("kis_account_no", "🏦 한국투자 계좌번호 (예: 12345678-01 · 읽기전용 잔고 조회)"),
        ("telegram_bot_token", "📲 텔레그램 봇 토큰 (위기·손절·브리핑 스마트폰 알림)"),
        ("telegram_chat_id", "📲 텔레그램 채팅 ID (비워두면 봇 대화 시 자동 탐색)"),
        ("krx", "KRX 인증키 (한국거래소)"),
        ("data_go_kr", "공공데이터포털 키 (V3)"),
        ("newsapi", "NewsAPI Key (영문 뉴스)"),
        ("alpha_vantage", "Alpha Vantage Key (보조)"),
        ("openai", "OpenAI API Key (유료 크레딧 별도)"),
    ]
    key_inputs = "".join(
        f"""
        <div class="form-field" style="background:var(--panel);padding:0.65rem;border-radius:9px;border:1px solid {'var(--accent)' if k == 'gemini' else 'var(--line)'}">
          <label style="display:flex;justify-content:space-between;gap:0.3rem"><span>{esc(label)}</span><b class="tag {tone_class(status_keys.get(k, '미저장'))}">{esc(status_keys.get(k, '미저장'))}</b></label>
          <input type="password" name="{k}" autocomplete="off" placeholder="변경·신규 입력 시에만 붙여넣기">
          <label class="clear-key"><input type="checkbox" name="clear_{k}" value="1"> 키 삭제</label>
        </div>
        """
        for k, label in fields
    )

    csv_links = "".join(
        f'<a class="button ghost" style="font-size:0.82rem;padding:0.35rem 0.65rem" href="/download/export?name={esc(item.get("name"))}">📄 {esc(item.get("name"))}</a>'
        for item in manifest.get("files", [])
        if item.get("name") in {"portfolio.csv", "trade_journal.csv", "watchlist.csv", "price_matrix.csv"}
    )

    steps_html = "".join(
        f"<li style='padding:0.45rem 0.7rem;background:var(--panel);border:1px solid var(--line);border-radius:8px;display:flex;justify-content:space-between'><span>{esc(r.get('name'))}</span><b>{esc(r.get('status', '완료'))} · {r.get('count', 0)}건{fmt_duration(r.get('duration_ms'))}</b></li>"
        for r in refresh.get("steps", [])
    )

    read_only = bool(result.get("_read_only"))
    public_cloud = bool(result.get("_public_cloud"))
    ai_refresh_btn = (
        ""
        if read_only
        else '<form method="post" action="/ai-analysis/update" style="margin:0"><input type="hidden" name="return_tab" value="news"><button type="submit" class="ghost" style="padding:0.25rem 0.65rem;font-size:0.8rem">✨ AI 종합의견 갱신</button></form>'
    )
    settings_section_html = (
        f"""
    <section class="partition" id="settings">
      {section_heading('quality', f"데이터 신뢰도 검수 ({fmt(quality.get('score'), 1)}점 · {quality.get('grade', '-')})", '공개 클라우드 열람판에서는 데이터 완전성 요약만 제공하며, API 키·계좌·개인 운영 설정은 비공개로 보호됩니다.', 'quality_score')}
      <p class="mobile-scroll-hint">↔ 표를 좌우로 밀어 수집률과 갱신 시각을 확인하세요</p>
      <div class="table-wrap" style="margin-bottom:0.8rem">
        <table style="min-width:520px"><thead><tr><th>데이터 영역</th><th>상태</th><th>수집률 {help_button('completeness', '수집률 설명')}</th><th>신뢰 점수</th><th>최근 갱신</th></tr></thead><tbody>{quality_rows}</tbody></table>
      </div>
      <div class="glossary-item"><strong>🔒 클라우드 보안·프라이버시 보호 적용됨</strong><p>스마트폰 공개 발행본에는 API 인증키, 텔레그램 설정, 개인 계좌 잔고 및 내부 스케줄러 운영 정보가 일절 노출되지 않습니다.</p></div>
    </section>
    """
        if public_cloud
        else f"""
    <section class="partition" id="settings">
      <div id="api-save-notice" hidden style="margin-bottom:0.9rem;padding:0.85rem 1.05rem;background:var(--good-bg);border:1.5px solid var(--good-line);border-radius:12px;color:var(--good);font-weight:700">
        ✅ API 키 설정이 안전하게 암호화 저장되었고 실제 연결 상태까지 즉시 확인했습니다! 아래 '🔌 API 실제 연결 진단' 표에서 Google Gemini 연결 결과를 확인하세요.
      </div>
      {section_heading('quality', f"데이터 신뢰도 검수 ({fmt(quality.get('score'), 1)}점 · {quality.get('grade', '-')}) & Gemini·API 연결 관리", 'API 실제 연결 진단, Google Gemini 키 저장, 자동 수집 예약을 한곳에서 관리합니다.', 'quality_score')}

      <p class="mobile-scroll-hint">↔ 표를 좌우로 밀어 수집률과 갱신 시각을 확인하세요</p>
      <div class="table-wrap" style="margin-bottom:1rem">
        <table style="min-width:520px"><thead><tr><th>데이터 영역</th><th>상태</th><th>수집률 {help_button('completeness', '수집률 설명')}</th><th>신뢰 점수</th><th>최근 갱신</th></tr></thead><tbody>{quality_rows}</tbody></table>
      </div>

      <details class="drawer">
        <summary>🔌 API 실제 연결 진단 ({diagnostics.get('usable_count', 0)}/{diagnostics.get('configured_count', 0)}개 정상 작동 중)</summary>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.75rem;flex-wrap:wrap;gap:0.5rem">
          <span style="font-size:0.9rem;color:var(--muted)">API 실제 연결 진단 {help_button('api_diagnostics', '진단 설명')}: 필수 권장 연동 {diagnostics.get('required_usable_count', 0)}/{diagnostics.get('required_count', 4)} 정상</span>
          <button class="primary" id="api-diagnostics-button" type="button">저장된 키 전체 진단</button>
        </div>
        <div class="table-wrap"><table style="min-width:540px"><thead><tr><th>서비스</th><th>실제 상태</th><th>발급·해결 안내</th></tr></thead><tbody>{diag_rows}</tbody></table></div>
      </details>

      <details class="drawer" id="api-keys-drawer">
        <summary>🔑 Google Gemini · 한투 계좌 · 텔레그램 알림 암호화 저장 · ⏰ 자동 수집 예약</summary>
        <div style="background:var(--accent-soft);border:1px solid var(--good-line);border-radius:10px;padding:0.85rem 1rem;margin-bottom:0.9rem;font-size:0.88rem">
          <strong>💡 OpenAI 대신 Google Gemini 연결 안내:</strong>
          <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer"><strong>Google AI Studio (키 발급 바로가기 ↗)</strong></a>에 구글 계정으로 로그인해 <b>Create API key</b>를 누르면 <b>별도 크레딧 결제 없이 무료 티어(Free Tier)</b>로 <code>gemini-3.5-flash-lite</code> 모델을 바로 사용할 수 있습니다. 발급받은 키를 아래 첫 번째 칸에 붙여넣고 [API 키 저장]을 눌러주세요.
        </div>
        <form method="post" action="/settings/api" style="margin-bottom:1.1rem">
          <input type="hidden" name="return_tab" value="news">
          <p style="font-size:0.85rem;color:var(--muted);margin-bottom:0.7rem">빈 칸은 기존 키를 그대로 유지하며, 저장 즉시 이 PC 전용 Windows DPAPI로 암호화됩니다. {help_button('encrypted_keys', '암호화 설명')}</p>
          <div class="settings-grid">{key_inputs}</div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:0.85rem;flex-wrap:wrap;gap:0.65rem;padding-top:0.75rem;border-top:1px solid var(--line)">
            <div style="display:flex;gap:0.75rem;flex-wrap:wrap;align-items:center;font-size:0.86rem">
              <label>AI 엔진 우선순위:
                <select name="ai_provider" style="width:auto;display:inline-block;margin-left:0.35rem">
                  <option value="auto" {'selected' if ai_provider_pref == 'auto' else ''}>자동 (Gemini 우선 → OpenAI)</option>
                  <option value="gemini" {'selected' if ai_provider_pref == 'gemini' else ''}>Google Gemini 전용</option>
                  <option value="openai" {'selected' if ai_provider_pref == 'openai' else ''}>OpenAI 전용</option>
                </select>
              </label>
              <label>Gemini 모델:
                <select name="gemini_model" style="width:auto;display:inline-block;margin-left:0.35rem">
                  <option value="gemini-3.5-flash-lite" {'selected' if gemini_model == 'gemini-3.5-flash-lite' else ''}>gemini-3.5-flash-lite (추천 · 초고속 무료 티어)</option>
                  <option value="gemini-flash-lite-latest" {'selected' if gemini_model == 'gemini-flash-lite-latest' else ''}>gemini-flash-lite-latest (최신 경량 모델 자동연결)</option>
                  <option value="gemini-3.1-flash-lite" {'selected' if gemini_model == 'gemini-3.1-flash-lite' else ''}>gemini-3.1-flash-lite (안정 호환 예비 모델)</option>
                </select>
              </label>
              <input type="hidden" name="openai_model" value="{esc(openai_model)}">
              <label style="display:flex;align-items:center;gap:0.3rem;cursor:pointer">
                <input type="checkbox" name="telegram_briefing" value="1" style="width:auto" {'checked' if tg_briefing_on else ''}>
                정기 수집 시 텔레그램 요약 브리핑 전송
              </label>
            </div>
            <div style="display:flex;gap:0.45rem;align-items:center;flex-wrap:wrap">
              <span id="telegram-test-result" style="font-size:0.82rem;font-weight:700"></span>
              <button type="button" id="telegram-test-button" class="ghost">📲 텔레그램 테스트 발송</button>
              <button class="primary" type="submit">API 키 저장</button>
            </div>
          </div>
        </form>

        <div style="padding-top:0.95rem;border-top:1px solid var(--line)">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:0.6rem;margin-bottom:0.6rem">
            <div style="font-size:0.88rem">
              <strong>⏰ 한·미 핵심 타임존 멀티 자동 수집 &amp; 놓친 수집 자동 보충 {help_button('scheduler', '자동 예약 설명')}:</strong>
              <span class="tag {tone_class(scheduler.get('status', '-'))}">{esc(scheduler.get('status', '-'))}</span>
              <span style="color:var(--muted);margin-left:0.35rem">(다음 Windows 예약: {esc(scheduler.get('next_run', '-'))})</span>
              <p style="font-size:0.81rem;color:var(--muted);margin-top:0.2rem">
                추천 6회 골든타임: <b>00:30</b>(미 본장 초반) · <b>03:30</b>(미 본장 중반·FOMC) · <b>07:30</b>(미장 마감·출근 전) · <b>09:25</b>(국장 개장 초반 수급) · <b>12:15</b>(국장 점심) · <b>16:10</b>(국장 마감·확정수급·공시) — 무료 API 일일 한도의 25% 미만만 사용하여 안전합니다.
              </p>
            </div>
            <button type="button" class="chip" data-schedule-preset="00:30, 03:30, 07:30, 09:25, 12:15, 16:10">추천 6회 골든타임 자동채우기</button>
          </div>
          <form style="display:flex;gap:0.6rem;flex-wrap:wrap;align-items:center" method="post" action="/scheduler/register">
            <input type="hidden" name="return_tab" value="news">
            <input id="schedule-times-input" name="time" value="{esc(schedule_time)}" placeholder="예: 00:30, 03:30, 07:30, 09:25, 12:15, 16:10" style="width:295px;max-width:100%">
            <label style="font-size:0.83rem;display:flex;align-items:center;gap:0.3rem;cursor:pointer">
              <input type="checkbox" name="auto_catchup" value="1" style="width:auto" {'checked' if auto_catchup_on else ''}>
              PC 늦게 켜도 놓친 수집 자동 보충
            </label>
            <label style="font-size:0.83rem;display:flex;align-items:center;gap:0.3rem">
              장중 시세·수급 자동갱신:
              <select name="quick_interval" style="width:auto">
                <option value="15" {'selected' if quick_interval_min == 15 else ''}>15분마다 (API 한도 무소모)</option>
                <option value="30" {'selected' if quick_interval_min == 30 else ''}>30분마다 (추천)</option>
                <option value="60" {'selected' if quick_interval_min == 60 else ''}>60분마다</option>
                <option value="0" {'selected' if quick_interval_min == 0 else ''}>수동만 사용</option>
              </select>
            </label>
            <button class="primary" type="submit">멀티 자동 수집 등록·저장</button>
          </form>
          <div style="display:flex;gap:0.5rem;align-items:center;flex-wrap:wrap;margin-top:0.55rem">
            <form method="post" action="/scheduler/unregister" style="margin:0"><input type="hidden" name="return_tab" value="news"><button type="submit" class="ghost" style="font-size:0.8rem;padding:0.25rem 0.6rem">Windows 예약 해제</button></form>
            <button type="button" id="cloud-sync-button" class="ghost" style="font-size:0.8rem;padding:0.25rem 0.65rem">☁️ 지금 스마트폰 클라우드에 동기화</button>
            <span style="font-size:0.8rem;color:var(--muted)">클라우드 상태: <b>{esc(load_cloud_sync_status().get('status', '자동 연동 활성'))}</b></span>
          </div>
        </div>
      </details>

      <details class="drawer">
        <summary>🔄 새로고침 단계별 실행 기록 &amp; 부분 갱신 도구</summary>
        <ul id="refresh-steps" style="list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:0.5rem">{steps_html}</ul>
        <div style="margin-top:0.85rem;display:flex;gap:0.45rem;flex-wrap:wrap">
          <form method="post" action="/data/update"><input type="hidden" name="return_tab" value="news"><button type="submit" class="ghost">시장 지표만 갱신</button></form>
          <form method="post" action="/deep-research/update"><input type="hidden" name="return_tab" value="news"><button type="submit" class="ghost">종목 시세만 갱신</button></form>
          <form method="post" action="/regulatory/update"><input type="hidden" name="return_tab" value="news"><button type="submit" class="ghost">공시 재무만 갱신</button></form>
          <form method="post" action="/excel/update"><input type="hidden" name="return_tab" value="news"><button type="submit" class="ghost">한글 엑셀 재생성</button></form>
          <form method="post" action="/weekly-report"><input type="hidden" name="return_tab" value="news"><button type="submit" class="ghost">주간 HTML 리포트 생성</button></form>
        </div>
      </details>

      <div style="margin-top:0.9rem;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;font-size:0.84rem;color:var(--muted)">
        <div style="display:flex;gap:0.4rem;align-items:center;flex-wrap:wrap">
          <span>데이터 CSV 백업:</span> {csv_links or '<span>생성 전</span>'}
        </div>
        <button id="opensource-export-button" type="button" class="ghost" style="font-size:0.82rem;padding:0.32rem 0.65rem">CSV 백업 갱신</button>
      </div>
    </section>
    """
    )

    with_summary_cnt = int(synthesis.get("with_summary_count") or 0)
    headline_only_cnt = int(synthesis.get("headline_only_count") or max(0, total_articles - with_summary_cnt))
    return f"""
    <section class="partition" id="news">
      {section_heading('news-head', '분야별 뉴스·공시 분류 & 종합의견 브리핑', f'수집 기사·공시 {total_articles}건(요약문 포함 {with_summary_cnt}건·제목 {headline_only_cnt}건)의 제목과 요약문을 대조해 중복 보도({dup_collapsed}건)를 묶고, 고유 이슈 {unique_issues}개를 6대 분야별로 정리했습니다. (AI 브리핑 연동 시 영향도 상위 100건 집중 요약)', 'news_flow')}

      <div class="news-editorial-banner">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:0.6rem;flex-wrap:wrap;margin-bottom:0.4rem">
          <strong style="font-size:1.08rem">📰 {esc(synthesis.get('overall_title', '오늘의 뉴스 총괄 의견'))}</strong>
          <div style="display:flex;gap:0.4rem;align-items:center">
            <span class="tag {esc(synthesis.get('overall_tone', 'caution'))}">{f'✨ {esc(ai_provider_used)} 상위 100건 심층요약 연동' if ai_provider_used else '내장 제목·요약 클러스터링 엔진'}</span>
            {ai_refresh_btn}
          </div>
        </div>
        <p style="font-size:0.95rem;color:var(--ink)">{esc(synthesis.get('overall_observation')) + (f' <span class="live-rec-only">{esc(synthesis.get("overall_advice"))}</span>' if synthesis.get('overall_advice') else '') if synthesis.get('overall_observation') else f'<span class="live-rec-only">{esc(synthesis.get("overall_opinion", ""))}</span><span class="rec-gated-only">데이터 유효 시각 확인 후 뉴스 종합 대응 의견이 표시됩니다.</span>'}</p>
      </div>

      <div class="filter-bar">
        <div class="chip-group">
          <button type="button" class="chip on" data-theme-filter="ALL">전체 분야 ({unique_issues}개 이슈)</button>
          {theme_chips}
        </div>
        <div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap;max-width:100%">
          <small id="news-visible-count" style="color:var(--muted);font-weight:700">{len(themes)}개 분류 브리핑 표시 중</small>
          <input type="search" id="news-search" aria-label="뉴스 키워드 검색" placeholder="주제·종목 키워드 검색..." style="width:210px;max-width:100%">
        </div>
      </div>

      <div id="news-empty-guide" hidden class="glossary-item" style="text-align:center;margin-bottom:1rem">
        <strong>🔍 입력하신 검색어와 일치하는 뉴스 분야가 없습니다.</strong>
        <p style="margin:0.3rem 0 0.6rem">철자를 확인하거나 아래 버튼을 눌러 전체 6대 분야 종합의견을 다시 확인해 보세요.</p>
        <button type="button" class="ghost" id="news-reset-filter">전체 뉴스 필터 초기화</button>
      </div>

      <div class="theme-synthesis-grid">{''.join(theme_cards_html) or '<p style="color:var(--muted)">분석할 뉴스가 없습니다.</p>'}</div>
    </section>

    <section class="partition" id="events">
      {section_heading('events-head', '다가오는 실적·경제지표 및 주요 공시 일정 (중복 제거됨)', '앞으로 예정된 일정이 맨 위에 표시되며, 반복되는 단순 임원 지분·내부거래 공시는 자동으로 압축했습니다.', 'events')}
      <p class="mobile-scroll-hint">↔ 표를 좌우로 밀어 핵심 내용과 공시 원문 링크를 확인하세요</p>
      <div class="table-wrap"><table class="events-table" style="min-width:540px"><thead><tr><th>일자</th><th>대상</th><th>구분</th><th>핵심 내용 및 공시 원문</th></tr></thead><tbody>{event_rows}</tbody></table></div>
    </section>

    {settings_section_html}
    """


def render_mobile_guide_modal(read_only: bool = False) -> str:
    method1_action = (
        '<div style="margin-top:0.65rem;padding:0.55rem 0.8rem;background:var(--good-bg);border:1px solid var(--good-line);border-radius:9px;font-size:0.84rem;color:var(--good);font-weight:700">'
        '✅ 현재 이미 스마트폰·클라우드 독립 웹앱으로 접속 중입니다! 브라우저 메뉴의 [홈 화면에 추가]를 누르면 앱 아이콘으로 바로 실행됩니다. (단일 HTML 파일 내려받기는 PC 본체 서버 전용 기능입니다)'
        '</div>'
        if read_only
        else '<div style="margin-top:0.65rem"><a class="button primary" href="/download/mobile">📲 스마트폰용 독립 앱 파일 내려받기</a></div>'
    )
    return f"""
    <dialog id="mobile-modal" class="glossary-modal" aria-label="PC가 꺼져도 핸드폰으로 보는 방법">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:1rem;flex-wrap:wrap">
        <div>
          <h2 style="font-size:1.28rem">📱 PC가 꺼져 있어도 핸드폰에서 보는 2가지 방법</h2>
          <p style="font-size:0.88rem;color:var(--muted)">이동 중 스마트폰에서 앱처럼 편하게 전망·시나리오·계산기를 이용할 수 있습니다.</p>
        </div>
        <button type="button" id="close-mobile-modal">✕ 닫기</button>
      </div>

      <div style="display:grid;gap:0.9rem;margin-top:1rem">
        <div class="glossary-item" style="border-left:4px solid var(--accent)">
          <strong>방법 1. 가장 쉬운 10초 휴대폰 전송 (카톡 · 클라우드 드라이브)</strong>
          <p>PC 본체 대시보드에서 <b>스마트폰 전용 단일 웹앱 파일(mobile_dashboard.html)</b>을 내려받은 뒤, 카카오톡 <b>'나에게 보내기'</b> 또는 클라우드 드라이브에 넣어 핸드폰에서 여세요.<br>
          ✅ <b>집 PC가 완전히 꺼져 있어도</b> 729개 시나리오 전망, 종목 5각 차트, 뉴스 분야별 종합의견, 분할매수·손실예산 계산기가 100% 작동하며 API 키 등 개인 비밀정보는 일절 포함되지 않습니다.</p>
          {method1_action}
        </div>

        <div class="glossary-item" style="border-left:4px solid var(--blue)">
          <strong>방법 2. PC가 365일 꺼져 있어도 매일 자동 업데이트 (무료 클라우드 웹앱 · 추천!)</strong>
          <p>이 프로젝트에는 <b>GitHub Actions + GitHub Pages 자동 발행 워크플로</b>(<code>.github/workflows/daily_mobile_publish.yml</code>)와 모바일 웹앱 폴더(<code>docs/</code>)가 내장되어 있습니다.<br>
          1) GitHub 저장소에 프로젝트를 올리고 <code>Settings → Secrets</code>에 API 키를 등록한 뒤 <code>Pages</code>를 켜면,<br>
          2) <b>집 PC가 꺼져 있어도 하루 6번 한·미 골든타임(00:30 · 03:30 · 07:30 · 09:25 · 12:15 · 16:10) + 평일 장중 경량 시세·스크리너 동기화로 GitHub 무료 클라우드가 자동 수집</b>하여 내 전용 웹 주소와 시장 온도 이력까지 끊김 없이 갱신합니다.<br>
          3) 아이폰(Safari)이나 갤럭시(Chrome)에서 해당 주소를 열고 <b>[홈 화면에 추가]</b>를 누르면 바탕화면 앱 아이콘과 하단 탭 바로 실행됩니다!</p>
        </div>
      </div>
    </dialog>
    """


def render_glossary_modal() -> str:
    items = "".join(
        f'<div class="glossary-item"><strong>{esc(term)}</strong><p>{esc(desc)}</p></div>'
        for term, desc in GLOSSARY_ITEMS
    )
    return f"""
    <dialog id="glossary-modal" class="glossary-modal" aria-label="쉬운 투자 용어 사전">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:1rem;flex-wrap:wrap">
        <div>
          <h2 style="font-size:1.28rem">📖 초보자를 위한 쉬운 투자 용어 사전</h2>
          <p style="font-size:0.88rem;color:var(--muted)">전망과 시나리오에 나오는 용어를 일상 언어로 쉽게 풀었습니다.</p>
        </div>
        <button type="button" id="close-glossary">✕ 닫기</button>
      </div>
      <input type="search" id="glossary-search" aria-label="투자 용어 검색" placeholder="궁금한 용어 검색 (예: 시나리오, 금리, PER, 분할매수, VaR...)" style="margin-top:0.85rem">
      <div class="glossary-list">{items}</div>
    </dialog>
    """


def industry_data(public_cloud: bool = False) -> dict:
    analysis = load_analysis()
    if public_cloud:
        analysis = sanitize_analysis_for_public(analysis)
    forecast = analysis.get("forecast", {})
    folder = BASE_DIR / "data"

    def read(path: Path) -> dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    days = {}
    for path in sorted(folder.glob("daily_digest_????????.json"), reverse=True):
        stamp = path.stem[-8:]
        if not stamp.isdigit():
            continue
        digest = read(path)
        if digest.get("items"):
            days[stamp] = [
                [item.get(key) for key in ("title", "source", "url", "published")]
                for item in digest["items"] if isinstance(item, dict) and item.get("title")
            ]
        if len(days) == 14:
            break
    filings = read(folder / "regulatory_snapshot.json")
    research = read(folder / "deep_research.json")
    facts = {row["ticker"]: row for row in filings.get("items", []) if row.get("ticker")}
    prices = {row["ticker"]: row for row in research.get("items", []) if row.get("ticker")}
    stock_outlooks = forecast.get("stock_outlooks", {})
    companies = []
    for stock in read(folder / "watchlist.json").get("stocks", []):
        symbol = stock.get("ticker")
        report = facts.get(symbol, {})
        price = prices.get(symbol, {})
        st_out = stock_outlooks.get(symbol, {})
        companies.append({
            "ticker": symbol, "name": stock.get("name"), "market": stock.get("market"),
            "price": price.get("price"), "currency": price.get("currency"),
            "month": (price.get("technicals") or {}).get("return_1m"),
            "earnings": price.get("earnings_date"),
            "earnings_estimated": bool(price.get("earnings_estimated")),
            "period_basis": report.get("period_basis", ""),
            "meaning": st_out.get("plain_meaning", ""),
            "topScenario": st_out.get("top_scenario", {}),
            "events": [{key: event.get(key) for key in ("title", "url", "date", "type")}
                       for event in report.get("events") or [] if isinstance(event, dict)],
            "updated": price.get("updated_at") or research.get("generated_at"),
            **{key: report.get(key) for key in (
                "period", "revenue", "operating_income", "net_income", "revenue_yoy",
                "operating_margin", "source", "source_url", "comparison_period", "statement_type"
            )},
        })
    snapshot = read(folder / "external_snapshot.json")
    indicators = []
    for row in snapshot.get("items", []):
        if not row.get("name") or not row.get("date") or row.get("value") is None:
            continue
        indicators.append({
            "name": INDICATOR_LABELS.get(row["name"], row["name"]),
            "signal": SIGNAL_LABELS.get(row.get("signal"), row.get("signal")),
            **{key: row.get(key) for key in ("value", "unit", "date", "source", "source_url", "cache_retained")},
        })
    fresh_ind = latest_data_stamp(analysis)
    ind_status = str((analysis.get("decision_center") or {}).get("status", "")).strip()
    ind_mode = VALID_DECISION_MODES.get(ind_status, "blocked")
    ind_ready = bool(ind_mode in {"full", "limited"} and fresh_ind.get("decision_valid", False))
    return {
        "days": days,
        "companies": companies,
        "asOf": filings.get("generated_at"),
        "market": indicators,
        "collected": snapshot.get("generated_at"),
        "updatedAt": fresh_ind.get("decision_basis_at") or "",
        "expiresAt": fresh_ind.get("decision_expires_at") or "",
        "fileUpdatedAt": fresh_ind.get("file_updated_at") or snapshot.get("generated_at") or "",
        "decisionReady": ind_ready,
        "decisionMode": ind_mode,
        "decisionStatus": ind_status or "판단 보류",
        "calendar": snapshot.get("economic_calendar") or [],
        "forecastHeadline": forecast.get("headline", {}),
        "topScenarios": (forecast.get("scenarios") or {}).get("top_scenarios", [])[:3],
    }


def render_dashboard(
    result: dict[str, Any] | None = None,
    mobile_standalone: bool = False,
    industry_href: str = "/industry",
    pwa_relative: bool = False,
    public_cloud: bool = False,
) -> str:
    result = dict(result) if isinstance(result, dict) else dict(load_analysis())
    if public_cloud:
        result = sanitize_analysis_for_public(result)
        result["portfolio_analysis"]["public_redacted"] = True
    result["_read_only"] = bool(mobile_standalone or public_cloud)
    result["_public_cloud"] = bool(public_cloud)
    result["_industry_href"] = industry_href
    market = result["market"]
    center = result.get("decision_center", {})
    refresh = result.get("refresh_status") or read_refresh_status()
    progress = max(0, min(100, int(refresh.get("progress", 0) or 0)))
    decision_status = str(center.get("status", "")).strip()
    decision_mode = VALID_DECISION_MODES.get(decision_status, "blocked")
    display_decision_status = decision_status if decision_mode in {"full", "limited"} else "판단 보류"
    short_decision = "보조 사용 가능" if decision_mode == "full" else ("제한적 사용" if decision_mode == "limited" else "판단 보류")
    stocks_count = len(result.get("research_desk", {}).get("equity_research", []) or result.get("stocks", []))

    css_text = (BASE_DIR / "dashboard.css").read_text(encoding="utf-8")
    js_text = (BASE_DIR / "dashboard.js").read_text(encoding="utf-8")
    manifest_href = "manifest.webmanifest" if pwa_relative else "/manifest.webmanifest"
    icon_href = "app-icon.svg" if pwa_relative else "/app-icon.svg"
    pwa_links = (
        ""
        if (mobile_standalone and not pwa_relative)
        else f'<link rel="manifest" href="{manifest_href}"><link rel="icon" href="{icon_href}" type="image/svg+xml"><link rel="apple-touch-icon" href="{icon_href}">'
    )
    quick_right = (
        '<span class="status-pill hide-mobile">📱 스마트폰 독립 열람판 (API 키 미포함 · 오프라인 안전)</span>'
        if mobile_standalone
        else '<div class="quick-right-wrap" style="display:flex;gap:0.45rem;flex-wrap:wrap"><button type="button" class="ghost trigger-quick-refresh-btn" id="quick-refresh-button" title="무료 API 한도 소모 없이 현재가·외인/기관 수급·36대 주도주 발굴·포트폴리오를 약 5초 만에 동시 최신화합니다">⚡ 시세·수급 5초 갱신</button><button type="button" class="primary trigger-refresh-btn" id="refresh-button">🔄 전체 정보 새로고침</button><a class="button" href="/download/excel">📥 한글 엑셀</a><button type="button" class="open-mobile-guide">📱 핸드폰으로 보기</button></div>'
    )

    news_tab_html = render_news_and_settings_tab(result)
    if mobile_standalone:
        news_tab_html = re.sub(
            r'<form method="post" action="/settings/api".*?</form>',
            '<div class="glossary-item"><strong>🔒 모바일 보안 보호 적용됨</strong><p>외부 유출 방지를 위해 스마트폰/클라우드 발행본에는 API 키 입력창과 비밀키 관련 요소를 포함하지 않습니다.</p></div>',
            news_tab_html,
            flags=re.DOTALL,
        )

    standalone_attr = ' data-standalone="1"' if mobile_standalone else ""
    fresh = latest_data_stamp(result)
    decision_ready_flag = "1" if (decision_mode in {"full", "limited"} and fresh.get("decision_valid", False)) else "0"
    decision_tone = tone_class(display_decision_status)
    static_age_fallback = fresh["updated_hm"] or str(result.get("as_of") or "시각 확인")
    prepaint_gate_js = (
        "(function(){try{var r=document.documentElement,u=(r.getAttribute('data-updated-at')||'').trim(),"
        "ex=(r.getAttribute('data-expires-at')||'').trim(),m=r.getAttribute('data-decision-mode')||'',"
        "ok=r.getAttribute('data-decision-ready')==='1'&&(m==='full'||m==='limited'),"
        "t=u?Date.parse(u):NaN,et=ex?Date.parse(ex):NaN,now=Date.now(),a=now-t,"
        "expOk=!ex||(Number.isFinite(et)&&now<=et);"
        "if(ok&&Number.isFinite(t)&&a>=0&&a<=84*3600*1000&&expOk){r.setAttribute('data-rec-valid','1');r.removeAttribute('data-stale-expired');}"
        "else{r.removeAttribute('data-rec-valid');r.setAttribute('data-stale-expired','1');}}catch(e){}})();"
    )

    m_sc_opt = _opt_score(getattr(market, "score", None))
    m_sc_pill_txt = f"{fmt(m_sc_opt, 1)}점" if m_sc_opt is not None else "미산출"

    return f"""<!doctype html>
<html lang="ko" data-updated-at="{esc(fresh['updated_at'])}" data-expires-at="{esc(fresh.get('decision_expires_at', ''))}" data-file-updated-at="{esc(fresh.get('file_updated_at', ''))}" data-as-of="{esc(result.get('as_of'))}" data-decision-ready="{decision_ready_flag}" data-decision-mode="{esc(decision_mode)}" data-decision-label="{esc(display_decision_status)}" data-decision-short="{esc(short_decision)}" data-decision-tone="{esc(decision_tone)}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <meta name="theme-color" content="#0f766e">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <meta name="mobile-web-app-capable" content="yes">
  {pwa_links}
  <title>장기 투자 방향 점검판 · 핵심 전망과 시나리오</title>
  <script>{prepaint_gate_js}</script>
  <style>{css_text}</style>
</head>
<body data-font="md" data-stamp="{esc(fresh['stamp'])}" data-updated-at="{esc(fresh['updated_at'])}" data-file-updated-at="{esc(fresh.get('file_updated_at', ''))}" data-as-of="{esc(result.get('as_of'))}"{standalone_attr}>
  <header class="app-header">
    <div class="header-inner">
      <div class="brand-box">
        <div class="brand-icon" aria-hidden="true">🔭</div>
        <div>
          <h1>장기 투자 전망 &amp; 시나리오 점검판</h1>
          <p>복잡한 경제 숫자의 '진짜 의미'와 앞으로 가장 유력한 '미래 시나리오'를 한눈에 보여줍니다 · 데이터 기준일 {esc(result.get('as_of'))} (v{APP_VERSION})</p>
        </div>
      </div>
      <button type="button" id="mobile-tools-toggle" class="mobile-tools-toggle" aria-expanded="false">⚙️ 화면·사전</button>
      <div class="toolbar-group" id="top-toolbar-group">
        <div class="font-controls" role="group" aria-label="글자 크기 조절">
          <button type="button" data-font-btn="md" class="on">가 기본</button>
          <button type="button" data-font-btn="lg">가+ 크게</button>
          <button type="button" data-font-btn="xl">가++ 아주 크게</button>
        </div>
        <button type="button" id="expand-toggle">📜 한 페이지로 펼치기</button>
        <button type="button" id="open-glossary">📖 용어 사전</button>
        <button type="button" id="theme-toggle">🌙 어두운 화면</button>
        <a class="button gold-btn" href="{esc(industry_href)}">🔬 산업·기업 연구실 ↗</a>
      </div>
    </div>
  </header>

  <div class="status-strip">
    <div class="status-strip-inner">
      <div class="status-pills">
        <span class="status-pill"><i class="dot caution js-decision-dot"></i> <span class="hide-mobile">현재 운용 판단: <strong class="js-decision-status">판단 보류 (시각 확인 대기)</strong></span><strong class="show-mobile-inline js-decision-short">확인 대기</strong></span>
        <span class="status-pill">🌡️ <span class="hide-mobile">시장 </span>온도 <strong>{m_sc_pill_txt}</strong><span class="hide-mobile"> (<span class="live-rec-only">{esc(market.label)}</span><span class="rec-gated-only">{esc(market_state_only_label(m_sc_opt))}</span>)</span></span>
        <span class="status-pill hide-mobile" title="데이터 수집·유효성 점수 (예측 적중률이 아닌 원자료 확보·최신성 지표)">🛡️ 수집·유효성 <strong>{fmt(center.get('quality_score'), 1)}점</strong></span>
        <span class="status-pill" id="freshness-age-pill" title="가장 최근 데이터 갱신 경과 시간">⏱️ <strong id="js-elapsed-age">{esc(static_age_fallback)}</strong> <small id="js-updated-hm" class="hide-mobile" style="color:var(--muted)">({esc(fresh['updated_hm'] or '-')})</small></span>
        <span class="status-pill hide-mobile">🕒 <strong class="js-refresh-status">{esc(refresh.get('status', '-'))}</strong></span>
      </div>
      {quick_right}
    </div>
    <div class="progress"><i class="js-refresh-bar" id="refresh-progress" style="width:{progress}%"></i></div>
  </div>

  <div id="new-data-banner" class="new-data-banner" hidden role="status" aria-live="polite">
    <div class="new-data-banner-inner">
      <span id="new-data-banner-text">🔔 <strong>새 시장 데이터가 도착했습니다!</strong> 최신 시세·수급·온도를 바로 화면에 반영해 보세요.</span>
      <div class="new-data-actions">
        <label class="auto-reload-toggle"><input type="checkbox" id="auto-reload-check"> 자동 새로고침</label>
        <button type="button" class="primary" id="new-data-reload-btn">🔄 원터치 새로고침</button>
        <button type="button" class="ghost" id="new-data-dismiss-btn" aria-label="알림 닫기">✕</button>
      </div>
    </div>
  </div>

  <nav class="main-tabs-bar" aria-label="핵심 메뉴 탭">
    <div class="main-tabs-inner" role="tablist">
      <button type="button" class="tab-btn active" role="tab" aria-selected="true" data-tab-target="outlook">
        <strong>🔭 1. 핵심 전망 &amp; 시나리오</strong>
        <small>729개 경로 분석 · 6대 동력의 의미</small>
      </button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab-target="stocks">
        <strong>🏆 2. 유망 산업 &amp; 종목 전망 ({stocks_count})</strong>
        <small>히트맵 · 5각 체력 · 종목 시나리오</small>
      </button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab-target="action">
        <strong>💼 3. 실전 대응 &amp; 계산기</strong>
        <small>분할매수 플래너 · 내 계좌 위험점검</small>
      </button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab-target="news">
        <strong>📰 4. {'핵심 뉴스 &amp; 신뢰도' if public_cloud else '핵심 뉴스 &amp; 설정'}</strong>
        <small>{'6대 분야별 종합의견 · 주요 일정 · 데이터 신뢰도' if public_cloud else '6대 분야별 종합의견 · Gemini/API'}</small>
      </button>
    </div>
  </nav>

  <main>
    <div class="tab-panel active" id="tab-outlook" role="tabpanel">{render_outlook_tab(result)}</div>
    <div class="tab-panel" id="tab-stocks" role="tabpanel">{render_stocks_tab(result)}</div>
    <div class="tab-panel" id="tab-action" role="tabpanel">{render_action_tab(result)}</div>
    <div class="tab-panel" id="tab-news" role="tabpanel">{news_tab_html}</div>
  </main>

  <nav class="mobile-bottom-nav" aria-label="모바일 하단 메뉴">
    <button type="button" class="mobile-nav-btn active" data-tab-target="outlook"><span class="m-ico">🔭</span><span>핵심전망</span></button>
    <button type="button" class="mobile-nav-btn" data-tab-target="stocks"><span class="m-ico">🏆</span><span>산업·종목</span></button>
    <button type="button" class="mobile-nav-btn" data-tab-target="action"><span class="m-ico">💼</span><span>계산·자산</span></button>
    <button type="button" class="mobile-nav-btn" data-tab-target="news"><span class="m-ico">📰</span><span>뉴스의견</span></button>
    <button type="button" class="mobile-nav-btn modal-nav-trigger open-mobile-guide" title="스마트폰 접속 안내 팝업 열기"><span class="m-ico">📱</span><span>연결안내↗</span></button>
  </nav>

  <button type="button" id="back-to-top-btn" class="back-to-top-btn" hidden aria-label="맨 위로 이동">↑ 맨 위로</button>

  {render_glossary_modal()}
  {render_mobile_guide_modal(read_only=bool(result.get("_read_only")))}

  <footer>
    <strong>투자 유의사항:</strong> 본 프로그램의 시나리오 비중(%)은 현재 수집된 거시·재무·심리 지표의 상태 점수 조합에서 도출한 휴리스틱 모형 상대 가중치이며 통계적으로 검정된 미래 실현 확률이나 수익 보장이 아닙니다. 실제 주문 전 반드시 전자공시 원문과 증권사 실시간 시세, 본인의 손실 감내 한도를 확인하세요.
  </footer>

  <script>{js_text}</script>
</body>
</html>"""


def is_trusted_local_request(headers: Any) -> bool:
    """Verify POST requests originate strictly from local loopback interface (CSRF defense)."""
    allowed_hosts = {"127.0.0.1", "localhost", "[::1]"}
    host_header = str(headers.get("Host") or "").strip().lower()
    if host_header:
        host_only = host_header.split(":")[0] if not host_header.startswith("[") else host_header.split("]")[0] + "]"
        if host_only not in allowed_hosts:
            return False

    sec_fetch_site = str(headers.get("Sec-Fetch-Site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        return False

    for hdr_name in ("Origin", "Referer"):
        raw = str(headers.get(hdr_name) or "").strip()
        if not raw:
            continue
        if raw.lower() == "null":
            # Same-origin form POSTs under strict Referrer-Policy serialize Origin as 'null'
            # while the browser guarantees Sec-Fetch-Site: same-origin.
            if sec_fetch_site == "same-origin":
                continue
            return False
        parsed = urlparse(raw)
        if parsed.hostname and parsed.hostname.lower() not in {"127.0.0.1", "localhost", "::1"}:
            return False
    return True


class Handler(BaseHTTPRequestHandler):
    def send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'",
        )

    def send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, default=lambda obj: obj.__dict__, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def redirect_home(self, return_tab: str = "", query: str = "") -> None:
        valid = {"outlook", "stocks", "action", "news"}
        q_part = f"?{query}" if query else ""
        location = f"/{q_part}#tab-{return_tab}" if return_tab in valid else f"/{q_part}"
        self.send_response(303)
        self.send_security_headers()
        self.send_header("Location", location)
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/industry":
            self.send_json(industry_data())
            return
        if path == "/industry":
            try:
                style = (BASE_DIR / "industry.css").read_text(encoding="utf-8")
                script = (BASE_DIR / "industry.js").read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                self.send_error(500)
                return
            body = f"""<!doctype html><html lang="ko"><meta charset="utf-8">
            <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
            <title>산업·기업 연구실 · 쉽게 배우는 산업과 실적</title><style>{style}</style>
            <body data-font="md"><header><nav>
            <a class="back-pill" href="/">← 메인 전망판으로</a>
            <strong>🔬 산업·기업 연구실</strong>
            <a href="/#tab-outlook">핵심 시나리오</a>
            <a href="/#tab-stocks">종목 전망</a>
            <a href="/#tab-action">분할매수 계산기</a>
            <div class="nav-tools">
              <button type="button" data-font="md" class="font-btn on">가</button>
              <button type="button" data-font="lg" class="font-btn">가+</button>
              <button type="button" id="theme">🌙 밤 모드</button>
            </div>
            </nav></header>
            <main>자료를 불러오는 중입니다…</main><dialog></dialog><script>{script}</script></body></html>""".encode("utf-8")
            self.send_response(200)
            self.send_security_headers()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/health":
            self.send_json({"status": "ok", "version": APP_VERSION, "port": PORT})
            return
        if path == "/api/freshness":
            fresh_info = latest_data_stamp()
            fresh_info["running"] = refresh_running() or quick_refresh_running()
            self.send_json(fresh_info)
            return
        if path == "/api/analysis":
            self.send_json(load_analysis())
            return
        if path == "/api/refresh-status":
            status = read_refresh_status()
            status["running"] = refresh_running()
            self.send_json(status)
            return
        if path == "/api/quick-status":
            from refresh_all import read_quick_status

            q_status = read_quick_status()
            q_status["running"] = quick_refresh_running()
            self.send_json(q_status)
            return
        if path == "/api/api-diagnostics":
            self.send_json(load_api_diagnostics())
            return
        if path == "/api/ticker":
            raw_ticker = parse_qs(parsed.query).get("ticker", [""])[0]
            clean_ticker = re.sub(r"[^A-Za-z0-9._^-]", "", raw_ticker)[:20]
            self.send_json(lookup_ticker(clean_ticker))
            return
        if path == "/manifest.webmanifest":
            from mobile_exporter import build_pwa_manifest

            self.send_json(build_pwa_manifest("/"))
            return
        if path == "/app-icon.svg":
            from mobile_exporter import APP_ICON_SVG

            body = APP_ICON_SVG.encode("utf-8")
            self.send_response(200)
            self.send_security_headers()
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/download/mobile":
            from mobile_exporter import MOBILE_SINGLE_FILE, export_mobile_bundle

            export_mobile_bundle()
            body = MOBILE_SINGLE_FILE.read_bytes()
            self.send_response(200)
            self.send_security_headers()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="mobile_investment_dashboard.html"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/download/excel":
            report_path = BASE_DIR / "investment_direction_report_ko.xlsx"
            if not report_path.exists():
                self.send_error(404, "Excel report not found")
                return
            body = report_path.read_bytes()
            self.send_response(200)
            self.send_security_headers()
            self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            self.send_header("Content-Disposition", 'attachment; filename="investment_direction_report_ko.xlsx"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/download/export":
            requested = parse_qs(parsed.query).get("name", [""])[0]
            allowed = {str(item.get("name")) for item in load_export_manifest().get("files", [])}
            if not requested or requested != Path(requested).name or requested not in allowed:
                self.send_error(404, "Export file not found")
                return
            export_path = EXPORT_DIR / requested
            if not export_path.is_file():
                self.send_error(404, "Export file not found")
                return
            body = export_path.read_bytes()
            self.send_response(200)
            self.send_security_headers()
            self.send_header("Content-Type", "text/csv; charset=utf-8" if export_path.suffix.lower() == ".csv" else "application/json; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{export_path.name}"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path in {
            "/settings/api",
            "/ai-analysis/update",
            "/scheduler/register",
            "/scheduler/unregister",
            "/data/update",
            "/deep-research/update",
            "/regulatory/update",
            "/excel/update",
            "/weekly-report",
        }:
            self.redirect_home("news")
            return
        if path == "/backtest/update":
            self.redirect_home("outlook")
            return
        if path in {"/portfolio/add", "/portfolio/delete", "/portfolio/sync", "/portfolio/seed", "/portfolio/clear", "/portfolio/import-kis", "/journal/add", "/journal/delete"}:
            self.redirect_home("action")
            return
        if path in {"/watchlist/add", "/watchlist/remove", "/screener/update"}:
            self.redirect_home("stocks")
            return
        if path not in {"/", "/index.html"}:
            self.send_error(404)
            return
        body = render_dashboard().encode("utf-8")
        self.send_response(200)
        self.send_security_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if not is_trusted_local_request(self.headers):
            self.send_json({"error": "신뢰할 수 없는 외부 출처 요청이 차단되었습니다(CSRF 방어)."}, 403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400)
            return
        if length < 0 or length > MAX_POST_BYTES:
            self.send_json({"error": "요청 크기가 허용 한도를 초과했습니다."}, 413)
            return

        path = urlparse(self.path).path
        raw_body = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
        fields = parse_qs(raw_body)
        values = {key: value[0] for key, value in fields.items()}
        return_tab = values.get("return_tab", "")

        if path == "/refresh/all":
            started = start_refresh()
            if "application/json" in self.headers.get("Accept", ""):
                self.send_json({"started": started, "running": refresh_running()}, 202 if started else 409)
            else:
                self.redirect_home(return_tab)
            return
        if path == "/refresh/quick":
            started = start_quick_refresh()
            if "application/json" in self.headers.get("Accept", ""):
                self.send_json({"started": started, "running": quick_refresh_running()}, 202 if started else 409)
            else:
                self.redirect_home(return_tab)
            return
        if path == "/api/api-diagnostics/run":
            try:
                self.send_json(run_api_diagnostics())
            except Exception as exc:
                self.send_json({"error": f"API 진단 중 오류: {exc}"}, 500)
            return
        if path == "/api/opensource/export":
            try:
                self.send_json(export_open_source_data())
            except Exception as exc:
                self.send_json({"error": f"호환 파일 생성 중 오류: {exc}"}, 500)
            return
        if path == "/api/cloud/sync":
            try:
                from mobile_exporter import export_mobile_bundle

                export_mobile_bundle()
                self.send_json(sync_public_pwa_to_cloud("manual-ui"))
            except Exception as exc:
                self.send_json({"error": f"클라우드 동기화 오류: {exc}"}, 500)
            return
        if path == "/api/alerts/test":
            try:
                from alert_notifier import send_test_alert

                self.send_json(send_test_alert(load_analysis()))
            except Exception as exc:
                self.send_json({"ok": False, "message": f"알림 발송 오류: {exc}"}, 500)
            return
        if path == "/watchlist/add":
            clean_t = re.sub(r"[^A-Za-z0-9._^-]", "", values.get("ticker", ""))[:20]
            info = lookup_ticker(clean_t)
            final_t = str(info.get("ticker") or clean_t).upper()
            final_name = str(values.get("name") or info.get("name") or final_t)
            final_mkt = str(values.get("market") or info.get("market") or ("Korea" if final_t.endswith((".KS", ".KQ")) else "US"))
            add_watch_stock(final_t, final_name, final_mkt)
            # Immediately hydrate deep research (1Y chart + KIS supply) for the newly added stock
            try:
                from deep_research import DEEP_RESEARCH_PATH, collect_ticker, load_deep_research

                existing_deep = load_deep_research()
                existing_items = [r for r in existing_deep.get("items", []) if str(r.get("ticker", "")).upper() != final_t]
                new_row = collect_ticker(final_t, final_name)
                existing_items.append(new_row)
                existing_deep["items"] = existing_items
                existing_deep["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
                tmp_dp = DEEP_RESEARCH_PATH.with_suffix(f".{os.getpid()}.tmp")
                tmp_dp.write_text(json.dumps(existing_deep, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp_dp.replace(DEEP_RESEARCH_PATH)
            except Exception:
                pass

            def _bg_reg() -> None:
                try:
                    from regulatory_data import collect_regulatory_data

                    collect_regulatory_data()
                except Exception:
                    pass

            threading.Thread(target=_bg_reg, name="watchlist-reg-hydrate", daemon=True).start()
        elif path == "/watchlist/remove":
            remove_watch_stock(values.get("ticker", ""))
        elif path == "/screener/update":
            from stock_screener import run_stock_screener

            run_stock_screener(load_analysis().get("sector_analysis", []))
        elif path == "/backtest/update":
            from backtest_engine import run_historical_backtest

            run_historical_backtest()
        elif path == "/portfolio/sync":
            sync_portfolio_prices()
        elif path == "/portfolio/seed":
            cur_analysis = load_analysis()
            fx_row = find_regime_row(cur_analysis, "USD/KRW")
            fx_val = float(fx_row["value"]) if (fx_row.get("usable") and fx_row.get("value")) else 1400.0
            seed_starter_portfolio(cur_analysis.get("stocks", []), fx_val)
        elif path == "/portfolio/clear":
            clear_portfolio()
        elif path == "/portfolio/import-kis":
            if not get_api_key("kis_account_no").strip():
                self.redirect_home("news", query="kis_import=need_acc")
                return
            try:
                imp = import_kis_account_holdings()
                cash_k = int(round(float(imp.get("cash_krw") or 0)))
                cash_u = round(float(imp.get("cash_usd") or 0), 2)
                acc_m = quote(str(imp.get("account_masked") or ""), safe="")
                self.redirect_home("action", query=f"kis_import=ok&cnt={imp.get('imported_count', 0)}&cash={cash_k}&usd={cash_u}&acc={acc_m}")
            except Exception as exc:
                safe_msg = quote(str(exc)[:240], safe="")
                self.redirect_home("action", query=f"kis_import=err&msg={safe_msg}")
            return
        elif path == "/history/save":
            load_analysis(persist_history=True)
        elif path == "/weekly-report":
            from weekly_report import create_weekly_report

            create_weekly_report()
        elif path == "/excel/update":
            from excel_report import generate_excel_report

            generate_excel_report()
        elif path == "/data/update":
            from data_connectors import build_external_snapshot

            build_external_snapshot()
        elif path == "/deep-research/update":
            from deep_research import collect_deep_research

            collect_deep_research()
        elif path == "/regulatory/update":
            from regulatory_data import collect_regulatory_data

            collect_regulatory_data()
        elif path == "/ai-analysis/update":
            from ai_analyzer import collect_ai_analysis

            collect_ai_analysis()
        elif path == "/settings/api":
            all_key_names = (
                "gemini", "fred", "opendart", "ecos", "naver_client_id", "naver_client_secret", "newsapi",
                "finnhub", "alpha_vantage", "openai", "krx", "data_go_kr", "kis_app_key", "kis_app_secret",
                "kis_account_no", "telegram_bot_token", "telegram_chat_id",
            )
            clear_keys = [key for key in all_key_names if values.get(f"clear_{key}") == "1"]
            touched_keys = {key for key in all_key_names if values.get(key, "").strip()} | set(clear_keys)
            if values.get("gemini_model") or values.get("ai_provider"):
                touched_keys.add("gemini")
            update_api_keys(
                values.get("fred", ""), values.get("opendart", ""), values.get("ecos", ""),
                values.get("naver_client_id", ""), values.get("naver_client_secret", ""), values.get("newsapi", ""),
                values.get("finnhub", ""), values.get("openai", ""), values.get("krx", ""), values.get("data_go_kr", ""),
                values.get("kis_app_key", ""), values.get("kis_app_secret", ""), values.get("alpha_vantage", ""), values.get("openai_model", ""),
                clear_keys=clear_keys,
                gemini=values.get("gemini", ""),
                gemini_model=values.get("gemini_model", ""),
                ai_provider=values.get("ai_provider", ""),
                kis_account_no=values.get("kis_account_no", ""),
                telegram_bot_token=values.get("telegram_bot_token", ""),
                telegram_chat_id=values.get("telegram_chat_id", ""),
                telegram_briefing=(values.get("telegram_briefing") == "1"),
            )
            try:
                refresh_diagnostics_for_keys(touched_keys or {"gemini"})
            except Exception:
                pass
            if values.get("gemini", "").strip() or values.get("openai", "").strip():
                def _bg_ai() -> None:
                    try:
                        from ai_analyzer import collect_ai_analysis

                        collect_ai_analysis()
                    except Exception:
                        pass

                threading.Thread(target=_bg_ai, name="gemini-auto-brief", daemon=True).start()
            self.redirect_home(return_tab or "news", query="saved=api")
            return
        elif path == "/scheduler/register":
            schedule_time = values.get("time", "00:30, 03:30, 07:30, 09:25, 12:15, 16:10")
            auto_catchup = values.get("auto_catchup") == "1"
            try:
                quick_int = int(values.get("quick_interval", "30"))
            except ValueError:
                quick_int = 30
            update_schedule_time(schedule_time, auto_catchup=auto_catchup, quick_interval_minutes=quick_int)
            register_daily_task(schedule_time)
        elif path == "/scheduler/unregister":
            unregister_daily_task()
        elif path == "/journal/add":
            add_trade(enrich_fields(values))
        elif path == "/journal/delete":
            delete_trade(values.get("id", ""))
        elif path == "/portfolio/add":
            add_holding(enrich_fields(values))
        elif path == "/portfolio/delete":
            delete_holding(values.get("id", ""))
        else:
            self.send_error(404)
            return
        self.redirect_home(return_tab)

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    start_auto_scheduler_daemon()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"대시보드 실행 중: http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
