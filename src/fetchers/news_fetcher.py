from __future__ import annotations

import logging
from typing import List, Set

import requests

from src.fetchers.rss_common import fetch_rss_batch
from src.models import RawFeedItem

logger = logging.getLogger(__name__)


def collect_news_candidates(
    session: requests.Session,
    seen_keys: Set[str],
    news_cfg: dict,
) -> List[RawFeedItem]:
    feeds = news_cfg.get("feeds", [])
    lookback_days = int(news_cfg.get("lookback_days", 3))
    items = fetch_rss_batch(
        session=session,
        feeds=feeds,
        lookback_days=lookback_days,
        seen_keys=seen_keys,
        max_workers=8,
    )
    logger.info("新闻候选条目采集完成: 共 %d 条（去重后）", len(items))
    return items
