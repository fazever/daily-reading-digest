from __future__ import annotations

from contextlib import closing
import hashlib
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


TRACKING_PARAM_PREFIXES = ("utm_", "at_", "fbclid", "gclid", "ocid", "ref", "src")

DEFAULT_FOLDERS = [
    "AIGC 相关",
    "低空与工程",
    "Agent 与插件",
    "实用工具与效率",
    "深度阅读与杂谈",
    "未分类",
]


def suggest_folder(item: Dict[str, Any]) -> str:
    """根据条目标题、标签与简介智能推荐默认收藏夹。"""
    blob = " ".join(
        str(item.get(k) or "")
        for k in ("title", "item_key", "tag", "summary", "extra_note")
    ).lower()

    if any(k in blob for k in ("低空", "无人机", "evtol", "drone", "uav", "px4", "ardupilot", "飞控", "机器人", "robot", "嵌入式", "esp32", "自动驾驶", "openpilot", "工科")):
        return "低空与工程"
    if any(k in blob for k in ("agent", "智能体", "mcp", "插件", "plugin", "skill", "claude code", "codex", "工作流", "workflow", "编排", "多代理")):
        return "Agent 与插件"
    if any(k in blob for k in ("aigc", "大模型", "llm", "微调", "生图", "视频生成", "语音", "模型", "transformer", "deepseek", "openai", "anthropic", "ai ")):
        return "AIGC 相关"
    if item.get("item_type") == "article":
        return "深度阅读与杂谈"
    return "实用工具与效率"


def make_item_id(item_type: str, url_or_key: str) -> str:
    """生成稳定的 12 位短 ID，供邮件内一键收藏链接使用。"""
    norm = normalize_url_key(url_or_key) if "://" in (url_or_key or "") else (url_or_key or "").strip().lower()
    raw = f"{item_type}:{norm}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def normalize_url_key(url: str) -> str:
    """规范化 URL（去尾部斜杠和追踪参数），避免同一文章因参数不同绕过去重。"""
    raw = (url or "").strip()
    if not raw or "://" not in raw:
        return raw.lower()
    parts = urlsplit(raw)
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not any(k.lower().startswith(p) for p in TRACKING_PARAM_PREFIXES)
    ]
    clean_path = parts.path.rstrip("/")
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            clean_path,
            urlencode(filtered_q),
            "",
        )
    )


