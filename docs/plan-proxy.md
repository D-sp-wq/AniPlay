# 任务计划：手机上给 AniPlay 配一个专用代理（mihomo）

> 状态：**已完成**（2026-12-18）。全部 10 条验收已通过，见第 4 节验收记录。

## 1. 目标

国内网络下 Bangumi 被屏蔽，手机上的 AniPlay 拿不到新番数据。在手机上常驻一个代理，**只给 AniPlay 用**：

- AniPlay 访问 Bangumi（以及以后的 Mikan、Nyaa 等）时走代理；
- **qBittorrent 的 BT 下载、上传绝不走代理**（用户明确要求）；
- 手机其他 App 的网络完全不受影响。

## 2. 方案

| 项目 | 做法 | 理由 |
| :--- | :--- | :--- |
| 代理程序 | **mihomo**（Clash Meta 内核），官方 GitHub 发布的 `linux-arm64` 版本 | 能直接用 Clash 订阅，单个文件，占用小 |
| 运行位置 | 手机上的 **Debian chroot**，用一个没有特权的专用用户 `mihomo` 运行 | 和 homedroid 分开，互不影响；出问题时通过 SSH 进 Debian 就能排查 |
| 工作方式 | **只开一个本机代理端口 `127.0.0.1:7890`**（HTTP + SOCKS5 混合端口）。**不开 TUN、不开 VPN、不改防火墙规则、不允许局域网连接** | 这是保证 qBittorrent 不走代理的关键：只有**主动设置了这个代理地址**的程序才会经过它，其他流量（包括 BT）根本不会碰到它 |
| 规则 | 本机和局域网地址直连，其他全部走代理（`MATCH → 代理`） | 会用这个代理的只有 AniPlay，它要访问的网站基本都在国外，规则越简单越不容易出错 |
| 节点选择 | 订阅里的节点自动测速，选延迟最低的（`url-test`），每 24 小时自动更新订阅 | 不用手动维护 |
| 订阅链接 | 由**你本人**输入：我做一个小命令，你运行后粘贴链接即可。配置文件权限 640、属于 `root:mihomo`（只有 root 和 mihomo 程序能读），**不进 Git，我不读取、不显示** | 订阅链接相当于密码 |
| 开机自启 | 参照现有的 `debian-sshd.sh`，在 KernelSU 的 `service.d` 里加一个启动脚本 | 手机重启后自动恢复 |
| 崩溃重启 | 启动脚本里用一个守护循环：mihomo 退出后 5 秒自动重启；日志限制大小 | 不需要额外安装进程管理工具 |
| AniPlay 设置 | 在 homedroid 部署里加环境变量 `ANIPLAY_PROXY=http://127.0.0.1:7890`（保留原有的两个变量） | homedroid 的部署和 Debian 共用手机的网络，`127.0.0.1` 互通 |

**以后写代码时的约束**（写进 `PLAN.md`）：Phase 2 的 qBittorrent 客户端**必须单独使用不走代理的连接**。`ANIPLAY_PROXY` 只用于访问外部网站，否则 AniPlay 连本机 qBittorrent 的 API 请求也会被送进代理。

## 3. 执行步骤

| # | 步骤 | 谁来做 |
| :--- | :--- | :--- |
| 1 | 在 Mac 上通过你的代理，从 GitHub 官方仓库 `MetaCubeX/mihomo` 下载最新的 `linux-arm64` 版本（约 10～15 MB），**核对官方提供的校验值**后，用 adb 传到手机 | Claude |
| 2 | 在 Debian 里创建 `mihomo` 用户，安装程序，生成配置文件（订阅链接处先留占位符） | Claude |
| 3 | 编写三个脚本：设置订阅、守护运行、开机启动；脚本和配置模板（不含订阅）放进仓库 `deploy/phone/`，方便以后重装 | Claude |
| 4 | **你**在 Mac 终端运行 `ssh <phone-ssh> -t sudo aniplay-proxy subscription`，粘贴订阅链接后回车（需要先解锁你的 SSH 密钥） | **你** |
| 5 | 验证代理能访问 Bangumi；验证 qBittorrent 不走代理（见验收 A4） | Claude |
| 6 | 在 homedroid 控制台给 aniplay 部署加上 `ANIPLAY_PROXY` 并重新部署。如果控制台登录过期了，需要**你**重新登录一次 | Claude（登录要你） |
| 7 | 验证手机上的新番日历；做崩溃恢复测试；**重启手机一次**，验证开机自启 | Claude（重启前会先告诉你） |
| 8 | 写使用说明 `docs/proxy-mihomo.md`，更新部署记录和 `PLAN.md`，提交并推送 | Claude |

