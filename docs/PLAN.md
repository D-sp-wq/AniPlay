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

## 2.5 可借鉴的开源项目与许可证规则

> 许可证信息核对于 2026-12-16。引入或复制前请再次确认对方仓库的当前许可证。

### 直接作为依赖库使用（优先）
| 项目 | 用途 | 许可证 | 用在哪 |
| :--- | :--- | :--- | :--- |
| [`aria2p`](https://github.com/pawamoy/aria2p) | aria2 JSON-RPC 客户端 | ISC | Phase 2：`aria2.py` 下载器，不自己手写 RPC |
| [`qbittorrent-api`](https://github.com/rmartin16/qbittorrent-api) | qBittorrent WebUI 客户端 | MIT | Phase 3：`qbittorrent.py` 下载器 |
| [`anitopy`](https://github.com/igorcmoura/anitopy) | Anitomy 的 Python 移植，用于解析文件名 | MPL-2.0 | Phase 2：标题解析的兜底方案（对中文字幕组标题支持一般，需配合自定义规则） |

### 可复制并修改代码（必须保留版权声明）
- **[AutoBangumi](https://github.com/EstrellaXD/Auto_Bangumi)**（MIT，Python）：功能与本项目 Phase 2～3 高度重合，重点参考：
  - `backend/src/module/parser/analyser/raw_parser.py`：中文字幕组标题解析正则 → 我们的 `services/parser.py`
  - `backend/src/module/network/site/mikan.py`：Mikan 页面与 RSS 解析 → `services/sources/mikan.py`
  - `backend/src/module/parser/analyser/bgm_calendar.py`：Bangumi 每日放送 → `services/bangumi.py`
  - `backend/src/module/downloader/`：下载器抽象基类 + aria2 / qB 实现 → `services/downloaders/`
  - `backend/src/module/manager/renamer.py`：重命名策略 → `services/organizer.py`

### 只参考思路，禁止复制代码
- **[ani-rss](https://github.com/wushuo894/ani-rss)**（GPL-2.0，Java）：复制代码会让 AniPlay 也必须改用 GPL 开源；可参考其功能设计与交互。
- **[bangumi/server](https://github.com/bangumi/server)**（AGPL-3.0）：只调用 Bangumi 公开 API，接口说明见 [bangumi/api](https://github.com/bangumi/api) 文档。

### 数据
- **[bangumi-data](https://github.com/bangumi-data/bangumi-data)**（数据采用 CC BY 4.0，需注明来源为 bangumi-data）：番剧在 Bangumi ID 与各放送站之间的对应关系，可用于 Mikan 番剧与 Bangumi 条目的匹配。

### 借鉴代码的操作规范
1. 只从 **MIT / BSD / ISC / Apache-2.0** 等宽松许可证项目复制代码；GPL / AGPL 项目只看思路。MPL-2.0 项目优先作为依赖使用，如复制文件，该文件需保持 MPL-2.0。
2. 复制或改写的文件头部注明来源，例如：`# Adapted from EstrellaXD/Auto_Bangumi (MIT) - backend/src/module/parser/analyser/raw_parser.py`。
3. 在仓库根目录维护 `THIRD_PARTY_NOTICES.md`，列出借鉴的项目、许可证与原版权声明；使用 bangumi-data 时在其中及界面「关于」处注明数据来源。
4. 借鉴来的代码同样要符合 `AGENTS.md` 的规范（`pathlib.Path`、async、类型注解、超时与异常处理），不能原样照搬不加检查。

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
   - `info_hash`（**唯一约束 UNIQUE**，去重的主要依据：同一个种子可能出现在多个 RSS 里，只按标题去重容易重复下载）
   - `downloader`（`aria2` / `qbittorrent`）, `external_gid`
   - `status`（`pending` / `downloading` / `completed` / `organized` / `failed`）, `progress`, `file_path`, `created_at`
3. **`settings`（系统配置表，Key-Value）**
   - 下载根目录、默认下载器、qBittorrent 连接配置、HTTP 代理、轮询间隔、重命名模板。
4. **`metadata_cache`（缓存表）**
   - 缓存 Bangumi 每日放送表与番剧详情，降低外部 API 请求频率并加速页面响应。
5. **`schema_version`（表结构版本表）**
   - 只存一个版本号。启动时对比版本号，按顺序执行 `backend/app/migrations/` 下的升级脚本（如 `001_init.sql`、`002_add_xxx.sql`）。
   - 不引入 Alembic 等迁移框架，保持简单；以后改表结构时只需新增一个脚本，不必删库重建。

---

## 4.5 关键约定（贯穿各阶段）

- **网络代理**：Bangumi API、Mikan、Nyaa 在国内常需代理。从 Phase 1 起，后端所有外部 HTTP 请求统一通过一个共享的 HTTP 客户端发出，代理地址从 `.env`（如 `ANIPLAY_PROXY=http://127.0.0.1:7890`）读取；后续设置页可覆盖该值。
- **监听地址与安全**：在完成密码鉴权之前，服务默认只监听 `127.0.0.1`（仅本机可访问）。需要局域网访问时须显式开启（如 `.env` 中 `ANIPLAY_HOST=0.0.0.0`），并在 Phase 2 前提供一个简单的访问口令，避免局域网内任何人都能操控下载。
- **前端部署方式**：开发时 Vite 开发服务器与 FastAPI 分开运行（Vite 代理 `/api` 到后端）；生产环境由 FastAPI 直接托管 `frontend/dist` 静态文件，Windows 主机上**只需运行一个 Python 进程，无需安装 Node.js**。
- **aria2c 二进制来源**：第一版不做自动下载。按以下顺序查找：设置中手动指定的路径 → `backend/bin/` 下的文件 → 系统 `PATH` 中的 `aria2c`（Mac 可用 `brew install aria2`，Windows 可从 aria2 官方 GitHub Releases 下载）。都找不到时给出清晰的提示与下载指引。
- **硬链接与目录规划**：硬链接要求下载目录与媒体库目录位于**同一分区**（NTFS / APFS 均支持）。这样既能继续做种，又不额外占用空间。设置页需提示这一点；跨盘时按 `AGENTS.md` 约定自动回退为复制或移动，并在日志中说明。

---

## 5. 分阶段开发路线图

### Phase 0：仓库初始化（已完成）
- [x] 创建 `AniPlay` 仓库与基础目录结构
- [x] 编写智能体协作规则 `AGENTS.md`
- [x] 编写项目规划文档 `docs/PLAN.md`
- [x] 关联并推送至 GitHub 远程仓库 `AniPlay`

### Phase 1：项目骨架 + 番剧浏览页（能逛番）（当前阶段）
> 建议按顺序小步推进，每一步都能单独启动验证，跑通后再做下一步。

- [ ] 1.1 搭建 `backend/` FastAPI 骨架：SQLite 初始化 + `schema_version` 升级机制 + `.env` 配置读取（含代理、监听地址，默认 `127.0.0.1`）+ 带超时与代理的共享 HTTP 客户端
- [ ] 1.2 对接 Bangumi.tv 每日放送接口，提供新番日历 API（含 `metadata_cache` 本地缓存）
- [ ] 1.3 搭建 `frontend/` Vue 3 + Vite + Tailwind 骨架（开发时 Vite 代理 `/api` 到后端）
- [ ] 1.4 前端每日新番日历页，前后端联调跑通
- [ ] 1.5 番剧搜索 + 详情页（后端 API + 前端页面）
- [ ] 1.6 FastAPI 托管前端构建产物 `frontend/dist`，实现单进程运行

### Phase 2：资源检索 + 内置 `aria2c` 一键下载（能手动下）
- [ ] 开工前：在本地试跑 AutoBangumi，逐个模块确认哪些可直接借鉴、哪些需重做（见 2.5 节），并创建 `THIRD_PARTY_NOTICES.md`
- [ ] 实现资源站适配器基类，首批支持 Mikan（蜜柑计划）与 DMHY（动漫花园）
- [ ] 实现番剧标题解析引擎（提取番名、集数、字幕组、分辨率；借鉴 AutoBangumi `raw_parser.py` 的规则，`anitopy` 兜底）
- [ ] 封装内置 `aria2c` 进程管理与 JSON-RPC 客户端（RPC 部分直接使用 `aria2p`；第一版按「手动指定路径 → `backend/bin/` → 系统 PATH」查找二进制，找不到时给出指引；自动下载二进制留到以后）
- [ ] 下载任务按 `info_hash` 去重
- [ ] 前端番剧详情页集成资源搜索筛选 + 一键下载 + 下载管理页（进度/速度/暂停/删除）
- [ ] 开启局域网访问前的简单访问口令（在完整鉴权之前，防止局域网内其他人操控下载）

### Phase 3：自动追番订阅 + 文件整理 + 兼容 qBittorrent（全自动）
- [ ] 番剧详情页支持「一键订阅追番」与规则配置（字幕组/清晰度/关键词）
- [ ] 实现 `APScheduler` 定时轮询 RSS、去重与自动推送下载
- [ ] 实现下载完成后自动重命名与硬链接/移动整理（兼容 Jellyfin / Emby / Plex；同分区用硬链接保留做种，跨盘自动回退为复制或移动，设置页提示目录规划）
- [ ] 实现 `qBittorrent` WebUI 适配器（基于 `qbittorrent-api`），设置页支持自由切换下载器

### Phase 4：跨平台体验打磨
- [ ] 提供 Mac (`.sh`) 与 Windows (`.bat`) 一键启动脚本
- [ ] 设置页提供局域网访问开关与正式的密码鉴权（替代 Phase 2 的简单访问口令，方便 Mac 远程控制 Windows 主机）
- [ ] （可选）封装 Tauri 跨平台桌面外壳

---

## 6. 规划的项目目录结构

```text
AniPlay/
├── AGENTS.md                   # 智能体协作规则
├── THIRD_PARTY_NOTICES.md      # 借鉴的开源项目、许可证与版权声明（Phase 2 创建）
├── README.md                   # 项目说明与启动指南
├── docs/
│   └── PLAN.md                 # 本文档：架构设计与进度跟踪
├── backend/                    # Python FastAPI 后端
│   ├── app/
│   │   ├── main.py             # 启动入口（API、定时任务、aria2c 管理）
│   │   ├── config.py           # 读取 .env（代理、监听地址等）
│   │   ├── database.py         # SQLite 连接与建表
│   │   ├── migrations/         # 表结构升级脚本 (001_init.sql, ...)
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
