# 在手机上部署 AniPlay（homedroid）

本文说明如何把 AniPlay 后端作为 homedroid 的「部署（Deployment）」运行在手机上，以及部署后要检查哪些项目（对应 `PLAN.md` 的 1.2 手机冒烟测试）。

> 以下 homedroid 的行为都对照过它的源码，并在你的手机上核对过（2026-12-17：Android 17、KernelSU、homedroid 里的 Alpine 3.25、Python 3.14）。homedroid 更新后如果界面或行为有变化，以实际为准，并更新本文。

---

## 0. 准备工作（已完成的打勾）

- [x] 手机已 root，homedroid 已安装，并授予 root 权限
- [x] 已安装 qBittorrent、Jellyfin 模块，已打开 Tailscale
- [x] 已打开「Keep modules alive」和 Battery guard
- [x] 媒体库目录保持默认（`/media`）。**不要改成其他文件夹**，否则部署里看到的 `/media` 和 qBittorrent、Jellyfin 看到的不是同一个目录
- [x] **打开「Start on boot」（开机自启）**：手机重启后 homedroid 和 AniPlay 才会自动运行。注意：手机重启后必须**先解锁一次**，加密存储解开后服务才能启动（见第 5 节）
- [ ] Jellyfin 已完成首次设置（第一个打开网页的人会成为管理员）

---

## 1. 新建部署

> 部署前，GitHub 上的 `main` 分支必须已经包含根目录的 `requirements.txt`（2026-12-17 之后的版本都有）。没有它的话，homedroid 不会安装任何依赖，部署会失败。

在 homedroid 里打开 Deployments，新建一个部署（New deployment），按下表填写（左列是 homedroid 界面上的英文名称）：

| 界面上的名称 | 填写内容 | 说明 |
| :--- | :--- | :--- |
| Name | `aniplay` | 部署的名字，部署目录会是 `/srv/aniplay` |
| From Git / Upload an archive | 选 **From Git** | 从 GitHub 拉取代码 |
| Repository URL | `https://github.com/Willleen/AniPlay.git` | 仓库是公开的，不需要令牌 |
| Branch | `main` | |
| Runtime | **Python** | 根目录有 `requirements.txt` 时也能自动识别，但明确选 Python 更稳妥 |
| Port | `8001` | **创建后不能修改**，想换只能删掉重建。不用 8000，因为 homedroid 的 Vaultwarden 模块固定用 8000，以后装了会冲突；也不能用 8080、8081、8096 等 homedroid 保留端口 |
| Build command | 留空 | |
| Start command | `cd backend && exec python -m app.main` | 代码在 `backend/` 子目录里；`exec` 让 homedroid 能正常停止和重启它 |
| Environment variables | 见下方 | 每行一个 `名字=值` |
| Redeploy when the branch changes | 建议**勾选** | 每 5 分钟检查一次 GitHub（实测间隔并不固定，有时要等十几分钟），`main` 有新提交就自动更新 |

**环境变量**（Environment variables 一栏，原样复制）：

```text
ANIPLAY_DATA_DIR=/var/lib/aniplay
PIP_ONLY_BINARY=:all:
```

- `ANIPLAY_DATA_DIR`：**必须设置**。数据库会存在 `/var/lib/aniplay/aniplay.db`。不设置的话，数据库会放在部署目录里，而 homedroid 每次更新部署都会清空部署目录里不属于 Git 的文件，数据就丢了。
- `PIP_ONLY_BINARY=:all:`：只安装预编译好的依赖包（手机上没有编译器）。如果某个依赖的最新版没有手机能用的预编译包，pip 会自动退回到有预编译包的旧版本，实在找不到才会报 `No matching distribution found`。
- **在国内网络下必须配置代理**（Bangumi 被屏蔽，见第 4 节第 3 项）：先按 [`proxy-mihomo.md`](./proxy-mihomo.md) 在手机上装好 AniPlay 专用代理，再加一行 `ANIPLAY_PROXY=http://127.0.0.1:7890`（2026-12-17 已加上）。
- 配置优先写在这里的环境变量里；唯一例外是监听地址（homedroid 的环境变量页面是在内存里的，改不生效），要写在数据目录里的 `.env`，见下面“电脑/平板直接访问手机”。**不要**写在 `backend/.env`：homedroid 每次重新部署都会覆盖代码目录，那里的文件会被删掉（2026-12-18 实测）。
- 环境变量里**不用**写 `ANIPLAY_PORT`：homedroid 会把上面 Port 一栏的值通过 `PORT` 传给 AniPlay。homedroid 还会传 `HOST=0.0.0.0`，AniPlay 故意不读取它，默认只监听 `127.0.0.1`（原因见 `PLAN.md` 4.5 节）。

