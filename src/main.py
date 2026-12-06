from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

import yaml

from src.analyzer import DeepSeekAnalyzer
from src.fetchers.article_fetcher import collect_article_candidates
from src.fetchers.github_fetcher import collect_github_candidates
from src.fetchers.http_client import build_session
from src.fetchers.news_fetcher import collect_news_candidates
from src.mailer import render_html_digest, save_local_html, send_email_digest
from src.models import DigestReport
from src.storage import SeenStorage, make_item_id


def setup_logging(log_path: str | Path) -> None:
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(path, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def load_config(config_path: Path) -> Dict[str, Any]:
    if not config_path.exists():
        raise FileNotFoundError(f"未找到配置文件: {config_path}")
    with config_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily Reading Digest — 个人每日伴读日报")
    parser.add_argument("--config", default="config.yaml", help="配置文件路径（默认 config.yaml）")
    parser.add_argument("--dry-run", action="store_true", help="试运行：仅生成本地 HTML，不发邮件、不写去重库")
    parser.add_argument("--test-sources", action="store_true", help="仅测试各信息源抓取连通性，不调用大模型")
    args = parser.parse_args()

    cfg = load_config(Path(args.config))
    general = cfg.get("general", {})
    setup_logging(general.get("log_path", "logs/digest.log"))
    logger = logging.getLogger("daily_digest")

    session = build_session(
        timeout=int(general.get("request_timeout", 15)),
        proxy_url=general.get("proxy_url") or None,
    )
    storage = SeenStorage(general.get("db_path", "data/digest.db"))

    seen_github = storage.get_seen_keys("github", days=45)
    seen_news = storage.get_seen_keys("news", days=14)
    seen_articles = storage.get_seen_keys("article", days=45)

    logger.info("====== 开始采集今日阅读素材 ======")
    github_candidates = collect_github_candidates(session, seen_github, cfg.get("github", {}))
    news_candidates = collect_news_candidates(session, seen_news, cfg.get("news", {}))
    article_candidates = collect_article_candidates(session, seen_articles, cfg.get("articles", {}))

    logger.info(
        "采集汇总 -> GitHub: %d 个 | 新闻: %d 条 | 文章: %d 篇",
        len(github_candidates),
        len(news_candidates),
        len(article_candidates),
    )

    if args.test_sources:
        logger.info("--test-sources 模式结束，未调用 DeepSeek 与发信。")
        return 0

    curation_cfg = cfg.get("curation", {})
    analyzer = DeepSeekAnalyzer(
        llm_cfg=cfg.get("llm", {}),
        user_profile=cfg.get("user_profile", ""),
        session=session,
    )

    recent_github_titles = storage.get_recent_titles("github", days=14, limit=30)
    recent_news_titles = storage.get_recent_titles("news", days=5, limit=50)
    recent_article_titles = storage.get_recent_titles("article", days=14, limit=35)

    logger.info("====== DeepSeek 正在进行三板块筛选与深度编译 ======")
    curated_github = analyzer.curate_github(
        github_candidates,
        target_count=int(curation_cfg.get("github_count", 7)),
        recent_titles=recent_github_titles,
    )
    curated_news = analyzer.curate_news(
        news_candidates,
        target_count=int(curation_cfg.get("news_count", 18)),
        recent_titles=recent_news_titles,
    )
    curated_articles, editor_note, daily_spark = analyzer.curate_articles(
        article_candidates,
        github_titles=[r.chinese_title for r in curated_github],
        news_titles=[n.title for n in curated_news],
        target_count=int(curation_cfg.get("article_count", 7)),
        recent_titles=recent_article_titles,
    )

    bm_cfg = cfg.get("bookmarks", {})
    bm_enabled = bool(bm_cfg.get("enabled", True))
    bm_base_url = (
        f"http://{bm_cfg.get('host', '127.0.0.1')}:{int(bm_cfg.get('port', 8765))}"
        if bm_enabled
        else ""
    )

    digest_item_records = []
    for r in curated_github:
        r.item_id = make_item_id("github", r.full_name)
        digest_item_records.append(
            {
                "id": r.item_id,
                "item_type": "github",
                "item_key": r.full_name,
                "title": r.chinese_title,
                "url": r.url,
                "tag": r.track,
                "summary": r.plain_intro,
                "extra_note": r.ai_remix_idea,
                "source_name": r.full_name,
            }
        )
    for a in curated_articles:
        a.item_id = make_item_id("article", a.url)
        digest_item_records.append(
            {
                "id": a.item_id,
                "item_type": "article",
                "item_key": a.url,
                "title": a.title,
                "url": a.url,
                "tag": a.category,
                "summary": a.digest,
                "extra_note": a.highlight_quote or a.why_recommended,
                "source_name": a.source_name,
            }
        )
    storage.save_digest_items(digest_item_records)

    date_str = datetime.now().strftime("%Y-%m-%d")
    report = DigestReport(
        date_str=date_str,
        editor_note=editor_note,
        daily_spark=daily_spark,
        github_repos=curated_github,
        news_items=curated_news,
        articles=curated_articles,
        source_stats={
            "github_raw": len(github_candidates),
            "news_raw": len(news_candidates),
            "articles_raw": len(article_candidates),
        },
        bookmark_base_url=bm_base_url,
    )

    html_content = render_html_digest(report)
    local_out_cfg = cfg.get("local_output", {})
    if local_out_cfg.get("enabled", True):
        out_path = save_local_html(html_content, local_out_cfg.get("output_dir", "output"), date_str)
        logger.info("本地 HTML 日报已保存至: %s", out_path.resolve())

    subject = f"每日伴读日报 ({date_str}) · {len(curated_github)}个开源灵感 + {len(curated_news)}条要闻 + {len(curated_articles)}篇精选"
    if args.dry_run:
        logger.info("--dry-run 模式：跳过邮件发送与去重库写入。")
    else:
        send_email_digest(cfg.get("email", {}), subject, html_content)
        seen_records = (
            [(r.full_name.lower(), "github", r.chinese_title) for r in curated_github]
            + [(n.url, "news", n.title) for n in curated_news]
            + [(a.url, "article", a.title) for a in curated_articles]
        )
        storage.mark_seen(seen_records)
        logger.info("已写入 %d 条已读去重记录。", len(seen_records))

    logger.info("====== 今日伴读日报流程完成 ======")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
