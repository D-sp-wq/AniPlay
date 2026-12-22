<!-- 下载管理页：实时查看 qBittorrent 下载进度与速度，支持暂停、继续、删种保留文件 -->
<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import {
  deleteDownload,
  getDownloads,
  getPlayInfo,
  organizeDownload,
  pauseDownload,
  resumeDownload,
} from '../api'
import { openInPlayer } from '../utils/player'

const route = useRoute()
const attention = computed(() => route.query.attention === '1')
const page = ref(1)
const pageSize = 100
const hasMore = ref(false)
let requestId = 0
let fetching = false
const loading = ref(true)
const error = ref('')
const items = ref([])
const qbConnected = ref(true)
const qbError = ref('')
const autoRefresh = ref(true)
const busyId = ref(null)
const organizeMessage = ref('')

let timerId = null

async function fetchList({ silent = false } = {}) {
  if (silent && fetching) return
  fetching = true
  const id = ++requestId
  if (!silent) loading.value = true
  error.value = ''
  try {
    const res = await getDownloads({
      attention: attention.value, offset: (page.value - 1) * pageSize, limit: pageSize,
    })
    if (id !== requestId) return
    if (!res.items.length && page.value > 1) {
      page.value--
      return
    }
    hasMore.value = res.has_more
    items.value = res.items
    qbConnected.value = res.qb_connected
    qbError.value = res.qb_error || ''
  } catch (e) {
    if (id === requestId) error.value = e.message
  } finally {
    if (id === requestId) {
      fetching = false
      loading.value = false
    }
  }
}

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return '—'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let val = bytes
  let i = 0
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024
    i++
  }
  return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`
}

function formatSpeed(bps) {
  if (!bps || bps <= 0) return '0 B/s'
  return `${formatBytes(bps)}/s`
}

const statusMeta = {
  downloading: { label: '下载中', cls: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300' },
  paused: { label: '已暂停', cls: 'bg-amber-100 text-amber-700 dark:bg-amber-950/70 dark:text-amber-300' },
  completed: { label: '已完成', cls: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/70 dark:text-emerald-300' },
  organized: { label: '已整理', cls: 'bg-teal-100 text-teal-700 dark:bg-teal-950/70 dark:text-teal-300' },
  failed: { label: '出错', cls: 'bg-rose-100 text-rose-700 dark:bg-rose-950/70 dark:text-rose-300' },
  pending: { label: '等待中', cls: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300' },
}

const stats = computed(() => {
  const total = items.value.length
  const active = items.value.filter((i) => i.status === 'downloading').length
  const done = items.value.filter((i) => i.status === 'completed' || i.status === 'organized').length
  return { total, active, done }
})

async function handlePause(task) {
  busyId.value = task.id
  try {
    await pauseDownload(task.id)
    await fetchList({ silent: true })
  } catch (e) {
    error.value = e.message
  } finally {
    busyId.value = null
  }
}

async function handleResume(task) {
  busyId.value = task.id
  try {
    await resumeDownload(task.id)
    await fetchList({ silent: true })
  } catch (e) {
    error.value = e.message
  } finally {
    busyId.value = null
  }
}

async function handlePlay(task) {
  busyId.value = task.id
  error.value = ''
  try {
    const info = await getPlayInfo(task.id)
    const result = await openInPlayer(info.stream_path)
    if (result.copied) organizeMessage.value = result.label
  } catch (e) {
    error.value = e.message || '无法拉起播放器'
  } finally {
    busyId.value = null
  }
}

async function handleOrganize(task) {
  busyId.value = task.id
  organizeMessage.value = ''
  try {
    const result = await organizeDownload(task.id)
    if (result.status !== 'done') organizeMessage.value = result.message
    await fetchList({ silent: true })
  } catch (e) {
    error.value = e.message
  } finally {
    busyId.value = null
  }
}

async function handleDelete(task, deleteFiles = false) {
  const history = task.organize_status === 'done'
  const action = history ? '只删除历史记录，保留媒体库文件' : deleteFiles ? '从下载器移除任务并删除下载文件（无法撤销）' : '移除下载任务，保留文件'
  if (!window.confirm(`${action}？\n${task.raw_title}`)) return
  busyId.value = task.id
  try {
    await deleteDownload(task.id, { deleteFiles })
    items.value = items.value.filter((i) => i.id !== task.id)
  } catch (e) {
    error.value = e.message
  } finally {
    busyId.value = null
  }
}

function startPolling() {
  stopPolling()
  if (autoRefresh.value) {
    timerId = setInterval(() => fetchList({ silent: true }), 5000)
  }
}

function stopPolling() {
  if (timerId) {
    clearInterval(timerId)
    timerId = null
  }
}

watch(autoRefresh, startPolling)
watch(attention, () => { page.value = 1 })
watch([page, attention], () => {
  items.value = []
  hasMore.value = false
  fetchList()
})

onMounted(() => {
  fetchList()
  startPolling()
})

onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="flex items-center gap-3">
        <h1 class="text-xl font-bold tracking-tight">下载管理</h1>
        <span
          class="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium"
          :class="
            qbConnected
              ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
              : 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
          "
        >
          <span class="size-2 rounded-full" :class="qbConnected ? 'bg-emerald-500' : 'bg-amber-500'" />
          {{ qbConnected ? 'qBittorrent 已连接' : 'qBittorrent 未连接' }}
        </span>
      </div>

      <div class="flex items-center gap-2.5 text-xs">
        <label class="flex cursor-pointer items-center gap-1.5 text-slate-600 dark:text-slate-300">
          <input v-model="autoRefresh" type="checkbox" class="rounded border-slate-300 text-indigo-600" />
          <span>每 5 秒自动刷新</span>
        </label>
        <button
          type="button"
          class="rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          @click="fetchList()"
        >
          ↻ 刷新
        </button>
      </div>
    </div>

    <nav class="flex flex-wrap items-center gap-4 text-sm">
      <RouterLink :class="{ 'font-bold text-indigo-500': !attention }" to="/downloads">全部任务</RouterLink>
      <RouterLink :class="{ 'font-bold text-indigo-500': attention }" to="/downloads?attention=1">待处理</RouterLink>
      <button class="ml-auto disabled:opacity-40" :disabled="loading || page === 1" @click="page--">上一页</button>
      <span>第 {{ page }} 页</span>
      <button class="disabled:opacity-40" :disabled="loading || !hasMore" @click="page++">下一页</button>
    </nav>

    <!-- 统计卡片 -->
    <div class="grid grid-cols-3 gap-3">
      <div class="rounded-xl border border-slate-200 bg-white p-3.5 dark:border-slate-800 dark:bg-slate-900">
        <div class="text-xs text-slate-500 dark:text-slate-400">本页任务</div>
        <div class="mt-1 text-xl font-bold">{{ stats.total }}</div>
      </div>
      <div class="rounded-xl border border-slate-200 bg-white p-3.5 dark:border-slate-800 dark:bg-slate-900">
        <div class="text-xs text-slate-500 dark:text-slate-400">下载中</div>
        <div class="mt-1 text-xl font-bold text-indigo-600 dark:text-indigo-400">{{ stats.active }}</div>
      </div>
      <div class="rounded-xl border border-slate-200 bg-white p-3.5 dark:border-slate-800 dark:bg-slate-900">
        <div class="text-xs text-slate-500 dark:text-slate-400">已完成</div>
        <div class="mt-1 text-xl font-bold text-emerald-600 dark:text-emerald-400">{{ stats.done }}</div>
      </div>
    </div>

    <!-- qBittorrent 未连接提示 -->
    <div
      v-if="!qbConnected && qbError"
      class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300"
    >
      <span>{{ qbError }}</span>
      <RouterLink to="/settings" class="font-semibold underline underline-offset-2">
        去设置 qBittorrent →
      </RouterLink>
    </div>

    <div
      v-if="organizeMessage"
      class="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300"
    >
      {{ organizeMessage }}
    </div>

    <div
      v-if="error"
      class="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
    >
      {{ error }}
    </div>

    <!-- 列表 -->
    <div v-if="loading" class="space-y-3">
      <div v-for="n in 3" :key="n" class="h-24 animate-pulse rounded-2xl bg-slate-200/70 dark:bg-slate-800/70" />
    </div>

    <div
      v-else-if="items.length === 0"
      class="rounded-2xl border border-slate-200 bg-white p-10 text-center dark:border-slate-800 dark:bg-slate-900"
    >
      <p class="text-sm text-slate-500 dark:text-slate-400">还没有下载任务。</p>
      <RouterLink
        to="/"
        class="mt-4 inline-flex items-center rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500"
      >
        去新番日历挑番
      </RouterLink>
    </div>

    <ul v-else class="space-y-3">
      <li
        v-for="task in items"
        :key="task.id"
        class="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900"
      >
        <div class="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
          <div class="min-w-0 flex-1 space-y-1.5">
            <div class="flex flex-wrap items-center gap-2">
              <span
                class="rounded-md px-2 py-0.5 text-[11px] font-medium"
                :class="(statusMeta[task.status] || statusMeta.pending).cls"
              >
                {{ (statusMeta[task.status] || statusMeta.pending).label }}
              </span>
              <span v-if="task.episode" class="text-xs font-medium text-slate-500 dark:text-slate-400">
                第 {{ task.episode }} 话
              </span>
              <RouterLink
                v-if="task.bangumi_id"
                :to="`/anime/${task.bangumi_id}`"
                class="text-xs text-indigo-600 hover:underline dark:text-indigo-400"
              >
                查看番剧
              </RouterLink>
            </div>
            <p class="break-all text-sm font-medium text-slate-900 dark:text-slate-100">
              {{ task.raw_title }}
            </p>
            <p
              v-if="task.organize_status === 'done' && task.organized_path"
              class="break-all text-xs text-teal-700 dark:text-teal-300"
            >
              已整理到：{{ task.organized_path }}
            </p>
            <p
              v-else-if="task.organize_status === 'failed'"
              class="break-all text-xs text-rose-600 dark:text-rose-400"
            >
              整理失败：{{ task.organize_error || '未知原因' }}（文件仍保留在原处）
            </p>
            <p
              v-else-if="task.status === 'completed' && task.organize_status === 'pending'"
              class="text-xs text-slate-500 dark:text-slate-400"
            >
              等待整理…
            </p>
          </div>

          <div class="flex shrink-0 flex-wrap items-center gap-1.5">
            <button
              v-if="task.status === 'completed' || task.status === 'organized'"
              type="button"
              :disabled="busyId === task.id"
              class="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 hover:bg-emerald-100 disabled:opacity-50 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
              @click="handlePlay(task)"
            >
              ▶ 播放
            </button>
            <button
              v-if="task.status === 'downloading'"
              type="button"
              :disabled="busyId === task.id"
              class="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
              @click="handlePause(task)"
            >
              暂停
            </button>
            <button
              v-else-if="task.status === 'paused'"
              type="button"
              :disabled="busyId === task.id"
              class="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300"
              @click="handleResume(task)"
            >
              继续
            </button>
            <button
              v-if="task.organize_status === 'failed' || (task.status === 'completed' && task.organize_status === 'pending')"
              type="button"
              :disabled="busyId === task.id"
              class="rounded-lg border border-teal-200 bg-teal-50 px-2.5 py-1 text-xs font-medium text-teal-700 hover:bg-teal-100 disabled:opacity-50 dark:border-teal-900/60 dark:bg-teal-950/60 dark:text-teal-300"
              @click="handleOrganize(task)"
            >
              {{ task.organize_status === 'failed' ? '重试整理' : '立即整理' }}
            </button>
            <button
              v-if="task.organize_status !== 'done'"
              type="button"
              :disabled="busyId === task.id"
              class="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              @click="handleDelete(task, false)"
            >
              删种(留文件)
            </button>
            <button
              type="button"
              :disabled="busyId === task.id"
              class="rounded-lg border border-rose-200 px-2.5 py-1 text-xs text-rose-600 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-900/60 dark:text-rose-400 dark:hover:bg-rose-950/40"
              @click="handleDelete(task, task.organize_status !== 'done')"
            >
              {{ task.organize_status === 'done' ? '删除历史记录' : '删种及下载文件' }}
            </button>
          </div>
        </div>

        <!-- 进度条与速度 -->
        <div class="mt-3 space-y-1.5">
          <div class="h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
            <div
              class="h-full rounded-full transition-all duration-500"
              :class="task.status === 'completed' || task.status === 'organized' ? 'bg-emerald-500' : 'bg-indigo-600'"
              :style="{ width: `${Math.min(100, Math.round((task.progress || 0) * 100))}%` }"
            />
          </div>
          <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
            <span>
              {{ Math.round((task.progress || 0) * 100) }}% · 大小 {{ formatBytes(task.size_bytes) }}
            </span>
            <span v-if="task.status === 'downloading'">
              ↓ {{ formatSpeed(task.dlspeed) }}
            </span>
          </div>
        </div>
      </li>
    </ul>
  </div>
</template>
