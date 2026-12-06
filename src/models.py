from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class RawGitHubRepo:
    full_name: str
    url: str
    description: str
    language: str = ""
    stars: int = 0
    stars_today: str = ""
    topics: List[str] = field(default_factory=list)
    source_tag: str = ""  # trending_daily / trending_weekly / search_recent / search_low_altitude
    readme_excerpt: str = ""


@dataclass
class RawFeedItem:
    title: str
    url: str
    source_name: str
    category: str  # 国内外大事 / 政经外交军事 / 低空经济与前沿科技 / 财经与商业 / 硬核文章 / 人文杂谈
    summary: str = ""
    published: str = ""
    lang: str = "zh"  # zh / en
    score: int = 0  # optional popularity score (e.g. HN points)


@dataclass
class CuratedGitHubRepo:
    full_name: str
    url: str
    chinese_title: str
    track: str  # 实用工具与AI / 低空与工科 / 破圈脑洞
    language: str
    stars: str
    difficulty: str  # 低 / 中 / 中高
    plain_intro: str
    tech_stack_note: str
    ai_remix_idea: str
    why_recommended: str
    item_id: str = ""


@dataclass
class CuratedNewsItem:
    title: str
    url: str
    source_name: str
    section: str  # 国内外大事 / 政经·外交·军事 / 低空经济与前沿科技 / 财经与商业
    summary: str
    insight: str
    is_english_source: bool = False


@dataclass
class CuratedArticle:
    title: str
    url: str
    source_name: str
    category: str  # 财报与经济 / 政评与深度 / 故事与哲理 / 科技与杂谈
    reading_time: str
    digest: str
    highlight_quote: str
    why_recommended: str
    is_english_source: bool = False
    item_id: str = ""


@dataclass
class DigestReport:
    date_str: str
    editor_note: str
    daily_spark: str
    github_repos: List[CuratedGitHubRepo] = field(default_factory=list)
    news_items: List[CuratedNewsItem] = field(default_factory=list)
    articles: List[CuratedArticle] = field(default_factory=list)
    source_stats: dict = field(default_factory=dict)
    bookmark_base_url: str = ""
