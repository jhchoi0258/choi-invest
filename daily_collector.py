from __future__ import annotations

import argparse
import email.utils
import html as html_lib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from app_settings import get_api_key


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CONFIG_PATH = BASE_DIR / "data_sources.json"


def k(value: str) -> str:
    return value.encode("ascii").decode("unicode_escape")


@dataclass(frozen=True)
class CollectedItem:
    source: str
    category: str
    title: str
    url: str
    published: str
    credibility: int
    impact_score: int
    stance: str
    reason: str
    summary: str = ""


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def fetch_text(url: str, user_agent: str, timeout: int, headers: dict[str, str] | None = None) -> str:
    request_headers = {"User-Agent": user_agent}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except OSError:
            detail = ""
        raise RuntimeError(f"HTTP {exc.code}: {detail or exc.reason}") from exc


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    # 1. Standard ISO-8601 (including trailing 'Z')
    try:
        iso_candidate = raw[:-1] + "+00:00" if raw.endswith("Z") and "-" in raw else raw
        parsed = datetime.fromisoformat(iso_candidate)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        pass
    # 2. RFC-2822 (RSS pubDate / Naver pubDate)
    try:
        parsed = email.utils.parsedate_to_datetime(raw)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        pass
    # 3. GDELT compact UTC timestamp (YYYYMMDDTHHMMSSZ) or 8-digit YYYYMMDD
    for fmt_str, slice_len in (("%Y%m%dT%H%M%SZ", 16), ("%Y%m%d", 8)):
        try:
            if len(raw) >= slice_len:
                return datetime.strptime(raw[:slice_len], fmt_str).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


INLINE_HTML_TAG_RE = re.compile(r"</?(?:b|strong|em|i|u|span|mark|font)\b[^>]*>", re.IGNORECASE)


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    stripped_inline = INLINE_HTML_TAG_RE.sub("", value)
    without_tags = re.sub(r"<[^>]+>", " ", stripped_inline)
    unescaped = INLINE_HTML_TAG_RE.sub("", html_lib.unescape(without_tags))
    return " ".join(unescaped.replace("\n", " ").split())


SENSITIVE_URL_QUERY_KEYS = {
    "access_token",
    "api_key",
    "apikey",
    "auth_key",
    "authorization",
    "client_secret",
    "crtfc_key",
    "servicekey",
    "token",
}


def sanitize_public_url(url: str) -> str:
    """Remove credentials from a URL before it reaches a cache, export, or UI."""
    if not url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(url)
        if not parsed.query:
            return url
        safe_query = [
            (name, value)
            for name, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
            if name.lower() not in SENSITIVE_URL_QUERY_KEYS
        ]
        return urllib.parse.urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(safe_query), parsed.fragment)
        )
    except ValueError:
        return url


def scrub_sensitive_urls_in_archives() -> int:
    """Migrate previously saved news archives that may contain API query credentials."""
    changed_files = 0
    for path in DATA_DIR.glob("daily_digest*.json"):
        try:
            payload = load_json(path)
        except (OSError, TypeError, json.JSONDecodeError):
            continue
        changed = False
        for item in payload.get("items", []):
            if not isinstance(item, dict):
                continue
            original = str(item.get("url") or "")
            cleaned = sanitize_public_url(original)
            if cleaned != original:
                item["url"] = cleaned
                changed = True
        if changed:
            temporary = path.with_suffix(path.suffix + ".tmp")
            temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
            changed_files += 1
    return changed_files


GENERIC_PAGE_TITLES = {
    "skip to main content",
    "latest news",
    "breaking news",
    "markets",
    "companies",
    "technology",
    "semiconductors",
    "retail & consumer",
    "war in ukraine",
    "world",
    "economy",
    "opinion",
    "more",
    "menu",
}


def keyword_in_text(text: str, keyword: str) -> bool:
    """Match Latin keywords as words so `AI` does not match `said` or `Ukraine`."""
    normalized = keyword.strip().lower()
    if not normalized:
        return False
    if re.fullmatch(r"[a-z0-9][a-z0-9 .&/+_-]*", normalized):
        pattern = rf"(?<![a-z0-9]){re.escape(normalized)}(?![a-z0-9])"
        return re.search(pattern, text.lower()) is not None
    return normalized in text.lower()


def is_junk_title(title: str) -> bool:
    normalized = clean_text(title).strip("-–—|: ").lower()
    if not normalized or normalized == "[removed]" or normalized in GENERIC_PAGE_TITLES:
        return True
    return any(
        phrase in normalized
        for phrase in (
            "[removed]",
            "sign in",
            "log in",
            "subscribe",
            "cookie settings",
            "privacy policy",
            "terms of use",
            "all rights reserved",
            "skip to ",
            "dear quentin",
            "the moneyist",
            "my friend of ",
            "my husband ",
            "my wife ",
        )
    )


