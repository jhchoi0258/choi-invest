from __future__ import annotations

import email.utils
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

KST_TZ = timezone(timedelta(hours=9))


STOPWORDS = {
    "뉴스", "기사", "오늘", "내일", "올해", "내년", "최근", "관련", "대한", "통해", "위해", "따른",
    "대비", "전망", "기록", "마감", "출발", "기준", "이후", "하루", "만에", "속보", "종합", "브리핑",
    "마켓", "시장", "증시", "주식", "기업", "투자", "기자", "특파원", "오전", "오후", "현지시간",
    "따르면", "밝혔다", "전했다", "나타났다", "보인다", "가운데", "이번", "지난", "오는", "현재", "향후",
    "경우", "수준", "규모", "부문", "분야", "특히", "한편", "다만", "최대", "최소", "이상", "이하",
    "주요사항보고서", "자율공시", "단일판매", "공급계약체결", "유형자산양수결정", "유상증자결정", "기재정정",
    "전환사채권발행결정", "타법인주식및출자증권양수결정", "제이에스링크", "연합뉴스", "뉴시스", "뉴스1",
    "이데일리", "머니투데이", "한국경제", "매일경제", "서울경제",
    "미국", "한국", "국내", "글로벌", "세계", "지수", "시세", "금융권", "업계",
    "하락", "상승", "상승률", "하락률", "가격", "만원", "억원", "조원", "혜택", "시험대", "연속", "최고", "최저", "마지막", "주요",
    "state", "county", "estimate", "estimates", "personal", "quarter", "annual", "monthly", "real",
    "investor", "investors", "second", "third", "fourth", "profits", "profit",
    "the", "and", "for", "with", "that", "this", "from", "into", "over", "after", "amid", "says", "said",
    "say", "how", "but", "about", "has", "have", "had", "are", "was", "were", "will", "would", "could",
    "should", "can", "may", "might", "its", "their", "they", "them", "what", "when", "where", "who",
    "whom", "why", "which", "more", "most", "than", "then", "also", "not", "out", "all", "any", "some",
    "one", "two", "three", "first", "last", "just", "now", "still", "even", "back", "here", "there",
    "while", "before", "during", "under", "between", "through", "against", "without", "within", "across",
    "around", "off", "down", "up", "high", "low", "big", "top", "set", "get", "got", "make", "made",
    "take", "took", "see", "seen", "his", "her", "our", "your", "you", "she", "him", "been", "being",
    "does", "did", "done", "doing", "very", "much", "many", "such", "each", "other", "another", "only",
    "own", "same", "both", "few", "week", "weeks", "month", "months", "day", "days", "time", "times",
    "reuters", "bloomberg", "cnbc", "wsj", "marketwatch", "yahoo", "finance", "financial", "associated",
    "press", "yonhap", "update", "exclusive", "analysis", "opinion", "watch", "live", "heres", "whats",
    "stock", "stocks", "market", "markets", "news", "report", "reports", "year", "years", "new", "us", "s", "p",
}

ALLOWED_SHORT_EN_KEYWORDS = {
    "ai", "hbm", "gpu", "cpu", "ssd", "fed", "cpi", "pce", "ppi", "gdp", "etf", "ipo",
    "oil", "gas", "lng", "ev", "esg", "roe", "eps", "per", "pbr", "krw", "usd", "dxy",
    "jpy", "cny", "btc", "eth", "sec", "bok", "imf", "wti", "amd", "tsm", "lly", "jpm",
}

