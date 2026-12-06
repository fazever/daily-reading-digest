import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from src.analyzer import DeepSeekAnalyzer, _match_feed_item
from src.models import RawFeedItem, RawGitHubRepo
from src.storage import SeenStorage, normalize_url_key


class TestAnalyzerMatching(unittest.TestCase):
    def test_match_feed_item_exact_url_and_title_fallback(self):
        item_a = RawFeedItem(
            title="Trump signs energy bill",
            url="https://example.com/energy",
            source_name="CNBC",
            category="财经与商业",
            lang="en",
        )
        item_b = RawFeedItem(
            title="Fortnite first person mode",
            url="https://example.com/fortnite",
            source_name="The Verge",
            category="科技",
            lang="en",
        )
        url_map = {item_a.url: item_a, item_b.url: item_b}
        title_map = {item_a.title.lower(): item_a, item_b.title.lower(): item_b}

        # Exact URL match
        self.assertIs(
            _match_feed_item({"url": "https://example.com/energy"}, url_map, title_map),
            item_a,
        )
        # Trailing slash tolerance
        self.assertIs(
            _match_feed_item({"url": "https://example.com/fortnite/"}, url_map, title_map),
            item_b,
        )
        # Truncated URL rescued by exact original_title
        self.assertIs(
            _match_feed_item(
                {"url": "https://example.com/truncated", "original_title": "Trump signs energy bill"},
                url_map,
                title_map,
            ),
            item_a,
        )
        # Hallucinated item rejected instead of mismatching
        self.assertIsNone(
            _match_feed_item(
                {"url": "https://example.com/fake", "original_title": "Not in pool"},
                url_map,
                title_map,
            )
        )

    def test_curate_github_matches_by_full_name_not_position(self):
        analyzer = DeepSeekAnalyzer(
            llm_cfg={"api_key": "dummy"},
            user_profile="test",
            session=MagicMock(),
        )
        repos = [
            RawGitHubRepo(full_name="bitcoin/bitcoin", url="https://github.com/bitcoin/bitcoin", description="Bitcoin"),
            RawGitHubRepo(full_name="PX4/PX4-Autopilot", url="https://github.com/PX4/PX4-Autopilot", description="Drone autopilot"),
            RawGitHubRepo(full_name="baidu/Unlimited-SVG", url="https://github.com/baidu/Unlimited-SVG", description="SVG tool"),
        ]
        analyzer._call_json = MagicMock(
            return_value={
                "items": [
                    {
                        "full_name": "PX4/PX4-Autopilot",
                        "chinese_title": "PX4 飞控",
                        "track": "低空与工科",
                        "difficulty": "中高",
                        "plain_intro": "开源无人机飞控",
                        "tech_stack_note": "C++",
                        "ai_remix_idea": "仿真调参",
                        "why_recommended": "专业相关",
                    },
                    {
                        "full_name": "nonexistent/repo",
                        "chinese_title": "幻觉仓库",
                        "track": "破圈脑洞",
                        "difficulty": "低",
                        "plain_intro": "不存在",
                        "tech_stack_note": "N/A",
                        "ai_remix_idea": "N/A",
                        "why_recommended": "N/A",
                    },
                ]
            }
        )
        curated = analyzer.curate_github(repos, target_count=2)
        self.assertEqual(len(curated), 1)
        self.assertEqual(curated[0].full_name, "PX4/PX4-Autopilot")
        self.assertEqual(curated[0].url, "https://github.com/PX4/PX4-Autopilot")

    def test_normalize_url_and_storage_recent_titles(self):
        u1 = "https://www.bbc.com/news/world-123/?utm_source=rss&at_medium=RSS"
        u2 = "https://www.bbc.com/news/world-123"
        self.assertEqual(normalize_url_key(u1), normalize_url_key(u2))

        with tempfile.TemporaryDirectory() as tmp:
            db = SeenStorage(Path(tmp) / "test.db")
            db.mark_seen([(u1, "news", "德国研发太空激光武器")])
            seen = db.get_seen_keys("news", days=7)
            self.assertIn(normalize_url_key(u2), seen)
            titles = db.get_recent_titles("news", days=5)
            self.assertEqual(titles, ["德国研发太空激光武器"])


if __name__ == "__main__":
    unittest.main()