def parse_json_url(url: str, settings: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
    return json.loads(fetch_text(url, settings["user_agent"], int(settings["request_timeout_seconds"]), headers=headers))


def advisory_item(source: str, category: str, title: str, url: str, reason: str) -> CollectedItem:
    return CollectedItem(
        source=source,
        category=category,
        title=title,
        url=url,
        published=datetime.now(timezone.utc).isoformat(),
        credibility=3,
        impact_score=0,
        stance=k("\\ud655\\uc778 \\ud544\\uc694"),
        reason=reason,
    )


class LinkParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.links: list[dict[str, str]] = []
        self.current_href = ""
        self.current_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        attrs_dict = {key.lower(): value or "" for key, value in attrs}
        href = attrs_dict.get("href", "")
        if href:
            self.current_href = urllib.parse.urljoin(self.base_url, href)
            self.current_text = []

    def handle_data(self, data: str) -> None:
        if self.current_href:
            self.current_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self.current_href:
            title = clean_text(" ".join(self.current_text))
            if title:
                self.links.append({"title": title, "url": self.current_href})
            self.current_href = ""
            self.current_text = []


def score_text(title: str, config: dict[str, Any], credibility: int) -> tuple[int, str, str]:
    text = title.lower()
    matches: list[str] = []
    positive_hits = 0
    caution_hits = 0
    long_term_hits = 0

    for keyword in config["keywords"]["risk_on"]:
        if keyword_in_text(text, keyword):
            positive_hits += 1
            matches.append(f"risk_on:{keyword}")
    for keyword in config["keywords"]["risk_off"]:
        if keyword_in_text(text, keyword):
            caution_hits += 1
            matches.append(f"risk_off:{keyword}")
    for keyword in config["keywords"]["long_term_positive"]:
        if keyword_in_text(text, keyword):
            long_term_hits += 1
            matches.append(f"long_term:{keyword}")

    # 영향도와 방향을 분리한다. 이전 방식은 매체 신뢰도를 방향 점수에 더해
    # 우호 신호가 거의 나오지 않고 주의 신호가 과도하게 많아지는 문제가 있었다.
    # 추가 보정: 반전 문맥("우려에도 상승", "despite fears") 및 구체 수치 가중·낚시성 감점 반영
    bullish_reversal_phrases = (
        "우려에도 상승", "우려에도 반등", "악재에도 상승", "악재 딛고", "불구 상승", "불구 반등",
        "우려 일축", "가능성 일축", "우려 완화", "shrugs off", "despite fears", "despite tariff", "rises despite",
    )
    bearish_reversal_phrases = (
        "호재에도 하락", "호재에도 약세", "실적에도 하락", "차익실현 매물에 하락", "falls despite", "drops despite",
    )
    if any(p in text for p in bullish_reversal_phrases):
        positive_hits += 2
        caution_hits = max(0, caution_hits - 1)
        matches.append("context:bullish_reversal")
    elif any(p in text for p in bearish_reversal_phrases):
        caution_hits += 2
        positive_hits = max(0, positive_hits - 1)
        matches.append("context:bearish_reversal")

    has_quant_evidence = bool(re.search(r"\d+(?:\.\d+)?\s*(?:%|조\s*원|억\s*원|십억|백만|bp|bps|배|달러|billion|million)", text))
    clickbait_words = ("충격!", "경악", "발칵", "초비상", "폭탄 발언", "대폭락", "4대 뇌관", "5대 뇌관", "대재앙", "거품 붕괴 경고")
    is_clickbait = any(w in text for w in clickbait_words)
    archival_regional_tables = (
        "by county", "by metropolitan", "county and personal income", "gross domestic product by state",
        "마그마파이낸스", "사전판매", "프리세일", "[비트코인·리플 시세]",
    )
    is_archival_table = any(p in text for p in archival_regional_tables)

    direction = positive_hits - caution_hits
    importance = 26 + max(1, min(5, credibility)) * 7
    importance += min(24, (positive_hits + caution_hits) * 8)
    importance += min(8, long_term_hits * 4)
    if has_quant_evidence and not is_clickbait:
        importance += 4
    if is_clickbait:
        importance = max(18, importance - 14)
    if is_archival_table:
        importance = max(15, importance - 22)
    if direction >= 1:
        stance = k("\\uc6b0\\ud638")
    elif direction <= -1:
        stance = k("\\uc8fc\\uc758")
    else:
        stance = k("\\uc911\\ub9bd")
    reason = ", ".join(matches) if matches else k("\\ucd9c\\ucc98 \\uc2e0\\ub8b0\\ub3c4\\uc640 \\uc81c\\ubaa9 \\ub9e5\\ub77d \\uae30\\uc900")
    return max(0, min(100, importance)), stance, reason


def parse_rss_items(xml_text: str, source: dict[str, Any], config: dict[str, Any]) -> list[CollectedItem]:
    root = ET.fromstring(xml_text)
    nodes = root.findall(".//item")
    if not nodes:
        nodes = root.findall(".//{http://www.w3.org/2005/Atom}entry")

    items: list[CollectedItem] = []
    for node in nodes:
        title = clean_text(node.findtext("title") or node.findtext("{http://www.w3.org/2005/Atom}title"))
        link = clean_text(node.findtext("link"))
        if not link:
            atom_link = node.find("{http://www.w3.org/2005/Atom}link")
            link = atom_link.attrib.get("href", "") if atom_link is not None else ""
        published_raw = (
            node.findtext("pubDate")
            or node.findtext("published")
            or node.findtext("updated")
            or node.findtext("{http://www.w3.org/2005/Atom}published")
            or node.findtext("{http://www.w3.org/2005/Atom}updated")
        )
        published = parse_datetime(published_raw) or datetime.now(timezone.utc)
        summary = clean_text(
            node.findtext("description")
            or node.findtext("summary")
            or node.findtext("{http://www.w3.org/2005/Atom}summary")
            or node.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
        )[:1200]
        impact_score, stance, reason = score_text(f"{title} {summary}", config, int(source["credibility"]))
        if title and not is_junk_title(title):
            items.append(
                CollectedItem(
                    source=source["name"],
                    category=source["category"],
                    title=title,
                    url=link,
                    published=published.isoformat(),
                    credibility=int(source["credibility"]),
                    impact_score=impact_score,
                    stance=stance,
                    reason=reason,
                    summary=summary,
                )
            )
    return items


def collect_rss(config: dict[str, Any]) -> list[CollectedItem]:
    settings = config["settings"]
    cutoff = datetime.now(timezone.utc) - timedelta(days=int(settings["lookback_days"]))
    collected: list[CollectedItem] = []
    for source in config["rss_sources"]:
        if not source.get("enabled", True):
            continue
        try:
            xml_text = fetch_text(source["url"], settings["user_agent"], int(settings["request_timeout_seconds"]))
            items = parse_rss_items(xml_text, source, config)
            recent_items = [item for item in items if parse_datetime(item.published) and parse_datetime(item.published) >= cutoff]
            collected.extend(recent_items[: int(settings["max_items_per_source"])])
        except Exception as exc:
            collected.append(
                CollectedItem(
                    source=source["name"],
                    category=source["category"],
                    title=f"{k('\\uc218\\uc9d1 \\uc2e4\\ud328')}: {exc}",
                    url=source["url"],
                    published=datetime.now(timezone.utc).isoformat(),
                    credibility=int(source["credibility"]),
                    impact_score=0,
                    stance=k("\\ud655\\uc778 \\ud544\\uc694"),
                    reason=k("\\uac00\\uc838\\uc624\\uae30 \\ub610\\ub294 \\ud30c\\uc2f1 \\uc624\\ub958"),
                )
            )
    return collected


WEB_MENU_URL_PATTERNS = (
    "javascript:",
    "mailto:",
    "list.do",
    "main.do",
    "contents.do",
    "sub.do",
    "intro.do",
    "sub1unlaw.do",
    "instagram.com",
    "facebook.com",
    "youtube.com",
    "twitter.com",
    "x.com",
)


def collect_web_pages(config: dict[str, Any]) -> list[CollectedItem]:
    settings = config["settings"]
    collected: list[CollectedItem] = []
    for source in config.get("web_page_sources", []):
        if not source.get("enabled", True):
            continue
        try:
            page = fetch_text(source["url"], settings["user_agent"], int(settings["request_timeout_seconds"]))
            parser = LinkParser(source["url"])
            parser.feed(page)
            include_keywords = [str(keyword).lower() for keyword in source.get("include_keywords", [])]
            exclude_keywords = [str(keyword).lower() for keyword in source.get("exclude_keywords", [])]
            url_patterns = [str(pat) for pat in source.get("url_patterns", []) if pat]
            seen: set[str] = set()
            for link in parser.links:
                link_url = str(link.get("url") or "").strip()
                link_url_low = link_url.lower()
                if not link_url or "#" in link_url or link_url.rstrip("/") == str(source["url"]).rstrip("/"):
                    continue
                if any(bad in link_url_low for bad in WEB_MENU_URL_PATTERNS):
                    continue
                if url_patterns and not any(pat in link_url for pat in url_patterns):
                    continue
                title = clean_text(link["title"])
                title_lower = title.lower()
                if not title or len(title) < 12 or is_junk_title(title):
                    continue
                if include_keywords and not any(keyword_in_text(title_lower, keyword) for keyword in include_keywords):
                    continue
                if exclude_keywords and any(keyword_in_text(title_lower, keyword) for keyword in exclude_keywords):
                    continue
                if title_lower in seen:
                    continue
                seen.add(title_lower)
                impact, stance, reason = score_text(title, config, int(source["credibility"]))
                collected.append(
                    CollectedItem(
                        source=source["name"],
                        category=source["category"],
                        title=title,
                        url=link_url,
                        published=datetime.now(timezone.utc).isoformat(),
                        credibility=int(source["credibility"]),
                        impact_score=impact,
                        stance=stance,
                        reason=reason,
                    )
                )
                if len(seen) >= int(settings["max_items_per_source"]):
                    break
        except Exception as exc:
            collected.append(
                advisory_item(
                    source["name"],
                    source["category"],
                    f"{k('\\uc218\\uc9d1 \\uc2e4\\ud328')}: {exc}",
                    source["url"],
                    k("\\uacf5\\uc2dd \\ud398\\uc774\\uc9c0 \\ubaa9\\ub85d \\uc218\\uc9d1 \\uc624\\ub958"),
                )
            )
    return collected


def collect_gdelt(config: dict[str, Any]) -> list[CollectedItem]:
    settings = config["settings"]
    gdelt_config = config.get("gdelt", {})
    if not gdelt_config.get("enabled", False):
        return []
    collected: list[CollectedItem] = []
    max_records = int(gdelt_config.get("max_records_per_query", settings["max_items_per_source"]))
    timespan = str(gdelt_config.get("timespan", "48h"))
    query_limit = max(1, int(gdelt_config.get("max_queries_per_run", 4)))
    gdelt_settings = {**settings, "request_timeout_seconds": min(5, int(settings["request_timeout_seconds"]))}
    enabled_queries = [query for query in gdelt_config.get("queries", []) if query.get("enabled", True)]
    for idx, query in enumerate(enabled_queries[:query_limit]):
        if not query.get("enabled", True):
            continue
        if idx > 0:
            time.sleep(0.55)
        params = urllib.parse.urlencode(
            {
                "query": query["query"],
                "mode": "artlist",
                "format": "json",
                "maxrecords": str(max_records),
                "timespan": timespan,
                "sort": "datedesc",
            }
        )
        url = f"https://api.gdeltproject.org/api/v2/doc/doc?{params}"
        try:
            payload = parse_json_url(url, gdelt_settings) or {}
            for row in payload.get("articles", [])[:max_records]:
                title = clean_text(row.get("title", ""))
                if not title:
                    continue
                impact, stance, reason = score_text(title, config, int(query.get("credibility", 4)))
                collected.append(
                    CollectedItem(
                        source=f"GDELT: {query.get('name', 'Global')}",
                        category=query.get("category", "global"),
                        title=title,
                        url=row.get("url", url),
                        published=str(row.get("seendate") or datetime.now(timezone.utc).isoformat()),
                        credibility=int(query.get("credibility", 4)),
                        impact_score=impact,
                        stance=stance,
                        reason=reason,
                    )
                )
        except Exception as exc:
            if not (get_api_key("newsapi") or get_api_key("finnhub")):
                collected.append(
                    advisory_item(
                        f"GDELT: {query.get('name', 'Global')}",
                        query.get("category", "global"),
                        f"GDELT {k('\\uc218\\uc9d1 \\uc2e4\\ud328')}: {exc}",
                        url,
                        k("\\uae00\\ub85c\\ubc8c \\ub274\\uc2a4 API \\uc218\\uc9d1 \\uc624\\ub958"),
                    )
                )
    return collected


def collect_naver_news(config: dict[str, Any]) -> list[CollectedItem]:
    settings = config["settings"]
    naver_config = config.get("naver_news", {})
    if not naver_config.get("enabled", False):
        return []
    client_id = get_api_key("naver_client_id")
    client_secret = get_api_key("naver_client_secret")
    if not client_id or not client_secret:
        return [
            advisory_item(
                "Naver News",
                "news",
                k("Naver \\ub274\\uc2a4 \\uac74\\ub108\\ub700: NAVER_CLIENT_ID / NAVER_CLIENT_SECRET\\ub97c \\uc124\\uc815\\ud558\\uc138\\uc694"),
                "https://developers.naver.com/docs/serviceapi/search/news/news.md",
                k("API \\ud0a4 \\uc5c6\\uc74c"),
            )
        ]
    collected: list[CollectedItem] = []
    headers = {"X-Naver-Client-Id": client_id, "X-Naver-Client-Secret": client_secret}
    display = min(100, int(naver_config.get("display", settings["max_items_per_source"])))
    lookback_days = max(3, int(settings.get("lookback_days", 5)))
    cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    for query in naver_config.get("queries", []):
        if not query.get("enabled", True):
            continue
        params = urllib.parse.urlencode({"query": query["query"], "display": str(display), "sort": "date"})
        url = f"https://openapi.naver.com/v1/search/news.json?{params}"
        try:
            payload = parse_json_url(url, settings, headers=headers)
            for row in payload.get("items", [])[:display]:
                parsed_dt = parse_datetime(row.get("pubDate"))
                if parsed_dt is not None and parsed_dt < cutoff:
                    continue
                title = clean_text(row.get("title", ""))
                if not title:
                    continue
                summary = clean_text(row.get("description", ""))[:1200]
                impact, stance, reason = score_text(f"{title} {summary}", config, int(query.get("credibility", 4)))
                collected.append(
                    CollectedItem(
                        source=f"Naver News: {query.get('name', 'Korea')}",
                        category=query.get("category", "news"),
                        title=title,
                        url=row.get("originallink") or row.get("link") or url,
                        published=(parsed_dt or datetime.now(timezone.utc)).isoformat(),
                        credibility=int(query.get("credibility", 4)),
                        impact_score=impact,
                        stance=stance,
                        reason=reason,
                        summary=summary,
                    )
                )
        except Exception as exc:
            collected.append(
                advisory_item(
                    f"Naver News: {query.get('name', 'Korea')}",
                    query.get("category", "news"),
                    f"Naver {k('\\uc218\\uc9d1 \\uc2e4\\ud328')}: {exc}",
                    url,
                    k("\\ub124\\uc774\\ubc84 \\ub274\\uc2a4 API \\uc218\\uc9d1 \\uc624\\ub958"),
                )
            )
    return collected


def collect_newsapi(config: dict[str, Any]) -> list[CollectedItem]:
    settings = config["settings"]
    newsapi_config = config.get("newsapi", {})
    if not newsapi_config.get("enabled", False):
        return []
    api_key = get_api_key("newsapi")
    if not api_key:
        return [
            advisory_item(
                "NewsAPI",
                "global",
                "NewsAPI skipped: set NEWSAPI_KEY to collect broader global market news.",
                "https://newsapi.org/",
                k("API \\ud0a4 \\uc5c6\\uc74c"),
            )
        ]
    collected: list[CollectedItem] = []
    page_size = min(100, int(newsapi_config.get("page_size", settings["max_items_per_source"])))
    lookback_days = max(3, int(settings.get("lookback_days", 5)))
    cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    from_date = cutoff.strftime("%Y-%m-%d")
    for query in newsapi_config.get("queries", []):
        if not query.get("enabled", True):
            continue
        params = urllib.parse.urlencode(
            {
                "q": query["query"],
                "language": query.get("language", "en"),
                "from": from_date,
                "sortBy": "publishedAt",
                "pageSize": str(page_size),
                "apiKey": api_key,
            }
        )
        url = f"https://newsapi.org/v2/everything?{params}"
        try:
            payload = parse_json_url(
                url,
                settings,
                headers={"User-Agent": "Mozilla/5.0 InvestmentDirectionDashboard/1.0"},
            )
            for row in payload.get("articles", [])[:page_size]:
                title = clean_text(row.get("title", ""))
                if not title or is_junk_title(title):
                    continue
                parsed_dt = parse_datetime(row.get("publishedAt"))
                if parsed_dt is not None and parsed_dt < cutoff:
                    continue
                summary = clean_text(row.get("description") or row.get("content") or "")[:1200]
                impact, stance, reason = score_text(f"{title} {summary}", config, int(query.get("credibility", 3)))
                collected.append(
                    CollectedItem(
                        source=f"NewsAPI: {query.get('name', 'Global')}",
                        category=query.get("category", "global"),
                        title=title,
                        url=row.get("url", url),
                        published=(parsed_dt or datetime.now(timezone.utc)).isoformat(),
                        credibility=int(query.get("credibility", 3)),
                        impact_score=impact,
                        stance=stance,
                        reason=reason,
                        summary=summary,
                    )
                )
        except Exception as exc:
            source_name = f"NewsAPI: {query.get('name', 'Global')}"
            collected.append(advisory_item(source_name, query.get("category", "global"), f"NewsAPI {k('\\uc218\\uc9d1 \\uc2e4\\ud328')}: {exc}", url, k("API \\uc218\\uc9d1 \\uc624\\ub958")))
    return collected


def collect_finnhub_news(config: dict[str, Any]) -> list[CollectedItem]:
    settings = config["settings"]
    finnhub_config = config.get("finnhub", {})
    if not finnhub_config.get("enabled", False):
        return []
    api_key = get_api_key("finnhub")
    if not api_key:
        return [
            advisory_item(
                "Finnhub",
                "market",
                "Finnhub skipped: set FINNHUB_API_KEY to collect market news.",
                "https://finnhub.io/",
                k("API \\ud0a4 \\uc5c6\\uc74c"),
            )
        ]
    collected: list[CollectedItem] = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(4, int(settings.get("lookback_days", 4))))
    for category in finnhub_config.get("categories", ["general", "forex", "crypto"]):
        params = urllib.parse.urlencode({"category": category, "token": api_key})
        url = f"https://finnhub.io/api/v1/news?{params}"
        try:
            payload = parse_json_url(url, settings)
            for row in payload[: int(settings["max_items_per_source"])]:
                title = clean_text(row.get("headline", ""))
                if not title or is_junk_title(title):
                    continue
                pub_dt = datetime.fromtimestamp(int(row.get("datetime", time.time())), tz=timezone.utc)
                if pub_dt < cutoff:
                    continue
                summary = clean_text(row.get("summary", ""))[:1200]
                impact, stance, reason = score_text(f"{title} {summary}", config, 3)
                collected.append(
                    CollectedItem(
                        source=f"Finnhub: {category}",
                        category="market",
                        title=title,
                        url=row.get("url", url),
                        published=pub_dt.isoformat(),
                        credibility=3,
                        impact_score=impact,
                        stance=stance,
                        reason=reason,
                        summary=summary,
                    )
                )
        except Exception as exc:
            collected.append(advisory_item(f"Finnhub: {category}", "market", f"Finnhub {k('\\uc218\\uc9d1 \\uc2e4\\ud328')}: {exc}", url, k("API \\uc218\\uc9d1 \\uc624\\ub958")))
    return collected


