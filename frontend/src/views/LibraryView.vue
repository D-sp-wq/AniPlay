<!-- 我的库海报墙：汇总正在追番与已下载的番剧，支持状态筛选、库内搜索、排序与一键检查新集 -->
<script setup>
// 名字给 App.vue 里的 KeepAlive 用（离开后保留页面）；打包后不会自动带上文件名，所以要写明
defineOptions({ name: 'LibraryView' })

import { computed, onActivated, onMounted, ref } from 'vue'

import { checkAllSubscriptions, getLibrary } from '../api'
import { peek, remember } from '../utils/memo'

const LIBRARY_MEMO = 'library'

const items = ref([])
const loading = ref(true)
const error = ref('')
const checkingAll = ref(false)
const checkMessage = ref('')
const checkError = ref('')

const activeFilter = ref('all') // 'all' | 'subscribed' | 'downloaded' | 'attention'
const searchQuery = ref('')
const sortBy = ref('recent') // 'recent' | 'downloaded' | 'title'
const failedCovers = ref({})

// quiet：界面上已有内容时在后台悄悄刷新，不显示转圈，失败也不清空现有内容
async function loadLibrary({ quiet = false } = {}) {
  if (!quiet) {
    loading.value = true
    error.value = ''
  }
  try {
    const res = await getLibrary()
    items.value = remember(LIBRARY_MEMO, Array.isArray(res?.items) ? res.items : [])
    error.value = ''
  } catch (e) {
    if (!quiet) error.value = e?.message || '加载我的库失败'
  } finally {
    loading.value = false
  }
}

async function handleCheckAll() {
  if (checkingAll.value) return
  checkingAll.value = true
  checkMessage.value = ''
  checkError.value = ''
  try {
    const res = await checkAllSubscriptions()
    const checked = res?.checked ?? 0
    const downloaded = res?.downloaded ?? 0
    const errors = res?.errors ?? 0
    checkMessage.value = `已检查 ${checked} 部追番，新增下载 ${downloaded} 集${errors > 0 ? `，${errors} 部检查出错` : ''}`
    await loadLibrary()
  } catch (e) {
    checkError.value = e?.message || '检查新集失败'
  } finally {
    checkingAll.value = false
  }
}

onMounted(() => {
  // 这次打开网页后看过我的库，就先显示上次的内容，再悄悄刷新
  const cached = peek(LIBRARY_MEMO)
  if (cached) {
    items.value = cached.value
    loading.value = false
    loadLibrary({ quiet: true })
  } else {
    loadLibrary()
  }
})

// 从别的页面返回时（页面是保留着的），下载进度可能变了，悄悄刷新一下
let firstActivation = true
onActivated(() => {
  if (firstActivation) {
    firstActivation = false
    return
  }
  loadLibrary({ quiet: true })
})

const totalCount = computed(() => items.value.length)
const subscribingCount = computed(() => items.value.filter((item) => item.subscribed && item.enabled).length)
const totalDownloadedEpisodes = computed(() =>
  items.value.reduce((sum, item) => sum + (Number(item.downloaded_count) || 0), 0),
)

const filterTabs = computed(() => [
  { key: 'all', label: '全部', count: items.value.length },
  { key: 'subscribed', label: '追番中', count: items.value.filter((i) => i.subscribed).length },
  {
    key: 'downloaded',
    label: '已下载',
    count: items.value.filter((i) => (Number(i.downloaded_count) || 0) > 0).length,
  },
  {
    key: 'attention',
    label: '需处理',
    count: items.value.filter((i) => Boolean(i.needs_attention) || i.last_check_status === 'error').length,
  },
])

function isNeedsAttention(item) {
  return Boolean(item.needs_attention) || item.last_check_status === 'error'
}

function statusBadge(item) {
  if (item.subscribed) {
    return item.enabled
      ? {
          text: '追番中',
          classes: 'bg-indigo-600/90 text-white',
        }
      : {
          text: '已暂停',
          classes: 'bg-slate-700/85 text-slate-200',
        }
  }
  return {
    text: '已下载',
    classes: 'bg-emerald-600/90 text-white',
  }
}

function progressPercent(item) {
  const downloaded = Number(item.downloaded_count) || 0
  const total = Number(item.total_episodes) || 0
  if (total > 0) {
    return Math.min(100, Math.round((downloaded / total) * 100))
  }
  return downloaded > 0 ? 100 : 0
}

function episodeText(item) {
  const downloaded = Number(item.downloaded_count) || 0
  const downloading = Number(item.downloading_count) || 0
  const total = Number(item.total_episodes) || 0
  const base = total > 0 ? `已入库 ${downloaded} / ${total} 集` : `已入库 ${downloaded} 集`
  return downloading > 0 ? `${base} · ${downloading} 下载中` : base
}

function detailLink(item) {
  return {
    path: `/anime/${item.bangumi_id}`,
    state: {
      anime: {
        id: item.bangumi_id,
        title: item.title,
        cover: item.cover || '',
      },
    },
  }
}

