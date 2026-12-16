# AniPlay 项目规划与开发路线图

## 1. 场景定位与形态选择

结合实际使用场景（**Mac 开发 + Windows 大硬盘存储 + 跨平台使用**），本项目采用 **「跨平台本地 Web 服务（后端服务 + 浏览器界面）」** 形态：

- **开发与运行分离**：在 Mac 上开发和调试；在 Windows 大硬盘主机上常驻后台自动下载和存番。
- **局域网远程逛番**：在 Mac、手机或平板的浏览器里访问 `http://<Windows局域网IP>:8000`，即可浏览新番、手动挑集下载或管理追番，文件直接落盘到 Windows 大硬盘。
- **平滑扩展桌面端**：核心服务稳定后，可按需套一层 Tauri 外壳打包为 Win/Mac 桌面应用。

---

## 2. 技术栈与成熟组件复用

| 层级 | 选型 | 说明 |
| :--- | :--- | :--- |
| **后端框架** | `Python 3.11+` + `FastAPI` | 语法直观、异步性能好、自带 Swagger 接口文档，Mac/Win 无缝运行 |
| **数据库** | `SQLite`（内置，零安装） | 单文件数据库，无需额外安装 MySQL/Docker |
| **定时任务** | `APScheduler` | 轻量定时轮询 RSS，驱动全自动追番 |
| **前端界面** | `Vue 3` + `Vite` + `Tailwind CSS` | 组件化清晰，适合构建新番日历、卡片墙与下载管理面板 |
| **下载引擎（双模式）** | 1. **内置 `aria2c`**（默认，开箱即用）<br>2. **外接 `qBittorrent`**（可选） | 后端自动拉起对应平台的 `aria2c` 并通过 JSON-RPC 控制；同时抽象统一下载器接口，兼容 qBittorrent WebUI |
| **数据源** | **Bangumi.tv API**（番剧元数据）<br>**Mikan / DMHY / Nyaa**（资源源） | 直接调用 Bangumi 开放 API；资源站用适配器模式解耦，便于扩展 |
| **标题解析** | `Anitomy` 思路 / 规则引擎（后续可选 LLM 兜底） | 从字幕组文件名中提取番名、季度、集数、字幕组、分辨率 |

---

## 3. 系统架构图

```mermaid
flowchart TD
    UI["Web 浏览器界面 (Mac / Win / 手机)"] --> API["FastAPI 后端服务"]

    subgraph Core ["核心业务模块"]
        API --> Meta["番剧元数据模块 (Bangumi API + 缓存)"]
        API --> Search["资源检索与适配器 (Mikan / DMHY / Nyaa)"]
        API --> Sub["自动追番调度器 (定时轮询 RSS)"]
        Search --> Parser["标题解析引擎 (提取番名/集数/字幕组/画质)"]
        Sub --> Parser
    end

    subgraph Storage ["数据与下载层"]
        API --> DB[("SQLite 数据库")]
        Sub --> DB
        Parser --> DL["统一下载器接口"]
        DL --> Aria2["内置 aria2c 进程 (默认)"]
        DL --> QB["外部 qBittorrent WebUI (可选)"]
    end

    Aria2 --> Org["文件整理模块 (重命名 / 硬链接)"]
    QB --> Org
    Org --> Disk["Windows 大硬盘媒体目录 (兼容 Jellyfin/Emby)"]
```

---

## 4. 核心数据表设计（SQLite）

1. **`subscriptions`（追番订阅表）**
   - `id`, `bangumi_id`, `title`, `poster_url`
   - `source`（如 `mikan`）, `rss_url`
   - `subgroup_filter`, `resolution_filter`, `include_keywords`, `exclude_keywords`
   - `save_dir`, `season`, `enabled`, `last_checked_at`
2. **`download_tasks`（下载记录与去重表）**
   - `id`, `subscription_id`（可为空，兼容手动单集/合集下载）, `bangumi_id`
   - `raw_title`, `episode`, `magnet_or_torrent`
   - `downloader`（`aria2` / `qbittorrent`）, `external_gid`
   - `status`（`pending` / `downloading` / `completed` / `organized` / `failed`）, `progress`, `file_path`, `created_at`
