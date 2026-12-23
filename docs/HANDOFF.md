# AniPlay 交接文档

> 写于 2026-12-18。接手的智能体或协作者先读本文，再读 [`AGENTS.md`](../AGENTS.md)、[`docs/PLAN.md`](./PLAN.md)、[`docs/TODO.md`](./TODO.md)。
> 本文只记"现在是什么状态、怎么操作、接下来做什么"。**不含任何密码或密钥**（也不要往里写）。

---

## 1. 一句话现状

后端功能（浏览番剧 → 检索资源 → 一键下载 → 自动订阅 → 自动整理进 Jellyfin 媒体库）已全部做完，并经过两轮独立审查加固。前端打磨进行中：顶栏状态条、逛番提速（F0）、**选集下载改版（F0b）** 已完成；下一步见第 0 节"最新一轮"末尾。

- 2026-12-23：`3a520ba`（往季番剧）已部署到手机，前端换成 `index-C7gw5sou.js`；旧前端备份在手机 `/data/local/tmp/aniplay-frontend-backup-20261223.tar`。手机上查过：往季列表、切换季度、本季日历、10 个下载任务和 2 个订阅都正常；`551918`（第一赛段）页面已不再列出标错的 02。12-22 夜里手机从局域网断开：原因是小米系统的“睡眠模式”（`com.miui.powerkeeper`，`sleep_mode_user=on`，时段 23～7 点）每晚约 23:15 关 Wi-Fi、早上约 7 点打开；12-23 09:33 已远程关闭：`settings put secure sec_pc_config_scenario_policies_open 0`，`sleep_mode_user` 随之变为 `off`（恢复：改回 1）。待 12-23 夜里 23:15 后确认手机仍在线。
- 2026-12-22：`29ab732` 已推送并部署到手机。片名带“第二&第三赛段”这类后缀时，`wide_keyword()` 去掉后缀再搜一次（只在 Bangumi 有编号差 `offset` 时采用），详情页、预检索、自动追番都用它；前端没有改动，Mac 应用不用重装。Bangumi 连不上且没有缓存时不做换算和排除，按原样显示。
- 2026-12-22：`5ae5bbd` 已部署到手机（数据库版本 9）并换上新前端 `index-BA06DBYN.js`；Mac `/Applications/AniPlay.app` 已换成同一版。手机上查过：药屋第三季显示 1～12，JOJO 1993 页隐藏 587 条其他作品，10 个已整理任务的 `play-info` 和 `stream` 都正常。**未测**：新代码的真实下载与整理、点击后 IINA 是否打开。回退用的备份：手机 `/data/local/tmp/aniplay-before-v9-20261222.db`、`/data/local/tmp/aniplay-frontend-backup-20261222b.tar`；Mac `~/Library/Application Support/aniplay-desktop/backup/AniPlay-old-20261222.zip`（同目录 `AniPlay-running-old.app` 是替换时还开着的旧版，退出旧版后可删）。任务 13（飙马野郎总第 12 集）已按用户要求从 JOJO 1993（38326）移到“第二&第三赛段”（639938）第 11 集，移动前的数据库备份在手机 `/data/local/tmp/aniplay-before-move13-20261222.db`。任务 14（标题误写“第一赛段 - 02”，时长 25 分钟）也已按用户要求移到 639938 第 1 集，备份 `/data/local/tmp/aniplay-before-move14-20261222.db`。
- 2026-12-22：新增 `backend/app/services/subject_matching.py`（**已推送 `main`（`5ae5bbd`）并部署**）。资源搜索带上 `bangumi_id` + `title` 时，后端用 Bangumi 的 `sort - ep` 得到连续编号差并换算 `parsed.episode`，再用同系列条目名里多出来的字排除别的作品；订阅检查走同一套。用户手动填了“集数偏移”时不自动换算。Bangumi 资料缓存一天（`bangumi:match:v2:*`），取不到就原样返回。手机上任务 13（《飙马野郎》第 12 集）仍归在 1993 年版《JOJO的奇妙冒险》下，未改动。
- 2026-12-22：`codex/acceptance-31` 的 31 项修复已合并到 `claude/loving-liskov-300447`，**已推送 `main`（`5ae5bbd`）并部署**。合并取舍：播放用那边的 `/api/downloads/{id}/play-info` + `/stream`（删掉 `routers/media.py`）；详情页保留两个资源站分开查和缓存；桌面端保留"有 `serverUrl` 就直接打开手机网页"，偏好存储按这台服务的地址放行。已用手机备份库的副本试过 6 → 9 版升级，任务、订阅、追番记录全部不变，8 个已下载视频都能对上。部署顺序：先备份手机数据库，推送并等后端更新到位，**再**换前端（新前端的播放依赖新后端）；桌面包也要重打。主文件夹 `<repo-root>` 里未提交的改动与 `3fc9691` 相同（`docs/TODO.md` 除外），已包含在合并里，没有动它。
- 2026-12-21：详情页 Mikan 和动漫花园分开检索、先到先显示（Mikan 本身要 5～15 秒）；检索缓存改存数据库并"先给旧结果再后台更新"；已下载的集在检索失败时也显示格子。已推送 `main`（`481d996`）并部署到手机，实测约 1 秒出集数、再次检索 0.1 秒。Mac 桌面版 2026-12-22 已换成本分支的包（之前是 `codex/acceptance-31` 打的，调用手机上不存在的接口），在 App 里点「用 IINA 播放」实测成功；旧版备份在 `~/Library/Application Support/aniplay-desktop/backup/AniPlay-old-20261219.zip`。手机 Wi-Fi 省电用 `iw dev wlan0 set power_save off` 关掉后几分钟内会自己打开，所以装了常驻脚本 `/data/adb/service.d/wifi-no-powersave.sh`（用户同意；开机自启，每分钟检查一次，发现打开就关掉），延迟中位数约 9 毫秒；撤销：删掉该文件并重启手机。
- 2026-12-20：界面提速（返回秒回原位、数据先显示后刷新、资源预检索、gzip 与长期缓存，见 `CHANGELOG.md`）连同上一轮的「我的库 / 活动页 / 搜索弹窗」已推送 `main`（用户同意）；前端已手动装到手机（旧前端备份 `/data/local/tmp/aniplay-frontend-backup-20261220.tar`）。手机实测：从详情页返回首页 50 毫秒内回到原滚动位置、不发请求；预检索过的番打开详情页资源 97 毫秒到。注意：这次之前入口页没有缓存头，浏览器可能还拿着旧的 `index.html`（测试时就遇到了），在地址后加 `?fresh=1` 或刷新几次即可；新后端已对入口页设 `no-cache`，以后不会再这样。
- 2026-12-18 晚：所有工作已合并进 `main` 并推送 GitHub（用户明确同意）。homedroid 会在几分钟内从 `main` 自动重新部署，**部署后请在手机上确认**（见第 0 节）。
- 后端测试：`305 passed`；前端 `npm run build` 通过。
- 用户可见变化记在根目录 [`CHANGELOG.md`](../CHANGELOG.md)（新的在上面）。