### 以后修改环境变量

homedroid 出于安全，**不会显示已保存的值**，而且保存时会用新列表**整个替换**旧列表，所以要小心：

1. Deployments → aniplay → Settings，勾选 **Replace the variables**；
2. 文本框里会列出已有的 `ANIPLAY_DATA_DIR=`、`PIP_ONLY_BINARY=` 等行（等号后面是空的）。**保留这些行不要删**，等号后面留空表示沿用原来的值；
3. 只增加或删除你要改的那一行，例如加上 `ANIPLAY_HOST=0.0.0.0`；
4. 保存（Save）后点 **Redeploy**，修改在下次部署时才生效。

---

## 2. 第一次部署会做什么

点 **Create** 创建后，homedroid 会立即开始部署，依次：

1. 用 `git clone` 拉取 `main` 分支到 `/srv/aniplay`；
2. 发现没有 Python 时自动安装（`apk add python3`，目前是 3.14）；
3. 在 `/srv/aniplay/.venv` 创建虚拟环境，用 pip 安装 `requirements.txt` 里的依赖（大约 30 个包，第一次要几分钟）；
4. 运行 Start 里的命令启动 AniPlay。程序崩溃时会自动重启。

部署日志可以在 homedroid 部署页面里查看。启动成功时最后几行类似：

```text
INFO aniplay: 数据库就绪：/var/lib/aniplay/aniplay.db（版本 1）
INFO:     Uvicorn running on http://127.0.0.1:8001 (Press CTRL+C to quit)
```

---

## 3. 检查清单（1.2 冒烟测试）

逐项检查，把结果记在第 4 节。

1. **依赖安装成功**：部署日志里没有 `error`，没有 `Building wheel`（出现说明在尝试编译）。
2. **服务正常**：在手机浏览器打开 <http://127.0.0.1:8001/api/health>，应看到 `"status":"ok"` 和 `"schema_version":1`。
3. **能连上 Bangumi**：打开 <http://127.0.0.1:8001/api/calendar>，应返回本季番剧列表。返回 502 时说明手机连不上 Bangumi，需要设置 `ANIPLAY_PROXY`。
4. **更新部署后数据还在**：记下第 3 步返回内容末尾的 `fetched_at`（获取时间），在 homedroid 里点 Redeploy（重新部署），完成后再打开一次。`fetched_at` 没变，说明数据库里的缓存保留了下来。
5. **通过 Tailscale 访问**：iPad / iPhone 打开 Tailscale，在浏览器访问 `http://<手机的 Tailscale IP>:8001/api/health`。
   - 能打开：说明 Tailscale 能访问只监听 `127.0.0.1` 的服务，保持现状即可。
   - 打不开：按第 1 节「以后修改环境变量」的步骤加上 `ANIPLAY_HOST=0.0.0.0`，重新部署后再试，并把结果告诉 Claude，以便更新计划。
6. **局域网访问**（可选）：临时加 `ANIPLAY_HOST=0.0.0.0`，在同一 Wi-Fi 下的设备上访问 `http://<手机局域网 IP>:8001/api/health`。验证完建议删掉这一行。AniPlay 现在有访问口令：第一次打开页面时设置，或在部署环境变量里加 `ANIPLAY_PASSCODE=<至少 6 位>`；`/api/health` 不需要口令，其他 `/api` 接口都需要。
7. **qBittorrent 与文件整理**：需要 Phase 2 的代码才能完整测试。现阶段可以让 Claude 通过 adb 协助检查：部署能否访问 `127.0.0.1:8081` 的 qBittorrent，以及在 proot 里把文件从 `/media/Downloads` 移动到 `/media/Anime` 后，Jellyfin 能否识别。

