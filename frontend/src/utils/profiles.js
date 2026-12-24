import { preferenceStore } from '../utils/storage.js'
// 服务器档案管理：支持在本机一体、Docker/NAS、局域网电脑、旧安卓手机等多个后端间自由切换
import { isDesktopApp, setServerUrl } from '../api/client'

const PROFILES_KEY = 'aniplay:profiles'
const ACTIVE_PROFILE_KEY = 'aniplay:activeProfileId'
const ONBOARDED_KEY = 'aniplay:onboarded'

export const MODE_LABELS = {
  local: '本机一体',
  docker: 'Docker / NAS',
  lan: '局域网电脑',
  android: '旧安卓手机',
}

function normalizeUrl(url) {
  return (url || '').trim().replace(/\/+$/, '')
}

function createDefaultLocalProfile() {
  return {
    id: 'local',
    name: '本机一体',
    mode: 'local',
    url: isDesktopApp() ? 'http://127.0.0.1:8000' : '',
  }
}

// 校验服务器地址：返回错误说明；地址没问题时返回空字符串。
// 例如 `192.168.1:8001`（缺了协议、IP 只有三段）会被拦下，避免存进一个永远连不上的档案。
export function validateServerUrl(url) {
  const text = normalizeUrl(url)
  if (!text) return '请填写服务端地址'
  if (!/^https?:\/\//i.test(text)) {
    return '地址要以 http:// 或 https:// 开头，例如 http://192.168.1.100:8001'
  }

  const hostPort = text.replace(/^https?:\/\//i, '').split(/[/?#]/)[0]
  const host = hostPort.replace(/:\d*$/, '')
  if (!host) return '地址里缺少主机名或 IP'
  // 浏览器会把不完整的数字 IP 悄悄补齐，这里手动检查必须是完整的四段 IPv4 且每段在 0~255 之间
  if (/^[\d.]+$/.test(host)) {
    const parts = host.split('.')
    if (parts.length !== 4 || parts.some((p) => !/^\d{1,3}$/.test(p) || Number(p) > 255)) {
      return 'IP 地址看起来不完整或超出范围，需要 4 段 0~255 的数字，例如 192.168.1.100'
    }
  }
  try {
    const parsed = new URL(text)
    if (parsed.port && Number(parsed.port) > 65535) return '端口号不能超过 65535'
  } catch {
    return '地址格式不正确'
  }
  return ''
}

export function getProfiles() {
  const fallback = [createDefaultLocalProfile()]
  if (typeof preferenceStore === 'undefined') return fallback

  try {
    const raw = preferenceStore.getItem(PROFILES_KEY)
    if (!raw) {
      preferenceStore.setItem(PROFILES_KEY, JSON.stringify(fallback))
      return fallback
    }
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed) || parsed.length === 0) {
      preferenceStore.setItem(PROFILES_KEY, JSON.stringify(fallback))
      return fallback
    }
    const normalized = parsed
      .filter((item) => item && typeof item.id === 'string')
      .map((item) => ({
        id: item.id,
        name: (item.name || '').trim() || '未命名服务器',
        mode: item.mode || 'lan',
        url: normalizeUrl(item.url),
      }))
    if (!normalized.some((item) => item.id === 'local')) {
      normalized.unshift(createDefaultLocalProfile())
    }
    return normalized
  } catch {
    return fallback
  }
}

export function saveProfiles(list) {
  const baseList = Array.isArray(list) ? list : []
  const normalized = baseList
    .filter((item) => item && typeof item.id === 'string')
    .map((item) => ({
      id: item.id,
      name: (item.name || '').trim() || '未命名服务器',
      mode: item.mode || 'lan',
      url: normalizeUrl(item.url),
    }))
  if (!normalized.some((item) => item.id === 'local')) {
    normalized.unshift(createDefaultLocalProfile())
  }
  if (typeof preferenceStore !== 'undefined') {
    preferenceStore.setItem(PROFILES_KEY, JSON.stringify(normalized))
  }
  return normalized
}

export function getActiveProfileId() {
  const profiles = getProfiles()
  if (typeof preferenceStore === 'undefined') return 'local'
  const stored = preferenceStore.getItem(ACTIVE_PROFILE_KEY)
  if (stored && profiles.some((p) => p.id === stored)) {
    return stored
  }
  return 'local'
}

export function setActiveProfile(id) {
  const profiles = getProfiles()
  const target = profiles.find((p) => p.id === id)
  if (!target) return null

  if (typeof preferenceStore !== 'undefined') {
    preferenceStore.setItem(ACTIVE_PROFILE_KEY, target.id)
  }
  setServerUrl(target.url)
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event('aniplay:server-url-changed'))
  }
  return target
}

export function addProfile({ name, mode = 'lan', url = '' }) {
  const profiles = getProfiles()
  const id = `profile-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`
  const nextProfile = {
    id,
    name: (name || '').trim() || '新服务器',
    mode,
    url: normalizeUrl(url),
  }
  saveProfiles([...profiles, nextProfile])
  return nextProfile
}

export function deleteProfile(id) {
  if (!id || id === 'local') return false
  const profiles = getProfiles()
  const filtered = profiles.filter((p) => p.id !== id)
  if (filtered.length === profiles.length) return false

  saveProfiles(filtered)
  if (getActiveProfileId() === id) {
    setActiveProfile('local')
  }
  return true
}

export function isOnboarded() {
  // 桌面端已经配好了服务器地址（config.json），不需要再走新手引导
  if (typeof window !== 'undefined' && window.aniplayDesktop?.configured) return true
  if (typeof preferenceStore === 'undefined') return false
  const val = preferenceStore.getItem(ONBOARDED_KEY)
  return val === '1' || val === 'true'
}

export function markOnboarded() {
  if (typeof preferenceStore !== 'undefined') {
    preferenceStore.setItem(ONBOARDED_KEY, '1')
  }
}