## 0. 最新一轮（2026-12-18 晚，工作区 `festive-mendel-c09df3`）

用户因额度快用完，要求暂停并交接。本轮做了什么（详见 `CHANGELOG.md`）：

- **F0 逛番提速**：卡片直接进详情页；海报改用 Bangumi 原图缩放（`services/bangumi.py` 的 `_cover_urls`，缓存键升 `v2`）；详情页不等资源检索；资源检索在接口层缓存 5 分钟（`routers/resources.py`，自动追番不走这层缓存）。
- **F0b 选集下载**：`frontend/src/components/EpisodePicker.vue` + `frontend/src/utils/episodes.js`（纯函数：按集分组、按偏好打分、人话描述）。偏好存设置表 `pref_subtitle` / `pref_resolution` / `pref_subgroup`。设计预览（用户已确认"先这么写"）：<design-preview>
- **修复**：检索结果按 info_hash 去重；"1 B" 占位大小当未知；下载接口磁力链接上限 2000 → 10000（动漫花园磁力链接实测 5120 字符）。

**用户刚做的决定（还没实现，下一个接手的先做）**：

1. **资源站只留 Mikan**（用户原话"就留 mikan 吧"，输入时打成了"六"）。理解为：详情页检索和自动追番都只用 Mikan，不再用动漫花园。**动手前用一句话向用户确认这个理解**，然后：`services/sources/__init__.py` 的 `SOURCES` 去掉 dmhy（`dmhy.py` 可先保留不删）；详情页"换个关键词搜索"里的资源站下拉框去掉；`/api/resources/search` 的 `source` 参数相应收窄；改测试；同步 PLAN/AGENTS/README 里"Mikan / DMHY"的说法。

