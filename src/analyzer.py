from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List, Tuple

import requests

from src.models import (
    CuratedArticle,
    CuratedGitHubRepo,
    CuratedNewsItem,
    RawFeedItem,
    RawGitHubRepo,
)
from src.storage import normalize_url_key

logger = logging.getLogger(__name__)


def _extract_json(text: str) -> Dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def _match_feed_item(
    entry: Dict[str, Any],
    url_map: Dict[str, RawFeedItem],
    title_map: Dict[str, RawFeedItem],
) -> RawFeedItem | None:
    """严格通过原样 url 或 original_title 匹配候选条目，彻底杜绝链接张冠李戴。"""
    raw_url = str(entry.get("url") or "").strip()
    if raw_url:
        if raw_url in url_map:
            return url_map[raw_url]
        norm_url = normalize_url_key(raw_url)
        for k, v in url_map.items():
            if normalize_url_key(k) == norm_url:
                return v

    orig_title = str(entry.get("original_title") or "").strip().lower()
    if orig_title:
        if orig_title in title_map:
            return title_map[orig_title]
        head_title = orig_title.split("—")[0].strip()
        if head_title and head_title in title_map:
            return title_map[head_title]

    return None


class DeepSeekAnalyzer:
    """使用 DeepSeek OpenAI 兼容接口进行多板块筛选、翻译与深度点评。"""

    def __init__(self, llm_cfg: dict, user_profile: str, session: requests.Session) -> None:
        self.base_url = (llm_cfg.get("base_url") or "https://api.deepseek.com/v1").rstrip("/")
        self.api_key = os.getenv("DAILY_DIGEST_LLM_API_KEY") or llm_cfg.get("api_key", "")
        self.model = llm_cfg.get("model") or "deepseek-chat"
        self.timeout = int(llm_cfg.get("timeout", 90))
        self.user_profile = user_profile.strip()
        self.session = session

        if not self.api_key:
            raise ValueError("未配置 DeepSeek API Key，请检查 config.yaml 或环境变量 DAILY_DIGEST_LLM_API_KEY。")

    def _call_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 4096) -> Dict[str, Any]:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.4,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        resp = self.session.post(url, headers=headers, json=payload, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return _extract_json(content)

    def curate_github(
        self,
        candidates: List[RawGitHubRepo],
        target_count: int = 7,
        recent_titles: List[str] | None = None,
    ) -> List[CuratedGitHubRepo]:
        if not candidates:
            return []

        pool = candidates[:55]
        repo_map = {r.full_name.lower(): r for r in pool}
        lines = []
        for r in pool:
            topics_str = ", ".join(r.topics) if r.topics else ""
            lines.append(
                f"- full_name: {r.full_name} | Lang:{r.language or 'N/A'} | Stars:{r.stars} ({r.stars_today}) "
                f"| Tag:{r.source_tag} | Topics:{topics_str} | Desc:{r.description[:240]}"
            )

        system_prompt = (
            "你是一位既懂工程开发又极擅长用大白话讲清技术的个人技术策展人。"
            "你的读者画像如下：\n"
            f"{self.user_profile}\n\n"
            "请从候选 GitHub 项目中精选最适合读者的项目，并严格以 JSON 格式输出。"
            "【极其重要】每条结果的 full_name 必须原样复制候选列表中的 full_name（如 owner/repo），绝对不能填错或张冠李戴！"
        )
        user_prompt = (
            f"请从以下 {len(pool)} 个 GitHub 热门项目中，精选 {target_count} 个项目。\n"
            "选品配比要求：\n"
            "1) 2~3 个「实用工具与AI」：日常能直接用上、AI 应用/Agent/效率脚本、好玩且上手门槛不高。\n"
            "2) 1~2 个「低空与工科」：与无人机/飞控/仿真/机器人/硬件/可视化/工科学习沾边，但不能晦涩难懂。\n"
            "3) 2 个左右「破圈脑洞」：能让读者走出舒适区、拓宽眼界和思维方式的跨界创意项目。\n"
            "4) 避开纯企业级超重型后端底座、纯刷榜无实质内容的列表仓库。\n"
            + (
                "\n以下项目主题最近已推送过，请避免重复推荐同类或同一项目：\n- "
                + "\n- ".join(recent_titles[:30])
                + "\n"
                if recent_titles
                else ""
            )
            + "\n请严格输出 JSON，格式如下：\n"
            "{\n"
            '  "items": [\n'
            "    {\n"
            '      "full_name": "原样复制候选列表中的 owner/repo",\n'
            '      "chinese_title": "简短有吸引力的中文一句话标题",\n'
            '      "track": "实用工具与AI 或 低空与工科 或 破圈脑洞",\n'
            '      "difficulty": "低 或 中 或 中高",\n'
            '      "plain_intro": "80~130字大白话介绍：它是干嘛的、解决什么痛点、为什么最近火",\n'
            '      "tech_stack_note": "40~70字：顺带用大白话科普它用到的主要技术栈，帮读者边看边建立技术认知",\n'
            '      "ai_remix_idea": "60~100字：如果读者用 AI 辅助写代码，如何复刻一个简化版或结合自己专业/生活场景做魔改",\n'
            '      "why_recommended": "一句话点明今天为什么挑它"\n'
            "    }\n"
            "  ]\n"
            "}\n\n"
            "候选项目列表：\n" + "\n".join(lines)
        )

        try:
            result = self._call_json(system_prompt, user_prompt, max_tokens=4096)
        except Exception as exc:
            logger.error("DeepSeek GitHub 策展失败: %s", exc)
            return []

        curated: List[CuratedGitHubRepo] = []
        used_keys = set()
        for entry in result.get("items", []):
            raw_name = str(entry.get("full_name") or "").strip().lower()
            raw = repo_map.get(raw_name)
            if raw is None and raw_name:
                # 若仅返回了仓库短名，仅在候选池中唯一匹配时才接受
                short = raw_name.split("/")[-1]
                matches = [r for k, r in repo_map.items() if k.split("/")[-1] == short]
                if len(matches) == 1:
                    raw = matches[0]
            if raw is None:
                logger.warning("GitHub 策展跳过无法精确匹配的仓库: %r", entry.get("full_name"))
                continue
            key = raw.full_name.lower()
            if key in used_keys:
                continue
            used_keys.add(key)
            stars_text = f"{raw.stars:,}" + (f" ({raw.stars_today})" if raw.stars_today else "")
            curated.append(
                CuratedGitHubRepo(
                    full_name=raw.full_name,
                    url=raw.url,
                    chinese_title=str(entry.get("chinese_title") or raw.full_name).strip(),
                    track=str(entry.get("track") or "实用工具与AI").strip(),
                    language=raw.language or "多语言",
                    stars=stars_text,
                    difficulty=str(entry.get("difficulty") or "中").strip(),
                    plain_intro=str(entry.get("plain_intro") or raw.description).strip(),
                    tech_stack_note=str(entry.get("tech_stack_note") or "").strip(),
                    ai_remix_idea=str(entry.get("ai_remix_idea") or "").strip(),
                    why_recommended=str(entry.get("why_recommended") or "").strip(),
                )
            )
        logger.info("DeepSeek 精选 GitHub 项目完成: %d 个", len(curated))
        return curated

    def curate_news(
        self,
        candidates: List[RawFeedItem],
        target_count: int = 18,
        recent_titles: List[str] | None = None,
    ) -> List[CuratedNewsItem]:
        if not candidates:
            return []

        pool = candidates[:95]
        url_map = {item.url.strip(): item for item in pool}
        title_map = {item.title.strip().lower(): item for item in pool}
        lines = []
        for item in pool:
            lines.append(
                f"- url: {item.url.strip()} | ({item.category} | {item.source_name} | {item.lang}) "
                f"title: {item.title} — {item.summary[:200]}"
            )

        system_prompt = (
            "你是一位视野开阔、客观犀利的个人早报主编。你的读者画像如下：\n"
            f"{self.user_profile}\n\n"
            "请从候选新闻中去重（同一事件只保留信息最全的一条），挑选高价值新闻，全部编译成自然流畅的简体中文，严格输出 JSON。"
            "【极其重要】每条结果的 url 和 original_title 必须原样复制自对应的那条候选新闻，绝对不能混用其他条目的链接！"
        )
        user_prompt = (
            f"请从以下 {len(pool)} 条候选新闻中，精选 {target_count} 条最具价值的当日新闻，均匀覆盖以下 4 个分区（每个分区 4~5 条）：\n"
            "- 「国内外大事」\n"
            "- 「政经·外交·军事」\n"
            "- 「低空经济与前沿科技」（重点关注无人机、eVTOL、低空政策、航天航空、AI 与硬科技）\n"
            "- 「财经与商业」\n\n"
            "要求：\n"
            "1) 英文新闻务必翻译成地道的中文标题与摘要，不得生硬机翻。\n"
            "2) 同一事件若有多家媒体报道，只选一条最有信息量的。\n"
            "3) 每条除了核心事实摘要（60~100字），必须给出一句「DeepSeek 点评」（背景补充、深层影响或与读者的关联）。\n"
            "4) 务必原样回传对应候选条目的 url 与 original_title，确保链接与正文 100% 一致。\n"
            "5) 【跨天去重】若某条候选新闻与下方「近几日已推送新闻」讲的是同一件事（即使换了不同媒体报道），请直接跳过不要重复选，除非有重大新进展。\n"
            + (
                "\n近几日已推送新闻（请避开重复事件）：\n- "
                + "\n- ".join(recent_titles[:50])
                + "\n"
                if recent_titles
                else ""
            )
            + "\n请严格输出 JSON：\n"
            "{\n"
            '  "items": [\n'
            "    {\n"
            '      "url": "原样复制该条新闻的 url",\n'
            '      "original_title": "原样复制该条新闻的原始 title",\n'
            '      "section": "国内外大事 或 政经·外交·军事 或 低空经济与前沿科技 或 财经与商业",\n'
            '      "title": "流畅的中文新闻标题",\n'
            '      "summary": "60~100字核心事实摘要",\n'
            '      "insight": "30~60字背景解读或影响点评"\n'
            "    }\n"
            "  ]\n"
            "}\n\n"
            "候选新闻列表：\n" + "\n".join(lines)
        )

        try:
            result = self._call_json(system_prompt, user_prompt, max_tokens=5000)
        except Exception as exc:
            logger.error("DeepSeek 新闻策展失败: %s", exc)
            return []

        curated: List[CuratedNewsItem] = []
        used_urls = set()
        for entry in result.get("items", []):
            raw = _match_feed_item(entry, url_map, title_map)
            if raw is None:
                logger.warning(
                    "新闻策展跳过无法精确匹配的条目: url=%r, original_title=%r",
                    entry.get("url"),
                    entry.get("original_title"),
                )
                continue
            key = raw.url.strip()
            if key in used_urls:
                continue
            used_urls.add(key)
            curated.append(
                CuratedNewsItem(
                    title=str(entry.get("title") or raw.title).strip(),
                    url=raw.url,
                    source_name=raw.source_name,
                    section=str(entry.get("section") or "国内外大事").strip(),
                    summary=str(entry.get("summary") or raw.summary).strip(),
                    insight=str(entry.get("insight") or "").strip(),
                    is_english_source=(raw.lang == "en"),
                )
            )
        logger.info("DeepSeek 精选新闻完成: %d 条", len(curated))
        return curated

    def curate_articles(
        self,
        candidates: List[RawFeedItem],
        github_titles: List[str],
        news_titles: List[str],
        target_count: int = 7,
        recent_titles: List[str] | None = None,
    ) -> Tuple[List[CuratedArticle], str, str]:
        """精选近期热门文章，并顺带生成今日早报卷首导语与一句话启发。"""
        if not candidates:
            return [], "早安！今日为你整理了最新的开源项目与世界动态，慢慢看。", "保持好奇，边做边学。"

        pool = candidates[:75]
        url_map = {item.url.strip(): item for item in pool}
        title_map = {item.title.strip().lower(): item for item in pool}
        lines = []
        for item in pool:
            score_tag = f" | 热度:{item.score}" if item.score else ""
            lines.append(
                f"- url: {item.url.strip()} | ({item.category} | {item.source_name} | {item.lang}{score_tag}) "
                f"title: {item.title} — {item.summary[:240]}"
            )

        system_prompt = (
            "你是一位品味极佳的深度阅读选编，既懂财经商业和时政评论，也欣赏有温度的短篇故事、人生哲理与科技人文杂谈。"
            "你的读者画像如下：\n"
            f"{self.user_profile}\n\n"
            "读者希望一天之内可以慢慢看，内容要充实有读头，英文文章必须提炼成自然流畅的中文精华导读。请严格输出 JSON。"
            "【极其重要】每条结果的 url 和 original_title 必须原样复制自对应的那篇候选文章，绝对不能混用其他文章的链接！"
        )
        context_hint = (
            f"今日已选 GitHub 主题预览：{'; '.join(github_titles[:5])}\n"
            f"今日已选新闻主题预览：{'; '.join(news_titles[:6])}\n"
        )
        user_prompt = (
            f"请从以下 {len(pool)} 篇候选文章中，精选 {target_count} 篇近期热门且值得一读的文章。\n"
            "题材搭配要求（硬核思考与轻松人文兼具）：\n"
            "- 「财报与经济」：财报分析、宏观经济预测、商业模式拆解\n"
            "- 「政评与深度」：国际政治评论、社会深度观察\n"
            "- 「故事与哲理」：热门短篇故事、人生思考、心理/人文随笔\n"
            "- 「科技与杂谈」：科技文化、AI 思考、效率方法、有趣杂谈\n\n"
            "同时请结合今天整期内容，写一段温暖利落的卷首导语（editor_note，60~100字）和一句「今日灵感火花」（daily_spark，20~40字）。\n"
            f"{context_hint}"
            + (
                "近两周已推送文章（请避开同一篇或高度重复主题）：\n- "
                + "\n- ".join(recent_titles[:35])
                + "\n"
                if recent_titles
                else ""
            )
            + "\n请严格输出 JSON：\n"
            "{\n"
            '  "editor_note": "今日早报导语，串联今天的看点",\n'
            '  "daily_spark": "今日一句话思考或启发",\n'
            '  "items": [\n'
            "    {\n"
            '      "url": "原样复制该篇文章的 url",\n'
            '      "original_title": "原样复制该篇文章的原始 title",\n'
            '      "category": "财报与经济 或 政评与深度 或 故事与哲理 或 科技与杂谈",\n'
            '      "title": "流畅有吸引力的中文标题",\n'
            '      "reading_time": "例如：约 5 分钟",\n'
            '      "digest": "120~200字中文精华导读：讲清核心论点、关键论据或故事脉络，让读者不点原文也有收获",\n'
            '      "highlight_quote": "一句提炼出的核心金句或耐人寻味的观点",\n'
            '      "why_recommended": "一句话说明为什么推荐给今天的你"\n'
            "    }\n"
            "  ]\n"
            "}\n\n"
            "候选文章列表：\n" + "\n".join(lines)
        )

        try:
            result = self._call_json(system_prompt, user_prompt, max_tokens=5000)
        except Exception as exc:
            logger.error("DeepSeek 文章策展失败: %s", exc)
            return [], "早安！今日阅读材料已送达，祝今天充实愉快。", "保持好奇，边做边学。"

        curated: List[CuratedArticle] = []
        used_urls = set()
        for entry in result.get("items", []):
            raw = _match_feed_item(entry, url_map, title_map)
            if raw is None:
                logger.warning(
                    "文章策展跳过无法精确匹配的条目: url=%r, original_title=%r",
                    entry.get("url"),
                    entry.get("original_title"),
                )
                continue
            key = raw.url.strip()
            if key in used_urls:
                continue
            used_urls.add(key)
            curated.append(
                CuratedArticle(
                    title=str(entry.get("title") or raw.title).strip(),
                    url=raw.url,
                    source_name=raw.source_name,
                    category=str(entry.get("category") or "科技与杂谈").strip(),
                    reading_time=str(entry.get("reading_time") or "约 5 分钟").strip(),
                    digest=str(entry.get("digest") or raw.summary).strip(),
                    highlight_quote=str(entry.get("highlight_quote") or "").strip(),
                    why_recommended=str(entry.get("why_recommended") or "").strip(),
                    is_english_source=(raw.lang == "en"),
                )
            )

        editor_note = str(result.get("editor_note") or "早安！今日份的开源灵感、世界新闻与深度阅读已为你备好，一天之内慢慢看。").strip()
        daily_spark = str(result.get("daily_spark") or "把每一次好奇，变成一个用 AI 亲手试出来的小实验。").strip()
        logger.info("DeepSeek 精选文章完成: %d 篇", len(curated))
        return curated, editor_note, daily_spark
