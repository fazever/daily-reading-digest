import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

from src.bookmark_server import create_server
from src.mailer import render_html_digest
from src.models import CuratedArticle, CuratedGitHubRepo, DigestReport
from src.storage import SeenStorage, make_item_id, suggest_folder


class TestBookmarksFeature(unittest.TestCase):
    def test_bookmark_http_save_list_delete_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            storage = SeenStorage(tmp_path / "test.db")
            md_path = tmp_path / "bookmarks.md"

            item_id = make_item_id("github", "commaai/openpilot")
            storage.save_digest_items(
                [
                    {
                        "id": item_id,
                        "item_type": "github",
                        "item_key": "commaai/openpilot",
                        "title": "开源自动驾驶系统",
                        "url": "https://github.com/commaai/openpilot",
                        "tag": "低空与工科",
                        "summary": "支持 300 多款车的开源智驾系统",
                        "extra_note": "参考其控制回路设计无人机航迹跟踪",
                        "source_name": "commaai/openpilot",
                    }
                ]
            )

            server = create_server("127.0.0.1", 0, storage, md_path, auto_star_github=False)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                with urlopen(f"http://127.0.0.1:{port}/health") as r:
                    self.assertEqual(r.status, 200)
                    self.assertIn('"ok": true', r.read().decode("utf-8"))

                with urlopen(f"http://127.0.0.1:{port}/save?id={item_id}") as r:
                    body = r.read().decode("utf-8")
                    self.assertIn("低空与工程", body)
                    self.assertIn("开源自动驾驶系统", body)

                self.assertTrue(md_path.exists())
                md_text = md_path.read_text(encoding="utf-8")
                self.assertIn("低空与工程", md_text)
                self.assertIn("commaai/openpilot", md_text)

                # Move to custom folder
                with urlopen(f"http://127.0.0.1:{port}/move?id={item_id}&folder={quote('Agent 与插件')}&next=saved") as r:
                    moved_body = r.read().decode("utf-8")
                    self.assertIn("已移动到「Agent 与插件」", moved_body)

                # Add & delete custom folder
                with urlopen(f"http://127.0.0.1:{port}/folder/add?name={quote('飞控算法')}") as r:
                    self.assertEqual(r.status, 200)
                self.assertIn("飞控算法", storage.list_folders())
                with urlopen(f"http://127.0.0.1:{port}/folder/delete?name={quote('飞控算法')}") as r:
                    self.assertEqual(r.status, 200)
                self.assertNotIn("飞控算法", storage.list_folders())

                with urlopen(f"http://127.0.0.1:{port}/") as r:
                    home = r.read().decode("utf-8")
                    self.assertIn("开源自动驾驶系统", home)
                    self.assertIn("AIGC 相关", home)
                    self.assertIn("Agent 与插件", home)

                with urlopen(f"http://127.0.0.1:{port}/delete?id={item_id}") as r:
                    self.assertEqual(r.status, 200)
                self.assertEqual(storage.list_bookmarks(), [])
            finally:
                server.shutdown()
                server.server_close()

    def test_suggest_folder_categories(self):
        self.assertEqual(
            suggest_folder({"title": "MCP 插件编排 Agent 工作流", "item_type": "github"}),
            "Agent 与插件",
        )
        self.assertEqual(
            suggest_folder({"title": "本地微调大模型生图工具", "item_type": "github"}),
            "AIGC 相关",
        )
        self.assertEqual(
            suggest_folder({"title": "无人机 PX4 飞控仿真", "item_type": "github"}),
            "低空与工程",
        )

    def test_mailer_includes_one_click_bookmark_links(self):
        report = DigestReport(
            date_str="2026-12-06",
            editor_note="早安",
            daily_spark="保持好奇",
            github_repos=[
                CuratedGitHubRepo(
                    full_name="unslothai/unsloth",
                    url="https://github.com/unslothai/unsloth",
                    chinese_title="本地微调大模型",
                    track="实用工具与AI",
                    language="Python",
                    stars="10,000",
                    difficulty="低",
                    plain_intro="介绍",
                    tech_stack_note="PyTorch",
                    ai_remix_idea="魔改",
                    why_recommended="推荐",
                    item_id="abc123456789",
                )
            ],
            articles=[
                CuratedArticle(
                    title="测试文章",
                    url="https://example.com/art",
                    source_name="Aeon",
                    category="故事与哲理",
                    reading_time="5 分钟",
                    digest="导读",
                    highlight_quote="金句",
                    why_recommended="理由",
                    item_id="def987654321",
                )
            ],
            bookmark_base_url="http://127.0.0.1:8765",
        )
        html_out = render_html_digest(report)
        self.assertIn("http://127.0.0.1:8765/save?id=abc123456789", html_out)
        self.assertIn("http://127.0.0.1:8765/save?id=def987654321", html_out)
        self.assertIn("我的收藏夹", html_out)


if __name__ == "__main__":
    unittest.main()
