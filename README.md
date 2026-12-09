---
title: NOVA Market Terminal
emoji: 📈
colorFrom: green
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
---

# NOVA Market Terminal

一个零依赖、前后端分层的 A 股查询作业。搜索 `600519`、公司名称或行业关键词，系统会从东方财富公开资讯搜索接口、东方财富上市公司公告接口和新浪财经滚动资讯接口抓取真实场外信息，清洗文本、规范发布时间、按标题与日期跨源去重，再写入 SQLite 并在“场外信息”卡片中展示。行情图表和指数带仍是明确标注的演示数据。

## 本地启动

需要 Python 3.10 或更新版本，无需安装第三方包。在项目根目录运行：

```powershell
python app.py
```

Windows 用户也可以双击 `start.bat` 启动。

浏览器访问 <http://localhost:8000>。也可以直接检查接口：

```powershell
Invoke-RestMethod "http://localhost:8000/api/quote?symbol=600519"
Invoke-RestMethod "http://localhost:8000/api/health"
Invoke-RestMethod "http://localhost:8000/api/news?q=600519&limit=12"
```

可用股票代码示例：`600519`（贵州茅台）、`000001`（平安银行）、`300750`（宁德时代）、`601318`（中国平安）。直接搜索中文公司名或行业关键词，可在资讯页面查看新闻结果。

## 前后端结构

- `frontend/`：独立的 HTML、CSS 和 JavaScript 界面；通过 `fetch('/api/quote?symbol=...')` 调用后端。
- `app.py`：演示行情 API 和静态页面服务。
- `news.py`：公开数据源适配、文本清洗、跨源去重、SQLite 持久化、查询缓存与筛选排序。
- `data/news.sqlite3`：运行时自动创建的 SQLite 库（已在 `.gitignore` 中排除）。记录包含资讯类型、来源、发布方、股票代码、标题、清洗后摘要、原文链接、标准 UTC 发布时间和抓取时间，并通过查询关联表保留关键词搜索记录。
- `render.yaml`：Render 免费 Web Service 的部署配置，Render 会自动提供端口并检查 `/api/health`。

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 服务健康状态 |
| GET | `/api/market` | 大盘指数 Mock 数据 |
| GET | `/api/quote?symbol=600519` | 股票报价、指标及模拟走势图序列 |
| GET | `/api/news?q=600519&limit=12` | 查询公告/财经资讯；支持 A 股代码、公司名称或行业关键词 |

可选参数：`kind=all|news|announcement` 筛选资讯类型，`sort=latest|relevance` 排序，`refresh=1` 忽略缓存并重新抓取。设置 `NEWS_DB_PATH` 可指定 SQLite 文件，`NEWS_FETCH_TIMEOUT` 可设置数据源请求超时，`NEWS_CACHE_SECONDS` 可调整缓存时间（默认 300 秒）。健康接口 `/api/health` 会报告数据库和资讯源模式。

## 场外信息数据链路

1. 搜索会并行调用东方财富资讯检索与新浪财经滚动资讯；对应 A 股代码或已知公司名还会抓取该上市公司的东方财富公告。
2. `clean_text()` 移除 HTML 标签、脚本、控制字符和多余空白；标题规范化后结合中国日期生成全局去重键，同一条新闻不会因被多个来源转载而重复入库。
3. 新闻摘要、公告分类和规范化的发布时间写入 SQLite。默认缓存 5 分钟，连接失败时也会返回该查询之前存好的内容，并标注哪些来源暂不可用。

可以通过环境变量调整行为：`NEWS_DB_PATH` 指定数据库文件，`NEWS_FETCH_TIMEOUT` 指定单个源的超时时间（默认 8 秒）。

## 部署到 Render

将本项目推送到 GitHub，然后在 Render 选择 **New → Blueprint** 并连接仓库。Render 会读取 `render.yaml` 创建服务；部署完成后，访问 Render 提供的 `https://…onrender.com` 地址。免费实例休眠后第一次访问可能需要几十秒唤醒。

## 不用 GitHub：部署到 Hugging Face Spaces

仓库和在线页面可以由同一个 Space 提供。登录 Hugging Face 后创建一个 **Public Space**，SDK 选择 **Docker**，将本项目文件上传到 Space。根目录中的 `Dockerfile` 会监听平台提供的 7860 端口；构建完成后，Space 页面同时给出源码地址和在线访问地址。

## 仓库交付

项目文件可直接提交到课程仓库。部署与公开仓库链接需要绑定到你的 GitHub / Render 账号；完成授权后，将仓库 URL 和 Render URL 填入作业提交即可。