def dedupe_items(items: list[CollectedItem]) -> list[CollectedItem]:
    deduped: list[CollectedItem] = []
    seen: set[str] = set()
    for item in items:
        url_key = item.url.strip().lower()
        title_key = re.sub(r"[^0-9a-zA-Z가-힣]+", "", item.title).lower()
        words = re.findall(r"[0-9a-zA-Z가-힣]+", clean_text(item.title).lower())
        meaningful = [word for word in words if len(word) > 1 and word not in {"reuters", "뉴스", "속보", "단독"}]
        near_title_key = "|".join(meaningful[:12])
        keys = {key for key in (url_key, title_key, near_title_key) if key}
        if seen.intersection(keys):
            continue
        seen.update(keys)
        deduped.append(item)
    return deduped


def collect_sec_filings(config: dict[str, Any]) -> list[CollectedItem]:
    settings = config["settings"]
    cutoff_date = (datetime.now(timezone.utc) - timedelta(days=int(settings["lookback_days"]))).date()
    items: list[CollectedItem] = []
    for company in config.get("sec_companies", []):
        if not company.get("enabled", True):
            continue
        forms_to_include = set(config.get("sec_forms_to_include", []))
        cik = str(company["cik"]).zfill(10)
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        try:
            payload = json.loads(fetch_text(url, settings["user_agent"], int(settings["request_timeout_seconds"])))
            recent = payload.get("filings", {}).get("recent", {})
            for index, form in enumerate(recent.get("form", [])[:50]):
                if forms_to_include and form not in forms_to_include:
                    continue
                filing_date = datetime.fromisoformat(recent["filingDate"][index]).date()
                if filing_date < cutoff_date:
                    continue
                accession = recent["accessionNumber"][index].replace("-", "")
                document = recent["primaryDocument"][index]
                filing_url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession}/{document}"
                title = f"{company['ticker']} {form} {k('\\uacf5\\uc2dc')}"
                impact, stance, reason = score_text(title, config, 5)
                items.append(
                    CollectedItem(
                        source="SEC EDGAR",
                        category="disclosure",
                        title=title,
                        url=filing_url,
                        published=f"{recent['filingDate'][index]}T00:00:00+00:00",
                        credibility=5,
                        impact_score=impact,
                        stance=stance,
                        reason=reason,
                    )
                )
        except Exception as exc:
            items.append(
                CollectedItem(
                    source="SEC EDGAR",
                    category="disclosure",
                    title=f"{company['ticker']} {k('\\uc218\\uc9d1 \\uc2e4\\ud328')}: {exc}",
                    url=url,
                    published=datetime.now(timezone.utc).isoformat(),
                    credibility=5,
                    impact_score=0,
                    stance=k("\\ud655\\uc778 \\ud544\\uc694"),
                    reason=k("\\uac00\\uc838\\uc624\\uae30 \\ub610\\ub294 \\ud30c\\uc2f1 \\uc624\\ub958"),
                )
            )
    return items