THEME_DEFINITIONS: list[dict[str, Any]] = [
    {
        "id": "ai_tech",
        "icon": "🤖",
        "title": "AI · 반도체 · 빅테크 실적 및 공급망",
        "subtitle": "HBM·메모리·AI 데이터센터 투자·빅테크 실적·반도체 수출규제",
        "keywords": [
            ("hbm", 4), ("고대역폭메모리", 4), ("엔비디아", 4), ("nvidia", 4), ("sk하이닉스", 4), ("하이닉스", 3),
            ("삼성전자", 3), ("마이크론", 3), ("micron", 3), ("tsmc", 3), ("반도체", 3), ("semiconductor", 3),
            ("데이터센터", 3), ("data center", 3), ("클라우드", 2), ("cloud", 2), ("마이크로소프트", 3), ("microsoft", 3),
            ("구글", 2), ("google", 2), ("알파벳", 2), ("alphabet", 2), ("아마존", 2), ("amazon", 2), ("메타", 2), ("meta", 2),
            ("애플", 2), ("apple", 2), ("broadcom", 3), ("amd", 3), ("intel", 2), ("openai", 3), ("gemini", 2),
            ("artificial intelligence", 3), ("chip", 3), ("chips", 3), ("gpu", 3), ("server", 2), ("software", 2),
            ("수출 규제", 3), ("수출규제", 3), ("파운드리", 3), ("foundry", 3), ("낸드", 3), ("d램", 3), ("dram", 3),
            ("ssd", 3), ("인공지능", 2), ("칩", 2), ("빅테크", 3), ("big tech", 3),
        ],
        "action_positive": "단기 시황 흔들림보다 AI 서버·메모리 실적이 실제 공시 숫자로 찍히는 핵심 대장주(HBM·클라우드)를 조정 시 분할로 모아가기 유리합니다.",
        "action_caution": "수출 규제나 고점 대비 밸류에이션 부담 뉴스가 혼재하므로, 급등일 추격 매수는 피하고 실적 가이던스와 설비투자(CAPEX) 유지 여부를 먼저 확인하세요.",
        "action_neutral": "장기 AI 인프라 수요와 단기 규제·차익실현 우려가 맞서고 있어 목표 가격대를 정해 둔 차분한 분할 접근이 적합합니다.",
    },
    {
        "id": "rates_macro",
        "icon": "🏦",
        "title": "금리 · 물가 · 중앙은행 통화정책",
        "subtitle": "미 연준(Fed)·한국은행 금리 경로·국채금리·물가(CPI)·가계/기업 이자부담",
        "keywords": [
            ("연준", 4), ("fed", 4), ("federal reserve", 4), ("fomc", 4), ("파월", 4), ("powell", 4),
            ("한국은행", 4), ("한은", 4), ("금통위", 4), ("central bank", 3), ("monetary", 3),
            ("기준금리", 4), ("금리 인하", 4), ("금리인하", 4), ("금리 인상", 4), ("rate cut", 4), ("rate hike", 4),
            ("interest rate", 4), ("국채금리", 4), ("국채", 3), ("10년물", 3), ("소비자물가", 4), ("cpi", 4),
            ("pce", 4), ("ppi", 3), ("인플레이션", 4), ("inflation", 4), ("yield", 3), ("treasury", 3),
            ("bond", 2), ("bonds", 2), ("이자부담", 3), ("취약차주", 3), ("가계부채", 3), ("통화정책", 4),
        ],
        "action_positive": "금리·물가 압력이 완화되는 조짐은 성장주 밸류에이션에 숨통을 틔워 줍니다. 다만 실제 지표 발표치로 재확인하며 비중을 넓히세요.",
        "action_caution": "고금리·이자부담 장기화 경고가 우세합니다. 부채가 많거나 적자인 테마주는 피하고 현금창출력이 검증된 기업과 현금 비중(35~45%)을 함께 지키세요.",
        "action_neutral": "통화정책 방향을 두고 신중론과 기대감이 팽팽합니다. 다음 물가·금리 발표 전까지 무리한 레버리지(빚투) 없이 균형 비중을 유지하세요.",
    },
    {
        "id": "global_geopolitics",
        "icon": "🌍",
        "title": "미국 · 글로벌 증시 및 지정학 · 무역 이슈",
        "subtitle": "뉴욕증시(S&P500·나스닥) 시황·지정학 긴장·관세/무역갈등·국제유가",
        "keywords": [
            ("뉴욕 증시", 4), ("뉴욕증시", 4), ("미 증시", 4), ("미국 증시", 3), ("s&p", 3), ("나스닥", 3),
            ("nasdaq", 3), ("다우", 3), ("월가", 3), ("wall street", 3), ("공습", 4), ("전쟁", 3), ("지정학", 4),
            ("관세", 4), ("tariff", 4), ("무역", 3), ("제재", 3), ("트럼프", 3), ("중국", 2), ("국제유가", 3),
            ("유가", 2), ("crude", 3), ("희토류", 3), ("산타 랠리", 3),
        ],
        "action_positive": "대외 지정학·무역 불확실성에도 글로벌 증시의 기초 추세가 견조합니다. 단기 소음보다 미국 대형 우량주 중심의 장기 추세를 활용하세요.",
        "action_caution": "지정학 긴장이나 무역·수출 규제 이슈로 글로벌 투자심리가 위축된 흐름입니다. 돌발 뉴스에 일희일비해 투매할 필요는 없으나 신규 진입 속도는 늦추는 편이 안전합니다.",
        "action_neutral": "대외 지정학 변수와 증시 펀더멘털이 힘겨루기를 하는 구간입니다. 유가·환율로의 2차 파급 여부만 차분히 점검하세요.",
    },
    {
        "id": "korea_market",
        "icon": "🇰🇷",
        "title": "국내 증시 · 외국인/기관 수급 · 기업 동향",
        "subtitle": "코스피·코스닥 흐름·외국인/개인 수급·배당/밸류업·국내 기업 공시",
        "keywords": [
            ("코스피", 4), ("코스닥", 4), ("kospi", 4), ("외국인", 3), ("순매수", 3), ("순매도", 3),
            ("개인 매수", 3), ("개인투자자", 3), ("기관", 2), ("배당락", 4), ("배당", 3), ("밸류업", 4),
            ("자사주", 3), ("유상증자", 4), ("공시", 3), ("금융위", 3), ("금감원", 3), ("한국거래소", 3),
            ("금융회장", 4), ("5대 금융", 4), ("은행장", 3), ("네이버", 3), ("카카오", 3), ("수급", 3),
        ],
        "action_positive": "국내 증시의 반등 탄력과 저가 매수세가 확인됩니다. 다만 외국인 수급이 꾸준히 뒷받침되는 실적 우량주 위주로 압축하는 것이 유리합니다.",
        "action_caution": "외국인 매도세나 개별 기업 자금조달(증자 등) 이슈에 주의가 필요합니다. 지수 전체 추종보다 수출 경쟁력과 주주환원이 확실한 종목만 선별하세요.",
        "action_neutral": "개인·외국인·기관 간 수급 공방이 이어지는 숨고르기 국면입니다. 연말연시·배당 등 일시적 수급 요인이 걷힌 뒤 본업 실적을 기준으로 판단하세요.",
    },
    {
        "id": "fx_crypto",
        "icon": "💵",
        "title": "환율 · 글로벌 유동성 · 디지털자산 흐름",
        "subtitle": "원/달러 환율·달러/엔화 흐름·비트코인 현물 ETF·스테이블코인 유동성",
        "keywords": [
            ("환율", 4), ("원/달러", 4), ("원화", 4), ("달러", 3), ("강달러", 4), ("엔화", 3), ("일본 국채", 3),
            ("외환", 4), ("비트코인", 4), ("bitcoin", 4), ("이더리움", 3), ("스테이블코인", 4), ("stablecoin", 4),
            ("코인", 3), ("crypto", 3), ("현물 etf", 3), ("유동성", 3),
        ],
        "action_positive": "환율 진정 또는 글로벌 위험자산 대기 유동성 유입 신호가 관찰됩니다. 위험선호 심리가 살아날 때 기술·성장 자산에 우호적 배경이 됩니다.",
        "action_caution": "환율 변동성 또는 유동성 위축 경고가 감지됩니다. 달러 자산과 원화 자산을 적절히 분산하고 고변동성 자산 비중은 보수적으로 관리하세요.",
        "action_neutral": "외환시장과 디지털자산 유동성이 박스권 탐색 중입니다. 원/달러 환율의 방향성이 잡힐 때까지 통화 분산 원칙을 유지하세요.",
    },
    {
        "id": "real_economy",
        "icon": "🏭",
        "title": "실물 경기 · 고용 · 주력 산업(조선·자동차·바이오·소비)",
        "subtitle": "고용·부동산·내수 소비·조선/전력기기/방산 수주·자동차/배터리/헬스케어",
        "keywords": [
            ("고용", 3), ("실업률", 4), ("일자리", 3), ("payroll", 4), ("payrolls", 4), ("jobs", 3), ("employment", 3),
            ("unemployment", 4), ("labor", 3), ("부동산", 3), ("housing", 3), ("mortgage", 3), ("소비", 3),
            ("소매판매", 3), ("retail sales", 4), ("consumer", 3), ("gdp", 3), ("manufacturing", 3), ("pmi", 3),
            ("조선", 4), ("shipbuilding", 3), ("수주잔고", 4), ("전력기기", 4), ("변압기", 4), ("power grid", 3),
            ("방산", 4), ("defense", 3), ("aerospace", 3), ("자동차", 3), ("hyundai", 3), ("tesla", 3),
            ("전기차", 3), ("electric vehicle", 3), ("배터리", 3), ("battery", 3), ("2차전지", 3),
            ("바이오", 3), ("biotech", 3), ("pharma", 3), ("healthcare", 3), ("제약", 3), ("임상", 3), ("수출", 2),
        ],
        "action_positive": "수주 잔고가 탄탄한 산업(조선·전력 인프라·방산 등)과 실물 지표에서 긍정적 모멘텀이 확인됩니다. 실적 가시성이 긴 수주 산업에 관심을 둘 만합니다.",
        "action_caution": "내수 소비나 실물 경기 둔화 부담이 읽힙니다. 내수 의존도가 높은 업종보다 글로벌 수주 경쟁력을 갖춘 기업 위주로 포트폴리오를 방어하세요.",
        "action_neutral": "업종별로 체감 경기가 뚜렷이 갈리는 차별화 구간입니다. 막연한 낙폭과대주보다 수주 잔고와 수출 데이터가 뒷받침되는 업종을 우선 점검하세요.",
    },
]


