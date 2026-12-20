// 用电脑上的播放器（IINA）播放媒体库里的某一集。
// 后端给出一个带签名的播放地址，这里把它交给 IINA：iina://weblink?url=...
// IINA 直接从手机读取视频，MKV、HEVC、特效字幕都能放，也能拖动进度条。
import { isDesktopApp, resolveApiUrl } from '../api/client'

// 是不是 Mac 电脑（iPad 的 Safari 也自称 Mac，但它有触屏，要排除）
export function isMacComputer() {
  if (typeof navigator === 'undefined') return false
  const platform = navigator.userAgentData?.platform || navigator.platform || ''
  return /mac/i.test(platform) && (navigator.maxTouchPoints || 0) <= 1
}

// 播放地址（以 / 开头）→ 完整地址（带上手机的 IP 和端口）
export function absolutePlayUrl(path) {
  return new URL(resolveApiUrl(path), window.location.href).href
}

export function openInIina(path) {
  const target = `iina://weblink?url=${encodeURIComponent(absolutePlayUrl(path))}`
  if (isDesktopApp()) {
    window.open(target) // 桌面端：交给系统打开 IINA
  } else {
    window.location.href = target // 浏览器：会弹出“是否打开 IINA”，确认即可
  }
}
