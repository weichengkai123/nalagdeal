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

一个零依赖、前后端分层的股票行情演示站。前端是独立的静态页面，后端用 Python 标准库提供 JSON API；输入股票代码后，浏览器会请求后端并展示行情、走势图和指标。当前全部行情均为 Mock 数据，不构成投资建议。

## 本地启动

需要 Python 3.10 或更新版本，无需安装第三方包。在项目根目录运行：

```powershell
python app.py
```

Windows 用户也可以双击 `start.bat` 启动。

浏览器访问 <http://localhost:8000>。也可以直接检查接口：

```powershell
Invoke-RestMethod "http://localhost:8000/api/quote?symbol=NVDA"
Invoke-RestMethod "http://localhost:8000/api/health"
```

常用示例：AAPL、NVDA、MSFT、TSLA、AMZN、GOOGL、META、BABA、NFLX、AMD。其他合法代码会返回可重复生成的 Mock 行情。

## 前后端结构

- `frontend/`：独立的 HTML、CSS 和 JavaScript 界面；通过 `fetch('/api/quote?symbol=...')` 调用后端。
- `app.py`：行情 API、Mock 数据生成和静态页面服务。UI 与数据接口代码分开，部署时同域提供服务，避免跨域配置。
- `render.yaml`：Render 免费 Web Service 的部署配置，Render 会自动提供端口并检查 `/api/health`。

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 服务健康状态 |
| GET | `/api/market` | 大盘指数 Mock 数据 |
| GET | `/api/quote?symbol=AAPL` | 股票报价、指标及走势图序列 |

## 部署到 Render

将本项目推送到 GitHub，然后在 Render 选择 **New → Blueprint** 并连接仓库。Render 会读取 `render.yaml` 创建服务；部署完成后，访问 Render 提供的 `https://…onrender.com` 地址。免费实例休眠后第一次访问可能需要几十秒唤醒。

## 不用 GitHub：部署到 Hugging Face Spaces

仓库和在线页面可以由同一个 Space 提供。登录 Hugging Face 后创建一个 **Public Space**，SDK 选择 **Docker**，将本项目文件上传到 Space。根目录中的 `Dockerfile` 会监听平台提供的 7860 端口；构建完成后，Space 页面同时给出源码地址和在线访问地址。

## 仓库交付

项目文件可直接提交到课程仓库。部署与公开仓库链接需要绑定到你的 GitHub / Render 账号；完成授权后，将仓库 URL 和 Render URL 填入作业提交即可。