class SeenStorage:
    """SQLite 去重存储，防止重复推送已看过的项目、新闻或文章。"""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seen_items (
                    item_key TEXT PRIMARY KEY,
                    item_type TEXT NOT NULL,
                    title TEXT,
                    seen_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS digest_items (
                    id TEXT PRIMARY KEY,
                    item_type TEXT NOT NULL,
                    item_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    tag TEXT DEFAULT '',
                    summary TEXT DEFAULT '',
                    extra_note TEXT DEFAULT '',
                    source_name TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bookmarks (
                    id TEXT PRIMARY KEY,
                    item_type TEXT NOT NULL,
                    item_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    tag TEXT DEFAULT '',
                    summary TEXT DEFAULT '',
                    extra_note TEXT DEFAULT '',
                    source_name TEXT DEFAULT '',
                    starred_github INTEGER DEFAULT 0,
                    folder TEXT DEFAULT '未分类',
                    saved_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS folders (
                    name TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL
                )
                """
            )
            # 兼容旧库：若 bookmarks 表尚未有 folder 列则平滑新增
            existing_cols = {
                row[1] for row in conn.execute("PRAGMA table_info(bookmarks)").fetchall()
            }
            if "folder" not in existing_cols:
                conn.execute("ALTER TABLE bookmarks ADD COLUMN folder TEXT DEFAULT '未分类'")
            now = datetime.now().isoformat()
            conn.executemany(
                "INSERT OR IGNORE INTO folders (name, created_at) VALUES (?, ?)",
                [(name, now) for name in DEFAULT_FOLDERS],
            )
            conn.commit()

    def get_seen_keys(self, item_type: str, days: int = 30) -> Set[str]:
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT item_key FROM seen_items WHERE item_type = ? AND seen_at >= ?",
                (item_type, cutoff),
            ).fetchall()
        keys: Set[str] = set()
        for (k,) in rows:
            keys.add(k)
            if item_type in ("news", "article"):
                keys.add(normalize_url_key(k))
            else:
                keys.add(k.lower())
        return keys

    def get_recent_titles(self, item_type: str, days: int = 5, limit: int = 80) -> List[str]:
        """获取最近 N 天已推送过的标题，用于大模型跨媒体/同事件语义去重。"""
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT title FROM seen_items
                WHERE item_type = ? AND seen_at >= ? AND title IS NOT NULL AND title != ''
                ORDER BY seen_at DESC
                LIMIT ?
                """,
                (item_type, cutoff, limit),
            ).fetchall()
        return [r[0].strip() for r in rows if r[0] and r[0].strip()]

    def mark_seen(self, items: Iterable[tuple[str, str, str]]) -> None:
        """items: iterable of (item_key, item_type, title)"""
        now = datetime.now().isoformat()
        normalized_rows = []
        for k, t, title in items:
            key = normalize_url_key(k) if t in ("news", "article") else k.strip().lower()
            normalized_rows.append((key, t, title, now))
        with closing(self._connect()) as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO seen_items (item_key, item_type, title, seen_at)
                VALUES (?, ?, ?, ?)
                """,
                normalized_rows,
            )
            conn.commit()

    def save_digest_items(self, items: Iterable[Dict[str, Any]]) -> None:
        """保存已生成的 GitHub/文章卡片元数据，供一键收藏按短 ID 查询。"""
        now = datetime.now().isoformat()
        rows = [
            (
                item["id"],
                item["item_type"],
                item["item_key"],
                item["title"],
                item["url"],
                item.get("tag", ""),
                item.get("summary", ""),
                item.get("extra_note", ""),
                item.get("source_name", ""),
                now,
            )
            for item in items
        ]
        if not rows:
            return
        with closing(self._connect()) as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO digest_items
                (id, item_type, item_key, title, url, tag, summary, extra_note, source_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()

    def _row_to_dict(self, row: sqlite3.Row | tuple, cols: List[str]) -> Dict[str, Any]:
        return dict(zip(cols, row))

    def get_digest_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        cols = ["id", "item_type", "item_key", "title", "url", "tag", "summary", "extra_note", "source_name", "created_at"]
        with closing(self._connect()) as conn:
            row = conn.execute(
                f"SELECT {', '.join(cols)} FROM digest_items WHERE id = ?",
                (item_id,),
            ).fetchone()
        return self._row_to_dict(row, cols) if row else None

    def add_bookmark_by_id(
        self, item_id: str, folder: Optional[str] = None
    ) -> Tuple[Optional[Dict[str, Any]], bool]:
        """按短 ID 将日报条目加入收藏夹，返回 (item_dict, is_newly_added)。"""
        item = self.get_digest_item(item_id)
        if not item:
            return None, False
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT folder, saved_at FROM bookmarks WHERE id = ?", (item_id,)
            ).fetchone()
            if row:
                item["folder"] = row[0] or "未分类"
                item["saved_at"] = row[1]
                return item, False
            target_folder = (folder or "").strip() or suggest_folder(item)
            conn.execute(
                "INSERT OR IGNORE INTO folders (name, created_at) VALUES (?, ?)",
                (target_folder, datetime.now().isoformat()),
            )
            conn.execute(
                """
                INSERT INTO bookmarks
                (id, item_type, item_key, title, url, tag, summary, extra_note, source_name, starred_github, folder, saved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    item["id"],
                    item["item_type"],
                    item["item_key"],
                    item["title"],
                    item["url"],
                    item.get("tag", ""),
                    item.get("summary", ""),
                    item.get("extra_note", ""),
                    item.get("source_name", ""),
                    target_folder,
                    now,
                ),
            )
            conn.commit()
        item["folder"] = target_folder
        item["saved_at"] = now
        return item, True

    def list_folders(self) -> List[str]:
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT name FROM folders ORDER BY rowid ASC").fetchall()
        names = [r[0] for r in rows if r[0]]
        if "未分类" not in names:
            names.append("未分类")
        return names

    def add_folder(self, name: str) -> bool:
        clean = (name or "").strip()
        if not clean:
            return False
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO folders (name, created_at) VALUES (?, ?)",
                (clean, datetime.now().isoformat()),
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_folder(self, name: str) -> bool:
        clean = (name or "").strip()
        if not clean or clean == "未分类":
            return False
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE bookmarks SET folder = '未分类' WHERE folder = ?",
                (clean,),
            )
            cur = conn.execute("DELETE FROM folders WHERE name = ?", (clean,))
            conn.commit()
            return cur.rowcount > 0

    def move_bookmark_folder(self, item_id: str, folder: str) -> bool:
        target = (folder or "").strip() or "未分类"
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO folders (name, created_at) VALUES (?, ?)",
                (target, datetime.now().isoformat()),
            )
            cur = conn.execute(
                "UPDATE bookmarks SET folder = ? WHERE id = ?",
                (target, item_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def mark_bookmark_starred(self, item_id: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE bookmarks SET starred_github = 1 WHERE id = ?",
                (item_id,),
            )
            conn.commit()

    def remove_bookmark(self, item_id: str) -> bool:
        with closing(self._connect()) as conn:
            cur = conn.execute("DELETE FROM bookmarks WHERE id = ?", (item_id,))
            conn.commit()
            return cur.rowcount > 0

    def list_bookmarks(
        self, item_type: Optional[str] = None, folder: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        cols = [
            "id",
            "item_type",
            "item_key",
            "title",
            "url",
            "tag",
            "summary",
            "extra_note",
            "source_name",
            "starred_github",
            "folder",
            "saved_at",
        ]
        clauses: List[str] = []
        params: List[Any] = []
        if item_type in ("github", "article"):
            clauses.append("item_type = ?")
            params.append(item_type)
        if folder:
            clauses.append("folder = ?")
            params.append(folder)
        query = f"SELECT {', '.join(cols)} FROM bookmarks"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY saved_at DESC"
        with closing(self._connect()) as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        results = []
        for r in rows:
            d = self._row_to_dict(r, cols)
            d["folder"] = d.get("folder") or "未分类"
            results.append(d)
        return results

    def export_bookmarks_markdown(self, md_path: str | Path) -> Path:
        """按收藏夹分组同步导出为可读的 Markdown 文件，方便随时备份或检索。"""
        out = Path(md_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        items = self.list_bookmarks()
        folders = self.list_folders()

        grouped: Dict[str, List[Dict[str, Any]]] = {f: [] for f in folders}
        for b in items:
            f = b.get("folder") or "未分类"
            grouped.setdefault(f, []).append(b)

        lines = [
            "# 我的每日伴读收藏夹",
            "",
            f"> 共收藏 **{len(items)}** 项，分布在 **{sum(1 for v in grouped.values() if v)}** 个收藏夹中",
            "",
        ]
        for folder_name, folder_items in grouped.items():
            if not folder_items:
                continue
            lines.append(f"## 📁 {folder_name}（{len(folder_items)}）")
            lines.append("")
            for b in folder_items:
                is_gh = b["item_type"] == "github"
                icon = "🚀" if is_gh else "📖"
                star_tag = " · ⭐ 已自动 Star" if b.get("starred_github") else ""
                lines.append(f"### {icon} [{b['title']}]({b['url']})")
                meta = (
                    f"- 仓库：`{b['item_key']}`"
                    if is_gh
                    else f"- 来源：{b['source_name']}"
                )
                lines.append(f"{meta} | 标签：{b['tag']} | 收藏时间：{b['saved_at']}{star_tag}")
                if b.get("summary"):
                    lines.append(f"- 简介：{b['summary']}")
                if b.get("extra_note"):
                    note_label = "AI 魔改灵感" if is_gh else "金句/亮点"
                    lines.append(f"- {note_label}：{b['extra_note']}")
                lines.append("")

        out.write_text("\n".join(lines), encoding="utf-8")
        return out
