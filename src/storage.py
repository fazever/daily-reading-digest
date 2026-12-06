from __future__ import annotations

from contextlib import closing
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, List, Set
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


TRACKING_PARAM_PREFIXES = ("utm_", "at_", "fbclid", "gclid", "ocid", "ref", "src")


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