---

## 4. 测试结果记录

第一次部署：2026-12-17，由 Claude 通过 adb 和 homedroid 控制台完成（部署名 `aniplay`，端口 8001，提交 `77a94e4`）。

| 项目 | 结果 | 日期 / 备注 |
| :--- | :--- | :--- |
| 1. 依赖安装 | ✅ 通过 | 12-17。30 个包全部使用 `musllinux_aarch64` 预编译包，没有编译，用时约 1 分钟 |
| 2. `/api/health` | ✅ 通过 | 12-17。`{"status":"ok","schema_version":1}`，数据库在 `/var/lib/aniplay/aniplay.db` |
| 3. `/api/calendar` | ✅ 通过（经代理） | 12-17。国内网络下 Bangumi（`api.bgm.tv`、`lain.bgm.tv`）被屏蔽：域名被解析到错误地址，用正确 IP 连接也会被切断。在手机 Debian 里装了 AniPlay 专用的 mihomo 代理（见 [`proxy-mihomo.md`](./proxy-mihomo.md)），设置 `ANIPLAY_PROXY=http://127.0.0.1:7890` 后返回 200，本季 114 部，`stale: false`，用时约 4.5 秒 |
| 4. 更新部署后数据保留 | ✅ 通过 | 12-17。Redeploy 后进程重启，数据库文件不变，升级脚本没有重复执行 |
| 5. Tailscale 访问 | ⏳ 未测 | 12-17。手机上的 Tailscale 还没登录（`NeedsLogin`），需要本人登录账号 |
| 6. 局域网访问 | ➖ 跳过 | 默认只监听 `127.0.0.1`，局域网访问 `:8001` 不通，符合预期；同一局域网能打开 homedroid 控制台 `:8800`，说明网络本身是通的 |
| 7. qBittorrent / 文件移动 | ✅ 通过（12-18） | 12-18 补测：qBittorrent v5.3.1，经 AniPlay 添加测试种子后约 20 秒自动整理到 `/media/Anime/<番名>/Season 01/`，种子已删除、文件校验和一致，AniPlay 与 qBittorrent 在同一文件系统。（以下是 12-17 的早期记录）| 12-17。手机本机能访问 `127.0.0.1:8081`，未登录时返回 Forbidden（需要登录，符合预期）；部署进程能读取 qB 密码文件；`/media/Downloads` 与 `/media/Anime` 在同一存储上，移动是瞬间完成的改名。用真实视频测试 Jellyfin 识别，留到 Phase 2 |

---

### Jellyfin 联动（C4，2026-12-18 实测）

- 做法：在 Jellyfin 控制台 → API 密钥 新建一个名为 AniPlay 的密钥，填到 AniPlay 设置页的「Jellyfin API 密钥」并保存；每集整理完成后 AniPlay 调用 `POST /Library/Refresh` 通知 Jellyfin 扫描（API 刷新，不用实时监控）。
- 媒体库：只保留指向 `/media/Anime` 的库；指向 `/media/Downloads` 的库已在设置页移除（只是 Jellyfin 不再显示，文件没动），避免重复条目。
- 实测：往 `/media/Anime/<番名>/Season 01/` 放入测试文件并触发刷新，Jellyfin 数秒内出现新集（远小于 1 分钟标准）；测试文件已删除。
- Jellyfin 通知失败不会影响整理结果，只会在整理记录里附一句提示。
- 忘记 Jellyfin 管理员密码：登录页点 Forgot Password，PIN 在手机 `/var/lib/jellyfin/passwordreset*.json` 里；每次提交用户名都会换新 PIN。

### 零配置使用（2026-12-18）

