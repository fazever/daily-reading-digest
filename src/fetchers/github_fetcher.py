from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Dict, List, Set

import requests
from bs4 import BeautifulSoup

from src.models import RawGitHubRepo

logger = logging.getLogger(__name__)


def _parse_int(text: str) -> int:
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else 0


def fetch_github_trending(
    session: requests.Session, since: str = "daily", limit: int = 20
) -> List[RawGitHubRepo]:
    url = f"https://github.com/trending?since={since}"
    timeout = getattr(session, "request_timeout", 15)
    repos: List[RawGitHubRepo] = []
    try:
        resp = session.get(url, timeout=timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for article in soup.select("article.Box-row")[:limit]:
            h2_a = article.select_one("h2 a")
            if not h2_a or not h2_a.get("href"):
                continue
            href = h2_a["href"].strip()
            full_name = href.lstrip("/")
            repo_url = f"https://github.com/{full_name}"

            desc_el = article.select_one("p")
            description = desc_el.get_text(" ", strip=True) if desc_el else ""

            lang_el = article.select_one("span[itemprop='programmingLanguage']")
            language = lang_el.get_text(strip=True) if lang_el else ""

            star_links = article.select("a.Link--muted")
            stars = _parse_int(star_links[0].get_text(strip=True)) if star_links else 0

            today_el = article.select_one("span.d-inline-block.float-sm-right")
            stars_today = today_el.get_text(" ", strip=True) if today_el else ""

            repos.append(
                RawGitHubRepo(
                    full_name=full_name,
                    url=repo_url,
                    description=description,
                    language=language,
                    stars=stars,
                    stars_today=stars_today,
                    source_tag=f"trending_{since}",
                )
            )
    except Exception as exc:
        logger.warning("抓取 GitHub Trending (%s) 失败: %s", since, exc)
    return repos


def fetch_github_search(
    session: requests.Session,
    query: str,
    source_tag: str,
    limit: int = 12,
    github_token: str | None = None,
) -> List[RawGitHubRepo]:
    timeout = getattr(session, "request_timeout", 15)
    headers = {"Accept": "application/vnd.github+json"}
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"

    repos: List[RawGitHubRepo] = []
    try:
        resp = session.get(
            "https://api.github.com/search/repositories",
            params={"q": query, "sort": "stars", "order": "desc", "per_page": limit},
            headers=headers,
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("items", []):
            full_name = item.get("full_name", "")
            if not full_name:
                continue
            repos.append(
                RawGitHubRepo(
                    full_name=full_name,
                    url=item.get("html_url", f"https://github.com/{full_name}"),
                    description=(item.get("description") or "").strip(),
                    language=item.get("language") or "",
                    stars=int(item.get("stargazers_count") or 0),
                    topics=list(item.get("topics") or [])[:6],
                    source_tag=source_tag,
                )
            )
    except Exception as exc:
        logger.warning("GitHub Search API (%s) 失败: %s", source_tag, exc)
    return repos


def collect_github_candidates(
    session: requests.Session,
    seen_keys: Set[str],
    github_cfg: dict,
) -> List[RawGitHubRepo]:
    """聚合多维度 GitHub 热门项目候选池，并过滤已推送过的仓库。"""
    token = github_cfg.get("token") or None
    all_repos: List[RawGitHubRepo] = []

    all_repos.extend(fetch_github_trending(session, since="daily", limit=20))
    all_repos.extend(fetch_github_trending(session, since="weekly", limit=15))

    recent_date = (datetime.utcnow() - timedelta(days=14)).strftime("%Y-%m-%d")
    all_repos.extend(
        fetch_github_search(
            session,
            query=f"created:>{recent_date} stars:>60",
            source_tag="search_recent_viral",
            limit=12,
            github_token=token,
        )
    )

    domain_query = github_cfg.get(
        "domain_query",
        "(drone OR uav OR evtol OR px4 OR ardupilot OR robotics OR flight) stars:>80",
    )
    pushed_date = (datetime.utcnow() - timedelta(days=30)).strftime("%Y-%m-%d")
    all_repos.extend(
        fetch_github_search(
            session,
            query=f"{domain_query} pushed:>{pushed_date}",
            source_tag="search_low_altitude_engineering",
            limit=10,
            github_token=token,
        )
    )

    dedup: Dict[str, RawGitHubRepo] = {}
    for repo in all_repos:
        key = repo.full_name.lower()
        if key in seen_keys or key in dedup:
            continue
        if not repo.description and not repo.topics:
            continue
        dedup[key] = repo

    candidates = list(dedup.values())
    logger.info("GitHub 候选项目采集完成: 共 %d 个（去重后）", len(candidates))
    return candidates
