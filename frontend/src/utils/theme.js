import { preferenceStore } from '../utils/storage.js'
// 外观主题管理：支持 system（跟随系统）、light（浅色）、dark（深色）
const THEME_KEY = 'aniplay:theme'

export function getTheme() {
  if (typeof preferenceStore === 'undefined') return 'system'
  const val = preferenceStore.getItem(THEME_KEY)
  return val === 'light' || val === 'dark' || val === 'system' ? val : 'system'
}

export function applyTheme(theme) {
  if (typeof document === 'undefined') return
  const resolved =
    theme === 'system'
      ? window.matchMedia('(prefers-color-scheme: dark)').matches
        ? 'dark'
        : 'light'
      : theme
  document.documentElement.classList.toggle('dark', resolved === 'dark')
}

export function setTheme(theme) {
  if (typeof preferenceStore !== 'undefined') {
    preferenceStore.setItem(THEME_KEY, theme)
  }
  applyTheme(theme)
}

export function initTheme() {
  applyTheme(getTheme())
  if (typeof window !== 'undefined' && window.matchMedia) {
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
      if (getTheme() === 'system') {
        applyTheme('system')
      }
    })
  }
}