## 4. 验收标准（全部满足才算完成）

| 编号 | 标准 | 怎么验证 |
| :--- | :--- | :--- |
| A1 | mihomo 在运行，**只监听 `127.0.0.1:7890`**，没有监听 `0.0.0.0` 或其他端口 | 查看手机的监听端口列表；从 Mac 通过局域网连 `<手机局域网IP>:7890` 应该连不上 |
| A2 | 在手机上通过代理访问 `https://api.bgm.tv/calendar` 返回 200 | 在手机上用 curl 测试 |
| A3 | 手机上 AniPlay 的 `/api/calendar` 返回 200，有本季番剧（约 114 部），`stale` 为 false | 通过 adb 端口转发访问 |
| A4 | **qBittorrent 不走代理**：① qBittorrent 配置里没有代理；② 手机上没有 VPN 和 TUN 网卡处于启用状态；③ 防火墙里没有把流量转进代理的规则；④ 直连时看到的公网 IP 和走代理时看到的不同，说明代理只对主动使用它的程序生效 | 逐项检查并记录 |
| A5 | 订阅链接安全：配置文件权限 640、属于 `root:mihomo`；仓库里没有订阅链接；日志里不出现订阅链接 | 检查文件权限，搜索仓库和日志 |
| A6 | 崩溃恢复：强制结束 mihomo 后，10 秒内自动恢复，A2 仍然通过 | 手动结束进程后重新测试 |
| A7 | 开机自启：手机重启后，不需要任何操作，A1、A2、A3 仍然通过 | 重启手机后重新测试 |
| A8 | AniPlay 原有配置没丢：重新部署后数据库仍在 `/var/lib/aniplay` | 查看部署日志 |
| A9 | 资源占用合理：mihomo 空闲时内存 < 100 MB，CPU 接近 0 | 查看进程状态 |
| A10 | 文档完整：使用说明（改订阅、重启、看日志、卸载）、部署记录第 3 项改为通过、`PLAN.md` 已更新；已提交并推送 | 检查文件和 GitHub |

### 验收记录（2026-12-17 ～ 2026-12-18）

| 编号 | 结果 | 验证摘要 |
| :--- | :---: | :--- |
| A1 | ✅ 通过 | `mihomo` 仅监听 `127.0.0.1:7890`，从 Mac 通过局域网连手机 `:7890` 无法连接 |
| A2 | ✅ 通过 | 手机上经 `http://127.0.0.1:7890` 请求 `https://api.bgm.tv/calendar` 返回 HTTP `200` |
| A3 | ✅ 通过 | 手机上 AniPlay `/api/calendar` 返回 `200`、`stale: false`、本季 `114` 部新番 |
| A4 | ✅ 通过 | qBittorrent 无代理配置、无 VPN/TUN 网卡、无转发规则，直连与代理公网 IP 不同 |
| A5 | ✅ 通过 | `/etc/mihomo/config.yaml` 权限 `640`（`root:mihomo`），仓库与日志均无订阅链接 |
| A6 | ✅ 通过 | 手动杀掉 `mihomo` 后约 7 秒自动恢复，A2 复测通过 |
| A7 | ✅ 通过 | 手机重启并第一次解锁后，`mihomo` 自动启动并通过 A1/A2；在系统设置开启 homedroid 自启动与省电无限制并启动 homedroid 后，AniPlay（`:8001`）、qBittorrent（`:8081`）、Jellyfin（`:8096`）均正常恢复并通过 A3 |
| A8 | ✅ 通过 | 加入 `ANIPLAY_PROXY` 重新部署后，`/var/lib/aniplay/aniplay.db` 保留完好 |
| A9 | ✅ 通过 | `mihomo` 空闲内存约 30 MB，CPU 接近 0 |
| A10 | ✅ 通过 | 使用说明、部署记录、`PLAN.md` 已更新并提交推送至 GitHub |

## 5. 风险和应对

- **订阅格式不兼容**：mihomo 支持 Clash YAML 和常见的节点链接格式。不兼容时我会看错误信息（不显示链接本身）调整配置。
- **节点全部不可用**：AniPlay 会继续显示上次缓存的数据（`stale`），不会崩溃。
- **Debian 没启动**：代理不可用，AniPlay 同样退回旧缓存；qBittorrent、Jellyfin 不受影响。
- **回滚**：删除开机脚本、结束进程，再删掉 AniPlay 的 `ANIPLAY_PROXY` 变量即可，完全恢复到现在的状态。

## 6. 不在本次范围内

- Tailscale 登录（需要你本人登录账号，登录后我再测远程访问）。
- AniPlay 的 Phase 2 功能（下载、qBittorrent 对接）。
