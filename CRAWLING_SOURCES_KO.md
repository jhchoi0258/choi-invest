# 뉴스/공시/공식자료 수집 출처

이 프로그램은 장기 투자 판단을 돕기 위해 다음 출처를 함께 수집하도록 확장되어 있습니다.

## 바로 수집 가능한 출처

- Federal Reserve Press Releases
- SEC Press Releases
- SEC Speeches and Statements
- MarketWatch Top Stories
- MarketWatch MarketPulse
- CNBC Top News
- CNBC Finance
- WSJ Markets
- WSJ World News
- BBC Business
- New York Times Business
- AP Business
- The Guardian Business
- NPR Business
- Yahoo Finance 미국 주요 지수 뉴스
- Yahoo Finance 한국 지수/환율/주요 종목 뉴스
- Reuters Markets / Business
- Bloomberg Markets / Economics
- Financial Times Markets / Companies
- Barron's Markets
- Investing.com News
- 금융위원회 보도자료 목록
- 금융감독원 보도자료 목록
- 한국은행 보도자료 목록
- 기획재정부 보도자료 목록
- 한국거래소 주요 페이지
- 미국 재무부 보도자료
- 미국 BLS 경제지표 발표
- 미국 BEA 경제지표 발표
- 미국 EIA 에너지 자료
- SEC EDGAR 주요 미국 기업 공시
- GDELT 글로벌 뉴스 검색

## API 키를 넣으면 활성화되는 출처

- Naver News Search API: 한국 뉴스 전반 검색
- NewsAPI: 글로벌 경제/시장 뉴스 검색
- Finnhub: 시장/외환/코인/인수합병 뉴스
- OpenDART: 한국 전자공시
- FRED: 미국 거시지표
- ECOS: 한국은행 경제통계

## 화면에서 저장할 API 키

웹 화면의 `연동/API 키 관리` 영역에 아래 값을 저장하면 됩니다.

- FRED API Key
- OpenDART API Key
- ECOS API Key
- Naver Client ID
- Naver Client Secret
- NewsAPI Key
- Finnhub API Key

## 수집 방식

- RSS가 있는 곳은 RSS를 우선 사용합니다.
- 공식기관은 보도자료 목록 페이지에서 제목과 링크를 수집합니다.
- 한국 뉴스는 Naver News API를 사용합니다.
- 글로벌 뉴스는 GDELT, NewsAPI, Finnhub를 함께 사용합니다.
- 같은 URL이 중복되면 하나만 남깁니다.
- 기사 전문을 무단 저장하지 않고 제목, 링크, 날짜, 출처, 간단한 점수만 저장합니다.

## 참고

현재 분석은 키워드/규칙 기반입니다. 진짜 AI 요약과 영향 분석을 하려면 OpenAI API 같은 AI 모델 연동을 추가해야 합니다.
