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
from urllib.parse import parse_qs, quote, urlparse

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


def render_saved_page(
    item: Dict[str, Any],
    is_new: bool,
    auto_star: bool,
    folders: List[str],
    just_moved: bool = False,
) -> str:
    current_folder = item.get("folder") or "未分类"
    if just_moved:
        status_badge = f"✅ 已移动到「{current_folder}」收藏夹！"
    elif is_new:
        status_badge = f"✅ 已一键收藏至「{current_folder}」！"
    else:
        status_badge = f"📌 已在「{current_folder}」收藏夹中"

    star_tip = (
        '<div style="margin-top:6px;font-size:13px;color:#0f766e;">⭐ 同时正在后台自动为你给该 GitHub 仓库点 Star...</div>'
        if (is_new and not just_moved and auto_star and item["item_type"] == "github")
        else ""
    )

    folder_pills: List[str] = []
    for f in folders:
        active = f == current_folder
        style = (
            "background:#0f172a;color:#fff;border:1px solid #0f172a;"
            if active
            else "background:#f8fafc;color:#334155;border:1px solid #cbd5e1;"
        )
        href = f"/move?id={quote(item['id'])}&folder={quote(f)}&next=saved"
        folder_pills.append(
            f'<a href="{href}" style="display:inline-block;text-decoration:none;font-size:12px;font-weight:600;padding:5px 11px;border-radius:999px;margin:0 6px 6px 0;{style}">📁 {_e(f)}</a>'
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
  <div style="max-width:590px;width:100%;background:#fff;border-radius:16px;padding:26px 26px;box-shadow:0 10px 30px rgba(15,23,42,0.08);border:1px solid #e5e7eb;">
    <div style="font-size:20px;font-weight:800;color:#0f172a;margin-bottom:4px;">{_e(status_badge)}</div>
    {star_tip}

    <div style="margin-top:14px;padding:12px 14px;background:#f8fafc;border-radius:12px;border:1px solid #e2e8f0;">
      <div style="font-size:12px;font-weight:700;color:#475569;margin-bottom:8px;">想换个收藏夹？点一下立即改放：</div>
      <div>{''.join(folder_pills)}</div>
      <form action="/move" method="get" style="margin-top:6px;display:flex;gap:6px;">
        <input type="hidden" name="id" value="{_e(item['id'])}" />
        <input type="hidden" name="next" value="saved" />
        <input type="text" name="folder" placeholder="或输入新收藏夹名称（如：飞控算法）..." required style="flex:1;padding:6px 10px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;outline:none;" />
        <button type="submit" style="background:#0f766e;color:#fff;border:none;padding:6px 12px;border-radius:8px;font-size:12px;font-weight:600;cursor:pointer;">新建并放入</button>
      </form>
    </div>

    <div style="margin-top:16px;padding-top:14px;border-top:1px solid #f1f5f9;">
      <div style="font-size:12px;color:#6b7280;margin-bottom:6px;">
        <span style="background:#f3f4f6;padding:2px 8px;border-radius:999px;margin-right:6px;">{_e(item.get('tag') or item['item_type'])}</span>
        <span>{_e(item.get('source_name') or item['item_key'])}</span>
      </div>
      <div style="font-size:17px;font-weight:700;color:#111827;line-height:1.45;margin-bottom:8px;">{_e(item['title'])}</div>
      <div style="font-size:14px;color:#4b5563;line-height:1.7;">{_e(item.get('summary', ''))}</div>
      {extra_html}
    </div>

    <div style="margin-top:20px;display:flex;gap:10px;flex-wrap:wrap;">
      <a href="/?folder={quote(current_folder)}" style="display:inline-block;background:#1d4ed8;color:#fff;text-decoration:none;font-size:14px;font-weight:600;padding:10px 16px;border-radius:10px;">⭐ 打开我的收藏夹</a>
      <a href="{_e(item['url'])}" target="_blank" style="display:inline-block;background:#f1f5f9;color:#1e293b;text-decoration:none;font-size:14px;font-weight:600;padding:10px 16px;border-radius:10px;">🔗 前往原链接 →</a>
    </div>
    <div style="margin-top:12px;font-size:12px;color:#9ca3af;">已自动保存中文标题、简介与灵感，可直接关闭此标签页继续看邮件。</div>
  </div>
</body>
</html>"""


def render_bookmarks_home(
    items: List[Dict[str, Any]],
    folders: List[str],
    active_folder: str = "",
) -> str:
    github_count = sum(1 for x in items if x["item_type"] == "github")
    article_count = sum(1 for x in items if x["item_type"] == "article")

    folder_counts: Dict[str, int] = {f: 0 for f in folders}
    for b in items:
        f = b.get("folder") or "未分类"
        folder_counts[f] = folder_counts.get(f, 0) + 1

    folder_tabs: List[str] = [
        f'<button class="folder-btn {"active" if not active_folder else ""}" data-folder="" onclick="setFolder(\'\', this)">📂 全部收藏 ({len(items)})</button>'
    ]
    for f in folders:
        cnt = folder_counts.get(f, 0)
        is_active = active_folder == f
        del_link = (
            f'<a href="/folder/delete?name={quote(f)}" onclick="event.stopPropagation();return confirm(\'删除收藏夹「{_e(f)}」？（里面的收藏会移回未分类，不会丢失）\')" title="删除此收藏夹" style="margin-left:5px;color:#94a3b8;text-decoration:none;font-weight:700;">×</a>'
            if f != "未分类"
            else ""
        )
        folder_tabs.append(
            f'<button class="folder-btn {"active" if is_active else ""}" data-folder="{_e(f)}" onclick="setFolder(\'{_e(f)}\', this)">📁 {_e(f)} ({cnt}){del_link}</button>'
        )

    cards_html: List[str] = []
    for b in items:
        is_gh = b["item_type"] == "github"
        folder_name = b.get("folder") or "未分类"
        type_label = "🚀 GitHub" if is_gh else "📖 文章"
        type_bg = "#dbeafe" if is_gh else "#d1fae5"
        type_fg = "#1d4ed8" if is_gh else "#047857"
        star_badge = (
            '<span style="font-size:12px;color:#92400e;background:#fef3c7;padding:2px 8px;border-radius:999px;margin-left:6px;">⭐ 已 Star</span>'
            if b.get("starred_github")
            else ""
        )
        extra_label = "🤖 AI 复刻/魔改灵感" if is_gh else "✨ 精选亮点"
        extra_block = (
            f'<div style="background:#f8fafc;border-left:3px solid #2563eb;padding:9px 12px;border-radius:0 8px 8px 0;margin-top:10px;font-size:13px;color:#1e3a8a;line-height:1.65;"><strong>{extra_label}：</strong>{_e(b.get("extra_note", ""))}</div>'
            if b.get("extra_note")
            else ""
        )
        options_html = "".join(
            f'<option value="{_e(f)}" {"selected" if f == folder_name else ""}>📁 {_e(f)}</option>'
            for f in folders
        )
        search_blob = _e(
            f"{b['title']} {b['item_key']} {folder_name} {b.get('tag','')} {b.get('summary','')} {b.get('extra_note','')} {b.get('source_name','')}".lower()
        )
        cards_html.append(
            f"""
            <div class="bm-card" data-type="{_e(b['item_type'])}" data-folder="{_e(folder_name)}" data-search="{search_blob}" style="background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:18px 20px;margin-bottom:14px;">
              <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
                <div>
                  <span style="font-size:12px;font-weight:600;color:{type_fg};background:{type_bg};padding:3px 10px;border-radius:999px;margin-right:6px;">{type_label}</span>
                  <span style="font-size:12px;font-weight:600;color:#0f766e;background:#ccfbf1;padding:3px 10px;border-radius:999px;margin-right:6px;">📁 {_e(folder_name)}</span>
                  <span style="font-size:12px;color:#4b5563;background:#f3f4f6;padding:3px 9px;border-radius:999px;">{_e(b.get('tag') or '')}</span>
                  {star_badge}
                </div>
                <div style="display:flex;align-items:center;gap:8px;font-size:12px;color:#9ca3af;">
                  <select onchange="moveItem('{_e(b['id'])}', this.value)" title="移动到其他收藏夹" style="font-size:12px;padding:3px 8px;border:1px solid #cbd5e1;border-radius:8px;background:#f8fafc;color:#334155;cursor:pointer;">
                    {options_html}
                  </select>
                  <span>{_e(b.get('saved_at', ''))}</span>
                  <a href="/delete?id={quote(b['id'])}" onclick="return confirm('确定取消收藏这条内容吗？')" style="color:#ef4444;text-decoration:none;">移除</a>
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
        '<div id="emptyHint" style="background:#fff;border:1px dashed #cbd5e1;border-radius:14px;padding:40px 20px;text-align:center;color:#64748b;">'
        '当前收藏夹还没有内容～ 在每日伴读邮件里看到喜欢的项目或文章，点 <strong>⭐ 一键收藏</strong> 就会自动归类进来！</div>'
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>我的灵感收藏夹 · 每日伴读</title>
<style>
  .folder-btn {{ border:1px solid #cbd5e1; background:#fff; color:#334155; padding:7px 13px; border-radius:10px; cursor:pointer; font-size:13px; font-weight:600; }}
  .folder-btn.active {{ background:#0f172a; color:#fff; border-color:#0f172a; }}
  .tab-btn {{ border:1px solid #e2e8f0; background:#fff; color:#475569; padding:6px 12px; border-radius:999px; cursor:pointer; font-size:12px; font-weight:600; }}
  .tab-btn.active {{ background:#1d4ed8; color:#fff; border-color:#1d4ed8; }}
</style>
</head>
<body style="margin:0;background:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;color:#1f2937;">
  <div style="max-width:840px;margin:0 auto;padding:24px 16px 48px 16px;">
    <div style="background:linear-gradient(135deg,#0f172a 0%,#1e3a8a 60%,#0f766e 100%);border-radius:16px;padding:24px;color:#fff;margin-bottom:18px;">
      <div style="font-size:12px;letter-spacing:1.4px;opacity:0.8;margin-bottom:4px;">DAILY READING DIGEST · BOOKMARKS</div>
      <div style="font-size:23px;font-weight:800;margin-bottom:6px;">⭐ 我的灵感收藏夹</div>
      <div style="font-size:14px;opacity:0.9;">共收藏 {len(items)} 项（GitHub {github_count} · 文章 {article_count}）· {len(folders)} 个收藏夹 · 已同步导出至 output/bookmarks.md</div>
    </div>

    <!-- 收藏夹分组栏 -->
    <div style="background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:14px 16px;margin-bottom:14px;">
      <div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        {''.join(folder_tabs)}
      </div>
      <form action="/folder/add" method="get" style="display:flex;gap:8px;max-width:380px;">
        <input type="text" name="name" placeholder="+ 新建自定义收藏夹（如：论文工具、硬件DIY）" required style="flex:1;padding:6px 12px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;outline:none;" />
        <button type="submit" style="background:#0f766e;color:#fff;border:none;padding:6px 14px;border-radius:8px;font-size:12px;font-weight:600;cursor:pointer;">新建</button>
      </form>
    </div>

    <!-- 类型筛选 + 搜索栏 -->
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:16px;">
      <button class="tab-btn active" onclick="setFilter('all', this)">全部类型</button>
      <button class="tab-btn" onclick="setFilter('github', this)">🚀 仅 GitHub</button>
      <button class="tab-btn" onclick="setFilter('article', this)">📖 仅文章</button>
      <input id="searchBox" type="text" placeholder="搜索中文标题、仓库名、AI 灵感..." oninput="applyFilters()" style="flex:1;min-width:200px;padding:7px 14px;border:1px solid #cbd5e1;border-radius:999px;font-size:13px;outline:none;" />
    </div>

    <div id="listContainer">
      {''.join(cards_html) if cards_html else empty_state}
    </div>
  </div>
<script>
let currentType = 'all';
let currentFolder = {json.dumps(active_folder, ensure_ascii=False)};

function setFolder(f, btn) {{
  currentFolder = f;
  document.querySelectorAll('.folder-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  applyFilters();
}}
function setFilter(t, btn) {{
  currentType = t;
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  applyFilters();
}}
function moveItem(id, folder) {{
  window.location.href = '/move?id=' + encodeURIComponent(id) + '&folder=' + encodeURIComponent(folder) + '&next=home';
}}
function applyFilters() {{
  const q = (document.getElementById('searchBox').value || '').trim().toLowerCase();
  document.querySelectorAll('.bm-card').forEach(card => {{
    const okType = currentType === 'all' || card.dataset.type === currentType;
    const okFolder = !currentFolder || card.dataset.folder === currentFolder;
    const okSearch = !q || (card.dataset.search || '').includes(q);
    card.style.display = (okType && okFolder && okSearch) ? '' : 'none';
  }});
}}
applyFilters();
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

        def _redirect(self, location: str) -> None:
            self.send_response(302)
            self.send_header("Location", location)
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/health":
                self._send_json(200, {"ok": True})
                return

            if path == "/save":
                item_id = (qs.get("id") or [""])[0].strip()
                folder = (qs.get("folder") or [""])[0].strip() or None
                if not item_id:
                    self._send_html(400, "<h3>缺少收藏参数 id</h3>")
                    return
                item, is_new = storage.add_bookmark_by_id(item_id, folder=folder)
                if not item:
                    self._send_html(404, "<h3>未找到对应的日报条目，可能来自更早之前的旧版邮件。</h3><p><a href='/'>返回收藏夹</a></p>")
                    return
                storage.export_bookmarks_markdown(md_path)
                if is_new and auto_star_github and item["item_type"] == "github":
                    _star_github_repo_async(storage, md_path, item_id, item["item_key"])
                self._send_html(
                    200,
                    render_saved_page(item, is_new, auto_star_github, storage.list_folders()),
                )
                return

            if path == "/move":
                item_id = (qs.get("id") or [""])[0].strip()
                folder = (qs.get("folder") or [""])[0].strip()
                next_view = (qs.get("next") or ["home"])[0].strip()
                if item_id and folder:
                    storage.move_bookmark_folder(item_id, folder)
                    storage.export_bookmarks_markdown(md_path)
                if next_view == "saved" and item_id:
                    matches = [x for x in storage.list_bookmarks() if x["id"] == item_id]
                    if matches:
                        self._send_html(
                            200,
                            render_saved_page(
                                matches[0],
                                is_new=False,
                                auto_star=False,
                                folders=storage.list_folders(),
                                just_moved=True,
                            ),
                        )
                        return
                self._redirect("/?folder=" + quote(folder) if folder else "/")
                return

            if path == "/folder/add":
                name = (qs.get("name") or [""])[0].strip()
                if name:
                    storage.add_folder(name)
                    storage.export_bookmarks_markdown(md_path)
                    self._redirect("/?folder=" + quote(name))
                    return
                self._redirect("/")
                return

            if path == "/folder/delete":
                name = (qs.get("name") or [""])[0].strip()
                if name:
                    storage.delete_folder(name)
                    storage.export_bookmarks_markdown(md_path)
                self._redirect("/")
                return

            if path == "/delete":
                item_id = (qs.get("id") or [""])[0].strip()
                if item_id:
                    storage.remove_bookmark(item_id)
                    storage.export_bookmarks_markdown(md_path)
                self._redirect("/")
                return

            if path == "/":
                active_folder = (qs.get("folder") or [""])[0].strip()
                items = storage.list_bookmarks()
                folders = storage.list_folders()
                self._send_html(200, render_bookmarks_home(items, folders, active_folder=active_folder))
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
