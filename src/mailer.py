from __future__ import annotations

import html
import logging
import os
import smtplib
from collections import defaultdict
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path
from typing import Dict, List

from src.models import CuratedNewsItem, DigestReport

logger = logging.getLogger(__name__)


def _e(text: str) -> str:
    return html.escape(text or "", quote=True)


def _track_style(track: str) -> tuple[str, str]:
    if "低空" in track or "工科" in track:
        return "#0f766e", "#ccfbf1"
    if "破圈" in track or "脑洞" in track:
        return "#6d28d9", "#ede9fe"
    return "#1d4ed8", "#dbeafe"


def _article_cat_style(category: str) -> tuple[str, str]:
    if "财报" in category or "经济" in category:
        return "#b45309", "#fef3c7"
    if "政评" in category or "深度" in category:
        return "#be123c", "#ffe4e6"
    if "故事" in category or "哲理" in category:
        return "#047857", "#d1fae5"
    return "#3730a3", "#e0e7ff"


def render_html_digest(report: DigestReport) -> str:
    bm_base = (report.bookmark_base_url or "").rstrip("/")
    github_cards: List[str] = []
    for idx, repo in enumerate(report.github_repos, start=1):
        fg, bg = _track_style(repo.track)
        bm_btn = ""
        if bm_base and repo.item_id:
            save_url = f"{bm_base}/save?id={repo.item_id}"
            bm_btn = (
                f'<div style="margin-top:10px;">'
                f'<a href="{_e(save_url)}" target="_blank" style="display:inline-block;font-size:12px;font-weight:600;color:#b45309;background:#fef3c7;border:1px solid #fde68a;padding:5px 12px;border-radius:999px;text-decoration:none;margin-right:8px;">⭐ 一键收藏（同步 Star）</a>'
                f'<a href="{_e(repo.url)}" target="_blank" style="display:inline-block;font-size:12px;font-weight:600;color:#2563eb;text-decoration:none;">前往 GitHub →</a>'
                f'</div>'
            )
        github_cards.append(
            f"""
            <div style="background:#ffffff;border:1px solid #e5e7eb;border-radius:12px;padding:18px 20px;margin-bottom:14px;">
              <div style="margin-bottom:8px;">
                <span style="display:inline-block;font-size:12px;font-weight:600;color:{fg};background:{bg};padding:3px 10px;border-radius:999px;margin-right:6px;">{_e(repo.track)}</span>
                <span style="display:inline-block;font-size:12px;color:#4b5563;background:#f3f4f6;padding:3px 9px;border-radius:999px;margin-right:6px;">⭐ {_e(repo.stars)}</span>
                <span style="display:inline-block;font-size:12px;color:#4b5563;background:#f3f4f6;padding:3px 9px;border-radius:999px;margin-right:6px;">{_e(repo.language)}</span>
                <span style="display:inline-block;font-size:12px;color:#92400e;background:#fef3c7;padding:3px 9px;border-radius:999px;">上手门槛：{_e(repo.difficulty)}</span>
              </div>
              <div style="font-size:17px;font-weight:700;color:#111827;line-height:1.45;margin-bottom:4px;">
                {idx}. <a href="{_e(repo.url)}" target="_blank" style="color:#111827;text-decoration:none;">{_e(repo.chinese_title)}</a>
              </div>
              <div style="font-size:12px;color:#6b7280;margin-bottom:10px;">
                仓库：<a href="{_e(repo.url)}" target="_blank" style="color:#2563eb;text-decoration:none;">{_e(repo.full_name)}</a>
              </div>
              <p style="margin:0 0 10px 0;font-size:14px;color:#374151;line-height:1.75;">{_e(repo.plain_intro)}</p>
              <div style="background:#f8fafc;border-left:3px solid #94a3b8;padding:9px 12px;border-radius:0 8px 8px 0;margin-bottom:8px;font-size:13px;color:#475569;line-height:1.65;">
                <strong style="color:#334155;">🔧 技术栈小科普：</strong>{_e(repo.tech_stack_note)}
              </div>
              <div style="background:#eff6ff;border-left:3px solid #2563eb;padding:9px 12px;border-radius:0 8px 8px 0;margin-bottom:8px;font-size:13px;color:#1e3a8a;line-height:1.65;">
                <strong>🤖 AI 辅助复刻 / 魔改灵感：</strong>{_e(repo.ai_remix_idea)}
              </div>
              <div style="font-size:12px;color:#6b7280;line-height:1.6;">
                💡 推荐理由：{_e(repo.why_recommended)}
              </div>
              {bm_btn}
            </div>
            """
        )

    section_order = [
        "国内外大事",
        "政经·外交·军事",
        "低空经济与前沿科技",
        "财经与商业",
    ]
    section_icons = {
        "国内外大事": "🌐",
        "政经·外交·军事": "🧭",
        "低空经济与前沿科技": "🚁",
        "财经与商业": "📈",
    }
    grouped_news: Dict[str, List[CuratedNewsItem]] = defaultdict(list)
    for item in report.news_items:
        grouped_news[item.section].append(item)

    news_blocks: List[str] = []
    ordered_keys = [s for s in section_order if grouped_news.get(s)] + [
        k for k in grouped_news.keys() if k not in section_order
    ]
    for sec in ordered_keys:
        icon = section_icons.get(sec, "🗞️")
        rows_html: List[str] = []
        for n in grouped_news[sec]:
            lang_badge = (
                '<span style="font-size:11px;color:#1d4ed8;background:#eff6ff;padding:1px 6px;border-radius:4px;margin-left:6px;">英文编译</span>'
                if n.is_english_source
                else ""
            )
            rows_html.append(
                f"""
                <div style="padding:13px 0;border-bottom:1px solid #f1f5f9;">
                  <div style="font-size:15px;font-weight:700;line-height:1.5;margin-bottom:5px;">
                    <a href="{_e(n.url)}" target="_blank" style="color:#111827;text-decoration:none;">{_e(n.title)}</a>
                    {lang_badge}
                  </div>
                  <p style="margin:0 0 6px 0;font-size:14px;color:#374151;line-height:1.7;">{_e(n.summary)}</p>
                  <div style="font-size:13px;color:#0f766e;background:#f0fdfa;padding:7px 10px;border-radius:6px;line-height:1.6;margin-bottom:4px;">
                    <strong>DeepSeek 点评：</strong>{_e(n.insight)}
                  </div>
                  <div style="font-size:12px;color:#9ca3af;">
                    来源：{_e(n.source_name)} · <a href="{_e(n.url)}" target="_blank" style="color:#6b7280;text-decoration:underline;">查看原文</a>
                  </div>
                </div>
                """
            )
        news_blocks.append(
            f"""
            <div style="background:#ffffff;border:1px solid #e5e7eb;border-radius:12px;padding:16px 20px;margin-bottom:14px;">
              <div style="font-size:15px;font-weight:700;color:#1e293b;padding-bottom:8px;border-bottom:2px solid #e2e8f0;margin-bottom:4px;">
                {icon} {_e(sec)}（{len(grouped_news[sec])} 条）
              </div>
              {''.join(rows_html)}
            </div>
            """
        )

    article_cards: List[str] = []
    for idx, art in enumerate(report.articles, start=1):
        fg, bg = _article_cat_style(art.category)
        orig_label = "阅读英文原文 →" if art.is_english_source else "阅读原文 →"
        quote_block = ""
        if art.highlight_quote:
            quote_block = (
                f'<div style="background:#faf5ff;border-left:3px solid #9333ea;padding:9px 12px;'
                f'border-radius:0 8px 8px 0;margin:10px 0;font-size:13px;color:#581c87;line-height:1.65;font-style:italic;">'
                f'“{_e(art.highlight_quote)}”</div>'
            )
        article_cards.append(
            f"""
            <div style="background:#ffffff;border:1px solid #e5e7eb;border-radius:12px;padding:18px 20px;margin-bottom:14px;">
              <div style="margin-bottom:8px;">
                <span style="display:inline-block;font-size:12px;font-weight:600;color:{fg};background:{bg};padding:3px 10px;border-radius:999px;margin-right:6px;">{_e(art.category)}</span>
                <span style="display:inline-block;font-size:12px;color:#4b5563;background:#f3f4f6;padding:3px 9px;border-radius:999px;margin-right:6px;">{_e(art.source_name)}</span>
                <span style="display:inline-block;font-size:12px;color:#6b7280;">⏱ {_e(art.reading_time)}</span>
              </div>
              <div style="font-size:17px;font-weight:700;color:#111827;line-height:1.45;margin-bottom:10px;">
                {idx}. <a href="{_e(art.url)}" target="_blank" style="color:#111827;text-decoration:none;">{_e(art.title)}</a>
              </div>
              <p style="margin:0 0 8px 0;font-size:14px;color:#374151;line-height:1.8;">{_e(art.digest)}</p>
              {quote_block}
              <div style="font-size:13px;color:#4b5563;line-height:1.6;margin-bottom:10px;">
                <strong>为什么值得读：</strong>{_e(art.why_recommended)}
              </div>
              <div style="margin-top:10px;">
                {(f'<a href="{_e(bm_base)}/save?id={_e(art.item_id)}" target="_blank" style="display:inline-block;font-size:12px;font-weight:600;color:#b45309;background:#fef3c7;border:1px solid #fde68a;padding:5px 12px;border-radius:999px;text-decoration:none;margin-right:10px;">⭐ 一键收藏</a>' if (bm_base and art.item_id) else '')}
                <a href="{_e(art.url)}" target="_blank" style="display:inline-block;font-size:13px;font-weight:600;color:#2563eb;text-decoration:none;">{orig_label}</a>
              </div>
            </div>
            """
        )

    stats = report.source_stats or {}
    stats_line = (
        f"今日候选池：GitHub {stats.get('github_raw', 0)} 个 · "
        f"新闻 {stats.get('news_raw', 0)} 条 · "
        f"文章 {stats.get('articles_raw', 0)} 篇 | "
        f"由 DeepSeek 智能筛选与编译"
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>每日伴读日报 · {_e(report.date_str)}</title>
</head>
<body style="margin:0;padding:0;background:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;color:#1f2937;">
  <div style="max-width:740px;margin:0 auto;padding:24px 14px 40px 14px;">

    <!-- Header -->
    <div style="background:linear-gradient(135deg,#0f172a 0%,#1e3a8a 60%,#0f766e 100%);border-radius:16px;padding:26px 24px;color:#ffffff;margin-bottom:18px;">
      <div style="font-size:12px;letter-spacing:1.5px;text-transform:uppercase;opacity:0.82;margin-bottom:6px;">DAILY READING DIGEST · 全天伴读版</div>
      <div style="font-size:24px;font-weight:800;margin-bottom:8px;">早安，这是你的今日阅读材料</div>
      <div style="font-size:14px;opacity:0.9;margin-bottom:16px;">{_e(report.date_str)} · 精选 {len(report.github_repos)} 个开源项目 · {len(report.news_items)} 条要闻 · {len(report.articles)} 篇深度/趣味文章</div>
      <div>
        <a href="#github" style="display:inline-block;background:rgba(255,255,255,0.16);color:#ffffff;text-decoration:none;font-size:13px;padding:6px 12px;border-radius:999px;margin-right:8px;margin-bottom:6px;">🚀 GitHub 灵感</a>
        <a href="#news" style="display:inline-block;background:rgba(255,255,255,0.16);color:#ffffff;text-decoration:none;font-size:13px;padding:6px 12px;border-radius:999px;margin-right:8px;margin-bottom:6px;">🌍 当日新闻</a>
        <a href="#articles" style="display:inline-block;background:rgba(255,255,255,0.16);color:#ffffff;text-decoration:none;font-size:13px;padding:6px 12px;border-radius:999px;margin-right:8px;margin-bottom:6px;">📖 精选文章</a>
        {(f'<a href="{_e(bm_base)}" target="_blank" style="display:inline-block;background:rgba(254,243,199,0.25);color:#fef3c7;text-decoration:none;font-size:13px;font-weight:600;padding:6px 12px;border-radius:999px;margin-bottom:6px;">⭐ 我的收藏夹</a>' if bm_base else '')}
      </div>
    </div>

    <!-- Editor Note -->
    <div style="background:#ffffff;border:1px solid #e5e7eb;border-radius:12px;padding:18px 20px;margin-bottom:22px;">
      <div style="font-size:14px;color:#374151;line-height:1.8;margin-bottom:10px;">
        <strong style="color:#111827;">☕ 卷首导语：</strong>{_e(report.editor_note)}
      </div>
      <div style="font-size:13px;color:#0f766e;background:#f0fdfa;padding:8px 12px;border-radius:8px;">
        <strong>✨ 今日灵感火花：</strong>{_e(report.daily_spark)}
      </div>
    </div>

    <!-- Section 1: GitHub -->
    <div id="github" style="margin-bottom:26px;">
      <div style="font-size:19px;font-weight:800;color:#111827;margin-bottom:12px;padding-left:4px;">
        🚀 一、近期热门 GitHub 项目（含 AI 复刻灵感）
      </div>
      {''.join(github_cards) if github_cards else '<div style="background:#fff;padding:16px;border-radius:12px;color:#6b7280;">今日暂无新筛出的 GitHub 项目。</div>'}
    </div>

    <!-- Section 2: News -->
    <div id="news" style="margin-bottom:26px;">
      <div style="font-size:19px;font-weight:800;color:#111827;margin-bottom:12px;padding-left:4px;">
        🌍 二、当日新闻速览与点评
      </div>
      {''.join(news_blocks) if news_blocks else '<div style="background:#fff;padding:16px;border-radius:12px;color:#6b7280;">今日暂无新筛出的新闻条目。</div>'}
    </div>

    <!-- Section 3: Articles -->
    <div id="articles" style="margin-bottom:26px;">
      <div style="font-size:19px;font-weight:800;color:#111827;margin-bottom:12px;padding-left:4px;">
        📖 三、近期热门精选文章（硬核 + 调剂）
      </div>
      {''.join(article_cards) if article_cards else '<div style="background:#fff;padding:16px;border-radius:12px;color:#6b7280;">今日暂无新筛出的精选文章。</div>'}
    </div>

    <!-- Footer -->
    <div style="text-align:center;font-size:12px;color:#9ca3af;padding-top:12px;border-top:1px solid #e5e7eb;line-height:1.8;">
      <div>{_e(stats_line)}</div>
      <div>一天之内慢慢看，遇到想复刻的项目随时拉 AI 一起折腾 ✨</div>
    </div>

  </div>
</body>
</html>
"""


def save_local_html(html_content: str, output_dir: str | Path, date_str: str) -> Path:
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"digest_{date_str}.html"
    out_path.write_text(html_content, encoding="utf-8")
    return out_path


def send_email_digest(email_cfg: dict, subject: str, html_content: str) -> None:
    if not email_cfg.get("enabled", False):
        logger.info("邮件发送未启用，跳过发信。")
        return

    smtp_host = email_cfg["smtp_host"]
    smtp_port = int(email_cfg.get("smtp_port", 465))
    use_ssl = bool(email_cfg.get("use_ssl", True))
    username = email_cfg["username"]
    password = os.getenv("DAILY_DIGEST_SMTP_PASSWORD") or email_cfg.get("password", "")
    sender_name = email_cfg.get("sender_name", "每日伴读小助手")
    to_addrs = email_cfg.get("to_addrs") or [username]

    if not password:
        raise ValueError("未配置 SMTP 授权码，请检查 config.yaml 或环境变量 DAILY_DIGEST_SMTP_PASSWORD。")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr((str(Header(sender_name, "utf-8")), username))
    msg["To"] = ", ".join(to_addrs)
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    if use_ssl:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=30) as server:
            server.login(username, password)
            server.sendmail(username, to_addrs, msg.as_string())
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as server:
            server.starttls()
            server.login(username, password)
            server.sendmail(username, to_addrs, msg.as_string())

    logger.info("邮件已成功发送至: %s", ", ".join(to_addrs))
