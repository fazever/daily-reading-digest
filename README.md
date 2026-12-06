# Daily Reading Digest（个人每日伴读日报）

每天早上自动聚合 **近期热门 GitHub 项目**、**当日国内外与政经军外/低空经济新闻**、**近期热门深度与趣味文章**，由 **DeepSeek API** 结合个人画像进行筛选、翻译、大白话解读与 AI 复刻灵感提炼，最终生成排版清晰的 HTML 伴读邮件发送到个人邮箱。

## 快速使用

```powershell
# 1. 测试各信息源连通性（不消耗 DeepSeek Token）
.\run_digest.bat --test-sources

# 2. 试运行（生成本地 HTML 预览到 output/，不发邮件、不写入去重库）
.\run_digest.bat --dry-run

# 3. 正式运行一次（发送邮件并记录已读去重）
.\run_digest.bat

# 4. 注册每日定时任务 + 开机自启本机一键收藏服务（默认每天 07:30 发日报）
.\register_task.ps1 -Time "07:30"

# 5. 手动启动本机一键收藏服务（访问 http://127.0.0.1:8765 查看收藏夹）
.\start_bookmarks.bat
```

## 一键收藏夹

- 在日报邮件的 **GitHub 项目** 和 **精选文章** 卡片底部，直接点击 **「⭐ 一键收藏」** 即可自动保存中文标题、大白话简介、AI 复刻灵感与原链接，无需手动添加浏览器书签。
- 收藏 GitHub 项目时，后台还会自动通过 `gh` CLI 为原仓库点 Star。
- 随时打开 `http://127.0.0.1:8765` 浏览、按分类筛选或搜索全部收藏，同时本地自动同步生成可读的 `output/bookmarks.md`。

## 自定义偏好

编辑 `config.yaml` 即可随时调整：
- `user_profile`：更新你的关注方向与阅读口味
- `curation`：调整每日推荐数量（默认 GitHub 7 个 + 新闻 18 条 + 文章 7 篇）
- `news.feeds` / `articles.feeds`：自由增删 RSS 订阅源