**未处理的遗留（需用户决定）**：

- 本轮浏览器测试时，Mac 上 `127.0.0.1:8081` 其实是 **adb 转发到手机 qBittorrent**，测试点"下载"真的把《学生会也有洞！》第 10 集（桜都字幕组·繁体，约 260 MB）加到了手机 qB：`/media/Downloads/[Sakurato] Seitokai ni mo Ana wa Aru！ [10][AVC-8bit 1080P AAC][CHT].mp4`，分类 `aniplay`，已下完、停止做种。手机上的 AniPlay 数据库里**没有**这个任务，所以不会自动整理它。问过用户"留着还是删掉"，**用户还没回答**，不要自行删除。
- 以后在 Mac 上本地测试：先在测试实例的设置里把 qB 地址改成一个不存在的端口，再点下载。

**部署后要在手机上确认**：详情页选集格子正常显示；海报清晰；切换偏好后刷新页面仍保留；点一集能真正开始下载并在下载页出现。

**下一步（按顺序）**：只留 Mikan（上面第 1 条）→ F2 活动页 → F3 剩余部分（详情页显示订阅的上次检查时间和结果）→ F4…（见 `docs/TODO.md` F 组）。格子显示每集播出日期（需 Bangumi 分集接口）和偏好里加"简繁都行"是小的后续项。电脑模式（TODO G 组）用户说暂缓。

## 2. 用户（项目主人）与协作规则

- 说中文，回复也用中文。编程入门，**要清晰、简单、可理解**；讨厌手动步骤（口令、密钥、多步向导），要"一键/开箱即用"，并且"永远不要出 bug"。能自己操作的（adb、浏览器、命令行）就自己做，不要让用户做。
- 提交信息用 Conventional Commits，结尾加 `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`。
- **不要未经同意推送到 GitHub**：homedroid 会自动从 `main` 拉取并重新部署，并且**覆盖整个代码目录**（所以 `backend/.env` 会被删，手机上的配置要放数据目录里的 `.env`）。拉取时间不固定（设置是每 5 分钟检查，实测一次推送 3 分钟内就拉了，另一次 18 分钟后还没拉）。本地 `origin/main` 引用可能过期，推送前先 `git fetch`。
- **不要替用户填写密码、API 密钥、令牌**（Jellyfin 的 API 密钥是用户自己粘贴进设置页的）。
- **不要点 macOS 的权限弹窗**（例如截屏授权）；**不要再截 Mac 屏幕**，需要看界面用内置浏览器（`mcp__Claude_Browser__*`）看手机上的网页。
- 删除、重装、改口令这类动作先问。用户已同意过的：移除 Jellyfin 的 Downloads 库、重装 Mac 桌面端、手机改成不设口令。
- 工程约定见 `AGENTS.md`：只用 `pathlib`；不用硬链接；所有网络请求有超时和异常捕获；新增 Python 依赖要有 musllinux arm64 预编译包；最小化修改；完成一项就勾 `docs/PLAN.md` / `docs/TODO.md`。

## 3. 环境与手机运维手册

### 3.1 设备与地址