function parseTimestamp(iso) {
  if (!iso) return 0
  const ts = new Date(iso).getTime()
  return Number.isNaN(ts) ? 0 : ts
}

const visibleItems = computed(() => {
  let list = items.value

  if (activeFilter.value === 'subscribed') {
    list = list.filter((item) => item.subscribed)
  } else if (activeFilter.value === 'downloaded') {
    list = list.filter((item) => (Number(item.downloaded_count) || 0) > 0)
  } else if (activeFilter.value === 'attention') {
    list = list.filter((item) => isNeedsAttention(item))
  }

  const keyword = searchQuery.value.trim().toLowerCase()
  if (keyword) {
    list = list.filter((item) => (item.title || '').toLowerCase().includes(keyword))
  }

  return [...list].sort((a, b) => {
    if (sortBy.value === 'downloaded') {
      const diff = (Number(b.downloaded_count) || 0) - (Number(a.downloaded_count) || 0)
      if (diff !== 0) return diff
      return (a.title || '').localeCompare(b.title || '', 'zh-Hans-CN')
    }
    if (sortBy.value === 'title') {
      return (a.title || '').localeCompare(b.title || '', 'zh-Hans-CN')
    }
    const diff = parseTimestamp(b.latest_activity_at) - parseTimestamp(a.latest_activity_at)
    if (diff !== 0) return diff
    return (Number(b.bangumi_id) || 0) - (Number(a.bangumi_id) || 0)
  })
})

function resetFilters() {
  activeFilter.value = 'all'
  searchQuery.value = ''
}
</script>

