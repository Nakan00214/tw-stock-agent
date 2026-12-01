"""Taiwan stock news & MOPS material disclosure aggregator."""

from __future__ import annotations

import html
import re
import urllib.parse
import xml.etree.ElementTree as ET

from tw_stock_agent.models import NewsItem
from tw_stock_agent.utils.http import HttpClient


GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"


def _clean_title(raw: str) -> str:
    text = html.unescape(raw or "").strip()
    text = re.sub(r"\s+", " ", text)
    return text


class NewsCollector:
    def __init__(self, http: HttpClient) -> None:
        self.http = http

    def fetch_google_news(self, query: str, limit: int = 5) -> list[NewsItem]:
        encoded_q = urllib.parse.quote(query)
        url = f"{GOOGLE_NEWS_RSS}?q={encoded_q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
        try:
            xml_text = self.http.get_text(url, timeout=10.0)
            root = ET.fromstring(xml_text)
        except Exception:
            return []

        items: list[NewsItem] = []
        for item in root.findall(".//item"):
            title = _clean_title(item.findtext("title") or "")
            link = (item.findtext("link") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            source_el = item.find("source")
            source = (source_el.text or "").strip() if source_el is not None else "Google News"
            if not title:
                continue
            # Strip trailing " - SourceName" from Google News titles if redundant
            if source and title.endswith(f" - {source}"):
                title = title[: -len(f" - {source}")].strip()
            items.append(
                NewsItem(
                    title=title,
                    source=source,
                    published=pub_date[:16],
                    url=link,
                    category="news",
                )
            )
            if len(items) >= limit:
                break
        return items

    def fetch_market_headlines(self, limit: int = 5) -> list[NewsItem]:
        items = self.fetch_google_news("台股 加權指數 三大法人", limit=limit)
        if len(items) < limit:
            extra = self.fetch_google_news("美股 費半 台積電 ADR", limit=limit - len(items))
            seen = {i.title for i in items}
            for e in extra:
                if e.title not in seen:
                    items.append(e)
                    seen.add(e.title)
        return items[:limit]

    def fetch_stock_catalysts(
        self,
        code: str,
        name: str,
        mops_disclosures: dict[str, list[NewsItem]],
        limit: int = 3,
        market: str = "TWSE",
    ) -> list[NewsItem]:
        results: list[NewsItem] = []
        if market != "US":
            for m in mops_disclosures.get(code, [])[:2]:
                results.append(m)
        remaining = max(0, limit - len(results))
        if remaining > 0:
            query = f"{code} 美股 ETF" if market == "US" else f"{code} {name}"
            news = self.fetch_google_news(query, limit=remaining)
            results.extend(news)
        return results[:limit]
