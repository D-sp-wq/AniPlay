// 全站共享的“系统状态”：每 30 秒问一次后端 /api/status，状态条和顶栏小圆点共用同一份数据。
import { computed, reactive } from 'vue'

import { getStatus } from '../api'

const POLL_MS = 30_000
const LOW_DISK_BYTES = 10 * 1024 ** 3 // 剩余不足 10GB 提醒
const LOW_DISK_RATIO = 0.05

const state = reactive({
  data: null, // /api/status 的结果
  error: '', // 连不上后端时的原因
  loading: false,
  fetchedAt: 0,
})

let timer = null
let started = false

export async function refreshStatus() {
  if (state.loading) return
  state.loading = true
  try {
    state.data = await getStatus()
    state.error = ''
  } catch (error) {
    // 401 由登录窗口处理，这里不当成“连不上”
    if (error.status === 401) {
      state.error = ''
    } else {
      state.error = error.message || '连不上后端'
    }
  } finally {
    state.loading = false
    state.fetchedAt = Date.now()
  }
}

function tick() {
  if (document.hidden) return // 页面在后台时不打扰手机
  refreshStatus()
}

export function startStatusPolling() {
  if (started) return
  started = true
  refreshStatus()
  timer = setInterval(tick, POLL_MS)
  document.addEventListener('visibilitychange', tick)
  window.addEventListener('aniplay:server-url-changed', refreshStatus)
  window.addEventListener('aniplay:status-changed', refreshStatus) // 其他页面做了会改变状态的操作后可以通知刷新
}

export function stopStatusPolling() {
  if (!started) return
  started = false
  clearInterval(timer)
  document.removeEventListener('visibilitychange', tick)
  window.removeEventListener('aniplay:server-url-changed', refreshStatus)
  window.removeEventListener('aniplay:status-changed', refreshStatus)
}

export function formatBytes(bytes) {
  if (bytes == null) return '未知'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let value = bytes
  let i = 0
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024
    i += 1
  }
  return `${value >= 100 || i === 0 ? Math.round(value) : value.toFixed(1)} ${units[i]}`
}

// “3 分钟前”这类说法；传入后端给的 ISO 时间
export function timeAgo(iso) {
  if (!iso) return '还没有'
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (Number.isNaN(seconds)) return '未知'
  if (seconds < 60) return '刚刚'
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分钟前`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} 小时前`
  return `${Math.floor(seconds / 86400)} 天前`
}

function diskIssue(disk, label) {
  if (!disk || disk.free_bytes == null || disk.total_bytes == null) return null
  const low = disk.free_bytes < LOW_DISK_BYTES || disk.free_bytes / disk.total_bytes < LOW_DISK_RATIO
  return low ? `${label}所在磁盘只剩 ${formatBytes(disk.free_bytes)}，快满了` : null
}

// 需要用户知道的事：error（红）影响“自动追番能不能工作”，warn（黄）是提醒。没有问题时是空数组
export const issues = computed(() => {
  const list = []
  if (state.error) {
    list.push({ id: 'backend', level: 'error', text: `连不上 AniPlay 服务：${state.error}` })
    return list // 连不上时别的信息都是过期的
  }
  const s = state.data
  if (!s) return list
  if (!s.qbittorrent.ok) {
    list.push({
      id: 'qb',
      level: 'error',
      text: `下载器 qBittorrent 连不上，新的一集不会被下载${s.qbittorrent.detail ? `（${s.qbittorrent.detail}）` : ''}`,
      to: '/settings',
      action: '去检查',
    })
  }
  if (s.jellyfin.configured && !s.jellyfin.ok) {
    list.push({
      id: 'jellyfin',
      level: 'warn',
      text: 'Jellyfin 连不上，整理好的番剧不会自动出现在媒体库里',
      to: '/settings',
      action: '去检查',
    })
  }
  if (!s.scheduler_enabled) {
    list.push({ id: 'scheduler', level: 'warn', text: '后台任务没有启动：不会自动检查新集数，也不会自动整理' })
  }
  const dl = diskIssue(s.download_disk, '下载目录')
  const media = diskIssue(s.media_disk, '媒体库')
  if (dl) list.push({ id: 'disk-dl', level: 'warn', text: dl })
  // 下载目录和媒体库通常在同一块磁盘，别重复提醒
  if (media && !(dl && s.download_disk.total_bytes === s.media_disk.total_bytes)) {
    list.push({ id: 'disk-media', level: 'warn', text: media })
  }
  if (s.needs_attention > 0) {
    list.push({
      id: 'attention',
      level: 'warn',
      text: `有 ${s.needs_attention} 个下载或整理没成功，需要你看一下`,
      to: '/downloads?attention=1',
      action: '去处理',
    })
  }
  return list
})

// 整体等级：error / warn / ok / checking
export const overall = computed(() => {
  if (!state.data && !state.error) return 'checking'
  if (issues.value.some((i) => i.level === 'error')) return 'error'
  if (issues.value.length) return 'warn'
  return 'ok'
})

export function useStatus() {
  return { state, issues, overall, refreshStatus }
}
