from __future__ import annotations

from contextlib import closing
import hashlib
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


TRACKING_PARAM_PREFIXES = ("utm_", "at_", "fbclid", "gclid", "ocid", "ref", "src")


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
                    saved_at TEXT NOT NULL
                )
                """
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

    def add_bookmark_by_id(self, item_id: str) -> Tuple[Optional[Dict[str, Any]], bool]:
        """按短 ID 将日报条目加入收藏夹，返回 (item_dict, is_newly_added)。"""
        item = self.get_digest_item(item_id)
        if not item:
            return None, False
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        with closing(self._connect()) as conn:
            exists = conn.execute(
                "SELECT 1 FROM bookmarks WHERE id = ?", (item_id,)
            ).fetchone()
            if exists:
                return item, False
            conn.execute(
                """
                INSERT INTO bookmarks
                (id, item_type, item_key, title, url, tag, summary, extra_note, source_name, starred_github, saved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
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
                    now,
                ),
            )
            conn.commit()
        item["saved_at"] = now
        return item, True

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

    def list_bookmarks(self, item_type: Optional[str] = None) -> List[Dict[str, Any]]:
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
            "saved_at",
        ]
        query = f"SELECT {', '.join(cols)} FROM bookmarks"
        params: tuple = ()
        if item_type in ("github", "article"):
            query += " WHERE item_type = ?"
            params = (item_type,)
        query += " ORDER BY saved_at DESC"
        with closing(self._connect()) as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._row_to_dict(r, cols) for r in rows]

    def export_bookmarks_markdown(self, md_path: str | Path) -> Path:
        """将全部收藏同步导出为可读的 Markdown 文件，方便随时备份或检索。"""
        out = Path(md_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        items = self.list_bookmarks()
        github_items = [x for x in items if x["item_type"] == "github"]
        article_items = [x for x in items if x["item_type"] == "article"]

        lines = [
            "# 我的每日伴读收藏夹",
            "",
            f"> 共收藏 **{len(items)}** 项（GitHub 项目 {len(github_items)} 个 · 精选文章 {len(article_items)} 篇）",
            "",
            "## 🚀 GitHub 项目收藏",
            "",
        ]
        if not github_items:
            lines.append("_暂无收藏的 GitHub 项目_")
            lines.append("")
        for b in github_items:
            star_tag = " · ⭐ 已自动 Star" if b.get("starred_github") else ""
            lines.append(f"### [{b['title']}]({b['url']})")
            lines.append(f"- 仓库：`{b['item_key']}` | 分类：{b['tag']} | 收藏时间：{b['saved_at']}{star_tag}")
            if b.get("summary"):
                lines.append(f"- 简介：{b['summary']}")
            if b.get("extra_note"):
                lines.append(f"- AI 魔改灵感：{b['extra_note']}")
            lines.append("")

        lines.extend(["## 📖 精选文章收藏", ""])
        if not article_items:
            lines.append("_暂无收藏的精选文章_")
            lines.append("")
        for b in article_items:
            lines.append(f"### [{b['title']}]({b['url']})")
            lines.append(f"- 来源：{b['source_name']} | 分类：{b['tag']} | 收藏时间：{b['saved_at']}")
            if b.get("summary"):
                lines.append(f"- 精华导读：{b['summary']}")
            if b.get("extra_note"):
                lines.append(f"- 金句/亮点：{b['extra_note']}")
            lines.append("")

        out.write_text("\n".join(lines), encoding="utf-8")
        return out
