"""Current headlines from public RSS feeds: title, source, time and a link to the publisher. No story text."""

import html
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from threading import Lock
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

LOG = logging.getLogger(__name__)
MAX_AGE = 15 * 60
RETRY_AGE = 60  # while some publisher has never answered
MAX_BYTES = 1_500_000
PER_SOURCE = 12
# market, publisher, the only domain its links may point to, feed address
FEEDS = (
    ("US", "SEC", "sec.gov", "https://www.sec.gov/news/pressreleases.rss"),
    ("US", "CNBC", "cnbc.com", "https://www.cnbc.com/id/10000664/device/rss/rss.html"),
    ("MX", "El Financiero", "elfinanciero.com.mx",
     "https://www.elfinanciero.com.mx/arc/outboundfeeds/rss/category/mercados/?outputType=xml"),
    ("MX", "Expansión", "expansion.mx", "https://expansion.mx/rss/mercados"),
    ("RO", "Ziarul Financiar", "zf.ro", "https://www.zf.ro/rss/burse-fonduri-mutuale"),
)
_lock = Lock()
_cache = {}  # feed address -> headlines from its last good read
_checked = None


def reset():
    global _checked
    with _lock:
        _cache.clear()
        _checked = None


def read(url):
    request = Request(url, headers={"User-Agent": "NewsReader/1.0"})
    with urlopen(request, timeout=7) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Feed too large")
    return data


def parse(raw, market, source, domain):
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ValueError("Feed declares a document type")
    headlines = []
    for item in ElementTree.fromstring(raw).iter("item"):
        title = html.unescape(item.findtext("title") or "")
        title = " ".join(re.sub(r"<[^>]*>", "", title).split())[:200]
        url = (item.findtext("link") or "").strip()
        link = urlsplit(url)
        host = (link.hostname or "").lower()
        if not title or link.scheme != "https" or not (host == domain or host.endswith("." + domain)):
            continue
        try:
            published = int(parsedate_to_datetime(item.findtext("pubDate") or "").timestamp())
        except (TypeError, ValueError, IndexError):
            continue
        headlines.append({"title": title, "url": url, "source": source, "market": market, "published": published})
    return sorted(headlines, key=lambda row: row["published"], reverse=True)[:PER_SOURCE]


def _load(feed):
    market, source, domain, url = feed
    try:
        return url, parse(read(url), market, source, domain)
    except Exception as failure:  # one unreachable or malformed publisher must not empty the page
        LOG.warning("News feed %s unavailable: %s", source, type(failure).__name__)
        return url, None


def latest(timestamp=None):
    """Headlines newest first, refreshed at most every MAX_AGE seconds."""
    global _checked
    if os.environ.get("PILOT_NEWS_FEEDS") != "1":
        return []
    timestamp = time.time() if timestamp is None else timestamp
    with _lock:
        limit = MAX_AGE if len(_cache) == len(FEEDS) else RETRY_AGE
        if _checked is None or timestamp - _checked > limit:
            _checked = timestamp
            with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
                for url, headlines in pool.map(_load, FEEDS):
                    if headlines:
                        _cache[url] = headlines
        return sorted((row for rows in _cache.values() for row in rows),
                      key=lambda row: row["published"], reverse=True)
