# AniPlay

自动追番、番剧浏览与下载管理工具（面向 **Mac 开发 + 已 root 的旧安卓机（[homedroid](https://github.com/sudiptacmd/homedroid)）常驻运行** 场景设计，详见 [docs/PLAN.md](./docs/PLAN.md)）。

## 核心特性（规划中）

- **新番浏览与搜索**：对接 Bangumi.tv API，提供当季每日放送表、番剧搜索与详情页。
- **多源资源检索**：通过统一适配器对接 Mikan（蜜柑计划）、DMHY（动漫花园）、Nyaa 等资源站，支持字幕组与清晰度筛选。
- **下载**：默认对接 homedroid 自带的 `qBittorrent`（WebUI），可选 aria2。
- **全自动追番与整理**：定时轮询 RSS、自动解析标题与集数、去重下载、下载完成后通过 qBittorrent 改名并整理为 Jellyfin 兼容目录。
- **随处访问**：服务常驻在安卓机上，iPad / iPhone / Mac 用浏览器逛番、用 Jellyfin 客户端看番，外出时通过 Tailscale 访问。

## 技术栈

- **后端**：Python 3.11+ / FastAPI / SQLite / APScheduler
- **前端**：Vue 3 / Vite / Tailwind CSS
- **下载器**：`qBittorrent`（默认，homedroid 模块） / `aria2`（可选）

## 项目文档

- [项目规划与开发路线图](./docs/PLAN.md)
- [智能体协作规则](./AGENTS.md)

## 目录结构

```text
AniPlay/
├── AGENTS.md           # 智能体协作规范与开发约束
├── README.md           # 项目说明
├── docs/
│   └── PLAN.md         # 完整架构设计与分阶段里程碑
├── backend/            # Python FastAPI 后端服务
└── frontend/           # Vue 3 前端 WebUI
```

## 后端快速启动（Mac 开发环境，Windows 同样适用）

需要先安装 [uv](https://docs.astral.sh/uv/)（Mac：`brew install uv`；Windows：`winget install astral-sh.uv`）。以下命令都在 `backend/` 目录下执行：

```bash
uv venv --python 3.12                    # 第一次：创建虚拟环境（会自动下载 Python 3.12）
uv pip install -r requirements-dev.txt   # 安装依赖
cp .env.example .env                     # 可选：按需修改代理、端口等（Windows 用 copy）
uv run python -m app.main                # 启动服务
```

启动后浏览器打开 <http://127.0.0.1:8000/docs> 查看接口文档，<http://127.0.0.1:8000/api/health> 应返回 `"status": "ok"`。
数据库默认保存在项目根目录的 `data/aniplay.db`（已被 Git 忽略）。

运行测试：`uv run pytest`