3. **`settings`（系统配置表，Key-Value）**
   - 下载根目录、默认下载器、qBittorrent 连接配置、HTTP 代理、轮询间隔、重命名模板。
4. **`metadata_cache`（缓存表）**
   - 缓存 Bangumi 每日放送表与番剧详情，降低外部 API 请求频率并加速页面响应。

---

## 5. 分阶段开发路线图

### Phase 0：仓库初始化（当前阶段）
- [x] 创建 `AniPlay` 仓库与基础目录结构
- [x] 编写智能体协作规则 `AGENTS.md`
- [x] 编写项目规划文档 `docs/PLAN.md`
- [x] 关联并推送至 GitHub 远程仓库 `AniPlay`

### Phase 1：项目骨架 + 番剧浏览页（能逛番）
- [ ] 搭建 `backend/` FastAPI 骨架与 SQLite 初始化
- [ ] 搭建 `frontend/` Vue 3 + Vite + Tailwind 骨架
- [ ] 对接 Bangumi.tv API，实现当季每日新番日历、番剧搜索与详情页（含本地缓存）

### Phase 2：资源检索 + 内置 `aria2c` 一键下载（能手动下）
- [ ] 实现资源站适配器基类，首批支持 Mikan（蜜柑计划）与 DMHY（动漫花园）
- [ ] 实现番剧标题解析引擎（提取番名、集数、字幕组、分辨率）
- [ ] 封装内置 `aria2c` 进程管理与 JSON-RPC 客户端（支持 Win/Mac 自动下载或指定二进制）
- [ ] 前端番剧详情页集成资源搜索筛选 + 一键下载 + 下载管理页（进度/速度/暂停/删除）

### Phase 3：自动追番订阅 + 文件整理 + 兼容 qBittorrent（全自动）
- [ ] 番剧详情页支持「一键订阅追番」与规则配置（字幕组/清晰度/关键词）
- [ ] 实现 `APScheduler` 定时轮询 RSS、去重与自动推送下载
- [ ] 实现下载完成后自动重命名与硬链接/移动整理（兼容 Jellyfin / Emby / Plex）
- [ ] 实现 `qBittorrent` WebUI 适配器，设置页支持自由切换下载器

### Phase 4：跨平台体验打磨
- [ ] 提供 Mac (`.sh`) 与 Windows (`.bat`) 一键启动脚本
- [ ] 支持局域网访问开关与基础密码鉴权（方便 Mac 远程控制 Windows 主机）
- [ ] （可选）封装 Tauri 跨平台桌面外壳

---

## 6. 规划的项目目录结构

```text
AniPlay/
├── AGENTS.md                   # 智能体协作规则
├── README.md                   # 项目说明与启动指南
├── docs/
│   └── PLAN.md                 # 本文档：架构设计与进度跟踪
├── backend/                    # Python FastAPI 后端
│   ├── app/
│   │   ├── main.py             # 启动入口（API、定时任务、aria2c 管理）
│   │   ├── database.py         # SQLite 连接与建表
│   │   ├── routers/            # 路由：bangumi / search / download / subscription / settings
│   │   └── services/
│   │       ├── bangumi.py      # Bangumi.tv API 封装
│   │       ├── parser.py       # 标题解析引擎
│   │       ├── organizer.py    # 重命名与硬链接整理
│   │       ├── scheduler.py    # 定时追番调度
│   │       ├── sources/        # 资源站适配器 (mikan.py, dmhy.py, nyaa.py)
│   │       └── downloaders/    # 下载器抽象层 (aria2.py, qbittorrent.py)
│   ├── bin/                    # 存放平台对应的 aria2c 二进制（不入库）
│   └── requirements.txt
└── frontend/                   # Vue 3 + Vite + Tailwind 前端
    └── src/
        ├── views/              # 每日新番 / 搜索 / 番剧详情 / 追番管理 / 下载列表 / 设置
        ├── components/         # 番剧卡片 / 资源列表 / 下载进度条
        └── api/                # 后端接口封装
```
