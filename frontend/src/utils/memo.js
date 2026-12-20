// 页面数据的小缓存：上次拿到的数据先记住，再次打开页面时先显示它，同时在后台悄悄刷新。
// 这样来回切换页面不会每次都白屏转圈。
// persist 为 true 时还会存进浏览器（localStorage），关掉网页再打开也能马上看到上次的内容。

const memory = new Map()
const STORAGE_PREFIX = 'aniplay:memo:'
// 内存里最多记多少条（详情页、资源检索按番剧分别记），超过就丢掉最早的
const MAX_MEMORY_ENTRIES = 60

// 读缓存：返回 { value, savedAt } 或 null
export function peek(key, { persist = false } = {}) {
  const hit = memory.get(key)
  if (hit) return hit
  if (!persist) return null
  try {
    const raw = window.localStorage.getItem(STORAGE_PREFIX + key)
    if (!raw) return null
    const entry = JSON.parse(raw)
    if (!entry || typeof entry.savedAt !== 'number') return null
    memory.set(key, entry)
    return entry
  } catch {
    return null // 浏览器不让存或数据坏了，当作没有缓存
  }
}

// 写缓存
export function remember(key, value, { persist = false } = {}) {
  const entry = { value, savedAt: Date.now() }
  memory.delete(key) // 先删再加，让它排到最新
  memory.set(key, entry)
  while (memory.size > MAX_MEMORY_ENTRIES) {
    memory.delete(memory.keys().next().value)
  }
  if (persist) {
    try {
      window.localStorage.setItem(STORAGE_PREFIX + key, JSON.stringify(entry))
    } catch {
      // 存储空间满了或被禁用，只保留内存里的就行
    }
  }
  return value
}

// 删缓存（数据被改动后调用，避免显示旧的）
export function forget(key) {
  memory.delete(key)
  try {
    window.localStorage.removeItem(STORAGE_PREFIX + key)
  } catch {
    // 忽略
  }
}

// 缓存是否比 maxAgeMs 更旧
export function isOlderThan(entry, maxAgeMs) {
  return !entry || Date.now() - entry.savedAt > maxAgeMs
}