INLINE_HTML_TAG_RE = re.compile(r"</?(?:b|strong|em|i|u|span|mark|font)\b[^>]*>", re.IGNORECASE)


def _clean(text: Any) -> str:
    raw = str(text or "")
    raw = INLINE_HTML_TAG_RE.sub("", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    return raw


def _tokenize_for_similarity(title: str, summary: str) -> set[str]:
    # Focus heavily on title + leading summary nouns/tokens so wire-copy articles merge cleanly
    combined = f"{title} {title} {summary[:140]}".lower()
    raw_tokens = re.findall(r"[가-힣]{2,}|[a-z]{3,}|\d+(?:\.\d+)?%", combined)
    tokens: set[str] = set()
    for tok in raw_tokens:
        # Strip common Korean particles at word end
        for suffix in ("에서", "으로", "에게", "까지", "부터", "에도", "에는", "은", "는", "이", "가", "을", "룰", "를", "에", "의", "도", "로", "와", "과"):
            if len(tok) > len(suffix) + 1 and tok.endswith(suffix):
                tok = tok[: -len(suffix)]
                break
        if len(tok) >= 2 and tok not in STOPWORDS:
            tokens.add(tok)
    return tokens


def _similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter < 2:
        return 0.0
    smaller = min(len(a), len(b))
    jaccard = inter / len(a | b)
    overlap = inter / max(1, smaller)
    bonus = 0.08 if inter >= 3 else 0.0
    return max(jaccard + bonus, overlap * 0.85)


def _classify_theme(title: str, summary: str, category_hint: str) -> str:
    full_text = f"{title} {summary}".lower()
    title_low = title.lower()
    best_id = ""
    best_score = 0
    for theme in THEME_DEFINITIONS:
        score = 0
        for kw, weight in theme["keywords"]:
            kw_low = kw.lower()
            if kw_low.isascii():
                pat = rf"(?<![a-z0-9]){re.escape(kw_low)}(?![a-z0-9])"
                if re.search(pat, title_low):
                    score += weight * 3
                elif re.search(pat, full_text):
                    score += weight
            else:
                if kw_low in title_low:
                    score += weight * 3
                elif kw_low in full_text:
                    score += weight
        if score > best_score:
            best_score = score
            best_id = theme["id"]
    if best_score > 0 and best_id:
        return best_id

    cat = category_hint.lower()
    has_korean = bool(re.search(r"[가-힣]", title))
    if "crypto" in cat:
        return "fx_crypto"
    if "macro" in cat or "policy" in cat:
        return "rates_macro"
    if "disclosure" in cat:
        return "korea_market" if has_korean else "ai_tech"
    if "sector" in cat or "earnings" in cat:
        return "real_economy"
    if has_korean or any(w in full_text for w in ["한국", "국내", "서울", "정부", "korea", "seoul"]):
        return "korea_market"
    return "global_geopolitics"


def _normalize_published_kst(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
        return raw
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(KST_TZ)
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is not None:
            dt = dt.astimezone(KST_TZ)
        return dt.strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        pass
    m = re.search(r"(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})", raw)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return raw[:10]


def _filing_identity(item: dict[str, Any]) -> str:
    url = str(item.get("url") or "")
    source = str(item.get("source") or "").lower()
    cat = str(item.get("category") or "").lower()
    title = _clean(item.get("title"))
    rcp_match = re.search(r"rcpNo=(\d+)", url)
    if rcp_match:
        return f"dart:{rcp_match.group(1)}"
    sec_match = re.search(r"/edgar/data/(\d+)/(\d+)/", url)
    if sec_match:
        return f"sec:{sec_match.group(1)}:{sec_match.group(2)}"
    if "opendart" in source or "sec" in source or "disclosure" in cat:
        corp_match = re.match(r"^\[([^\]]+)\]", title)
        pub = _normalize_published_kst(item.get("published"))
        if corp_match:
            return f"filing:{corp_match.group(1).strip()}:{title}:{pub}"
        if url:
            return f"filing:{url}"
    return ""


def _cluster_articles(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Read every article's title & summary, group near-identical wire stories into single event clusters
    deterministically (100% PYTHONHASHSEED-invariant), while keeping distinct corporate filings separate.
    """
    usable = [
        item for item in items
        if isinstance(item, dict)
        and not item.get("advisory")
        and _clean(item.get("title"))
        and "수집 실패" not in str(item.get("title"))
    ]
    usable.sort(
        key=lambda x: (
            -float(x.get("impact_score") or 0),
            _normalize_published_kst(x.get("published")),
            _clean(x.get("title")),
            str(x.get("url") or ""),
            _clean(x.get("summary")),
            str(x.get("source") or ""),
            str(x.get("category") or ""),
            str(x.get("stance") or ""),
        )
    )

    clusters: list[dict[str, Any]] = []
    for item in usable:
        title = _clean(item.get("title"))
        summary = _clean(item.get("summary"))
        tokens = _tokenize_for_similarity(title, summary)
        filing_id = _filing_identity(item)
        matched_cluster = None
        for cl in clusters:
            if filing_id or cl["filing_id"]:
                if filing_id and filing_id == cl["filing_id"]:
                    matched_cluster = cl
                    break
                continue
            if _similarity(tokens, cl["tokens"]) >= 0.40:
                matched_cluster = cl
                break
        if matched_cluster is not None:
            matched_cluster["articles"].append(item)
            # Sorted deterministic token union prevents PYTHONHASHSEED order drift!
            matched_cluster["tokens"] |= set(sorted(tokens)[:8])
            matched_cluster["sources"].add(str(item.get("source") or "언론"))
            st = str(item.get("stance") or "중립")
            matched_cluster["stance_counts"][st] += 1
            if len(summary) > len(matched_cluster["best_summary"]):
                matched_cluster["best_summary"] = summary
        else:
            st = str(item.get("stance") or "중립")
            clusters.append(
                {
                    "lead": item,
                    "filing_id": filing_id,
                    "title": title,
                    "best_summary": summary,
                    "url": item.get("url", ""),
                    "published": _normalize_published_kst(item.get("published")),
                    "impact_score": float(item.get("impact_score") or 0),
                    "tokens": set(sorted(tokens)),
                    "articles": [item],
                    "sources": {str(item.get("source") or "언론")},
                    "stance_counts": Counter({st: 1}),
                    "theme_id": _classify_theme(title, summary, str(item.get("category") or "")),
                }
            )

    for cl in clusters:
        pos = cl["stance_counts"].get("우호", 0)
        cau = cl["stance_counts"].get("주의", 0)
        lead_stance = str(cl["lead"].get("stance") or "중립")
        if pos > cau:
            cl["stance"] = "우호"
        elif cau > pos:
            cl["stance"] = "주의"
        else:
            cl["stance"] = lead_stance
        cl["coverage_count"] = len(cl["articles"])
        cl["cluster_score"] = round(min(99.0, cl["impact_score"] + min(12, (cl["coverage_count"] - 1) * 2.5)), 1)

    clusters.sort(
        key=lambda c: (
            -c["cluster_score"],
            -c["coverage_count"],
            c["published"],
            c["title"],
            c["url"],
            c["best_summary"],
        )
    )
    return clusters


def _short_topic(title: str, max_len: int = 44) -> str:
    cleaned = re.sub(r"^\[[^\]]+\]\s*", "", title)
    cleaned = re.sub(r"^\([^)]+\)\s*", "", cleaned).strip(" ·…")
    return cleaned if len(cleaned) <= max_len else cleaned[: max_len - 1].rstrip() + "…"


BILINGUAL_KEYWORD_CANON = {
    "trump": "트럼프",
    "iran": "이란",
    "nvidia": "엔비디아",
    "bitcoin": "비트코인",
    "tariff": "관세",
    "tariffs": "관세",
    "kospi": "코스피",
    "semiconductor": "반도체",
    "semiconductors": "반도체",
    "hyundai": "현대차",
    "kia": "기아",
    "apple": "애플",
    "google": "구글",
    "tesla": "테슬라",
}


def _extract_top_keywords(clusters: list[dict[str, Any]], limit: int = 6) -> list[str]:
    freq: Counter[str] = Counter()
    for cl in clusters:
        weight = max(1, min(4, cl["coverage_count"]))
        for tok in sorted(cl["tokens"]):
            if len(tok) < 2 or tok.isdigit() or tok in STOPWORDS:
                continue
            if tok.isascii() and len(tok) <= 3 and tok not in ALLOWED_SHORT_EN_KEYWORDS:
                continue
            canon = BILINGUAL_KEYWORD_CANON.get(tok, tok)
            if canon in STOPWORDS:
                continue
            freq[canon] += weight
    ordered = sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))
    return [word for word, _ in ordered[:limit]]


def _build_theme_opinion(theme_meta: dict[str, Any], theme_clusters: list[dict[str, Any]]) -> dict[str, Any]:
    article_count = sum(c["coverage_count"] for c in theme_clusters)
    issue_count = len(theme_clusters)
    pos_clusters = [c for c in theme_clusters if c["stance"] == "우호"]
    cau_clusters = [c for c in theme_clusters if c["stance"] == "주의"]
    pos_articles = sum(c["stance_counts"].get("우호", 0) for c in theme_clusters)
    cau_articles = sum(c["stance_counts"].get("주의", 0) for c in theme_clusters)

    if pos_articles >= cau_articles * 1.35 and pos_articles >= 2:
        verdict = "우호 신호 우세"
        tone = "positive"
        action_guide = theme_meta["action_positive"]
        ordered_clusters = sorted(
            theme_clusters,
            key=lambda c: (
                -(1 if c["stance"] == "우호" else 0),
                -c["cluster_score"],
                -c["coverage_count"],
                c["published"],
                c["title"],
                c["url"],
            ),
        )
    elif cau_articles >= pos_articles * 1.25 and cau_articles >= 2:
        verdict = "주의·경계 우세"
        tone = "negative"
        action_guide = theme_meta["action_caution"]
        ordered_clusters = sorted(
            theme_clusters,
            key=lambda c: (
                -(1 if c["stance"] == "주의" else 0),
                -c["cluster_score"],
                -c["coverage_count"],
                c["published"],
                c["title"],
                c["url"],
            ),
        )
    else:
        verdict = "긍정·경계 팽팽(혼조)"
        tone = "caution"
        action_guide = theme_meta["action_neutral"]
        ordered_clusters = list(theme_clusters)

    lead_topics = [_short_topic(c["title"], 42) for c in ordered_clusters[:2]]
    lead_summary_snippet = _clean(ordered_clusters[0]["best_summary"])[:130] if ordered_clusters else ""

    # Sentence 1: Core issue overview from reading all articles in this theme
    s1 = (
        f"수집된 {article_count}건의 관련 기사를 중복 통합해 {issue_count}개의 핵심 이슈로 분석한 결과, "
        f"현재 가장 큰 초점은 「{'」 및 「'.join(lead_topics)}」입니다."
    )

    # Sentence 2: Concrete synthesis of Bullish vs Bearish arguments extracted from the articles
    if pos_clusters and cau_clusters:
        pos_point = _short_topic(pos_clusters[0]["title"], 46)
        cau_point = _short_topic(cau_clusters[0]["title"], 46)
        s2 = (
            f"세부 내용을 보면 긍정 측에서는 '{pos_point}' 등 회복·성장 근거(우호 {pos_articles}건)가 부각되는 반면, "
            f"경계 측에서는 '{cau_point}' 등 위험 요인(주의 {cau_articles}건)이 맞서고 있습니다."
        )
    elif cau_clusters:
        cau_points = ", ".join(f"'{_short_topic(c['title'], 42)}'" for c in cau_clusters[:2])
        s2 = f"특히 기사 본문 전반에서 {cau_points} 등 경계 요인(주의 {cau_articles}건)이 집중적으로 다뤄지고 있어 단기 변동성에 유의해야 합니다."
    elif pos_clusters:
        pos_points = ", ".join(f"'{_short_topic(c['title'], 42)}'" for c in pos_clusters[:2])
        s2 = f"기사 전반에서 {pos_points} 등 우호적 모멘텀(우호 {pos_articles}건)이 일관되게 확인되고 있습니다."
    else:
        s2 = f"주요 보도 내용은 단기 방향성 치우침보다 사실 전달 위주이며({lead_summary_snippet}…), 후속 데이터 확인이 필요합니다."

    # Sentence 3: Actionable Comprehensive Verdict for the investor
    s3 = f"[종합 판단] {action_guide}"

    keywords = _extract_top_keywords(theme_clusters, 6)
    headline = f"{lead_topics[0]}" if lead_topics else theme_meta["title"]

    # Build balanced top-4 representative issues: lead with verdict-aligned stories while keeping top contrasting view
    top_pick_list = list(ordered_clusters[:3])
    if tone == "positive" and cau_clusters and cau_clusters[0] not in top_pick_list:
        top_pick_list.append(cau_clusters[0])
    elif tone == "negative" and pos_clusters and pos_clusters[0] not in top_pick_list:
        top_pick_list.append(pos_clusters[0])
    elif len(ordered_clusters) >= 4:
        top_pick_list.append(ordered_clusters[3])

    picked_ids = {id(c) for c in top_pick_list}
    remaining_clusters = [c for c in ordered_clusters if id(c) not in picked_ids]

    representative = [
        {
            "title": c["title"],
            "summary": c["best_summary"][:210] + ("…" if len(c["best_summary"]) > 210 else ""),
            "url": c["url"],
            "source": str(c["lead"].get("source") or ""),
            "published": c["published"],
            "stance": c["stance"],
            "coverage_count": c["coverage_count"],
            "score": c["cluster_score"],
        }
        for c in top_pick_list[:4]
    ]
    more_items = [
        {
            "title": c["title"],
            "url": c["url"],
            "source": str(c["lead"].get("source") or ""),
            "published": c["published"],
            "stance": c["stance"],
            "coverage_count": c["coverage_count"],
        }
        for c in remaining_clusters[:12]
    ]

    return {
        "id": theme_meta["id"],
        "icon": theme_meta["icon"],
        "title": theme_meta["title"],
        "subtitle": theme_meta["subtitle"],
        "article_count": article_count,
        "issue_count": issue_count,
        "supportive_count": pos_articles,
        "caution_count": cau_articles,
        "verdict": verdict,
        "tone": tone,
        "headline": headline,
        "opinion_overview": s1,
        "opinion_contrast": s2,
        "opinion_conclusion": s3,
        "full_opinion": f"{s1} {s2} {s3}",
        "ai_enhanced": False,
        "keywords": keywords,
        "top_issues": representative,
        "more_issues": more_items,
    }


def build_thematic_news_synthesis(
    daily_digest: dict[str, Any],
    ai_analysis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    items = (daily_digest or {}).get("items") or []
    clusters = _cluster_articles(items)
    total_articles = sum(c["coverage_count"] for c in clusters)
    total_issues = len(clusters)
    with_summary_count = sum(
        1
        for cl in clusters
        for art in cl["articles"]
        if len(_clean(art.get("summary"))) >= 15
    )
    headline_only_count = max(0, total_articles - with_summary_count)

    by_theme: dict[str, list[dict[str, Any]]] = {t["id"]: [] for t in THEME_DEFINITIONS}
    for cl in clusters:
        by_theme.setdefault(cl["theme_id"], []).append(cl)

    # Optional Gemini / OpenAI thematic overlay
    ai_theme_lookup: dict[str, dict[str, Any]] = {}
    ai_provider_label = ""
    if ai_analysis and ai_analysis.get("status") == "완료":
        ai_provider_label = f"{ai_analysis.get('provider') or 'AI'} ({ai_analysis.get('model') or ''})".strip()
        for row in (ai_analysis.get("analysis") or {}).get("news_themes") or []:
            if isinstance(row, dict) and row.get("theme_id") and row.get("opinion"):
                ai_theme_lookup[str(row["theme_id"])] = row

    themes: list[dict[str, Any]] = []
    for meta in THEME_DEFINITIONS:
        t_clusters = by_theme.get(meta["id"], [])
        if not t_clusters:
            continue
        card = _build_theme_opinion(meta, t_clusters)
        ai_row = ai_theme_lookup.get(meta["id"])
        if ai_row:
            card["full_opinion"] = str(ai_row.get("opinion"))
            card["opinion_overview"] = str(ai_row.get("opinion"))
            card["opinion_contrast"] = ""
            ai_st = str(ai_row.get("stance", ""))
            ai_act_key = "action_positive" if "우호" in ai_st else ("action_caution" if "주의" in ai_st else "action_neutral")
            card["opinion_conclusion"] = f"[AI 종합 시사점] {meta[ai_act_key]}"
            if ai_row.get("headline"):
                card["headline"] = str(ai_row["headline"])
            card["ai_enhanced"] = True
            card["ai_provider"] = ai_provider_label
        themes.append(card)

    # Sort themes so the most heavily covered / impactful categories appear first (total deterministic order)
    themes.sort(key=lambda t: (-t["article_count"], -t["issue_count"], t["id"]))

    # Overall cross-category editorial synthesis
    total_pos = sum(t["supportive_count"] for t in themes)
    total_cau = sum(t["caution_count"] for t in themes)
    most_discussed = [f"{t['title'].split('·')[0].strip()}({t['issue_count']}개 이슈)" for t in themes[:3]]
    top3_headlines = [f"「{_short_topic(c['title'], 40)}」(보도 {c['coverage_count']}건)" for c in clusters[:3]]

    if total_articles == 0:
        overall_title = "아직 수집된 뉴스가 없습니다"
        overall_observation = "수집된 국내외 언론·공시 기사가 없습니다."
        overall_advice = "상단 [전체 정보 새로고침]을 실행하면 국내외 언론·공시 기사를 전수 판독해 분야별 종합의견을 작성합니다."
        overall_opinion = overall_advice
        overall_tone = "neutral"
    else:
        if total_cau > total_pos * 1.2:
            overall_tone = "caution"
            mood_phrase = f"주의·경계성 보도({total_cau}건)가 호재성 보도({total_pos}건)보다 우세한 '신중 탐색' 분위기"
            advice_phrase = "단기 악재 헤드라인이 반복 보도되며 불안감을 키우기 쉬운 날이므로, 중복 기사에 현혹되지 말고 실제 기업 실적과 금리·환율 숫자 변화만 차분히 확인하며 분할 대응하는 것이 핵심입니다."
        elif total_pos > total_cau * 1.2:
            overall_tone = "positive"
            mood_phrase = f"우호적 보도({total_pos}건)가 경계성 보도({total_cau}건)를 앞서는 '심리 개선' 분위기"
            advice_phrase = "뉴스 분위기가 밝을수록 이미 급등한 종목을 추격 매수하기보다, 이익 성장이 공시로 검증된 주도 업종을 중심으로 원칙대로 분할 접근하세요."
        else:
            overall_tone = "caution"
            mood_phrase = f"우호 보도({total_pos}건)와 주의 보도({total_cau}건)가 팽팽히 맞서는 '재료 혼조' 분위기"
            advice_phrase = "호재와 악재가 업종별로 뚜렷이 갈리고 있으므로 시장 전체를 한 방향으로 단정하기보다 아래 분야별 종합의견을 보고 순풍이 부는 업종만 선별적으로 접근하세요."

        overall_title = (
            f"수집 기사·공시 {total_articles}건(요약 포함 {with_summary_count}건·제목 {headline_only_count}건) 분류 → "
            f"중복 {max(0, total_articles - total_issues)}건 통합 → 고유 이슈 {total_issues}개 ({len(themes)}대 분야)"
        )
        overall_observation = (
            f"수집된 기사·공시의 제목과 요약문을 대조해 동일 사안의 중복 보도를 묶어 집계한 결과, 현재 언론과 시장의 관심은 "
            f"{', '.join(most_discussed)} 순으로 집중되어 있으며 전체 논조는 {mood_phrase}입니다. "
            f"가장 많이 다뤄진 대표 이슈는 {', '.join(top3_headlines)}입니다."
        )
        overall_advice = advice_phrase
        overall_opinion = f"{overall_observation} {advice_phrase}"

    return {
        "total_articles": total_articles,
        "with_summary_count": with_summary_count,
        "headline_only_count": headline_only_count,
        "unique_issues": total_issues,
        "duplicate_collapsed": max(0, total_articles - total_issues),
        "supportive_total": total_pos,
        "caution_total": total_cau,
        "overall_title": overall_title,
        "overall_observation": overall_observation,
        "overall_advice": overall_advice,
        "overall_opinion": overall_opinion,
        "overall_tone": overall_tone,
        "ai_provider": ai_provider_label,
        "themes": themes,
    }
