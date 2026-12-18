# AniPlay 待办与验收标准

> 2026-12-18 盘点。每项做完后，必须逐条满足"验收标准"才能打勾，并同步更新 `docs/PLAN.md`。
> 基线：后端 `pytest` 76 项全过；前端 `npm run build` 通过；手机重启后 `/media` 挂载 1 层、smbd/qBittorrent/Jellyfin/AniPlay/mihomo/tailscaled 均在运行。

## A. 手机运维（先做，半天内）

- [ ] A1 Samba 启动脚本开机稳定（2026-12-18 16:16 重启后实测：挂载 1 层、三个文件夹可见、smbd 自启；还差"再重启 2 次不增长"）
  - 验收：手机重启并解锁后 2 分钟内，`/proc/mounts` 里 `homedroid-media` 不超过 2 行；`ls` 挂载点能看到 `Anime`、`Downloads`、`Photos`；`smbd` 在运行；连续重启 2 次挂载数不增长。
- [ ] A2 Mac Finder 能挂 `smb://192.168.1.100` 的单个 `Media` 盘
  - 验收：Finder 里只出现一个 `Media`；能看到三个文件夹；能在 `Photos` 里新建并删除一个文件。
- [ ] A3 Tailscale 登录并拿到 `100.x` 地址
  - 验收：Tailscale 管理页能看到手机在线；iPad 或 iPhone 在外网（关 Wi-Fi）能打开 `http://100.x.x.x:8001/api/health` 和 Jellyfin。2026-12-18 实测：`tailscaled` 在跑但状态为 Logged out，已于 2026-12-18 重新授权，手机 tailnet 地址 100.x.x.x（设备名 homedroid）。还差：从另一台设备实测访问，且 AniPlay 现在只监听 127.0.0.1，需要决定对外方式（见下）。CLI 路径：`/data/data/dev.homedroid/files/bin/tailscale --socket=/data/data/dev.homedroid/files/tailscale/tailscaled.sock status`。
- [ ] A4 更换 Samba 密码，且密码不写进仓库
  - 验收：`git grep` 仓库里搜不到旧密码；旧密码登录失败，新密码登录成功。

## B. 安全（上 Tailscale 前必做）

- [x] B1 访问口令（PLAN Phase 2 遗留；2026-12-18 完成，后端 90 项测试全过，前端构建通过，已在浏览器里走通设置/错误口令/登录/退出）
  - 验收：不带口令请求 `/api/*`（含 `127.0.0.1`）返回 401；`/api/health` 可按设计放行或同样校验，需在文档写明；前端设置页能填写口令并保存；后端新增测试覆盖"无口令/错口令/正确口令"三种情况；口令不进 Git。

## C. Phase 3 主线

- [x] C1 自动整理（先于订阅做）（2026-12-18 完成：133 项测试通过；手机上用真实 qBittorrent 和 2MB 测试文件跑通，校验和一致）
  - 验收：给定一个已下载完成的种子，调用整理后：qBittorrent 里种子被删除但文件保留；文件被改名并移动到 `/media/Anime/<番名>/Season N/`，命名符合 Jellyfin；跨文件系统时改为复制后删除；整理失败时源文件保持不动，下载管理页显示失败原因；不使用硬链接；单元测试覆盖正常、重名、跨文件系统（可模拟）、失败四种情况；在手机上用真实小文件跑通一次。
- [x] C2 订阅规则（2026-12-18 完成：详情页可设规则一键订阅，规则可在追番页修改并保存；规则过滤有样例标题测试；用真实 Mikan 数据核对过）
  - 验收：详情页能"一键订阅"并设置字幕组、清晰度、关键词；规则保存后重新打开仍在；规则能正确过滤样例 RSS 条目（测试覆盖）。
- [x] C3 APScheduler 定时轮询（2026-12-18 完成：206 项测试通过，界面已走通；手机上经真实 Mikan 检索与定时任务实测通过，见 PLAN）
  - 验收：服务启动后按设定间隔（默认较长，如 30 分钟）轮询订阅；同一 `info_hash` 不会重复下载；单个站点超时不影响其他订阅和服务运行；轮询结果与最近一次时间能在追番页看到；有测试（可用假数据源）。
- [x] C4 Jellyfin 联动（2026-12-18 完成：224 项测试通过；手机实测通过，采用「整理后调用 Jellyfin API 刷新」，不用实时监控——proot 里 inotify 不可靠）
  - 验收：建立 `Anime` 媒体库指向 `/media/Anime`；整理完成后 Jellyfin 在 1 分钟内能看到新集（API 刷新或实时监控二选一，写明）；`Downloads` 库已隐藏或移除，没有重复条目。
- [x] C5 设置页补全（2026-12-18 完成：227 项测试通过；整理时每次都读最新设置，保存后立即生效无需重启；模板必须含 {season} 和 {episode}，手机上验证坏模板被拒）
  - 验收：下载目录、媒体库目录、重命名模板可在设置页修改并持久化；改完无需改代码或重启即可生效，或明确提示需重启。

## D. 文档与收尾

- [ ] D1 补完 PLAN 1.2 手机冒烟测试剩余项
  - 验收：Tailscale 远程访问、整理后 Jellyfin 识别两项有实测结果，写入 `docs/deploy-homedroid.md`，并把 1.2 勾上。
- [ ] D2 `THIRD_PARTY_NOTICES.md` 与 AutoBangumi 借鉴核对（PLAN Phase 2 开工前项）
  - 验收：若有借用代码，文件存在且列明来源与许可证；若没有借用，在 PLAN 里写明"未借用代码"并勾掉。
- [ ] D3 Phase 4 暂缓项（aria2、rclone、正式密码鉴权、备份）
  - 验收：不在本轮范围，只在 PLAN 保持未勾选。

## 通用验收（每项都要满足）
1. 后端改动：`uv run pytest` 全过，新增接口有测试，包含边界错误。
2. 前端改动：`npm run build` 无报错，关键交互手动点过一遍。
3. 无仅限某系统的 shell 调用，路径全部用 `pathlib.Path`；新增 Python 依赖先确认有 `musllinux` arm64 预编译包。
4. 网络请求有超时和异常捕获；不提交密码、令牌、`*.db`、运行数据。
5. 提交信息用 Conventional Commits，并同步更新 `docs/PLAN.md` 的复选框。