| 项 | 值 |
|---|---|
| 手机 | Android phone，已 root，adb 设备 `<adb-device-id>`，root 命令用 `su -mm -c '...'` |
| 手机局域网 IP | `192.168.1.100`（Mac 是 `192.168.1.101`），IP 可能变，建议固定或用 Tailscale |
| AniPlay | `http://192.168.1.100:8001`（监听 `0.0.0.0`，由手机数据目录里的 `.env`（`$A/var/lib/aniplay/.env`）里 `ANIPLAY_HOST=0.0.0.0` 决定） |
| qBittorrent | `:8081`（v5.3.1，**本机免登录**：`bypass_local_auth`，AniPlay 里 qB 密码为空即可） |
| Jellyfin | `:8096`（v12.3.0） |
| homedroid 控制台 | `:8800` |
| Tailscale | 手机设备名 `homedroid`，tailnet 地址 `100.x.x.x`；还没从另一台设备实测过访问 |

手机上没有 `curl`，要测接口就在 Mac 上直接 `curl http://192.168.1.100:8001/...`。

### 3.2 手机上的目录（Alpine 根 `A=/data/data/dev.homedroid/files/alpine`）

- 代码：`$A/srv/aniplay/backend/app`；前端构建产物：`$A/var/lib/aniplay/frontend`
- 数据库与数据：`$A/var/lib/aniplay/aniplay.db`；备份：`…/backups/`；日志：`…/logs/aniplay.log`
- 媒体：`$A/media/Anime`（媒体库）、`$A/media/Downloads`（下载目录）
- homedroid 日志：`/data/data/dev.homedroid/files/logs/`（`deploy-aniplay.log`、`qbittorrent.log` 等）
- 进程以用户 `<homedroid-uid>` 运行，装完文件要 `chown -R <homedroid-uid>:<homedroid-uid>`
- 手机上没有 `sqlite3`，要改库用 `chroot $A /usr/bin/python3 -c "..."`
- 手机上的回滚备份在 `/data/local/tmp/`：`aniplay-backend-backup3..9.tar`（9 是最新一次部署前的代码）、`aniplay.db.backup7`（本轮部署前的数据库）、`qBittorrent.conf.backup`、`deploys.json.backup`

### 3.3 部署配方（后端 + 前端，已重复使用多次）

在仓库根目录执行（`S` 是你自己的临时目录）：

```bash
# 前端有改动时先构建
cd frontend && npm run build && cd ..

# 打包（COPYFILE_DISABLE 防止 macOS 带入 ._ 开头的隐藏文件；--exclude 双保险）
COPYFILE_DISABLE=1 tar -C backend --exclude=__pycache__ --exclude='._*' -cf $S/backend-app.tar app
COPYFILE_DISABLE=1 tar -C frontend/dist --exclude='._*' -cf $S/frontend-dist.tar .
adb push $S/backend-app.tar /data/local/tmp/ ; adb push $S/frontend-dist.tar /data/local/tmp/

A=/data/data/dev.homedroid/files/alpine
adb shell "su -mm -c 'cd $A/srv/aniplay/backend && tar -cf /data/local/tmp/aniplay-backend-backupN.tar app && rm -rf app && tar -xf /data/local/tmp/backend-app.tar && find app -name \"._*\" -delete; rm -rf $A/var/lib/aniplay/frontend && mkdir -p $A/var/lib/aniplay/frontend && tar -xf /data/local/tmp/frontend-dist.tar -C $A/var/lib/aniplay/frontend && chown -R <homedroid-uid>:<homedroid-uid> app $A/var/lib/aniplay && kill \$(pgrep -f \"[p]ython -m app.main\")'"
# 等约 25 秒，homedroid 会自动重新拉起进程
curl http://192.168.1.100:8001/api/health      # 应返回 schema_version 6
```

只改前端时可以跳过后端那几步。

**adb 连不上手机时的备用路线**（2026-12-20 实际用过）：Mac 上 `ssh phone-root` 进 Debian 调试环境（root），再用 `nsenter -t 1 -m -- /system/bin/sh -c "..."` 进入安卓本身的文件系统，等同于 `adb shell su -mm -c`。传文件可以 `cat 文件 | ssh phone-root 'cat > /sdcard/x.tar && nsenter -t 1 -m -- /system/bin/sh -c "cp /sdcard/x.tar /data/local/tmp/ ..."'`（Debian 里看得到 `/sdcard`，看不到 `/data/data`）。Mac 的 SSH 密钥有口令，需要用户先解锁过。

