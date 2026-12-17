#!/bin/bash
# 在手机的 Debian 里安装 AniPlay 专用代理。用 root 运行，参数是 mihomo 程序文件：
#   bash install.sh /path/to/mihomo-linux-arm64
# 重复运行没关系（会覆盖程序和脚本，不会动已经设置好的订阅）。
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
BIN=${1:?用法：bash install.sh /path/to/mihomo-linux-arm64}

[ "$(id -u)" = 0 ] || { echo "请用 root 运行"; exit 1; }

install -m 755 "$BIN" /usr/local/bin/mihomo

if ! id mihomo >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/mihomo --no-create-home --shell /usr/sbin/nologin mihomo
fi
usermod -aG aid_inet mihomo   # Android 只允许 aid_inet 组的进程联网

install -d -m 750 -o root -g mihomo /etc/mihomo
install -d -m 700 -o mihomo -g mihomo /var/lib/mihomo
install -m 640 -o root -g mihomo "$HERE/config.template.yaml" /etc/mihomo/config.template.yaml
install -d -m 755 /usr/local/lib/aniplay-proxy
install -m 755 "$HERE/run" /usr/local/lib/aniplay-proxy/run
install -m 755 "$HERE/aniplay-proxy" /usr/local/sbin/aniplay-proxy

echo "安装完成：$(/usr/local/bin/mihomo -v | head -1)"