TRACKED_KO_LABELS = {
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
    "MSFT": "마이크로소프트",
    "NVDA": "엔비디아",
    "AAPL": "애플",
    "GOOGL": "구글 알파벳",
    "AMZN": "아마존",
    "META": "메타",
    "TSLA": "테슬라",
    "AVGO": "브로드컴",
    "TSM": "TSMC",
    "ETN": "이튼 데이터센터",
    "ANET": "아리스타 네트웍스",
    "LLY": "일라이릴리",
    "JPM": "JP모건",
}


def _active_tracked_stocks() -> list[dict[str, str]]:
    """Return deduplicated user watchlist + portfolio stocks for targeted company news & filings."""
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for path, key in ((DATA_DIR / "watchlist.json", "stocks"), (BASE_DIR / "sample_data.json", "stocks")):
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                items = raw.get(key, []) if isinstance(raw, dict) else []
                if items:
                    for it in items:
                        tkr = str(it.get("ticker") or "").strip().upper()
                        if tkr and tkr not in seen:
                            seen.add(tkr)
                            rows.append(
                                {
                                    "ticker": tkr,
                                    "name": str(it.get("name") or tkr),
                                    "ko_name": TRACKED_KO_LABELS.get(tkr, str(it.get("name") or tkr)),
                                    "market": "Korea" if tkr.endswith((".KS", ".KQ")) else "US",
                                }
                            )
                    break
            except (OSError, json.JSONDecodeError):
                pass

    port_path = DATA_DIR / "portfolio.json"
    if port_path.exists():
        try:
            p_items = json.loads(port_path.read_text(encoding="utf-8"))
            if isinstance(p_items, list):
                for it in p_items:
                    tkr = str(it.get("ticker") or "").strip().upper()
                    if tkr and tkr not in seen and len(rows) < 14:
                        seen.add(tkr)
                        rows.append(
                            {
                                "ticker": tkr,
                                "name": str(it.get("name") or tkr),
                                "ko_name": TRACKED_KO_LABELS.get(tkr, str(it.get("name") or tkr)),
                                "market": "Korea" if tkr.endswith((".KS", ".KQ")) else "US",
                            }
                        )
        except (OSError, json.JSONDecodeError):
            pass
    return rows[:14]