注意：

- `pkill -f "python -m app.main"` 会连执行它的 shell 一起杀（退出码 143，属预期）；上面用 `[p]ython` 的写法避免这个问题。
- 迁移目录里混进 `._*.sql` 以前会让启动失败；现在加载器会忽略隐藏文件，但仍建议用 `COPYFILE_DISABLE=1`。
- homedroid 的环境变量保存在内存里，改 `deploys.json` **不会生效**；要改配置就写手机**数据目录**里的 `.env`（`$A/var/lib/aniplay/.env`，后端会读取它，优先于 `backend/.env`）。**不要写 `backend/.env`：homedroid 从 GitHub 重新部署会覆盖整个代码目录，该文件会被删，导致监听地址退回 127.0.0.1、局域网访问不了（2026-12-18 推送后实际发生过）。**

## 4. 系统怎么工作（速览）

```
Bangumi(新番/详情) ─┐
Mikan/DMHY(RSS) ───┼─► FastAPI 后端 ──► qBittorrent(下载) ──► 整理器 ──► /media/Anime ──► Jellyfin
                   │      │  ▲                                   (改名/移动)    (API 通知刷新)
APScheduler 定时 ──┘      ▼  │
                       SQLite   Vue 3 前端(同一个进程托管) / Electron 桌面端(直接打开手机网页)
```

### 4.1 后端（`backend/app/`）

- `routers/`：`anime`（搜索/详情/`{id}/progress` 追番进度）、`calendar`、`resources`（检索）、`downloads`（列表/创建/暂停/恢复/整理/删除，`delete` 支持 `force`）、`subscriptions`、`settings`、`jellyfin`、`auth`（口令/开放模式）、`events`（`/api/events`、`/api/status`、`POST /api/backup`）、`health`。
- `services/`：
  - `download_service.py`：推送下载（先写库再交给 qB，失败回滚）、安全抓取 `.torrent`（SSRF 防护、限 5MB、手动处理最多 3 次重定向）、`sync_task_states`（把 qB 进度写回数据库）。
  - `organizer.py`（纯文件操作）/ `organize_service.py`（流程编排）：先生成"整理清单"并**落库**（`organize_plan`），再删种子、再移动；中途崩溃由定时任务按清单接着做完；按 qB 的文件列表整理，不会误搬下载目录里别的文件。
  - `subscription_rules.py` / `subscription_service.py`：规则过滤、去重（`subscription_seen`）、定时轮询、追完自动暂停。
  - `parser.py`：字幕组标题解析（`season_explicit` 区分"明确写了季度"）。
  - `sources/`：Mikan、DMHY；`net_safety.py`：SSRF 防护；`events.py`：活动记录；`backup.py`：数据库备份；`jellyfin.py`、`settings_store.py`、`auth.py`。
- 数据库迁移 `migrations/001…006`：`005` 加整理清单与备注，`006` 加 `events` 表。迁移由 `database.py` 在单事务里执行，脚本里不能写 `BEGIN/COMMIT`。
- 定时任务（`main.py`）：整理检查（默认 30 秒）、订阅轮询（默认 30 分钟，启动 1 分钟后先跑一次）、备份检查（每 6 小时看一眼，超 20 小时没备份才备份）、资源预检索（每 30 分钟，启动 3 分钟后先跑一次；`services/resource_warmup.py`，把开启中的订阅和最近 30 天下载过的番，按 Mikan、动漫花园分别查好放进缓存；缓存存在 `metadata_cache` 表，键 `resources:v1:{source}:{limit}:{keyword}`，几分钟内算新、一天内的旧结果先返回再后台更新）。都设了 `misfire_grace_time=None`（手机休眠醒来会补跑）。
- 安全机制（都有测试）：
  - `/api` 的 Host 白名单（IP、`localhost`、无点内网名、`.local/.lan/.ts.net` 等；额外域名用 `ANIPLAY_ALLOWED_HOSTS`）。
  - 写请求的跨站拦截：`Origin` 必须同源或在 `ANIPLAY_CORS_ORIGINS` 白名单里，`Sec-Fetch-Site: cross-site` 也拒绝。
  - 换 qB/Jellyfin 地址不重填密码会清掉旧密码；`test-qb` 只在地址未变时复用已保存密码。
  - 目录设置必须是安全绝对路径；种子地址只放行公网 http(s)（含 Unicode 句号、`127.1`、IPv6 映射等写法）。