<template>
  <div class="space-y-5">
    <!-- 顶部标题、统计与操作 -->
    <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-xl font-bold tracking-tight text-slate-900 dark:text-slate-100">我的库</h1>
        <p class="mt-1 text-xs text-slate-500 dark:text-slate-400">
          共 {{ totalCount }} 部 · 追番中 {{ subscribingCount }} 部 · 已入库 {{ totalDownloadedEpisodes }} 集
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          :disabled="checkingAll || loading"
          class="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white shadow-xs transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60 sm:text-sm"
          @click="handleCheckAll"
        >
          <span v-if="checkingAll" class="size-3.5 animate-spin rounded-full border-2 border-white/30 border-t-white" />
          {{ checkingAll ? '检查中…' : '立即检查新集' }}
        </button>

        <RouterLink
          to="/subscriptions"
          class="inline-flex items-center rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800 sm:text-sm"
        >
          规则管理
        </RouterLink>
      </div>
    </div>

    <!-- 检查新集结果提示 -->
    <div
      v-if="checkMessage"
      class="flex items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300"
    >
      <span>{{ checkMessage }}</span>
      <button type="button" class="shrink-0 opacity-70 hover:opacity-100" @click="checkMessage = ''">✕</button>
    </div>

    <div
      v-if="checkError"
      class="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
    >
      <span>{{ checkError }}</span>
      <button type="button" class="shrink-0 opacity-70 hover:opacity-100" @click="checkError = ''">✕</button>
    </div>

    <!-- 筛选条 -->
    <div
      class="flex flex-col gap-3 rounded-2xl border border-slate-200/80 bg-white p-3 dark:border-slate-800 dark:bg-slate-900 lg:flex-row lg:items-center lg:justify-between"
    >
      <div class="flex flex-wrap items-center gap-1.5">
        <button
          v-for="tab in filterTabs"
          :key="tab.key"
          type="button"
          class="inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition"
          :class="
            activeFilter === tab.key
              ? 'bg-indigo-600 text-white shadow-xs'
              : 'bg-slate-100 text-slate-600 hover:bg-slate-200/80 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700'
          "
          @click="activeFilter = tab.key"
        >
          <span>{{ tab.label }}</span>
          <span
            class="rounded-full px-1.5 py-0.2 text-[11px]"
            :class="
              activeFilter === tab.key
                ? 'bg-white/20 text-white'
                : 'bg-slate-200/80 text-slate-500 dark:bg-slate-700 dark:text-slate-400'
            "
          >
            {{ tab.count }}
          </span>
        </button>
      </div>

      <div class="flex flex-col gap-2 sm:flex-row sm:items-center">
        <div class="relative flex-1 sm:w-52">
          <input
            v-model="searchQuery"
            type="search"
            placeholder="库内搜番名…"
            class="w-full rounded-xl border border-slate-200 bg-slate-50 py-1.5 pr-3 pl-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900 sm:text-sm"
          />
        </div>

        <select
          v-model="sortBy"
          aria-label="排序方式"
          class="rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-700 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-200 sm:text-sm"
        >
          <option value="recent">最近动态</option>
          <option value="downloaded">已入库集数</option>
          <option value="title">名称排序</option>
        </select>
      </div>
    </div>

    <!-- 加载中骨架 -->
    <div v-if="loading" class="grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 md:grid-cols-4 lg:grid-cols-5">
      <div
        v-for="n in 10"
        :key="n"
        class="overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"
      >
        <div class="aspect-[3/4] w-full animate-pulse bg-slate-200 dark:bg-slate-800" />
        <div class="space-y-2 p-2.5">
          <div class="h-4 w-4/5 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
          <div class="h-2.5 w-1/2 animate-pulse rounded bg-slate-100 dark:bg-slate-800/70" />
        </div>
      </div>
    </div>

    <!-- 加载失败 -->
    <div
      v-else-if="error"
      class="rounded-2xl border border-rose-200 bg-rose-50 p-8 text-center text-sm text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
    >
      <p>{{ error }}</p>
      <button
        type="button"
        class="mt-3 rounded-xl bg-rose-600 px-4 py-2 text-xs font-medium text-white hover:bg-rose-500"
        @click="loadLibrary"
      >
        重新加载
      </button>
    </div>

    <!-- 库为空 -->
    <div
      v-else-if="!items.length"
      class="rounded-2xl border border-slate-200 bg-white p-10 text-center dark:border-slate-800 dark:bg-slate-900"
    >
      <p class="text-sm font-medium text-slate-700 dark:text-slate-200">你的番剧库还是空的</p>
      <p class="mt-1 text-xs text-slate-500 dark:text-slate-400">
        去新番日历挑几部喜欢的番剧点「追番」，或使用右上角搜索找番。
      </p>
      <RouterLink
        to="/"
        class="mt-4 inline-flex rounded-xl bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500"
      >
        去逛逛新番日历
      </RouterLink>
    </div>

    <!-- 筛选无匹配 -->
    <div
      v-else-if="!visibleItems.length"
      class="rounded-2xl border border-slate-200 bg-white p-10 text-center dark:border-slate-800 dark:bg-slate-900"
    >
      <p class="text-sm text-slate-600 dark:text-slate-300">当前筛选条件下没有匹配的番剧</p>
      <button
        type="button"
        class="mt-3 rounded-xl border border-slate-200 px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
        @click="resetFilters"
      >
        重置筛选
      </button>
    </div>

    <!-- 3:4 响应式海报墙 -->
    <div v-else class="grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 md:grid-cols-4 lg:grid-cols-5">
      <RouterLink
        v-for="item in visibleItems"
        :key="item.bangumi_id"
        :to="detailLink(item)"
        class="group flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white text-left shadow-xs transition hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-md focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:outline-none dark:border-slate-800 dark:bg-slate-900 dark:hover:border-slate-700"
      >
        <div class="relative aspect-[3/4] w-full overflow-hidden bg-slate-100 dark:bg-slate-800">
          <img
            v-if="item.cover && !failedCovers[item.bangumi_id]"
            :src="item.cover"
            :alt="item.title"
            loading="lazy"
            referrerpolicy="no-referrer"
            class="h-full w-full object-cover transition duration-300 group-hover:scale-105"
            @error="failedCovers[item.bangumi_id] = true"
          />
          <div
            v-else
            class="flex h-full w-full items-center justify-center px-3 text-center text-xs text-slate-400 dark:text-slate-500"
          >
            暂无封面
          </div>

          <!-- 左上角状态角标 -->
          <span
            class="absolute top-2 left-2 rounded-md px-1.5 py-0.5 text-[11px] font-medium backdrop-blur-xs"
            :class="statusBadge(item).classes"
          >
            {{ statusBadge(item).text }}
          </span>

          <!-- 右上角需处理红标 -->
          <span
            v-if="isNeedsAttention(item)"
            :title="item.last_check_message || '检查或下载出现问题，点击查看详情'"
            class="absolute top-2 right-2 rounded-md bg-rose-600/95 px-1.5 py-0.5 text-[11px] font-semibold text-white shadow-xs backdrop-blur-xs"
          >
            需处理
          </span>

          <!-- 海报底部进度条 -->
          <div class="absolute inset-x-0 bottom-0 h-1 bg-slate-900/35">
            <div
              class="h-full transition-all duration-300"
              :class="isNeedsAttention(item) ? 'bg-rose-500' : 'bg-indigo-500'"
              :style="{ width: `${progressPercent(item)}%` }"
            />
          </div>
        </div>

        <div class="flex flex-1 flex-col justify-between gap-1.5 p-2.5">
          <h2
            class="line-clamp-2 text-sm font-medium leading-snug text-slate-900 dark:text-slate-100"
            :title="item.title"
          >
            {{ item.title }}
          </h2>

          <div class="flex items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-slate-400">
            <span class="truncate">{{ episodeText(item) }}</span>
            <span v-if="item.season && item.season > 1" class="shrink-0 font-medium text-slate-400">
              S{{ item.season }}
            </span>
          </div>
        </div>
      </RouterLink>
    </div>
  </div>
</template>