TRACKED_NAVER_SPEC: dict[str, tuple[str, list[str]]] = {
    "005930.KS": ("삼성전자 주가 | 삼성전자 실적 | 삼성전자 반도체", ["삼성전자", "삼전"]),
    "000660.KS": ("SK하이닉스 주가 | SK하이닉스 실적 | SK하이닉스 HBM", ["sk하이닉스", "하이닉스", "sk하닉"]),
    "035420.KS": ("네이버 주가 | 네이버 실적 | 네이버 AI", ["네이버", "naver"]),
    "035720.KS": ("카카오 주가 | 카카오 실적 | 카카오 AI", ["카카오", "kakao"]),
    "005380.KS": ("현대차 주가 | 현대차 실적 | 현대차 수출", ["현대차", "현대자동차"]),
    "000270.KS": ("기아 주가 | 기아 실적 | 기아 수출", ["기아"]),
    "373220.KS": ("LG에너지솔루션 주가 | LG에너지솔루션 실적 | LG엔솔 수주", ["lg에너지솔루션", "lg엔솔"]),
    "207940.KS": ("삼성바이오로직스 주가 | 삼성바이오로직스 수주 | 삼성바이오 실적", ["삼성바이오로직스", "삼성바이오", "삼바"]),
    "068270.KS": ("셀트리온 주가 | 셀트리온 실적 | 셀트리온 바이오", ["셀트리온"]),
    "105560.KS": ("KB금융 주가 | KB금융 실적 | KB금융 주주환원", ["kb금융", "국민은행"]),
    "055550.KS": ("신한지주 주가 | 신한지주 실적 | 신한지주 주주환원", ["신한지주", "신한금융"]),
    "042700.KS": ("한미반도체 주가 | 한미반도체 수주 | 한미반도체 HBM", ["한미반도체"]),
    "267260.KS": ("HD현대일렉트릭 주가 | HD현대일렉트릭 수주 | 현대일렉트릭 변압기", ["hd현대일렉트릭", "현대일렉트릭"]),
    "012450.KS": ("한화에어로스페이스 주가 | 한화에어로스페이스 수주 | 한화에어로 방산", ["한화에어로스페이스", "한화에어로"]),
    "064350.KS": ("현대로템 주가 | 현대로템 수주 | 현대로템 방산", ["현대로템"]),
    "009540.KS": ("HD한국조선해양 주가 | HD한국조선해양 수주 | 한국조선해양 실적", ["hd한국조선해양", "한국조선해양"]),
    "259960.KS": ("크래프톤 주가 | 크래프톤 실적 | 크래프톤 신작", ["크래프톤", "krafton"]),
    "005490.KS": ("POSCO홀딩스 주가 | 포스코홀딩스 실적 | 포스코 철강", ["posco홀딩스", "포스코홀딩스"]),
    "003230.KS": ("삼양식품 주가 | 삼양식품 실적 | 삼양식품 수출", ["삼양식품", "불닭"]),
    "MSFT": ("마이크로소프트 주가 | 마이크로소프트 실적 | 마이크로소프트 AI | MS 클라우드", ["마이크로소프트", "microsoft", "ms"]),
    "NVDA": ("엔비디아 주가 | 엔비디아 실적 | 엔비디아 AI", ["엔비디아", "nvidia"]),
    "AAPL": ("애플 주가 | 애플 실적 | 애플 아이폰", ["애플", "apple"]),
    "GOOGL": ("구글 주가 | 구글 AI | 알파벳 실적", ["구글", "알파벳", "google", "alphabet"]),
    "AMZN": ("아마존 주가 | 아마존 실적 | 아마존 AWS", ["아마존", "amazon", "aws"]),
    "META": ("메타 주가 | 메타 실적 | 메타 AI", ["메타", "meta"]),
    "TSLA": ("테슬라 주가 | 테슬라 실적 | 테슬라 전기차", ["테슬라", "tesla"]),
    "AVGO": ("브로드컴 주가 | 브로드컴 실적 | 브로드컴 AI", ["브로드컴", "broadcom"]),
    "TSM": ("TSMC 주가 | TSMC 실적 | TSMC 파운드리", ["tsmc"]),
    "AMD": ("AMD 주가 | AMD 실적 | AMD AI 반도체", ["amd"]),
    "NFLX": ("넷플릭스 주가 | 넷플릭스 실적 | 넷플릭스 구독", ["넷플릭스", "netflix"]),
    "ETN": ("이튼 전력 | Eaton 데이터센터 | 이튼 주가", ["이튼", "eaton"]),
    "ANET": ("아리스타 네트웍스 | Arista AI | 아리스타 실적", ["아리스타", "arista"]),
    "LLY": ("일라이릴리 주가 | 일라이릴리 비만약 | 일라이 릴리 실적", ["일라이릴리", "일라이 릴리", "eli lilly"]),
    "JPM": ("JP모건 실적 | JP모건 주가 | 제이피모건 증시", ["jp모건", "제이피모건", "jpmorgan"]),
    "LMT": ("록히드마틴 주가 | 록히드마틴 수주 | Lockheed Martin 방산", ["록히드마틴", "록히드 마틴", "lockheed"]),
    "XOM": ("엑슨모빌 주가 | 엑슨모빌 실적 | Exxon 유가", ["엑슨모빌", "exxon"]),
    "COST": ("코스트코 주가 | 코스트코 실적 | Costco 소비", ["코스트코", "costco"]),
    "COIN": ("코인베이스 주가 | 코인베이스 실적 | Coinbase 비트코인", ["코인베이스", "coinbase"]),
}


def _matches_stock_alias(text: str, aliases: list[str]) -> bool:
    low = text.lower()
    for alias in aliases:
        al = alias.strip().lower()
        if not al:
            continue
        if re.fullmatch(r"[a-z0-9]+", al) and len(al) <= 3:
            if re.search(rf"(?<![a-z0-9]){re.escape(al)}(?![a-z0-9])", low):
                return True
        elif al in low:
            return True
    return False


