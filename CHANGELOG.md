# Changelog

本文件记录 AniPlay 项目值得注意的改动，新的在上面。

## 2026-12-18

### 新增
- 手机 NAS 共享：手机 Debian chroot 里的 Samba 共享名定为 `Nest`（用户 `nas`），Mac 用 Finder `⌘K` 输入 `smb://<手机 IP>/Nest` 连接，可放入番剧、下载文件和照片。
- `docs/deploy-homedroid.md` 新增第 6 节：Nest 共享的连接步骤、手机上的相关脚本、排障与备份提醒。

### 修复（手机端脚本，位于手机上，非仓库代码）
- `debian.sh`：判断 chroot 根目录是否已挂载时，由 `mountpoint -q` 改为查 `/proc/mounts`。原来每调用一次就多叠一层挂载，新叠的一层会盖住 `/mnt/homedroid-media`，导致 Samba 共享变成空目录、Finder 复制报错 -43。
- `debian-samba.sh`：已在运行时检查 `smbd` 是否真的看到共享内容，看不到就重启；用「目录里有没有内容」判断是否已挂载；启动后复查一次。
- 开机脚本 `debian-samba.sh` 的延迟由 10 秒改为 40 秒，避免与 sshd 脚本同时抢挂载。
