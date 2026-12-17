#!/system/bin/sh
# KernelSU 开机脚本：Android 启动完成后，启动 Debian 里的 AniPlay 代理。
# 放在手机的 /data/adb/service.d/debian-mihomo.sh。
R=/data/local/chroot/debian
until [ "$(getprop sys.boot_completed)" = "1" ] && [ -d /data/media/0/Android ]; do sleep 5; done
# 等 debian-sshd.sh 先把 Debian 挂载好（它在解锁后约 10 秒开始），避免两个脚本同时挂载；
# 最多等 60 秒，到时还没挂载就自己挂载（debian.sh 会跳过已挂载的部分）
i=0
while [ $i -lt 60 ] && ! grep -q " $R/dev/pts " /proc/mounts; do sleep 2; i=$((i + 2)); done
sleep 3
/data/local/chroot/debian-mihomo.sh > /data/local/chroot/debian-mihomo.boot.log 2>&1