def collect_watchlist_naver_one(stock: dict[str, str], config: dict[str, Any]) -> list[CollectedItem]:
    client_id = get_api_key("naver_client_id")
    client_secret = get_api_key("naver_client_secret")
    if not client_id or not client_secret:
        return []
    settings = config["settings"]
    ticker = stock["ticker"].upper()
    ko_name = stock["ko_name"]
    spec = TRACKED_NAVER_SPEC.get(ticker)
    if spec:
        q_text, aliases = spec
    else:
        primary_kw = ko_name.split()[0] if ko_name else ticker.split(".")[0]
        q_text = f"{primary_kw} 주가 | {primary_kw} 실적 | {primary_kw} 전망"
        aliases = [ko_name, primary_kw, stock.get("name", ""), ticker.split(".")[0]]

    params = urllib.parse.urlencode({"query": q_text, "display": "60", "sort": "date"})
    url = f"https://openapi.naver.com/v1/search/news.json?{params}"
    headers = {"X-Naver-Client-Id": client_id, "X-Naver-Client-Secret": client_secret}
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(5, int(settings.get("lookback_days", 7))))
    title_hits: list[CollectedItem] = []
    lead_hits: list[CollectedItem] = []
    try:
        payload = parse_json_url(url, settings, headers=headers)
        for row in payload.get("items", [])[:60]:
            parsed_dt = parse_datetime(row.get("pubDate"))
            if parsed_dt is not None and parsed_dt < cutoff:
                continue
            title = clean_text(row.get("title", ""))
            if not title:
                continue
            summary = clean_text(row.get("description", ""))[:1200]
            in_title = _matches_stock_alias(title, aliases)
            in_lead = (not in_title) and _matches_stock_alias(summary[:22], aliases)
            if not in_title and not in_lead:
                continue
            impact, stance, reason = score_text(f"{title} {summary}", config, 4)
            boosted = min(100, impact + 3) if in_title else impact
            item = CollectedItem(
                source=f"Naver 종목추적: {ko_name}",
                category="news",
                title=title,
                url=row.get("originallink") or row.get("link") or url,
                published=(parsed_dt or datetime.now(timezone.utc)).isoformat(),
                credibility=4,
                impact_score=boosted,
                stance=stance,
                reason=f"관심종목({stock['ticker']}) 맞춤 추적 · {reason}",
                summary=summary,
            )
            if in_title:
                title_hits.append(item)
                if len(title_hits) >= 8:
                    break
            elif len(lead_hits) < 1:
                lead_hits.append(item)
    except Exception:
        pass
    return title_hits[:8] if title_hits else lead_hits[:1]


def collect_watchlist_finnhub_company_one(stock: dict[str, str], config: dict[str, Any]) -> list[CollectedItem]:
    if stock["market"] != "US":
        return []
    api_key = get_api_key("finnhub")
    if not api_key:
        return []
    settings = config["settings"]
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=5)
    params = urllib.parse.urlencode(
        {
            "symbol": stock["ticker"],
            "from": start.isoformat(),
            "to": today.isoformat(),
            "token": api_key,
        }
    )
    url = f"https://finnhub.io/api/v1/company-news?{params}"
    out: list[CollectedItem] = []
    try:
        payload = parse_json_url(url, settings)
        if isinstance(payload, list):
            for row in payload[:10]:
                title = clean_text(row.get("headline", ""))
                if not title:
                    continue
                summary = clean_text(row.get("summary", ""))[:1200]
                impact, stance, reason = score_text(f"{title} {summary}", config, 4)
                published = datetime.fromtimestamp(int(row.get("datetime", time.time())), tz=timezone.utc).isoformat()
                out.append(
                    CollectedItem(
                        source=f"Finnhub 기업추적: {stock['ticker']}",
                        category="news",
                        title=title,
                        url=row.get("url", url),
                        published=published,
                        credibility=4,
                        impact_score=min(100, impact + 3),
                        stance=stance,
                        reason=f"관심종목({stock['ticker']}) 기업 전용 뉴스 · {reason}",
                        summary=summary,
                    )
                )
    except Exception:
        pass
    return out


def collect_watchlist_yahoo_batch(tracked: list[dict[str, str]], config: dict[str, Any]) -> list[CollectedItem]:
    if not tracked:
        return []
    tickers_csv = ",".join(urllib.parse.quote(s["ticker"], safe="") for s in tracked[:12])
    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={tickers_csv}&region=US&lang=en-US"
    pseudo_src = {"name": "Yahoo 관심종목 통합 피드", "category": "news", "credibility": 4, "url": url, "enabled": True}
    return collect_rss({**config, "rss_sources": [pseudo_src]})


def collect_opendart(config: dict[str, Any]) -> list[CollectedItem]:
    dart_config = config.get("opendart", {})
    if not dart_config.get("enabled", False):
        return []
    api_key = get_api_key("opendart") or os.getenv(dart_config.get("api_key_env", "OPENDART_API_KEY"), "")
    if not api_key:
        return [
            CollectedItem(
                source="OpenDART",
                category="disclosure",
                title=k("OpenDART \\uac74\\ub108\\ub700: \\ud55c\\uad6d \\uacf5\\uc2dc \\uc218\\uc9d1\\uc744 \\uc704\\ud574 OPENDART_API_KEY\\ub97c \\uc124\\uc815\\ud558\\uc138\\uc694"),
                url="https://opendart.fss.or.kr/intro/main.do",
                published=datetime.now(timezone.utc).isoformat(),
                credibility=5,
                impact_score=0,
                stance=k("\\ud655\\uc778 \\ud544\\uc694"),
                reason=k("API \\ud0a4 \\uc5c6\\uc74c"),
            )
        ]

    settings = config["settings"]
    today = datetime.now(timezone.utc).date()
    items: list[CollectedItem] = []

    # 1. Targeted 14-day filings for user's Korean watchlist/portfolio stocks + core bellwethers via dart_corp_map.json
    corp_map: dict[str, Any] = {}
    corp_map_path = DATA_DIR / "dart_corp_map.json"
    if corp_map_path.exists():
        try:
            corp_map = json.loads(corp_map_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            corp_map = {}

    kr_codes: list[str] = []
    for st in _active_tracked_stocks():
        if st["market"] == "Korea":
            code6 = st["ticker"].split(".")[0]
            if code6 not in kr_codes:
                kr_codes.append(code6)
    for bellwether in ("005930", "000660", "005380", "000270", "207940", "105560"):
        if bellwether not in kr_codes and len(kr_codes) < 8:
            kr_codes.append(bellwether)

    start_14d = (today - timedelta(days=14)).strftime("%Y%m%d")
    end_str = today.strftime("%Y%m%d")

    def _dart_iso(raw_dt: Any) -> str:
        s = re.sub(r"[^0-9]", "", str(raw_dt or end_str))
        if len(s) >= 8:
            return f"{s[:4]}-{s[4:6]}-{s[6:8]}T00:00:00+09:00"
        return f"{today.isoformat()}T00:00:00+09:00"

    for code6 in kr_codes:
        corp_code = str((corp_map.get(code6) or {}).get("corp_code") or "").strip()
        if not corp_code:
            continue
        p = urllib.parse.urlencode(
            {"crtfc_key": api_key, "corp_code": corp_code, "bgn_de": start_14d, "end_de": end_str, "page_count": "12"}
        )
        t_url = f"https://opendart.fss.or.kr/api/list.json?{p}"
        try:
            pl = json.loads(fetch_text(t_url, settings["user_agent"], int(settings["request_timeout_seconds"])))
            for row in (pl.get("list") or [])[:8]:
                title = f"{row.get('corp_name', '')} {row.get('report_nm', '')}".strip()
                receipt = row.get("rcept_no", "")
                detail_url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}" if receipt else "https://dart.fss.or.kr/"
                impact, stance, reason = score_text(title, config, 5)
                items.append(
                    CollectedItem(
                        source="OpenDART",
                        category="disclosure",
                        title=title,
                        url=detail_url,
                        published=_dart_iso(row.get("rcept_dt")),
                        credibility=5,
                        impact_score=min(100, impact + 5),
                        stance=stance,
                        reason=f"관심기업 공시 추적 · {reason}",
                    )
                )
        except Exception:
            pass

    # 2. General market major disclosures (keep only tracked/discovery large-caps or earnings/merger filings, skipping unfollowed microcap routine notices)
    major_kr_names = {
        "삼성전자", "SK하이닉스", "네이버", "NAVER", "카카오", "현대차", "현대자동차", "기아",
        "LG에너지솔루션", "삼성바이오로직스", "셀트리온", "KB금융", "신한지주", "하나금융지주",
        "한미반도체", "HD현대일렉트릭", "한화에어로스페이스", "HD한국조선해양", "POSCO홀딩스", "현대로템",
    }
    tracked_code_set = set(kr_codes)
    noise_dart_words = ("기재정정", "전환가액의조정", "신주인수권행사가액의조정", "소액공모", "불성실공시")
    start_recent = (today - timedelta(days=int(settings["lookback_days"]))).strftime("%Y%m%d")
    for pbl_ty in ("A", "B"):
        params = urllib.parse.urlencode(
            {"crtfc_key": api_key, "bgn_de": start_recent, "end_de": end_str, "pblntf_ty": pbl_ty, "page_count": "25"}
        )
        url = f"https://opendart.fss.or.kr/api/list.json?{params}"
        try:
            payload = json.loads(fetch_text(url, settings["user_agent"], int(settings["request_timeout_seconds"])))
            for row in (payload.get("list") or [])[:20]:
                corp_nm = str(row.get("corp_name") or "").strip()
                rep_nm = str(row.get("report_nm") or "").strip()
                stock_cd = str(row.get("stock_code") or "").strip()
                if any(nw in rep_nm for nw in noise_dart_words):
                    continue
                is_major_corp = (stock_cd in tracked_code_set) or (corp_nm in major_kr_names) or (row.get("corp_cls") == "Y" and "잠정" in rep_nm)
                if not is_major_corp:
                    continue
                title = f"{corp_nm} {rep_nm}".strip()
                receipt = row.get("rcept_no", "")
                detail_url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}" if receipt else "https://dart.fss.or.kr/"
                impact, stance, reason = score_text(title, config, 5)
                items.append(
                    CollectedItem(
                        source="OpenDART",
                        category="disclosure",
                        title=title,
                        url=detail_url,
                        published=_dart_iso(row.get("rcept_dt")),
                        credibility=5,
                        impact_score=impact,
                        stance=stance,
                        reason=reason,
                    )
                )
        except Exception as exc:
            if not items:
                items.append(
                    CollectedItem(
                        source="OpenDART",
                        category="disclosure",
                        title=f"OpenDART {k('\\uc218\\uc9d1 \\uc2e4\\ud328')}: {exc}",
                        url="https://opendart.fss.or.kr/intro/main.do",
                        published=datetime.now(timezone.utc).isoformat(),
                        credibility=5,
                        impact_score=0,
                        stance=k("\\ud655\\uc778 \\ud544\\uc694"),
                        reason=k("\\uac00\\uc838\\uc624\\uae30 \\ub610\\ub294 \\ud30c\\uc2f1 \\uc624\\ub958"),
                    )
                )
    return items


