# 手机上的 AniPlay 专用代理（mihomo）

国内网络下 Bangumi、Mikan、Nyaa 等网站被屏蔽。手机上的 Debian 里常驻一个 mihomo（Clash Meta 内核），**只给 AniPlay 用**。设计和验收过程见 [`plan-proxy.md`](./plan-proxy.md)。

## 1. 它是怎么工作的

```text
AniPlay（homedroid 部署）──ANIPLAY_PROXY──▶ 127.0.0.1:7890 mihomo（Debian）──▶ 订阅里的节点 ──▶ Bangumi 等
qBittorrent（homedroid）──────────────────────────────────────────────────────▶ 直连（不经过代理）
手机上的其他 App ─────────────────────────────────────────────────────────────▶ 直连（不受影响）
```

- mihomo **只监听手机本机的 `127.0.0.1:7890`**，不开 TUN、不开 VPN、不改防火墙，局域网里的其他设备也连不上它。
- 只有**主动设置了这个代理地址**的程序才会走代理。目前只有 AniPlay（homedroid 部署里的环境变量 `ANIPLAY_PROXY=http://127.0.0.1:7890`）。
- **qBittorrent 的下载和上传永远直连**：它没有设置代理，手机上也没有任何把流量转进代理的规则。
- 代理里的规则：本机、局域网、Tailscale 地址直连，其他全部走订阅里延迟最低的节点（自动测速，订阅每 24 小时自动更新）。

## 2. 日常操作

在 Mac 终端里先 `ssh <phone-ssh>` 登录手机的 Debian（或者一步到位：`ssh <phone-ssh> -t sudo aniplay-proxy status`）：

| 想做的事 | 命令 |
| :--- | :--- |
| 查看状态，并测试能否访问 Bangumi | `sudo aniplay-proxy status` |
| 更换订阅链接 | `sudo aniplay-proxy subscription`（粘贴时屏幕上不显示，这是正常的） |
| 重启代理（例如节点都不能用时） | `sudo aniplay-proxy restart` |
| 停止 / 启动代理 | `sudo aniplay-proxy stop` / `sudo aniplay-proxy start` |
| 查看最近的日志 | `sudo aniplay-proxy log`（日志里的网址都已隐藏） |

- **崩溃自动恢复**：mihomo 意外退出后，守护进程会在 5 秒后把它重新拉起来。
- **开机自启**：手机重启并**第一次解锁**后，大约 1 分钟内代理会自动启动（见第 4 节）。
- 代理不可用时，AniPlay 不会崩溃：新番日历会继续显示上次缓存的数据，页面顶部提示「Bangumi 暂时无法连接，当前显示本地缓存数据」。

## 3. 文件位置

仓库里的 `deploy/phone/` 保存了安装所需的全部文件（**不含订阅链接**），以后重装或换手机时可以直接用：

| 仓库里的文件 | 装到手机上的位置 | 作用 |
| :--- | :--- | :--- |
| `deploy/phone/mihomo/install.sh` | — | 安装脚本（在 Debian 里用 root 运行，参数是 mihomo 程序文件） |
| `deploy/phone/mihomo/config.template.yaml` | Debian：`/etc/mihomo/config.template.yaml` | 配置模板，订阅处是占位符 |
| （由 `aniplay-proxy subscription` 生成） | Debian：`/etc/mihomo/config.yaml` | 真正的配置，**含订阅链接**，权限 640，只有 root 和 mihomo 用户能读 |
| `deploy/phone/mihomo/aniplay-proxy` | Debian：`/usr/local/sbin/aniplay-proxy` | 管理命令 |
| `deploy/phone/mihomo/run` | Debian：`/usr/local/lib/aniplay-proxy/run` | 守护进程（崩溃后自动重启；每 10 分钟检查日志，超过 5 MB 自动轮换） |
| `deploy/phone/android/debian-mihomo.sh` | Android：`/data/local/chroot/debian-mihomo.sh` | 从 Android 一侧启动 Debian 里的代理 |
| `deploy/phone/android/service.d-debian-mihomo.sh` | Android：`/data/adb/service.d/debian-mihomo.sh` | KernelSU 开机脚本 |

其他位置：mihomo 程序在 Debian 的 `/usr/local/bin/mihomo`（官方 `MetaCubeX/mihomo` 的 `linux-arm64` 版本，安装时核对过 SHA-256），订阅缓存在 `/var/lib/mihomo/`，日志在 `/var/log/mihomo.log`。mihomo 以没有特权的 `mihomo` 用户运行（只加入了联网需要的 `aid_inet` 组）。

## 4. 手机重启后

Android 的存储是加密的：**手机重启后，必须先解锁一次**（输入锁屏密码），存储才会解密。在此之前 homedroid（AniPlay、qBittorrent、Jellyfin）和 Debian 里的服务都无法启动。解锁后不需要打开任何 App，几分钟内所有服务会自动恢复。

停电、系统更新等导致手机重启后，记得去解锁一次。

## 5. 升级 mihomo

1. 在 Mac 上从 <https://github.com/MetaCubeX/mihomo/releases> 下载新的 `mihomo-linux-arm64-vX.Y.Z.gz`，核对发布页给出的 SHA-256，解压；
2. 把解压后的程序文件，以及 `deploy/phone/mihomo/` **里面的 4 个文件**（不是整个文件夹），一起放进手机 Debian 的 `/tmp/aniplay-proxy/`；
3. 在 Debian 里运行 `sudo bash /tmp/aniplay-proxy/install.sh /tmp/aniplay-proxy/<程序文件>`，再运行 `sudo aniplay-proxy restart`。

安装脚本不会动已经设置好的订阅。也可以直接让 Claude 通过 adb 完成。

## 6. 卸载（完全恢复到没有代理的状态）

1. homedroid → Deployments → aniplay → Settings：勾选 Replace the variables，**删掉 `ANIPLAY_PROXY=` 这一行**（保留其他行），保存后 Redeploy；
2. 在 Debian 里：`sudo aniplay-proxy stop`；
3. 在 Android 的 root shell 里：`rm /data/adb/service.d/debian-mihomo.sh /data/local/chroot/debian-mihomo.sh`；
4. 可选：在 Debian 里删除 `/usr/local/bin/mihomo`、`/usr/local/sbin/aniplay-proxy`、`/usr/local/lib/aniplay-proxy`、`/etc/mihomo`、`/var/lib/mihomo`、`/var/log/mihomo.log*`，以及 `userdel mihomo`。

## 7. 常见问题

- **`status` 显示访问 Bangumi 失败**：先 `sudo aniplay-proxy log` 看日志；常见原因是订阅过期或节点全部失效。在 Mac 的 Clash 客户端里确认订阅还能用，必要时重新运行 `sudo aniplay-proxy subscription`。
- **想确认 qBittorrent 没有走代理**：qBittorrent 的 WebUI → 设置 → 连接 → 代理服务器，类型应为「无」。手机上也不应该开着任何 VPN App。
- **以后 AniPlay 访问本机 qBittorrent**：Phase 2 的 qBittorrent 客户端必须使用**不走代理**的连接（见 `PLAN.md` 4.5 节）；即使误用了代理，规则里 `127.0.0.1` 也会直连，不会出问题。