- **qBittorrent 不用密码**：在 qB 设置里开启「对本机客户端跳过验证」（`bypass_local_auth`）。AniPlay 和 qB 在同一台手机上，AniPlay 的 qB 密码留空即可；局域网里别的设备访问 qB 网页仍然要密码。
- **电脑/平板直接访问手机**：在手机的数据目录里创建 `.env`（路径 `/var/lib/aniplay/.env`，即 `ANIPLAY_DATA_DIR` 下），写一行 `ANIPLAY_HOST=0.0.0.0`，然后重启 AniPlay。这个文件在数据目录里，重新部署不会丢（后端会同时读取数据目录里的 `.env` 和 `backend/.env`，前者优先）。注意 homedroid 的环境变量页面是在内存里的，改 `deploys.json` 不会生效。
- **口令可以跳过**：第一次打开时有「不设口令，直接使用」按钮（开放模式），之后可在「设置 → 访问口令」里补设。
- **Mac 桌面端直连手机**：在 `~/Library/Application Support/aniplay-desktop/config.json` 写 `{"serverUrl": "http://<手机局域网 IP>:8001"}`，桌面端就不再启动自带后端，也跳过新手引导，并且直接打开手机上的网页（所以手机更新后桌面端自动是最新界面）。macOS 首次连接局域网会弹「本地网络」授权，要允许；被拒绝过则在「系统设置 → 隐私与安全性 → 本地网络」里打开 AniPlay。

## 5. 常见问题

- **手机重启后什么服务都没起来**：Android 的存储是加密的，重启后必须**先解锁一次**手机（输入锁屏密码），homedroid 和 Debian 里的服务才能启动。另外在小米 / HyperOS 等系统上，除了在 homedroid 内打开「Start on boot」，还需在系统设置里给 **homedroid** 开启**「自启动」**并将省电策略设为**「无限制」**。
- **部署失败，日志里有 `unable to access 'https://github.com/...': Unexpected TLS EOF`**：手机直连 GitHub 时连接偶尔被切断（国内网络常见），与配置无关。再点一次 Redeploy 即可；部署失败时 homedroid 会保留原来正在运行的版本。
- **部署失败，日志里有 `No matching distribution found`**：某个依赖没有手机能用的预编译包。不要在手机上装编译器，把日志发给 Claude，换一个依赖版本或替代方案。
- **如果以后把仓库改成私有**：Repository 填 `https://<GitHub 令牌>@github.com/Willleen/AniPlay.git`。令牌在 GitHub → Settings → Developer settings → Personal access tokens 里创建，只给这个仓库的只读权限（Contents: Read）。homedroid 只在拉取代码时使用令牌，不会把它写进代码目录。
- **端口被占用**：Port 创建后不能改，只能删掉部署再用别的端口重建（1024～65535，避开保留端口和其他模块用的端口）。删除部署不会删掉 `/var/lib/aniplay` 里的数据。
- **数据库不见了**：检查 `ANIPLAY_DATA_DIR` 是否设置成 `/var/lib/aniplay`。删除部署不会删掉 `/var/lib/aniplay`。
- **网页界面**：后端会自动查找 `/var/lib/aniplay/frontend`（以及 `ANIPLAY_FRONTEND_DIR` 或仓库内的 `frontend/dist`）来托管前端网页。把在 Mac 上构建好的 `frontend/dist` 同步到手机的 `/var/lib/aniplay/frontend` 后，打开 <http://127.0.0.1:8001>（或 Tailscale 地址）即可直接浏览完整网页，且重新部署代码时不会被 `git clean` 删掉。

---

## 6. 用电脑访问手机文件（Nest 共享）

手机当 NAS 用：电脑（Mac）通过 SMB 连到手机的 `Nest` 共享，往里放番剧、下载文件和照片。这个共享**不是 homedroid 自带的功能**，而是跑在手机 Debian chroot（见 [`proxy-mihomo.md`](./proxy-mihomo.md) 同一个 chroot）里的 Samba。

### 怎么连（Mac）

1. Finder 按 `⌘K`，输入 `smb://<手机局域网 IP>/Nest`（例如 `smb://192.168.1.100/Nest`），点「连接」。
2. 选「注册用户」，用户名 `nas`，密码是当初给 Samba 用户 `nas` 设置的那个（可以勾选「记住此密码」）。
3. 里面有三个文件夹：`Anime`（番剧库）、`Downloads`（下载目录）、`Photos`（照片）。它们就是手机上 homedroid 的 `/media`，和 qBittorrent、Jellyfin 看到的是同一个目录。
4. 只能在同一 Wi-Fi 下连；在外面需要先在手机上登录 Tailscale。