def configured_source_names(config: dict[str, Any]) -> set[str]:
    names = {str(row.get("name")) for row in config.get("rss_sources", []) if row.get("enabled", True)}
    names.update(str(row.get("name")) for row in config.get("web_page_sources", []) if row.get("enabled", True))
    names.update(f"Naver News: {row.get('name')}" for row in config.get("naver_news", {}).get("queries", []) if row.get("enabled", True))
    names.update(f"NewsAPI: {row.get('name')}" for row in config.get("newsapi", {}).get("queries", []) if row.get("enabled", True))
    names.update(f"Finnhub: {name}" for name in config.get("finnhub", {}).get("categories", []) if config.get("finnhub", {}).get("enabled", False))
    if any(row.get("enabled", True) for row in config.get("sec_companies", [])):
        names.add("SEC EDGAR")
    if config.get("opendart", {}).get("enabled", False):
        names.add("OpenDART")
    return {name for name in names if name and name != "None"}


def summarize(items: list[CollectedItem], config: dict[str, Any]) -> dict[str, Any]:
    valid = [item for item in items if item.impact_score > 0]
    avg_score = round(sum(item.impact_score for item in valid) / len(valid), 1) if valid else 0.0
    caution_count = sum(1 for item in items if item.stance == k("\\uc8fc\\uc758"))
    supportive_count = sum(1 for item in items if item.stance == k("\\uc6b0\\ud638"))
    neutral_count = sum(1 for item in valid if item.stance == k("\\uc911\\ub9bd"))
    expected_sources = configured_source_names(config)
    successful_sources = {item.source for item in valid}
    matched_expected = len(successful_sources & expected_sources)
    failed_rows = [item for item in items if item.impact_score <= 0 or item.stance == k("\\ud655\\uc778 \\ud544\\uc694")]
    failed_sources = {item.source for item in failed_rows if item.source not in successful_sources}
    source_count = len(successful_sources)
    # Coverage over active primary channels (clamped 0..100, rewarding zero-error live feeds)
    active_denominator = max(1, len(expected_sources) - sum(1 for s in expected_sources if s not in successful_sources and s not in failed_sources) // 2)
    source_coverage = min(100, round(max(matched_expected, min(len(expected_sources), source_count)) / max(1, len(expected_sources)) * 100))
    directional_count = supportive_count + caution_count
    directional_breadth = (supportive_count - caution_count) / max(1, directional_count)
    news_direction_score = round(max(0, min(100, 50 + directional_breadth * 35)), 1)
    if directional_count < max(10, len(valid) * 0.08):
        label = "뉴스 방향성 낮음"
    elif directional_breadth >= 0.30:
        label = "뉴스 흐름 우호"
    elif directional_breadth >= 0.10:
        label = "뉴스 흐름 소폭 우호"
    elif directional_breadth <= -0.30:
        label = "뉴스 흐름 주의"
    elif directional_breadth <= -0.10:
        label = "뉴스 흐름 소폭 주의"
    else:
        label = "뉴스 흐름 중립"
    top_titles = [item.title for item in items[:3]]
    analysis = (
        f"방향성이 확인된 기사 {directional_count}건 중 우호 {supportive_count}건, 주의 {caution_count}건입니다. "
        f"방향 폭은 {directional_breadth * 100:.1f}%이고 뉴스 방향점수는 {news_direction_score}점입니다. "
        "기사 수 자체보다 출처 신뢰도와 실제 이익 추정치·공시 변화로 이어지는지 확인해야 합니다."
    )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "item_count": len(items),
        "usable_item_count": len(valid),
        "advisory_item_count": len(failed_rows),
        "average_impact_score": avg_score,
        "supportive_count": supportive_count,
        "caution_count": caution_count,
        "neutral_count": neutral_count,
        "directional_count": directional_count,
        "directional_breadth": round(directional_breadth * 100, 1),
        "news_direction_score": news_direction_score,
        "source_count": source_count,
        "successful_source_count": source_count,
        "expected_source_count": len(expected_sources),
        "failed_source_count": len(failed_sources),
        "source_coverage": source_coverage,
        "source_coverage_pct": source_coverage,
        "collection_errors": [f"{item.source}: {item.title}" for item in failed_rows[:12]],
        "label": label,
        "analysis_method": k("\\ud0a4\\uc6cc\\ub4dc \\ubc29\\ud5a5\\u00b7\\uc601\\ud5a5\\ub3c4 \\ubd84\\ub9ac + \\ucd9c\\ucc98 \\ucee4\\ubc84\\ub9ac\\uc9c0"),
        "analysis": analysis,
        "top_titles": top_titles,
    }


