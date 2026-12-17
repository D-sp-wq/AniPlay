#!/system/bin/sh
# 在 Android 一侧启动 Debian 里的 AniPlay 代理（已在运行就什么都不做）。
# 放在手机的 /data/local/chroot/debian-mihomo.sh，手动运行：su -mm -c /data/local/chroot/debian-mihomo.sh
/data/local/chroot/debian.sh "aniplay-proxy start"