- 统一错误格式：所有错误都是 `{"detail": "中文说明", "code": "..."}`；校验错误 `code=validation_error` 并带 `errors`；未预料的异常返回 500 JSON 且带跨域头。时间统一为 `YYYY-MM-DDTHH:MM:SSZ`。
- 配置（环境变量，前缀 `ANIPLAY_`）：`HOST`、`PORT`、`DATA_DIR`、`PROXY`、`PASSCODE`、`CORS_ORIGINS`、`ALLOWED_HOSTS`、`SCHEDULER_ENABLED`、`ORGANIZE_INTERVAL_SECONDS`、`POLL_INTERVAL_MINUTES` 等，见 `app/config.py`。配置错误启动时只提示哪一项不对，不回显值。

### 4.2 前端（`frontend/src/`）

- `App.vue`（顶栏 + `StatusBanner` + 路由出口）、`views/`（Home/Search/AnimeDetail/Subscriptions/Downloads/Settings）、`components/`（`StatusBanner.vue`、`BackendStatus.vue` 状态圆点与面板、`AuthModal.vue`、`PasscodeSettings.vue`、`OnboardingModal.vue` 等）。
- `api/client.js`：统一请求/超时/错误；`api/index.js`：所有接口函数（改变状态的操作会触发 `aniplay:status-changed` 让状态条立刻刷新）；`utils/status.js`：共享的 `/api/status` 轮询（30 秒，页面在后台时暂停）与"问题清单"计算。
- 设置页：页面由后端提供时（`http(s)` 协议）只显示"已连接到 AniPlay 服务 <地址>"，不再显示旧的"服务器档案"；`file://` 老模式保留原界面。
- 路由用 Hash 模式。前端由后端进程直接托管，**手机上不需要 Node.js**。

### 4.3 桌面端（`desktop/`，Electron）

- 读 `~/Library/Application Support/aniplay-desktop/config.json` 的 `serverUrl`（已写成 `http://192.168.1.100:8001`）。有 `serverUrl` 时不启动内置后端，直接 `loadURL` 手机网页，连不上时显示等待页每 3 秒重试。
- `package.json` 的 `build.mac.extendInfo` 声明了 `NSLocalNetworkUsageDescription`（否则 macOS 会拦局域网访问）。重新打包后需 `codesign --force --deep -s -` 做 ad-hoc 签名。
- 因为页面来自手机，**前端改动只需重新部署手机上的 `frontend/`，桌面端不用重装**。
- 构建：`cd desktop && npm run build:frontend && uv run --directory ../backend --with-requirements requirements-dev.txt python build_server.py && npx electron-builder --mac`。

### 4.4 当前认证状态（重要）

手机上的 AniPlay 处于**开放模式**（`auth_open_mode`，用户选择"不设口令"，旧口令哈希已删）。局域网内谁都能访问。**要通过 Tailscale 对外访问前，必须先在设置页设置口令。**

## 5. 本轮（审计加固 + 状态条）完成了什么

按提交（新 → 旧）：

| 提交 | 内容 |
|---|---|
| `e8df37a` | 顶栏状态条：问题提醒条 + 状态圆点面板 |
| `1c9260a` | 设置页不再显示过期的"本机一体 127.0.0.1:8000"档案 |
| `9241bcf` | 第二轮审查修复：Unicode 句号绕过 SSRF、白名单来源被 `Sec-Fetch-Site` 误拦、畸形 Host/Origin、状态同步误标 |
| `c1aba54` | 第一轮审查修复：SSRF 写法绕过、Host 白名单、换地址清密码、字幕冲突、整理清单死锁、状态写回数据库、事件去重、合集正则 |
| `734dcd7` | 数据库自动备份、日志轮换、迁移容错、`busy_timeout`、配置错误提示 |
| `bb60284` | `/api/status`、`/api/events`、`/api/anime/{id}/progress`、统一错误格式、ISO 时间 |
| `cdc7ae0` | 解析器与订阅修复（x265-10bit、S02E05、季度规则、非 RSS、集数偏移、追完暂停） |
| `d7dd59a` | 下载→整理崩溃安全（整理清单落库等） |
| `46d8713` | 安全加固（SSRF、跨站、密码外泄、目录校验） |
| `8204a22` | 改为上传 `.torrent` 文件给 qB（手机上的 qB 没有代理，原来直接给 URL 会静默失败） |

