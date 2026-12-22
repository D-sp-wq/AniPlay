# AniPlay 项目规划与开发路线图

## 1. 场景定位与形态选择

实际使用场景：**Mac 开发 + 已 root 的旧安卓机（512GB）当 24 小时家庭服务器 + iPad / iPhone / Mac 看番**。
本项目采用 **「轻量 Web 服务（后端服务 + 浏览器界面）」** 形态，运行在 [homedroid](https://github.com/sudiptacmd/homedroid) 之上：

- **开发与运行分离**：在 Mac 上开发和调试；在安卓机上常驻运行，负责自动追番和存番。
- **复用 homedroid 已有的能力，AniPlay 只做它缺少的部分**：
  - homedroid 提供：Linux 运行环境（Alpine，经 proot 运行）、**qBittorrent**（下载）、**Jellyfin**（影音库与播放）、**Tailscale**（外网访问）、开机自启与进程保活。
  - AniPlay 负责：**Bangumi 新番日历与番剧信息、Mikan / DMHY 等中文资源检索、字幕组标题解析、追番订阅、整理成 Jellyfin 能识别的目录**。homedroid 自带的 Sonarr / Prowlarr 不支持这些。
- **随处看番**：iPad / iPhone / Mac 用 Jellyfin 客户端（Swiftfin、Infuse 等）在家里局域网或通过 Tailscale 在外面看；浏览器打开 AniPlay 页面逛番、挑集、管理追番。
- **不再作为主要目标**：Windows 大硬盘主机、内置 `aria2c` 二进制、Windows `.bat` 启动脚本、Tauri 桌面外壳。代码仍保持跨平台（Mac 能直接运行开发），这些作为可选项保留在 Phase 4。

### 1.1 手机端部署架构

```text
已 root 的安卓机（homedroid）
├── qBittorrent 模块   :8081   下载到 /media/Downloads
├── Jellyfin 模块      :8096   媒体库 /media/Anime（AniPlay 整理后的番剧）
├── Tailscale 模块              外网访问所有端口
└── AniPlay（homedroid「部署 Deployment」，Python 运行时，proot 内）
        ├── 通过 http://127.0.0.1:8081 控制 qBittorrent
        ├── 数据库与配置：/var/lib/aniplay（内部存储）
        └── 整理番剧到 /media/Anime
```

**homedroid 侧的建议设置**（root 功能均为可选、默认关闭）：

| 设置 | 建议 | 原因 |
| :--- | :--- | :--- |
| Keep modules alive（root） | **开** | 解除 Android 12+ 的后台子进程数量限制并加入电池白名单，防止下载和服务被系统杀掉 |
| Start on boot | **开** | 手机重启后自动恢复服务 |
| Battery guard / 充电控制（root） | **开** | 长期插电时限制充电上限，减少电池鼓包风险；注意 homedroid 被强制结束时可能一直停止充电，需重启 homedroid 或手机恢复 |
| Media 存储位置 | **保持默认（Alpine 内的 `/media`，在机身存储里）** | 默认位置对 AniPlay 部署可见。一旦移到其他位置（共享存储、SD 卡、U 盘），`/media` 只绑定给模块，部署看到的是空目录（只能改用 `/storage/<卷>` 路径，且需开启「所有文件访问」）。另外 FAT32/exFAT 不支持链接，FAT32 单文件不能超过 4GB |
| Run modules with chroot（root，实验性） | **关** | 对 AniPlay 部署不生效（部署总是在 proot 中运行），而且会让被入侵的模块获得整机 root 权限 |
| USB disks（root） | 按需 | 以后空间不够时，可挂载 ext4 格式的 U 盘 / 硬盘扩容 |

**手机配置**（2026-12-16 确认）：16GB 内存 + 512GB 存储，Android 16（准备升级 Android 17），已 root。满足 homedroid 与 Jellyfin 的要求（64 位、内存 ≥ 3GB、Android 8+）。

> ⚠️ 已 root 的手机做系统更新（OTA）通常会丢失 root，部分机型会更新失败。升级前先按所用 root 工具（Magisk / KernelSU / APatch）的说明准备，升级后重新修补启动镜像，确认 root 与 homedroid 的 root 功能恢复正常。

---

## 2. 技术栈与成熟组件复用

| 层级 | 选型 | 说明 |
| :--- | :--- | :--- |
| **后端框架** | `Python 3.11+` + `FastAPI` | 语法直观、异步性能好、自带 Swagger 接口文档；Mac 开发，手机上在 Alpine Linux（musl）中运行 |
| **数据库** | `SQLite`（内置，零安装） | 单文件数据库，无需额外安装 MySQL/Docker |
| **定时任务** | `APScheduler` | 轻量定时轮询 RSS，驱动全自动追番 |
| **前端界面** | `Vue 3` + `Vite` + `Tailwind CSS` | 组件化清晰，适合构建新番日历、卡片墙与下载管理面板 |
| **下载器** | 1. **qBittorrent**（默认，使用 homedroid 的 qBittorrent 模块）<br>2. aria2（可选，homedroid 的 aria2 模块） | 统一下载器接口 `BaseDownloader`；qBittorrent 支持分类、改名和设置保存位置，便于整理文件。AniPlay 不再自带或启动 `aria2c` 二进制 |
| **播放** | **Jellyfin**（homedroid 模块） | AniPlay 不做播放器，只把番剧整理成 Jellyfin 能识别的目录 |
| **数据源** | **Bangumi.tv API**（番剧元数据）<br>**Mikan / DMHY / Nyaa**（资源源） | 直接调用 Bangumi 开放 API；资源站用适配器模式解耦，便于扩展 |
| **标题解析** | `Anitomy` 思路 / 规则引擎（后续可选 LLM 兜底） | 从字幕组文件名中提取番名、季度、集数、字幕组、分辨率 |

---

## 2.5 可借鉴的开源项目与许可证规则

> 许可证信息核对于 2026-12-16。引入或复制前请再次确认对方仓库的当前许可证。

### 运行平台（并行运行，不复制代码）
- **[homedroid](https://github.com/sudiptacmd/homedroid)**（GPL-3.0，Kotlin）：AniPlay 的运行平台。AniPlay 作为独立程序在其中运行，并通过 HTTP 调用 qBittorrent / Jellyfin，不产生 GPL 义务。**不要把 homedroid 的 Kotlin / Shell 代码复制进 AniPlay**；也不打算修改它的 APK 或给它加模块（它的模块清单打包在 APK 里，改动需要维护分支版本，并失去官方更新）。

### 直接作为依赖库使用（优先）
| 项目 | 用途 | 许可证 | 用在哪 |
| :--- | :--- | :--- | :--- |
| [`qbittorrent-api`](https://github.com/rmartin16/qbittorrent-api) | qBittorrent WebUI 客户端 | MIT | Phase 2：`qbittorrent.py` 默认下载器 |
| [`aria2p`](https://github.com/pawamoy/aria2p) | aria2 JSON-RPC 客户端 | ISC | Phase 4（可选）：`aria2.py` 下载器 |
| [`anitopy`](https://github.com/igorcmoura/anitopy) | Anitomy 的 Python 移植，用于解析文件名 | MPL-2.0 | Phase 2：标题解析的兜底方案（对中文字幕组标题支持一般，需配合自定义规则） |

### 可复制并修改代码（必须保留版权声明）
- **[AutoBangumi](https://github.com/EstrellaXD/Auto_Bangumi)**（MIT，Python）：功能与本项目 Phase 2～3 高度重合，而且同样以 qBittorrent 为主要下载器，重点参考：
  - `backend/src/module/parser/analyser/raw_parser.py`：中文字幕组标题解析正则 → 我们的 `services/parser.py`
  - `backend/src/module/network/site/mikan.py`：Mikan 页面与 RSS 解析 → `services/sources/mikan.py`
  - `backend/src/module/parser/analyser/bgm_calendar.py`：Bangumi 每日放送 → `services/bangumi.py`
  - `backend/src/module/downloader/`：下载器抽象基类 + qB 实现 → `services/downloaders/`
  - `backend/src/module/manager/renamer.py`：重命名规则（番名 / 季 / 集的命名格式） → `services/organizer.py`

### 只参考思路，禁止复制代码
- **[ani-rss](https://github.com/wushuo894/ani-rss)**（GPL-2.0，Java）：复制代码会让 AniPlay 也必须改用 GPL 开源；可参考其功能设计与交互。
- **[bangumi/server](https://github.com/bangumi/server)**（AGPL-3.0）：只调用 Bangumi 公开 API，接口说明见 [bangumi/api](https://github.com/bangumi/api) 文档。
- **homedroid**（GPL-3.0）：见上，只并行运行、参考思路。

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
    UI["浏览器 (Mac / iPad / iPhone)"] --> API["AniPlay FastAPI 后端 (homedroid 部署)"]
    Player["Jellyfin 客户端 (Swiftfin / Infuse)"] --> JF

    subgraph Core ["AniPlay 核心业务模块"]
        API --> Meta["番剧元数据模块 (Bangumi API + 缓存)"]
        API --> Search["资源检索与适配器 (Mikan / DMHY / Nyaa)"]
        API --> Sub["自动追番调度器 (定时轮询 RSS)"]
        Search --> Parser["标题解析引擎 (提取番名/集数/字幕组/画质)"]
        Sub --> Parser
        API --> DB[("SQLite 数据库 /var/lib/aniplay")]
        Sub --> DB
        Parser --> DL["统一下载器接口"]
        DL --> Org["文件整理模块 (下载完删除种子，移动并改名到媒体库)"]
    end

    subgraph Homedroid ["homedroid 提供的模块（同一台手机）"]
        QB["qBittorrent :8081"]
        JF["Jellyfin :8096"]
        TS["Tailscale (外网访问)"]
        Media[("/media：Downloads / Anime")]
    end

    DL --> QB
    Org --> QB
    QB --> Media
    JF --> Media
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
   - `downloader`（`qbittorrent` / `aria2`）, `external_gid`
   - `status`（`pending` / `downloading` / `completed` / `organized` / `failed`）, `progress`, `file_path`, `created_at`
3. **`settings`（系统配置表，Key-Value）**
   - qBittorrent 地址与账号、下载目录、媒体库目录、HTTP 代理、轮询间隔、重命名模板。
4. **`metadata_cache`（缓存表）**
   - 缓存 Bangumi 每日放送表与番剧详情，降低外部 API 请求频率并加速页面响应。
5. **`schema_version`（表结构版本表）**
   - 只存一个版本号。启动时对比版本号，按顺序执行 `backend/app/migrations/` 下的升级脚本（如 `001_init.sql`、`002_add_xxx.sql`）。
   - 不引入 Alembic 等迁移框架，保持简单；以后改表结构时只需新增一个脚本，不必删库重建。

---

## 4.5 关键约定（贯穿各阶段）

- **网络代理**：Bangumi API、Mikan、Nyaa 在国内常需代理。后端所有外部 HTTP 请求统一通过一个共享的 HTTP 客户端发出，代理地址只从 `ANIPLAY_PROXY` 读取（不自动使用系统代理）；后续设置页可覆盖该值。手机上使用 Debian 里常驻的 AniPlay 专用代理 `http://127.0.0.1:7890`（mihomo，只监听本机、不开 TUN/VPN，见 `docs/proxy-mihomo.md`）。
  - **qBittorrent 永远不走代理**（用户要求，2026-12-17）：qBittorrent 自身不设代理；AniPlay 连接本机 qBittorrent 的客户端**必须单独使用不走代理的连接**，`ANIPLAY_PROXY` 只用于访问外部网站。
- **监听地址与安全**：
  - 服务默认只监听 `127.0.0.1`。在 homedroid 上，Tailscale 会把外网访问转发到手机的 `127.0.0.1`，所以**只监听 `127.0.0.1` 时仍可通过 Tailscale 访问，但局域网设备访问不到**。需要局域网直连时再设置 `ANIPLAY_HOST=0.0.0.0`。
  - 鉴权**不能信任来自 `127.0.0.1` 的请求**（Tailscale 和隧道的流量都显示为来自本机），所有访问都要校验口令。
- **前端部署方式**：开发时 Vite 开发服务器与 FastAPI 分开运行（Vite 代理 `/api` 到后端）；生产环境由 FastAPI 直接托管 `frontend/dist` 静态文件，手机上**只运行一个 Python 进程，不需要 Node.js**。前端在 Mac 上构建，构建产物如何送到手机见 Phase 1 的 1.7。
- **目录约定（手机上）**：
  - 下载目录：`/media/Downloads`（qBittorrent 默认）；媒体库：`/media/Anime`（AniPlay 专用，**不要用 `/media/Shows`**，那是 Sonarr 的目录）。
  - AniPlay 数据目录：`ANIPLAY_DATA_DIR=/var/lib/aniplay`。**必须放在部署目录 `/srv/<id>` 之外**：homedroid 每次从 git 重新部署（包括自动部署）都会执行 `git clean -fdx`，删除部署目录里所有未提交的文件（包括默认的 `data/` 和 `backend/.env`）。
  - 手机上**不使用 `backend/.env`**：所有 `ANIPLAY_*` 配置（数据目录、代理、qB 密码等）都填在 homedroid 部署的环境变量设置里。
  - 所有路径都是配置项，不写死在代码里；Mac 开发时用本机路径。
- **做种策略：下载完成即停止做种**（用户决定，2026-12-16，担心运营商对上传限流）：
  - 下载过程中的上传不做限制（BT 下载时本身会边下边传，无法完全关闭）；设置页保留一个可选的「下载时上传限速」，默认不限。注意 qBittorrent 中限速填 0 表示不限速。
  - AniPlay 添加种子时为每个种子设置分享率上限 0、做种时间上限 0，作为保险；homedroid 的 qBittorrent 全局默认是无限做种，AniPlay 不修改全局设置，只管自己添加的种子（统一放在 `aniplay` 分类下）。
  - 下载完成后，AniPlay 立即**删除种子（保留文件）**，再整理文件。
- **文件整理**：因为不做种，整理时**直接移动并改名**即可，不需要硬链接。下载目录 `/media/Downloads` 与媒体库 `/media/Anime` 在同一个文件系统上，移动只是改名，瞬间完成、不占额外空间。这也避开了 homedroid 的 proot 环境里没有真正硬链接的问题。跨文件系统时（例如以后媒体库放到 U 盘）自动改为复制后删除原文件。
- **手机上的 Python 依赖**：手机上的 Alpine Linux 使用 musl，新增依赖前要确认有 `musllinux` 的 arm64 预编译包，避免在手机上编译。`pydantic-core` 已确认有；其余依赖在 1.2 冒烟测试中验证，不行就改用不带原生扩展的版本（例如用 `uvicorn` 代替 `uvicorn[standard]`）。
- **适合直接播放的资源**：手机的硬件只帮助视频编码，解码、ASS 字幕烧录等都靠 CPU，旧手机转码很吃力。追番规则应能偏好可直接播放的版本（AVC/HEVC、内封或外挂字幕，避免需要服务端转码的格式），客户端选择能自己渲染 ASS 字幕的播放器（如 Infuse）。

---

## 5. 分阶段开发路线图

### Phase 0：仓库初始化（已完成）
- [x] 创建 `AniPlay` 仓库与基础目录结构
- [x] 编写智能体协作规则 `AGENTS.md`
- [x] 编写项目规划文档 `docs/PLAN.md`
- [x] 关联并推送至 GitHub 远程仓库 `AniPlay`

### Phase 1：项目骨架 + 番剧浏览页（能逛番）（当前阶段）
> 建议按顺序小步推进，每一步都能单独启动验证，跑通后再做下一步。

- [x] 1.1 搭建 `backend/` FastAPI 骨架：SQLite 初始化 + `schema_version` 升级机制 + `.env` 配置读取（含代理、监听地址，默认 `127.0.0.1`）+ 带超时与代理的共享 HTTP 客户端
- [ ] 1.2 **手机端冒烟测试**（尽早排除风险）：手机上安装 homedroid 与 qBittorrent、Jellyfin、Tailscale 模块，按 1.1 节表格打开建议的设置；装好 Jellyfin 后立即完成首次设置（第一个访问者会成为管理员）。把当前后端以「部署」方式跑起来，验证：
  - Python 依赖在 Alpine arm64 上能直接安装（不需要编译）；
  - 部署配置（已准备好，详见 `docs/deploy-homedroid.md`）：仓库根目录的 `requirements.txt` 引用 `backend/requirements.txt`；运行时选 python，启动命令 `cd backend && exec python -m app.main`；`config.py` 在没有 `ANIPLAY_PORT` 时读取 homedroid 注入的 `PORT`。homedroid 还会注入 `HOST=0.0.0.0`，**AniPlay 故意不读取它**，监听地址仍只认 `ANIPLAY_HOST`（默认 `127.0.0.1`）；
  - 已确认（2026-12-17，通过 adb）：手机 Android 17 + KernelSU，homedroid 的 Alpine 3.25 提供 Python 3.14；全部 30 个依赖都有 `musllinux` arm64 的 cp314 预编译包，后端测试在 Python 3.14 下全部通过；媒体库目录为默认 `/media`。手机上另有 Debian 13 chroot（`ssh phone`），只作调试工具，AniPlay 运行在 homedroid 部署中；
  - 重新部署后，`/var/lib/aniplay` 里的数据库仍然保留；
  - 部署进程能读写 `/media` 与 `/var/lib/aniplay`，能访问 `http://127.0.0.1:8081` 的 qBittorrent；
  - 在 proot 里测试：通过接口删除 qBittorrent 种子（保留文件）后，把文件从 `/media/Downloads` 移动到 `/media/Anime`，Jellyfin 能正常识别；
  - iPad / iPhone 通过 Tailscale 能打开 `/api/health` 与 Jellyfin；临时设置 `ANIPLAY_HOST=0.0.0.0` 后，局域网也能打开 `/api/health`（验证完改回）。
  - 结果写入 `docs/deploy-homedroid.md`。
  - **2026-12-17 首次部署结果**：依赖安装、`/api/health`、重新部署后数据保留均通过；qBittorrent 可从本机访问，下载目录与媒体库在同一存储上。**未完成**：① 国内网络下 Bangumi 被屏蔽（DNS 污染 + 连接被切断），手机上需要一个常驻代理供 `ANIPLAY_PROXY` 使用；② 手机上的 Tailscale 尚未登录，iPad / iPhone 远程访问未测。
  - **2026-12-17 代理**：①已解决。手机 Debian 里装了 AniPlay 专用的 mihomo 代理（只监听 `127.0.0.1:7890`，qBittorrent 不走代理），部署加上 `ANIPLAY_PROXY` 后 `/api/calendar` 返回本季 114 部。详见 `docs/plan-proxy.md`、`docs/proxy-mihomo.md`。另外发现：手机重启后必须先解锁一次，所有服务才会启动。
- [x] 1.3 对接 Bangumi.tv 每日放送接口，提供新番日历 API（含 `metadata_cache` 本地缓存）
  - 接口：`GET /api/calendar`（`?refresh=true` 强制刷新），返回固定 7 天、按在看人数排序；缓存 6 小时，Bangumi 连不上时返回旧缓存并标记 `stale: true`，失败后 5 分钟内不反复重试
- [x] 1.4 搭建 `frontend/` Vue 3 + Vite + Tailwind 骨架（开发时 Vite 代理 `/api` 到后端）
  - Vue 3 + Vite 8 + Tailwind 4（JavaScript，不用 TypeScript，降低上手难度）；路由用 `#` 形式网址（如 `/#/settings`），1.7 托管时后端无需额外配置；接口统一经 `src/api/` 调用；导航栏右侧圆点显示后端连接状态；首页目前是占位页，1.5 替换为日历
- [x] 1.5 前端每日新番日历页，前后端联调跑通
  - 2026-12-22 增加往季番剧：首页可切换季度（网址 `/#/?season=2024-07`），接口 `GET /api/calendar/season?year=2024&month=7`，见 `services/seasons.py`。
  - 按星期 Tab 切换（默认今天）+「全部」Tab；支持按热度/评分排序、关键词快速筛选、手动刷新与旧缓存降级提示；点击卡片弹出预览弹窗并支持跳转 Bangumi
- [x] 1.6 番剧搜索 + 详情页（后端 API + 前端页面）
  - 后端：`GET /api/anime/search`（Bangumi v0 动画搜索）与 `GET /api/anime/{id}`（带 6h 缓存与降级）；前端：搜索页（支持分页）与番剧详情页
- [x] 1.7 FastAPI 托管前端构建产物 `frontend/dist`，实现单进程运行；确定构建产物送到手机的方式（推荐：Mac 上打包含 `dist` 的压缩包，用 homedroid 部署的上传功能；备选：单独的发布分支）
  - FastAPI 按 `ANIPLAY_FRONTEND_DIR` → `frontend/dist` → `ANIPLAY_DATA_DIR/frontend` 优先级自动托管前端；手机上放在 `/var/lib/aniplay/frontend` 以跨 git 重新部署保留

### Phase 2：资源检索 + qBittorrent 一键下载（能手动下）
- [ ] 开工前：在本地试跑 AutoBangumi，逐个模块确认哪些可直接借鉴、哪些需重做（见 2.5 节），并创建 `THIRD_PARTY_NOTICES.md`
- [x] 实现资源站适配器基类，首批支持 Mikan（蜜柑计划）与 DMHY（动漫花园）
- [x] 实现番剧标题解析引擎（提取番名、集数、字幕组、分辨率、编码、字幕形式；纯正则轻量实现，零原生编译依赖）
- [x] 实现下载器抽象基类 `BaseDownloader` 与 **qBittorrent 适配器**：登录（连接 qB 使用单独的不走 `ANIPLAY_PROXY` 的 HTTP 客户端）、按 `aniplay` 分类添加种子（同时设置分享率上限 0、做种时间上限 0）、查询进度、暂停/恢复/删除（默认保留文件）
- [x] 下载任务按 `info_hash` 去重
- [x] 前端番剧详情页集成资源搜索筛选 + 一键下载 + 下载管理页（进度/速度/暂停/删除）+ 追番管理页 + 设置页 qBittorrent 连接测试
  - 2026-12-18 改版：详情页的原始标题列表换成「选集下载」（`components/EpisodePicker.vue`）：按集显示格子和下载状态，每集按偏好（字幕语言/画质/字幕组，存在设置表 `pref_*`，各设备共用）推荐一个版本，一键补齐缺的集；其他版本用人话描述，原始标题默认收起。资源检索按 info_hash 去重（Mikan 和动漫花园常收录同一个种子），结果缓存 5 分钟。
- [x] 访问口令：所有请求都要校验（包括来自 `127.0.0.1` 的请求），防止通过局域网或 Tailscale 被他人操控下载
  - 2026-12-18 完成：除 `/api/health` 和 `/api/auth/*` 外，所有 `/api` 请求都校验 `Authorization: Bearer <令牌>`（含本机请求）；口令第一次打开页面时设置（只存 PBKDF2 哈希），或用环境变量 `ANIPLAY_PASSCODE`；令牌由口令哈希派生，改口令即失效；登录连错 5 次锁 1 分钟；开发/测试可用 `ANIPLAY_AUTH_DISABLED=true` 关闭。前端有口令弹窗与设置页修改入口。

### Phase 3：自动追番订阅 + 文件整理（全自动）
- [x] 番剧详情页支持「一键订阅追番」与规则配置（字幕组/清晰度/关键词/偏好可直接播放的版本）
  - 2026-12-18 完成：详情页订阅前可展开“追番规则”（季度、搜索关键词、字幕组、清晰度、必须包含、排除、集数偏移），订阅后在「追番」页修改。规则细节：字幕组/清晰度可写多个（逗号隔开，靠前的优先）；必须包含是“每个词都要有”，排除是“任一个就不要”；季度必须和资源标题一致；合集与认不出集数的资源不自动下载；清晰度 `1080`/`1080P`/`1920x1080`/`4K` 都能识别。纯函数在 `services/subscription_rules.py`，有样例标题测试。
  - 续作的连续编号：有的字幕组把第二季第 10 集写成 `[38]`，有的写 `- 10`。订阅有两个设置处理它：“集数偏移”（填前作总集数 28，38 自动换算成 10，两种写法合并成同一集）和“本季总话数”（订阅时取自 Bangumi，换算后超过的不自动下载，避免误下连续编号的资源）。任务里记录换算后的集数，整理时据此命名 `S02E10`。
- [x] 实现 `APScheduler` 定时轮询 RSS、去重与自动推送到 qBittorrent（手机上轮询间隔适当放长，节省电量与性能）
  - 2026-12-18 代码完成（后端 206 项测试全过，前端构建通过，浏览器里用假资源站走通订阅/检查/改规则）：`services/subscription_service.py` + 迁移 `004_subscription_polling.sql`；默认每 30 分钟查一次（`ANIPLAY_POLL_INTERVAL_MINUTES`，1～1440），服务启动一分钟后先查一次；追番页每个订阅有“立即检查”，顶部有“立即检查全部”，并显示最近检查时间与结果。
  - **2026-12-18 手机实测**（homedroid）：部署后数据库升到版本 4，调度器日志显示“每 30 分钟检查追番订阅”；经手机的代理检索真实 Mikan 返回 100 条（约 6.5 秒），按规则全部过滤、没有误下载；启动一分钟后定时任务自动跑了一次，日志“订阅轮询完成：检查 1 个订阅，推送 0 集下载”。**尚未让它真正下载一集新番**（推送这一步在 12-18 的整理实测里已用真实 qBittorrent 验证过）。部署时注意：macOS 的 tar 会带入 `._` 开头的隐藏文件，迁移目录里有它会启动失败，用 `COPYFILE_DISABLE=1 tar` 或部署后删除。
  - 去重：同一资源（info_hash）、同一集（不管哪个字幕组、哪个站）只下一次；记录存在 `subscription_seen` 表，所以手动删掉下载任务也不会被重新下载。第一次检查只下当前最新一集，更早的只记录不补下（想要的去详情页手动选）；之后每次最多推送 3 集，防止标题解析出错时一次推太多。改规则后下次检查同样按“第一次”处理。
  - 容错：单个订阅或单个资源站出错只记在该订阅上（追番页红字显示原因）；qBittorrent 连不上时不记录，下次重试；qBittorrent 拒绝某一个种子（链接失效、已在里面）时记为失败、不再重试它，继续处理后面的集数。
  - 一次对抗式评审（三个独立评审 + 质疑验证）发现并已修复：番名以数字结尾（`某番 2 - 05`）被误判成合集、被拒绝的种子会让订阅永久卡死、推送后没有立刻记录、`S02E05` / `[12 END]` / `2nd Season` / `第十二期` 解析不到、小数集（12.5）排序错误、清晰度写 `4K` 对不上。
- [x] 实现下载完成后的自动整理：从 qBittorrent 删除种子（保留文件），再按 Jellyfin 规则改名并移动到 `/media/Anime/<番名>/Season N/`；跨文件系统时自动改为复制后删除原文件；整理失败时保留原文件并在下载管理页提示
  - 2026-12-18 代码完成（后端 133 项测试全过，前端构建通过）：`services/organizer.py`（纯文件操作：生成计划、改名、移动、跨文件系统复制校验后删除、只清空目录）、`services/organize_service.py`（流程编排）、迁移 `003_organize.sql`。流程：确认下载完成 → 先生成完整计划（不合格不动任何东西）→ 删种子保留文件 → 改名移动 → 记录；每 30 秒由 APScheduler 检查一次（设置里可关），失败的任务不自动重试，下载页有“重试整理”。
  - 命名：`<媒体库>/<番名>/Season 01/<番名> - S01E05.mkv`，同名字幕随视频一起整理；合集会逐集识别，无法识别集数的文件（如片头片尾）跳过并提示。番名优先级：详情页传入 > 订阅标题 > 资源标题解析。
  - **2026-12-18 手机实测通过**（homedroid，qBittorrent v5.3.1）：经 AniPlay 的 `POST /api/downloads` 添加一个本地做好的 2MB 测试种子 → 约 20 秒内自动整理，文件移到 `/media/Anime/<番名>/Season 01/<番名> - S01E01.mkv`，校验和一致，种子已从 qBittorrent 删除，`/media/Downloads` 为空；确认 AniPlay 与 qBittorrent 看到同一个文件系统，不需要路径映射。实测中发现并修复：qBittorrent v5 登录成功返回 204（无内容），旧代码只认 200+`Ok.` 导致误报登录失败。Jellyfin 识别留到 C4。
  - 前提：AniPlay 能直接读写 qBittorrent 报告的文件路径（homedroid 里两者同一个文件系统）。若 qBittorrent 在另一台机器或容器里，需要后续加路径映射。
- [x] 在 Jellyfin 中建立「Anime」媒体库指向 `/media/Anime`，整理完成后通知 Jellyfin 刷新（调用 Jellyfin API，或依赖其实时监控）
  - 2026-12-18 完成（C4）：采用“整理后调用 Jellyfin API 刷新”，不用实时监控（proot 里 inotify 不可靠）；设置页可连接 Jellyfin、一键建库。详见 `docs/TODO.md` C4。
- [x] 按需移除或隐藏 Jellyfin 自动创建的「Downloads」媒体库，避免未整理的文件重复出现
  - 2026-12-18 完成：已在用户同意后移除 Downloads 库。
- [x] 设置页：qBittorrent 连接、下载目录、媒体库目录、重命名模板、下载时上传限速（可选，默认不限）
  - 2026-12-18 完成（C5）：整理时每次读取最新设置，保存后立即生效。

### Phase 4：体验打磨与可选扩展
- [ ] `docs/deploy-homedroid.md` 完善为一步步的部署与升级指南（含 homedroid 设置截图说明）
- [ ] 设置页提供正式的密码鉴权（替代 Phase 2 的简单访问口令），以及 Tailscale 外网访问说明
- [x] 数据库与配置的定期备份（可利用 homedroid 的备份功能或导出到其他设备）
  - 2026-12-18 完成：数据库每天自动在线备份、升级前自动备份、保留最近 10 份，`POST /api/backup` 可手动备份（见 `docs/deploy-homedroid.md`）。导出到其他设备仍未做。
- [ ] （可选）aria2 下载器适配器（基于 `aria2p`，对接 homedroid 的 aria2 模块）
- [ ] （可选）在 Mac / Windows 电脑上独立运行：自带 `aria2c` 二进制管理、`.sh` / `.bat` 启动脚本
- [ ] （可选）用 rclone 把整理好的番剧备份到 OneDrive / Google Drive
- [x] 跨平台桌面端（Mac / Windows 共用同一套 `frontend/` 代码，Electron 外壳在 `desktop/`）：支持配置服务器地址（本机或手机）、自动拉起本地后端、打包 `.app` / `.dmg`（Mac）与 `.exe`（Windows）

---

## 6. 规划的项目目录结构

```text
AniPlay/
├── AGENTS.md                   # 智能体协作规则
├── THIRD_PARTY_NOTICES.md      # 借鉴的开源项目、许可证与版权声明（Phase 2 创建）
├── README.md                   # 项目说明与启动指南
├── requirements.txt            # homedroid 部署入口：引用 backend/requirements.txt（1.2 创建）
├── docs/
│   ├── PLAN.md                 # 本文档：架构设计与进度跟踪
│   ├── deploy-homedroid.md     # 手机（homedroid）部署指南（1.2 创建）
│   ├── plan-proxy.md           # 手机专用代理的任务计划与验收记录
│   └── proxy-mihomo.md         # 手机专用代理（mihomo）使用说明
├── deploy/phone/               # 手机上 mihomo 代理的安装脚本、配置模板、开机脚本（不含订阅链接）
├── backend/                    # Python FastAPI 后端
│   ├── app/
│   │   ├── main.py             # 启动入口（API、定时任务）
│   │   ├── config.py           # 读取配置（代理、监听地址、数据目录等）
│   │   ├── http_client.py      # 共享 HTTP 客户端（超时、代理）
│   │   ├── database.py         # SQLite 连接与建表
│   │   ├── migrations/         # 表结构升级脚本 (001_init.sql, ...)
│   │   ├── routers/            # 路由：bangumi / search / download / subscription / settings
│   │   └── services/
│   │       ├── bangumi.py      # Bangumi.tv API 封装
│   │       ├── cache.py        # metadata_cache 缓存读写
│   │       ├── parser.py       # 标题解析引擎
│   │       ├── organizer.py    # 下载完成后移动并重命名到媒体库
│   │       ├── scheduler.py    # 定时追番调度
│   │       ├── sources/        # 资源站适配器 (mikan.py, dmhy.py, nyaa.py)
│   │       └── downloaders/    # 下载器抽象层 (qbittorrent.py；可选 aria2.py)
│   ├── tests/                  # 单元测试
│   ├── .env.example            # 配置样例（手机上改用部署环境变量）
│   ├── bin/                    # （可选，Phase 4 电脑独立运行时）aria2c 二进制（不入库）
│   └── requirements.txt
└── frontend/                   # Vue 3 + Vite + Tailwind 前端
    └── src/
        ├── views/              # 每日新番 / 搜索 / 番剧详情 / 追番管理 / 下载列表 / 设置
        ├── components/         # 番剧卡片 / 资源列表 / 下载进度条
        └── api/                # 后端接口封装
```

## 两轮审查修复与验收（独立工作树）

编号按合并验收报告。原有播放器和选集工作基线为 3fc9691。
- [x] P0 01、02、03、13、16、17：内容比对、文件清单、删除历史、重试校验、混合媒体库保护和详情切换。旧清单缺少校验值时需人工核对。
- [x] P1 04–09、14、15、18、19、21、22、24、25、27–29：按季跟踪、起点与完结判断、暂停、补齐与手动选集、超时核对、丢失文件、逐集入库及播放、并发去重、模板检查、升级备份、桌面启动与分篇。迁移 007/008 保留旧任务；历史合集缺少逐集路径时不推测历史清单。
- [x] P2 10–12、20、23、26、30、31：下载标识、字幕、长文件名、暂停丢失复核、历史任务分页、备份、桌面偏好和长篇选集。迁移 009 保存已核对的下载器添加时间及缺失次数。
- [x] [两轮本地验收记录](ACCEPTANCE-31.md) 已逐项登记。后端 353 项、Node 7 项、前端生产构建及 Electron 四次独立启动通过。手机和外部服务联调未执行。
