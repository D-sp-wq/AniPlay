import { preferenceStore } from '../utils/storage.js'
// 外部播放器工具：按设备保存偏好播放器，并生成各平台拉起协议链接。
import { getServerUrl, isDesktopApp } from '../api/client'

const PLAYER_KEY = 'aniplay:externalPlayer'

export const PLAYER_OPTIONS = [
  { id: 'iina', label: 'IINA', hint: 'macOS 推荐' },
  { id: 'potplayer', label: 'PotPlayer', hint: 'Windows 推荐' },
  { id: 'infuse', label: 'Infuse', hint: 'iPad / iPhone / Mac' },
  { id: 'vlc', label: 'VLC', hint: '跨平台' },
  { id: 'mpv', label: 'mpv', hint: '轻量播放器' },
  { id: 'copy', label: '仅复制链接', hint: '粘贴到任意播放器' },
]

export function detectDefaultPlayer() {
  if (typeof navigator === 'undefined') return 'vlc'
  const ua = (navigator.userAgent || '').toLowerCase()
  const platform = (
    (isDesktopApp() && window.aniplayDesktop?.platform) ||
    navigator.platform ||
    ''
  ).toLowerCase()
  if (/iphone|ipad|ipod/.test(ua) || (platform.includes('mac') && navigator.maxTouchPoints > 1)) {
    return 'infuse'
  }
  if (platform.includes('mac') || platform === 'darwin') return 'iina'
  if (platform.includes('win')) return 'potplayer'
  return 'vlc'
}

export function getPlayerPreference() {
  if (typeof preferenceStore === 'undefined') return detectDefaultPlayer()
  const stored = preferenceStore.getItem(PLAYER_KEY)
  if (stored && PLAYER_OPTIONS.some((p) => p.id === stored)) return stored
  return detectDefaultPlayer()
}

export function setPlayerPreference(playerId) {
  if (typeof preferenceStore === 'undefined') return playerId
  if (PLAYER_OPTIONS.some((p) => p.id === playerId)) {
    preferenceStore.setItem(PLAYER_KEY, playerId)
  }
  return playerId
}

export function getPlayerLabel(playerId = getPlayerPreference()) {
  return PLAYER_OPTIONS.find((p) => p.id === playerId)?.label || '播放器'
}

// 桌面端代理模式下，优先让外部播放器直连手机后端（避免经过 Electron 的临时端口）
export function buildStreamUrl(streamPath) {
  if (/^https?:\/\//i.test(streamPath)) return streamPath
  const remoteBase =
    isDesktopApp() && window.aniplayDesktop?.remoteServerUrl
      ? window.aniplayDesktop.remoteServerUrl.replace(/\/+$/, '')
      : ''
  const base = remoteBase || getServerUrl() || (typeof window !== 'undefined' ? window.location.origin : '')
  return `${base}${streamPath}`
}

export function buildPlayerUrl(playerId, streamUrl) {
  switch (playerId) {
    case 'iina':
      return `iina://weblink?url=${encodeURIComponent(streamUrl)}`
    case 'infuse':
      return `infuse://x-callback-url/play?url=${encodeURIComponent(streamUrl)}`
    case 'potplayer':
      return `potplayer://${streamUrl}`
    case 'vlc':
      return `vlc://${streamUrl}`
    case 'mpv':
      return `mpv://${streamUrl}`
    default:
      return streamUrl
  }
}

export async function openInPlayer(streamPath, playerId = getPlayerPreference()) {
  const streamUrl = buildStreamUrl(streamPath)
  if (playerId === 'copy') {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(streamUrl)
      return { copied: true, url: streamUrl, label: '已复制播放链接' }
    }
    throw new Error(`无法自动复制，请手动复制：${streamUrl}`)
  }

  const playerUrl = buildPlayerUrl(playerId, streamUrl)
  if (isDesktopApp() && typeof window.aniplayDesktop?.openExternal === 'function') {
    const ok = await window.aniplayDesktop.openExternal(playerUrl)
    if (!ok) {
      throw new Error('拉起播放器失败，请确认本机已安装对应播放器')
    }
    return { copied: false, url: streamUrl, label: `正在打开 ${getPlayerLabel(playerId)}…` }
  }

  if (isDesktopApp()) {
    window.open(playerUrl) // 旧桌面包没有 openExternal，由主进程拦下来交给系统
  } else {
    window.location.href = playerUrl // 浏览器会弹出"是否打开播放器"，确认即可
  }
  return { copied: false, url: streamUrl, label: `正在打开 ${getPlayerLabel(playerId)}…` }
}