不想用 Finder 时，也可以用 `scp -O 文件 <phone-ssh-root>:/mnt/homedroid-media/Downloads/`（手机上没有 rsync，必须加 `-O`）。

### 手机上的相关文件（都在 root 下）

| 文件 | 作用 |
| :--- | :--- |
| `/etc/samba/smb.conf`（Debian 里） | 共享名 `[Nest]`、用户 `nas`、路径 `/mnt/homedroid-media`；改名就改这个方括号里的名字，然后 `smbcontrol smbd reload-config` |
| `/data/adb/service.d/debian-samba.sh` | 开机脚本：等手机启动完成、再等 40 秒后调用下面的脚本 |
| `/data/local/chroot/debian-samba.sh` | 把 homedroid 的媒体目录挂载到 chroot 的 `/mnt/homedroid-media`，再启动 `smbd`；启动后会检查共享里是否真的看得到内容 |
| `/data/local/chroot/debian.sh` | 进入 chroot 的脚本，负责挂载 `proc`、`sys`、`dev` 等 |

### 踩过的坑：连上了但共享是空的 / 复制报 -43

- **现象**：Finder 连接成功，但 `Nest` 里什么都没有，往里拖文件报「找不到所需项目（错误 -43）」，并且没有写权限。
- **原因**：`debian.sh` 原来用 `mountpoint -q` 判断 chroot 根目录是否已挂载，但对这种「目录绑定挂载到自己」的情况它总判断为「没挂」，于是每调用一次就多叠一层挂载（排查时已经叠了 2047 层）。新叠的一层不带子挂载，会盖住已经挂好的 `/mnt/homedroid-media`，在那之后启动的 `smbd` 就只看到一个空目录。
- **已修复（2026-12-18）**：`debian.sh` 改成查 `/proc/mounts`，反复调用不再叠层；`debian-samba.sh` 现在会检查 `smbd` 是否看得到 `Downloads`，看不到就重启，并改用「目录里有没有内容」判断是否已挂载。原脚本留有 `.bak` 备份。
- **临时恢复办法**（共享又变空时）：
  ```bash
  ssh <phone-ssh-root> 'pkill -x smbd; sleep 2; smbd -D'
  ```
- **清理旧的叠层**：已经叠起来的挂载不影响使用，也不会再增长，重启手机即可清掉。
- **另一个 -43 来源**：复制 iCloud 里「仅在线、未下载」的文件，Finder 也会报同样的 -43，与手机无关。先在 Finder 里右键选「立即下载」再复制。

### 注意

- 照片只存在这一部手机上，没有备份。重要的照片请在电脑或网盘里另留一份。
- 手机重启后要先解锁一次，Samba 才会自动起来（见下一节第一条）。

---
## 7. 数据安全与排错

- **自动备份**：数据库每天（超过 20 小时没备份时）自动备份一份到数据目录的 `backups/`，只留最近 10 份；每次升级数据库结构之前也会先留一份（文件名带 `-before-vN`）。设置页/状态接口可看到最近一次备份时间，`POST /api/backup` 可立刻备份。恢复：停止 AniPlay，把备份文件复制回 `aniplay.db` 即可。
- **日志**：除了 homedroid 的日志页，AniPlay 自己也写数据目录下的 `logs/aniplay.log`（自动轮换，约 3MB 封顶）。
- **活动记录**：`GET /api/events` 记录“开始下载 / 整理完成或失败 / 订阅检查出错”，`GET /api/status` 给出 qBittorrent、Jellyfin 是否在线、后台任务最近运行时间、磁盘剩余。
- **跨站保护**：默认只有同源页面（手机自带网页、桌面端）和本机开发服务器 `127.0.0.1:5173` 能修改数据；要从别的网址（如另一台电脑上的 Vite）访问，在数据目录的 `.env` 里写 `ANIPLAY_CORS_ORIGINS=http://电脑IP:5173`；域名访问同理用 `ANIPLAY_ALLOWED_HOSTS`。
