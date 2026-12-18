<!-- 活动页：按时间倒序展示下载、整理和自动追番的最近动态，支持筛选与分页加载 -->
<script setup>
import { computed, onMounted, ref } from 'vue'

import { getEvents } from '../api'
import { timeAgo } from '../utils/status'

const PAGE_SIZE = 30

const activeLevel = ref('') // '' | 'error' | 'warn'
const items = ref([])
const loading = ref(true)
const loadingMore = ref(false)
const error = ref('')
const loadMoreError = ref('')
const hasMore = ref(false)

const filterTabs = [
  { value: '', label: '全部' },
  { value: 'error', label: '出错' },
  { value: 'warn', label: '需要注意' },
]

// 递增请求序号，防止快速切换筛选时旧请求覆盖新结果
let requestSeq = 0

async function fetchEvents() {
  const seq = ++requestSeq
  loading.value = true
  error.value = ''
  loadMoreError.value = ''
  try {
    const res = await getEvents({
      limit: PAGE_SIZE,
      level: activeLevel.value || undefined,
    })
    if (seq !== requestSeq) return
    const list = res.items || []
    items.value = list
    hasMore.value = list.length === PAGE_SIZE
  } catch (e) {
    if (seq === requestSeq) error.value = e.message || '加载失败'
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

async function loadMore() {
  if (loadingMore.value || !hasMore.value || !items.value.length) return
  const seq = requestSeq
  const beforeId = items.value[items.value.length - 1].id
  loadingMore.value = true
  loadMoreError.value = ''
  try {
    const res = await getEvents({
      limit: PAGE_SIZE,
      level: activeLevel.value || undefined,
      beforeId,
    })
    if (seq !== requestSeq) return
    const next = res.items || []
    const existingIds = new Set(items.value.map((i) => i.id))
    for (const entry of next) {
      if (!existingIds.has(entry.id)) {
        items.value.push(entry)
      }
    }
    hasMore.value = next.length === PAGE_SIZE
  } catch (e) {
    if (seq === requestSeq) loadMoreError.value = e.message || '加载更多失败'
  } finally {
    if (seq === requestSeq) loadingMore.value = false
  }
}

function selectLevel(level) {
  if (activeLevel.value === level && !error.value) return
  activeLevel.value = level
  items.value = []
  hasMore.value = false
  fetchEvents()
}

function formatFullTime(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString('zh-CN')
}

const infoKindMeta = {
  download: {
    label: '下载',
    icon: '↓',
    badgeCls: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300',
    iconCls: 'bg-indigo-50 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-300',
  },
  organize: {
    label: '整理',
    icon: '✓',
    badgeCls: 'bg-teal-100 text-teal-700 dark:bg-teal-950/70 dark:text-teal-300',
    iconCls: 'bg-teal-50 text-teal-600 dark:bg-teal-950/60 dark:text-teal-300',
  },
  poll: {
    label: '追番检查',
    icon: '↻',
    badgeCls: 'bg-violet-100 text-violet-700 dark:bg-violet-950/70 dark:text-violet-300',
    iconCls: 'bg-violet-50 text-violet-600 dark:bg-violet-950/60 dark:text-violet-300',
  },
}

const defaultInfoMeta = {
  label: '动态',
  icon: '•',
  badgeCls: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
  iconCls: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
}

function itemMeta(item) {
  if (item.level === 'error') {
    return {
      label: '出错',
      icon: '!',
      badgeCls: 'bg-rose-100 text-rose-700 dark:bg-rose-950/70 dark:text-rose-300',
      iconCls: 'bg-rose-50 text-rose-600 dark:bg-rose-950/60 dark:text-rose-300',
    }
  }
  if (item.level === 'warn') {
    return {
      label: '需要注意',
      icon: '!',
      badgeCls: 'bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300',
      iconCls: 'bg-amber-50 text-amber-600 dark:bg-amber-950/60 dark:text-amber-300',
    }
  }
  return infoKindMeta[item.kind] || defaultInfoMeta
}

const emptyText = computed(() =>
  activeLevel.value === '' ? '暂无活动记录' : '暂时没有出错或需要注意的记录',
)

onMounted(fetchEvents)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-xl font-bold tracking-tight">活动</h1>
        <p class="mt-1 text-xs text-slate-500 dark:text-slate-400">
          下载、整理和自动追番的最近动态
        </p>
      </div>

      <button
        type="button"
        :disabled="loading"
        class="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
        @click="fetchEvents"
      >
        {{ loading ? '刷新中…' : '刷新' }}
      </button>
    </div>

    <!-- 筛选栏 -->
    <div class="flex flex-wrap items-center gap-1.5">
      <button
        v-for="tab in filterTabs"
        :key="tab.value"
        type="button"
        class="rounded-lg px-3 py-1.5 text-xs font-medium transition"
        :class="
          activeLevel === tab.value
            ? 'bg-indigo-600 text-white shadow-xs dark:bg-indigo-500'
            : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800'
        "
        @click="selectLevel(tab.value)"
      >
        {{ tab.label }}
      </button>
    </div>

    <!-- 首次加载骨架屏 -->
    <div v-if="loading && !items.length" class="space-y-3">
      <div
        v-for="n in 4"
        :key="n"
        class="animate-pulse rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
      >
        <div class="flex items-start gap-3">
          <div class="size-8 shrink-0 rounded-full bg-slate-200 dark:bg-slate-800" />
          <div class="flex-1 space-y-2">
            <div class="h-3.5 w-24 rounded bg-slate-200 dark:bg-slate-800" />
            <div class="h-4 w-3/4 rounded bg-slate-200 dark:bg-slate-800" />
          </div>
        </div>
      </div>
    </div>

    <!-- 错误提示 -->
    <div
      v-else-if="error && !items.length"
      class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
    >
      <span>加载活动记录失败：{{ error }}</span>
      <button
        type="button"
        class="rounded-lg border border-rose-300 bg-white px-3 py-1 text-xs font-medium text-rose-700 hover:bg-rose-100 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-200 dark:hover:bg-rose-900"
        @click="fetchEvents"
      >
        重试
      </button>
    </div>

    <!-- 空状态 -->
    <div
      v-else-if="!items.length"
      class="rounded-2xl border border-dashed border-slate-200 py-14 text-center text-sm text-slate-500 dark:border-slate-800 dark:text-slate-400"
    >
      {{ emptyText }}
    </div>

    <!-- 活动列表 -->
    <template v-else>
      <div
        v-if="error"
        class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
      >
        <span>刷新失败：{{ error }}</span>
        <button
          type="button"
          class="rounded-md border border-rose-300 bg-white px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-100 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-200"
          @click="fetchEvents"
        >
          重试
        </button>
      </div>

      <ul class="space-y-2.5">
        <li
          v-for="item in items"
          :key="item.id"
          class="rounded-xl border border-slate-200 bg-white p-4 transition hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-slate-700"
          :class="{
            'border-rose-200/80 dark:border-rose-900/60': item.level === 'error',
            'border-amber-200/80 dark:border-amber-900/60': item.level === 'warn',
          }"
        >
          <div class="flex items-start gap-3">
            <span
              class="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-bold"
              :class="itemMeta(item).iconCls"
              aria-hidden="true"
            >
              {{ itemMeta(item).icon }}
            </span>

            <div class="min-w-0 flex-1 space-y-1.5">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span
                  class="rounded-full px-2 py-0.5 text-[11px] font-medium"
                  :class="itemMeta(item).badgeCls"
                >
                  {{ itemMeta(item).label }}
                </span>

                <time
                  v-if="item.created_at"
                  :datetime="item.created_at"
                  :title="formatFullTime(item.created_at)"
                  class="text-xs text-slate-400 dark:text-slate-500"
                >
                  {{ timeAgo(item.created_at) }}
                </time>
              </div>

              <p class="break-words text-sm text-slate-800 dark:text-slate-100">
                {{ item.message }}
              </p>

              <div
                v-if="item.task_id || item.bangumi_id || item.subscription_id"
                class="flex flex-wrap items-center gap-3 pt-0.5"
              >
                <RouterLink
                  v-if="item.task_id"
                  to="/downloads"
                  class="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                >
                  去下载页 →
                </RouterLink>
                <RouterLink
                  v-if="item.bangumi_id"
                  :to="`/anime/${item.bangumi_id}`"
                  class="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                >
                  查看番剧 →
                </RouterLink>
                <RouterLink
                  v-if="!item.task_id && !item.bangumi_id && item.subscription_id"
                  to="/subscriptions"
                  class="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                >
                  去追番页 →
                </RouterLink>
              </div>
            </div>
          </div>
        </li>
      </ul>

      <!-- 加载更多 / 底部提示 -->
      <div class="flex flex-col items-center gap-2 pt-2">
        <p v-if="loadMoreError" class="text-xs text-rose-600 dark:text-rose-400">
          {{ loadMoreError }}
        </p>
        <button
          v-if="hasMore"
          type="button"
          :disabled="loadingMore"
          class="w-full rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50 sm:w-auto sm:min-w-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          @click="loadMore"
        >
          {{ loadingMore ? '加载中…' : '加载更多' }}
        </button>
        <p v-else class="text-xs text-slate-400 dark:text-slate-500">
          已显示全部记录
        </p>
      </div>
    </template>
  </div>
</template>
