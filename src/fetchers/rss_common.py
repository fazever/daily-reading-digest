from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Dict, List, Set

import feedparser
import requests
from bs4 import BeautifulSoup

from src.models import RawFeedItem
from src.storage import normalize_url_key

logger = logging.getLogger(__name__)


def clean_html(raw: str, max_chars: int = 500) -> str:
    if not raw:
        return ""
    soup = BeautifulSoup(raw, "html.parser")
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "..."
    return text


def _parse_entry_datetime(entry: dict) -> datetime | None:
    for field in ("published_parsed", "updated_parsed"):
        tp = entry.get(field)
        if tp:
            try:
                return datetime(*tp[:6], tzinfo=timezone.utc)
            except Exception:
                pass
    for field in ("published", "updated"):
        raw = entry.get(field)
        if raw:
            try:
                dt = parsedate_to_datetime(raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass
    return None


def fetch_single_rss(
    session: requests.Session,
    feed_cfg: dict,
    lookback_days: int,
) -> List[RawFeedItem]:
    if not feed_cfg.get("enabled", True):
        return []

    name = feed_cfg["name"]
    url = feed_cfg["url"]
    category = feed_cfg.get("category", "综合")
    lang = feed_cfg.get("lang", "zh")
    max_items = int(feed_cfg.get("max_items", 10))
    timeout = getattr(session, "request_timeout", 15)

    items: List[RawFeedItem] = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)

    try:
        resp = session.get(url, timeout=timeout)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
        for entry in parsed.entries:
            title = clean_html(entry.get("title", ""), max_chars=200)
            link = (entry.get("link") or "").strip()
            if not title or not link:
                continue

            dt = _parse_entry_datetime(entry)
            if dt and dt < cutoff:
                continue

            raw_summary = ""
            if entry.get("summary"):
                raw_summary = entry["summary"]
            elif entry.get("content") and isinstance(entry["content"], list):
                raw_summary = entry["content"][0].get("value", "")

            summary = clean_html(raw_summary, max_chars=450)
            published_str = dt.strftime("%Y-%m-%d %H:%M") if dt else ""

            items.append(
                RawFeedItem(
                    title=title,
                    url=link,
                    source_name=name,
                    category=category,
                    summary=summary,
                    published=published_str,
                    lang=lang,
                )
            )
            if len(items) >= max_items:
                break
        logger.info("RSS [%s] 成功抓取 %d 条", name, len(items))
    except Exception as exc:
        logger.warning("RSS [%s] (%s) 抓取失败: %s", name, url, exc)

    return items


def fetch_rss_batch(
    session: requests.Session,
    feeds: List[dict],
    lookback_days: int,
    seen_keys: Set[str],
    max_workers: int = 8,
) -> List[RawFeedItem]:
    collected: List[RawFeedItem] = []
    enabled_feeds = [f for f in feeds if f.get("enabled", True)]
    if not enabled_feeds:
        return []

    with ThreadPoolExecutor(max_workers=min(max_workers, len(enabled_feeds))) as pool:
        futures = {
            pool.submit(fetch_single_rss, session, cfg, lookback_days): cfg["name"]
            for cfg in enabled_feeds
        }
        for fut in as_completed(futures):
            try:
                collected.extend(fut.result())
            except Exception as exc:
                logger.warning("RSS 并发任务异常 (%s): %s", futures[fut], exc)

    dedup: Dict[str, RawFeedItem] = {}
    for item in collected:
        raw_key = item.url.strip()
        norm_key = normalize_url_key(raw_key)
        if raw_key in seen_keys or norm_key in seen_keys or norm_key in dedup:
            continue
        dedup[norm_key] = item
    return list(dedup.values())