def collect_all_parallel(config: dict[str, Any]) -> list[CollectedItem]:
    fast_settings = {
        **config.get("settings", {}),
        "request_timeout_seconds": min(7, int(config.get("settings", {}).get("request_timeout_seconds", 8))),
    }
    fast_cfg = {**config, "settings": fast_settings}
    jobs: list[tuple[str, Any]] = []
    for source in fast_cfg.get("rss_sources", []):
        if source.get("enabled", True):
            jobs.append((f"RSS {source.get('name')}", lambda s=source: collect_rss({**fast_cfg, "rss_sources": [s]})))
    for source in fast_cfg.get("web_page_sources", []):
        if source.get("enabled", True):
            jobs.append((f"웹 {source.get('name')}", lambda s=source: collect_web_pages({**fast_cfg, "web_page_sources": [s]})))

    gdelt = fast_cfg.get("gdelt", {})
    gdelt_queries = [row for row in gdelt.get("queries", []) if row.get("enabled", True)]
    if gdelt_queries:
        # Rotate across all 10 GDELT topics by hour-of-day (3 per run in 1 gentle thread -> zero SSL throttling!)
        q_lim = max(1, int(gdelt.get("max_queries_per_run", 3)))
        offset = (datetime.now().hour * 3) % len(gdelt_queries)
        rotated = (gdelt_queries[offset:] + gdelt_queries[:offset])[:q_lim]
        jobs.append(("GDELT", lambda rot=rotated: collect_gdelt({**fast_cfg, "gdelt": {**gdelt, "queries": rot, "max_queries_per_run": len(rot)}})))

    naver = fast_cfg.get("naver_news", {})
    for query in naver.get("queries", []):
        if query.get("enabled", True):
            jobs.append((f"네이버 {query.get('name')}", lambda q=query: collect_naver_news({**fast_cfg, "naver_news": {**naver, "queries": [q]}})))

    # Dynamic per-watchlist & portfolio company-targeted news & RSS tracking
    tracked_stocks = _active_tracked_stocks()
    for st in tracked_stocks:
        jobs.append((f"종목네이버 {st['ticker']}", lambda s=st: collect_watchlist_naver_one(s, fast_cfg)))
        if st["market"] == "US":
            jobs.append((f"종목Finnhub {st['ticker']}", lambda s=st: collect_watchlist_finnhub_company_one(s, fast_cfg)))
    if tracked_stocks:
        jobs.append(("Yahoo 관심종목 통합", lambda: collect_watchlist_yahoo_batch(tracked_stocks, fast_cfg)))

    newsapi = fast_cfg.get("newsapi", {})
    for query in newsapi.get("queries", []):
        if query.get("enabled", True):
            jobs.append((f"NewsAPI {query.get('name')}", lambda q=query: collect_newsapi({**fast_cfg, "newsapi": {**newsapi, "queries": [q]}})))

    finnhub = fast_cfg.get("finnhub", {})
    for category in finnhub.get("categories", []):
        jobs.append((f"Finnhub {category}", lambda c=category: collect_finnhub_news({**fast_cfg, "finnhub": {**finnhub, "categories": [c]}})))

    for company in fast_cfg.get("sec_companies", []):
        if company.get("enabled", True):
            jobs.append((f"SEC {company.get('ticker')}", lambda row=company: collect_sec_filings({**fast_cfg, "sec_companies": [row]})))
    jobs.append(("OpenDART", lambda: collect_opendart(fast_cfg)))

    collected: list[CollectedItem] = []
    with ThreadPoolExecutor(max_workers=28) as executor:
        futures = {executor.submit(job): label for label, job in jobs}
        for future in as_completed(futures):
            label = futures[future]
            try:
                collected.extend(future.result())
            except Exception as exc:
                collected.append(advisory_item(label, "news", f"수집 실패: {exc}", "", "병렬 수집 오류"))
    return collected


def run_once() -> dict[str, Any]:
    config = load_json(CONFIG_PATH)
    DATA_DIR.mkdir(exist_ok=True)
    scrub_sensitive_urls_in_archives()
    items = collect_all_parallel(config)
    items = [item for item in dedupe_items(items) if not is_junk_title(item.title)]
    items.sort(key=lambda item: (item.impact_score, item.published), reverse=True)
    payload = {
        "summary": summarize(items, config),
        "items": [{**item.__dict__, "url": sanitize_public_url(item.url)} for item in items],
    }
    output_path = DATA_DIR / "daily_digest.json"
    archive_path = DATA_DIR / f"daily_digest_{datetime.now().strftime('%Y%m%d')}.json"
    usable_count = sum(1 for item in items if item.impact_score > 0 and item.stance != k("\\ud655\\uc778 \\ud544\\uc694"))
    if usable_count < 5 and output_path.exists():
        try:
            previous = json.loads(output_path.read_text(encoding="utf-8"))
            previous_usable = sum(
                1
                for item in previous.get("items", [])
                if float(item.get("impact_score", 0) or 0) > 0 and item.get("stance") != k("\\ud655\\uc778 \\ud544\\uc694")
            )
            if previous_usable >= 20:
                failed_path = DATA_DIR / f"daily_digest_failed_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
                failed_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
                previous.setdefault("summary", {})["cache_retained"] = True
                previous["summary"]["refresh_warning"] = k("\\uc2e0\\uaddc \\uc218\\uc9d1 \\uc720\\ud6a8 \\uc790\\ub8cc\\uac00 \\ubd80\\uc871\\ud574 \\uc9c1\\uc804 \\uc815\\uc0c1 \\uce90\\uc2dc\\ub97c \\uc720\\uc9c0\\ud588\\uc2b5\\ub2c8\\ub2e4.")
                return previous
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass
    tmp_out = output_path.with_suffix(f".{os.getpid()}.tmp")
    tmp_out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_out.replace(output_path)
    tmp_arch = archive_path.with_suffix(f".{os.getpid()}.tmp")
    tmp_arch.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_arch.replace(archive_path)
    return payload


def run_forever(hour: int, minute: int) -> None:
    while True:
        now = datetime.now()
        next_run = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if next_run <= now:
            next_run += timedelta(days=1)
        print(f"{k('\\ub2e4\\uc74c \\uc218\\uc9d1 \\uc2dc\\uac01')}: {next_run.isoformat(timespec='minutes')}")
        time.sleep(max(1, int((next_run - now).total_seconds())))
        payload = run_once()
        print(f"{payload['summary']['item_count']} {k('\\uac1c \\uc790\\ub8cc\\ub97c \\uc218\\uc9d1\\ud588\\uc2b5\\ub2c8\\ub2e4')}")


def main() -> None:
    parser = argparse.ArgumentParser(description=k("\\ud22c\\uc790 \\ucc38\\uace0 \\uc790\\ub8cc\\ub97c \\uc218\\uc9d1\\ud569\\ub2c8\\ub2e4."))
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--daily", action="store_true")
    parser.add_argument("--hour", type=int, default=7)
    parser.add_argument("--minute", type=int, default=30)
    args = parser.parse_args()
    if args.daily:
        run_forever(args.hour, args.minute)
    else:
        print(json.dumps(run_once()["summary"], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
