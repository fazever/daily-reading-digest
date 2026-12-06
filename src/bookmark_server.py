from __future__ import annotations

import argparse
import html
import json
import logging
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlparse

import yaml

from src.storage import SeenStorage

logger = logging.getLogger("bookmark_server")


def _e(text: str) -> str:
    return html.escape(text or "", quote=True)


def _star_github_repo_async(storage: SeenStorage, md_path: Path, item_id: str, full_name: str) -> None:
    """后台静默调用 gh CLI 给 GitHub 仓库点 Star，不阻塞网页响应。"""
    def _worker() -> None:
        if "/" not in full_name:
            return
        try:
            proc = subprocess.run(
                ["gh", "api", "-X", "PUT", f"/user/starred/{full_name}"],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0:
                storage.mark_bookmark_starred(item_id)
                storage.export_bookmarks_markdown(md_path)
                logger.info("已自动为 GitHub 仓库点 Star: %s", full_name)
            else:
                logger.warning("GitHub 自动 Star 失败 (%s): %s", full_name, proc.stderr.strip())
        except Exception as exc:
            logger.warning("GitHub 自动 Star 异常 (%s): %s", full_name, exc)

    threading.Thread(target=_worker, daemon=True).start()


def render_saved_page(item: Dict[str, Any], is_new: bool, auto_star: bool) -> str:
    status_badge = "✅ 已一键收藏！" if is_new else "📌 这条已经在你的收藏夹里啦"
    star_tip = (
        '<div style="margin-top:8px;font-size:13px;color:#0f766e;">⭐ 同时正在后台自动为你给该 GitHub 仓库点 Star...</div>'
        if (is_new and auto_star and item["item_type"] == "github")
        else ""
    )
    extra_label = "🤖 AI 复刻/魔改灵感" if item["item_type"] == "github" else "✨ 精选亮点"
    extra_html = (
        f'<div style="background:#eff6ff;border-left:3px solid #2563eb;padding:10px 14px;border-radius:0 8px 8px 0;margin-top:12px;font-size:13px;color:#1e3a8a;line-height:1.65;"><strong>{extra_label}：</strong>{_e(item.get("extra_note", ""))}</div>'
        if item.get("extra_note")
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{_e(status_badge)}</title>
</head>
<body style="margin:0;background:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;display:flex;align-items:center;justify-content:center;min-height:100vh;padding:20px;">
  <div style="max-width:560px;width:100%;background:#fff;border-radius:16px;padding:28px 26px;box-shadow:0 10px 30px rgba(15,23,42,0.08);border:1px solid #e5e7eb;">
    <div style="font-size:20px;font-weight:800;color:#0f172a;margin-bottom:6px;">{_e(status_badge)}</div>
    {star_tip}
    <div style="margin-top:16px;padding-top:16px;border-top:1px solid #f1f5f9;">
      <div style="font-size:12px;color:#6b7280;margin-bottom:6px;">
        <span style="background:#f3f4f6;padding:2px 8px;border-radius:999px;margin-right:6px;">{_e(item.get('tag') or item['item_type'])}</span>
        <span>{_e(item.get('source_name') or item['item_key'])}</span>
      </div>
      <div style="font-size:17px;font-weight:700;color:#111827;line-height:1.45;margin-bottom:8px;">{_e(item['title'])}</div>
      <div style="font-size:14px;color:#4b5563;line-height:1.7;">{_e(item.get('summary', ''))}</div>
      {extra_html}
    </div>
    <div style="margin-top:22px;display:flex;gap:10px;flex-wrap:wrap;">
      <a href="/" style="display:inline-block;background:#1d4ed8;color:#fff;text-decoration:none;font-size:14px;font-weight:600;padding:10px 16px;border-radius:10px;">⭐ 打开我的收藏夹</a>
      <a href="{_e(item['url'])}" target="_blank" style="display:inline-block;background:#f1f5f9;color:#1e293b;text-decoration:none;font-size:14px;font-weight:600;padding:10px 16px;border-radius:10px;">🔗 前往原链接 →</a>
    </div>
    <div style="margin-top:14px;font-size:12px;color:#9ca3af;">已自动保存中文标题、简介与灵感，可直接关闭此标签页继续看邮件。</div>
  </div>
</body>
</html>"""


def render_bookmarks_home(items: List[Dict[str, Any]]) -> str:
    github_count = sum(1 for x in items if x["item_type"] == "github")
    article_count = sum(1 for x in items if x["item_type"] == "article")

    cards_html: List[str] = []
    for b in items:
        is_gh = b["item_type"] == "github"
        type_label = "🚀 GitHub 项目" if is_gh else "📖 精选文章"
        type_bg = "#dbeafe" if is_gh else "#d1fae5"
        type_fg = "#1d4ed8" if is_gh else "#047857"
        star_badge = (
            '<span style="font-size:12px;color:#92400e;background:#fef3c7;padding:2px 8px;border-radius:999px;margin-left:6px;">⭐ 已自动 Star</span>'
            if b.get("starred_github")
            else ""
        )
        extra_label = "🤖 AI 复刻/魔改灵感" if is_gh else "✨ 精选亮点"
        extra_block = (
            f'<div style="background:#f8fafc;border-left:3px solid #2563eb;padding:9px 12px;border-radius:0 8px 8px 0;margin-top:10px;font-size:13px;color:#1e3a8a;line-height:1.65;"><strong>{extra_label}：</strong>{_e(b.get("extra_note", ""))}</div>'
            if b.get("extra_note")
            else ""
        )
        search_blob = _e(
            f"{b['title']} {b['item_key']} {b.get('tag','')} {b.get('summary','')} {b.get('extra_note','')} {b.get('source_name','')}".lower()
        )
        cards_html.append(
            f"""
            <div class="bm-card" data-type="{_e(b['item_type'])}" data-search="{search_blob}" style="background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:18px 20px;margin-bottom:14px;">
              <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:8px;">
                <div>
                  <span style="font-size:12px;font-weight:600;color:{type_fg};background:{type_bg};padding:3px 10px;border-radius:999px;margin-right:6px;">{type_label}</span>
                  <span style="font-size:12px;color:#4b5563;background:#f3f4f6;padding:3px 9px;border-radius:999px;">{_e(b.get('tag') or '')}</span>
                  {star_badge}
                </div>
                <div style="font-size:12px;color:#9ca3af;">
                  收藏于 {_e(b.get('saved_at', ''))}
                  · <a href="/delete?id={_e(b['id'])}" onclick="return confirm('确定取消收藏这条内容吗？')" style="color:#ef4444;text-decoration:none;margin-left:4px;">移除</a>
                </div>
              </div>
              <div style="font-size:17px;font-weight:700;line-height:1.45;margin-bottom:4px;">
                <a href="{_e(b['url'])}" target="_blank" style="color:#111827;text-decoration:none;">{_e(b['title'])}</a>
              </div>
              <div style="font-size:12px;color:#6b7280;margin-bottom:10px;">
                <a href="{_e(b['url'])}" target="_blank" style="color:#2563eb;text-decoration:none;">{_e(b['item_key'] if is_gh else (b.get('source_name') or b['url']))}</a>
              </div>
              <p style="margin:0;font-size:14px;color:#374151;line-height:1.75;">{_e(b.get('summary', ''))}</p>
              {extra_block}
            </div>
            """
        )

    empty_state = (
        '<div style="background:#fff;border:1px dashed #cbd5e1;border-radius:14px;padding:40px 20px;text-align:center;color:#64748b;">'
        '还没有收藏内容～ 在每日伴读邮件里看到喜欢的 GitHub 项目或文章，直接点 <strong>⭐ 一键收藏</strong> 就会出现在这里！</div>'
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>我的灵感收藏夹 · 每日伴读</title>
<style>
  .tab-btn {{ border:1px solid #e2e8f0; background:#fff; color:#334155; padding:7px 14px; border-radius:999px; cursor:pointer; font-size:13px; font-weight:600; }}
  .tab-btn.active {{ background:#0f172a; color:#fff; border-color:#0f172a; }}
</style>
</head>
<body style="margin:0;background:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;color:#1f2937;">
  <div style="max-width:780px;margin:0 auto;padding:24px 16px 48px 16px;">
    <div style="background:linear-gradient(135deg,#0f172a 0%,#1e3a8a 60%,#0f766e 100%);border-radius:16px;padding:24px;color:#fff;margin-bottom:18px;">
      <div style="font-size:12px;letter-spacing:1.4px;opacity:0.8;margin-bottom:4px;">DAILY READING DIGEST · BOOKMARKS</div>
      <div style="font-size:23px;font-weight:800;margin-bottom:6px;">⭐ 我的灵感收藏夹</div>
      <div style="font-size:14px;opacity:0.9;">共收藏 {len(items)} 项 · GitHub 项目 {github_count} 个 · 精选文章 {article_count} 篇（已自动同步保存至 output/bookmarks.md）</div>
    </div>

    <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:16px;">
      <button class="tab-btn active" onclick="setFilter('all', this)">全部 ({len(items)})</button>
      <button class="tab-btn" onclick="setFilter('github', this)">🚀 GitHub 项目 ({github_count})</button>
      <button class="tab-btn" onclick="setFilter('article', this)">📖 精选文章 ({article_count})</button>
      <input id="searchBox" type="text" placeholder="搜索中文标题、仓库名、AI 灵感..." oninput="applyFilters()" style="flex:1;min-width:200px;padding:8px 14px;border:1px solid #cbd5e1;border-radius:999px;font-size:13px;outline:none;" />
    </div>

    <div id="listContainer">
      {''.join(cards_html) if cards_html else empty_state}
    </div>
  </div>
<script>
let currentType = 'all';
function setFilter(t, btn) {{
  currentType = t;
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  applyFilters();
}}
function applyFilters() {{
  const q = (document.getElementById('searchBox').value || '').trim().toLowerCase();
  document.querySelectorAll('.bm-card').forEach(card => {{
    const okType = currentType === 'all' || card.dataset.type === currentType;
    const okSearch = !q || (card.dataset.search || '').includes(q);
    card.style.display = (okType && okSearch) ? '' : 'none';
  }});
}}
</script>
</body>
</html>"""


def create_server(
    host: str,
    port: int,
    storage: SeenStorage,
    md_path: Path,
    auto_star_github: bool = True,
) -> ThreadingHTTPServer:
    class BookmarkHandler(BaseHTTPRequestHandler):
        def _send_html(self, status: int, body: str) -> None:
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/health":
                self._send_json(200, {"ok": True})
                return

            if path == "/save":
                item_id = (qs.get("id") or [""])[0].strip()
                if not item_id:
                    self._send_html(400, "<h3>缺少收藏参数 id</h3>")
                    return
                item, is_new = storage.add_bookmark_by_id(item_id)
                if not item:
                    self._send_html(404, "<h3>未找到对应的日报条目，可能来自更早之前的旧版邮件。</h3><p><a href='/'>返回收藏夹</a></p>")
                    return
                storage.export_bookmarks_markdown(md_path)
                if is_new and auto_star_github and item["item_type"] == "github":
                    _star_github_repo_async(storage, md_path, item_id, item["item_key"])
                self._send_html(200, render_saved_page(item, is_new, auto_star_github))
                return

            if path == "/delete":
                item_id = (qs.get("id") or [""])[0].strip()
                if item_id:
                    storage.remove_bookmark(item_id)
                    storage.export_bookmarks_markdown(md_path)
                self.send_response(302)
                self.send_header("Location", "/")
                self.end_headers()
                return

            if path == "/":
                items = storage.list_bookmarks()
                self._send_html(200, render_bookmarks_home(items))
                return

            self._send_html(404, "<h3>404 Not Found</h3><p><a href='/'>返回收藏夹</a></p>")

        def log_message(self, format: str, *args: Any) -> None:
            logger.info("%s - %s", self.address_string(), format % args)

    return ThreadingHTTPServer((host, port), BookmarkHandler)


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily Reading Digest 本机一键收藏服务")
    parser.add_argument("--config", default="config.yaml", help="配置文件路径")
    args = parser.parse_args()

    cfg_path = Path(args.config)
    with cfg_path.open("r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    general = cfg.get("general", {})
    bm_cfg = cfg.get("bookmarks", {})
    log_path = Path(bm_cfg.get("log_path", "logs/bookmarks.log"))
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8"), logging.StreamHandler(sys.stdout)],
    )

    host = bm_cfg.get("host", "127.0.0.1")
    port = int(bm_cfg.get("port", 8765))
    auto_star = bool(bm_cfg.get("auto_star_github", True))
    md_path = Path(bm_cfg.get("markdown_path", "output/bookmarks.md"))
    storage = SeenStorage(general.get("db_path", "data/digest.db"))

    server = create_server(host, port, storage, md_path, auto_star_github=auto_star)
    logger.info("本机收藏夹服务已启动: http://%s:%d (auto_star_github=%s)", host, port, auto_star)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