更早：零配置（开放模式、qB 免登录、桌面端预配置）、C1–C5（自动整理、订阅规则、定时轮询、Jellyfin 联动、可编辑重命名模板）、B1（访问口令）。

**已在手机上真机验证过的**：部署后数据库升到版本 6 且升级前自动备份；qB 与 Jellyfin 状态读取正常；两个订阅检索正常；陌生 Host 返回 403；`127.1`、`127。0.0.1` 这类地址被拒；任务 5（《学生会也有洞！》S01E10）完整走通"下载 → 自动整理到 `/media/Anime/学生会也有洞！/Season 01/`"。

## 6. 待办（全部）

### 6.1 前端体验打磨（主线，按这个顺序）

设计预览已给用户看过（四个页面示意）。**用户尚未对版式提出修改意见**。

1. ~~顶栏状态条~~（已完成）。
2. **"活动"页**：顶栏加入口 `/activity`；调用 `getEvents`（已封装）；按时间倒序，筛选"全部/出错/需要注意"；每条有图标、原因、相对时间，点击跳到对应番或下载任务；支持"加载更多"（`before_id`）。
3. **番剧详情页"我追到哪了"**：调用 `getAnimeProgress`（已封装）；顶部显示订阅状态、已下载 N/总集数、上次检查结果、"立即检查/暂停追番"；每集一个小卡（已入库 / 下载中带进度 / 整理失败 / 尚未播出）。注意 `progress` 接口现在读到的是后台任务每 30 秒同步的进度。
4. **下载页**：失败任务红框，显示中文原因（`organize_error`、`error_message`）和补充说明（`organize_note`：跳过的文件、Jellyfin 通知失败）；按钮：重试整理、删除记录；整理到一半被打断的任务，普通删除会返回 409，需提示"强制删除"（`DELETE ...?force=true`）。"打开所在位置"手机上无意义，**倾向先不做**。
5. **追番页**：检查失败/追完自动暂停的文案；订阅第 2 季及以后且标题没写季度时，提示去设置"集数偏移"；检查耗时较长时的等待状态（超时已放宽到 120 秒/300 秒）。
6. **首页日历卡片**：已订阅的番标"追到 10 / 12"，有失败集数标"需处理"。需要一次拿到所有订阅进度，**可能要加一个批量接口**（现在只有单部番的 `progress`），先别一部部循环请求。
7. **设置页整理**：连接 Jellyfin / qB 的成功与失败反馈；改地址后提示"需要重新填密码/密钥"（后端已会清掉旧密码）；改目录的保存失败提示。
8. **通用**：统一的加载中、空状态、出错样式；iPad/手机排版检查（触控按钮大小、横竖屏）；深色模式检查。
9. **清理旧代码**：前端里已经用不上的"服务器档案"和新手引导逻辑（只保留 `file://` 老模式需要的）。

做前端时的原则：用户要的是**零配置、少操作、出问题时说清楚原因和下一步**；文案用中文，不用术语；失败要告诉用户"文件有没有丢"。

### 6.2 真机还没验证的项

- 让订阅**真正自动下载一集新番**（目前只分段验证：检索 → 规则 → 推送 → 整理）。
- 确认 Jellyfin 里**已能看到《学生会也有洞！》S01E10**。
- 真机上验证 qB 断线时状态条红色提示出现/消失（目前只用模拟数据验证过；做法：在 homedroid 页面暂停 qBittorrent 再恢复）。

