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
