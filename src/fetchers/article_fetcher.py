from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Set

import requests

from src.fetchers.rss_common import fetch_rss_batch
from src.models import RawFeedItem
from src.storage import normalize_url_key

logger = logging.getLogger(__name__)


def _fetch_hn_item(session: requests.Session, item_id: int) -> dict | None:
    timeout = getattr(session, "request_timeout", 12)
    try:
        resp = session.get(
            f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json",
            timeout=timeout,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return None


def fetch_hacker_news_articles(
    session: requests.Session,
    seen_keys: Set[str],
    limit: int = 18,
    min_score: int = 80,
) -> List[RawFeedItem]:
    """抓取 Hacker News 高分热门文章（排除纯 GitHub 仓库链接，留给 GitHub 板块）。"""
    timeout = getattr(session, "request_timeout", 15)
    results: List[RawFeedItem] = []
    try:
        resp = session.get(
            "https://hacker-news.firebaseio.com/v0/topstories.json",
            timeout=timeout,
        )
        resp.raise_for_status()
        story_ids = (resp.json() or [])[:45]
    except Exception as exc:
        logger.warning("获取 Hacker News topstories 失败: %s", exc)
        return []

    raw_items: List[dict] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(_fetch_hn_item, session, sid) for sid in story_ids]
        for fut in as_completed(futures):
            data = fut.result()
            if data:
                raw_items.append(data)

    raw_items.sort(key=lambda x: int(x.get("score") or 0), reverse=True)
    for data in raw_items:
        url = (data.get("url") or "").strip()
        title = (data.get("title") or "").strip()
        score = int(data.get("score") or 0)
        if not url or not title or score < min_score:
            continue
        if "github.com/" in url.lower():
            continue
        if url in seen_keys or normalize_url_key(url) in seen_keys:
            continue
        results.append(
            RawFeedItem(
                title=title,
                url=url,
                source_name="Hacker News",
                category="科技与深度杂谈",
                summary=f"Hacker News 热门讨论（{score} 赞，{data.get('descendants', 0)} 条评论）",
                lang="en",
                score=score,
            )
        )
        if len(results) >= limit:
            break

    logger.info("Hacker News 热门文章抓取完成: %d 篇", len(results))
    return results


def collect_article_candidates(
    session: requests.Session,
    seen_keys: Set[str],
    articles_cfg: dict,
) -> List[RawFeedItem]:
    feeds = articles_cfg.get("feeds", [])
    lookback_days = int(articles_cfg.get("lookback_days", 14))
    rss_items = fetch_rss_batch(
        session=session,
        feeds=feeds,
        lookback_days=lookback_days,
        seen_keys=seen_keys,
        max_workers=8,
    )

    hn_items: List[RawFeedItem] = []
    if articles_cfg.get("enable_hacker_news", True):
        hn_items = fetch_hacker_news_articles(
            session=session,
            seen_keys=seen_keys,
            limit=int(articles_cfg.get("hn_limit", 16)),
            min_score=int(articles_cfg.get("hn_min_score", 80)),
        )

    dedup: Dict[str, RawFeedItem] = {}
    for item in rss_items + hn_items:
        if item.url not in dedup:
            dedup[item.url] = item

    candidates = list(dedup.values())
    logger.info("文章候选条目采集完成: 共 %d 篇（去重后）", len(candidates))
    return candidates
