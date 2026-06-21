# Reddit 英语学习阅读器

抓取已登录 Reddit 账号的 front page listing，把标题和正文翻译成简体中文，
并生成英文版、中文版、英中对照版 Markdown，以及便于后续导入 Anki/数据库的
JSONL。

## 先说清楚：API 能抓到什么

`reddit.front.best()` 对应 Reddit 的 front page `best` listing。登录后，它通常会
反映账号订阅和 Reddit 的首页排序，因此很适合做“接近首页”的个人阅读源。

它不保证与网页 UI 完全一致。网页上的 `Because you visited...`、
`Recommended for you`、地域推荐、推荐社区卡片等前端模块，没有公开的、
可保证逐条复刻的帖子 API。因此建议先比较 API `best` 和网页 `Best` 的前
20～30 条；学习用途通常不需要追求 100% 一致。

另外，Reddit 在 2026-06-05 更新的 Responsible Builder Policy 中明确说明：
访问 Reddit 数据需要申请并获得批准。请只按获批范围使用官方 OAuth API，
不要绕过限流、验证码或访问控制。本项目定位为个人、低频、本地学习工具。

- [Reddit Responsible Builder Policy](https://support.reddithelp.com/hc/en-us/articles/42728983564564-Responsible-Builder-Policy)
- [Reddit Data API Terms](https://redditinc.com/policies/data-api-terms)
- [Reddit API 文档](https://www.reddit.com/dev/api/)
- [PRAW front page 文档](https://praw.readthedocs.io/en/stable/code_overview/reddit/front.html)

## 1. 先申请 Reddit Data API 权限

截至 2026-06，Reddit 已关闭新 OAuth Client ID 的自助申请。未获批账号访问
`/prefs/apps` 时，通常只会看到 Responsible Builder Policy 提示，无法创建
应用。这不是表单填写错误。

先打开以下官方表单：

https://support.reddithelp.com/hc/en-us/requests/new?ticket_form_id=14868593862164

在 `What do you need assistance with?` 中选择 `Request Data Access`，以
`Developer`、非商业个人用途申请。应如实说明：

- 工具只读取登录用户自己的 front-page listing；
- 用于个人英语学习，在本地生成英中对照材料；
- 不发帖、评论、投票、私信或执行任何账号操作；
- 不训练模型、不出售或公开分发 Reddit 数据；
- 低频使用，并遵守 OAuth、User-Agent、限流和内容删除要求；
- Devvit 不适用，因为这是用户电脑上的本地个人阅读器，不是在 Reddit 内运行
  的社区应用。

收到 Reddit 明确批准后，再登录
https://www.reddit.com/prefs/apps 创建 OAuth 应用并取得 Client ID。不要通过
换账号、重复申请或非官方抓取来绕过审批。

## 2. 安装

Windows PowerShell：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

编辑 `.env`，填入获批 Reddit 应用的 `client_id` 和清楚标识用途及账号的
`user_agent`。Web/script app 通常还要填写 `client_secret`；installed app
可能没有 secret，可保持为空。`.env` 已被 `.gitignore` 排除，不要提交密钥。

## 3. 登录 Reddit

推荐使用 OAuth refresh token，避免把 Reddit 密码保存在配置中：

```powershell
python reddit_auth.py
```

脚本会给出 Reddit 授权链接。授权后，把浏览器地址栏里的完整回调 URL 粘贴
回终端，再把生成的 `REDDIT_REFRESH_TOKEN` 放进 `.env`。

如果你的应用暂时只能使用 script/password flow，也可留空
`REDDIT_REFRESH_TOKEN`，并填写 `REDDIT_CLIENT_SECRET`、`REDDIT_USERNAME`
和 `REDDIT_PASSWORD`。

## 4. 先测试首页 API

先关闭翻译，免费验证抓取结果：

```powershell
python reddit_reader.py --feed best --limit 30 --translator none
```

打开 `output/*_en.md`，和 Reddit 网页首页的 `Best` 排序比较。如果内容重合度
够高，就继续使用 API；若你必须逐条复刻网页推荐卡片，公开 API 做不到保证
一致，而浏览器自动化只能作为低频、脆弱的兜底。

其他 listing：

```powershell
python reddit_reader.py --feed hot --limit 20 --translator none
python reddit_reader.py --feed top --time-filter week --limit 20 --translator none
```

## 5. 开启中文翻译

在 `.env` 填入 `OPENAI_API_KEY`。模型可通过 `OPENAI_MODEL` 或 `--model`
自行选择：

```powershell
python reddit_reader.py --feed best --limit 20
```

默认会生成：

```text
output/
  YYYY-MM-DD_reddit_best_en.md
  YYYY-MM-DD_reddit_best_zh.md
  YYYY-MM-DD_reddit_best_bilingual.md
  YYYY-MM-DD_reddit_best.jsonl
  .translation_cache.json
```

翻译缓存以模型、提示词和原文计算哈希，同一内容再次运行不会重复请求模型。

常用选项：

```powershell
# 只保留 Reddit 自带正文的 self posts
python reddit_reader.py --only-self-posts

# 跳过正文翻译长度限制（长帖会增加成本）
python reddit_reader.py --max-body-chars 0

# 包含 NSFW 帖子（默认跳过）
python reddit_reader.py --include-nsfw

# 查看完整帮助
python reddit_reader.py --help
```

运行本地测试：

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

## 当前边界

- 只读取帖子标题和 Reddit self-text，不抓外链文章全文。
- 不抓评论；评论树需要额外请求，且会显著增加数据量和翻译成本。
- API 返回的是 Reddit front page listing，不是网页前端所有推荐模块的镜像。
- 不应用于训练模型、公开镜像、批量再分发或商业数据采集，除非你另外取得了
  Reddit 及相关权利人的许可。