### 6.3 手机运维（`docs/TODO.md` A 组；要等用户有空配合再做，不要主动开始）

- **A1** 再重启两次，确认 `/media` 挂载数不增长。
- **A2** Mac Finder 挂 `smb://192.168.1.100` 的单个 `Media` 盘。
- **A3** Tailscale：从另一台设备在外网实测访问；决定对外访问方式；**对外前先设置口令**（见 4.4）。Tailscale 的 `.ts.net` 域名已在 Host 白名单里。
- **A4** 更换 Samba 密码且不写进仓库。
- Jellyfin 管理员密码目前是之前重置的临时密码，需要用户自己改掉。

### 6.4 文档与仓库

- `docs/PLAN.md` 里"Jellyfin 联动"和"设置页"两项仍是未勾状态，实际已完成（C4/C5），需要勾上并补一句说明；`docs/TODO.md` 顶部基线数字（"76 项"）已过期，应改为 298。
- **D1** 补完手机冒烟测试剩余项（Tailscale 远程访问、整理后 Jellyfin 识别）并写进 `docs/deploy-homedroid.md`。
- **D2** `THIRD_PARTY_NOTICES.md` 与 AutoBangumi 借鉴核对（有借用就列来源与许可证，没借用就在 PLAN 里写明）。
- **推送 GitHub**：已于 2026-12-18 完成一次合并推送；以后仍需用户同意；先 `git fetch` 确认 `origin/main` 是否有别的工作区推来的提交，合并后再推；推送后 homedroid 会自动重新部署，但时间不固定；2026-12-18 已推送合并（`e3c0d87`）并验证过一次。每次推送后都要确认 `/api/health` 能从局域网访问、前端页面还在（前端 `dist` 不在 git 里，放在数据目录的 `frontend/`，重新部署不受影响）。
- 推送后若新建 PR，按 `ccd_pr` 流程绑定。

### 6.5 刻意推后（影响小，有需要再做）

登录令牌过期；依赖版本锁定；重新订阅时继承历史；Docker 相关文件；正式的密码鉴权（替代简单口令）；aria2 下载器；rclone 备份；电脑独立运行。

## 7. 已知限制与陷阱

- 订阅第 2 季及以后、而字幕组标题**没写第几季**时，规则会拒收并提示设置"集数偏移"（这是有意的取舍）。订阅第 1 季不受影响。
- 开放模式下 `/setup` 能被任何人调用来设置口令（已接受并在文档中说明）。
- 后台同步只对 `organize_status='pending'` 的任务写回 qB 状态；已整理、整理失败的任务状态不再被覆盖。
- qB 的 `category` 过滤是 `aniplay`：不是 AniPlay 添加的种子不会被管理。
- 整理依赖 AniPlay 与 qB **共享同一个文件系统路径**（homedroid 里是这样）；若 qB 将来换到别的机器，需要加路径映射。
- 手机上 proot 没有真正的硬链接，代码里不要用；跨文件系统移动靠"复制校验后删除"。
- `feedparser` 在线程里解析；DNS 污染可能让资源站解析成怪地址，所以 SSRF 防护**故意不做 DNS 解析**，只检查地址字面量和常见内网写法。
- 想看界面效果用内置浏览器打开 `http://192.168.1.100:8001/#/`；改 `window.fetch` 可以模拟各种后端状态（状态条就是这样验证的）。

## 8. 验证命令

```bash
cd backend && uv run --with-requirements requirements-dev.txt pytest -q    # 应为 298 passed
cd frontend && npm run build                                                # 应无报错
curl http://192.168.1.100:8001/api/health                                    # schema_version 6
curl http://192.168.1.100:8001/api/status                                    # qB/Jellyfin/磁盘/备份
```

- 含中文的 Python 脚本要用 `PYTHONUTF8=1 python3 -I -` 并指定 `encoding='utf-8'`；macOS 的 `sed -i` 需要 `-i ''`。
- 工作流（`Workflow`）已用于两轮独立审查：先让多个审查员各查一个维度，再让验证员尝试推翻。改动较大后建议再做一次。
