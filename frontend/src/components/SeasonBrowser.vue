<!-- 往季番剧列表：显示某一季开播的番，可换排序和类型，分页加载 -->
<script setup>
import { computed, ref, watch } from 'vue'

import { getSeason } from '../api'
import { peek, remember } from '../utils/memo'
import { seasonKey } from '../utils/seasons'
import AnimeCard from './AnimeCard.vue'

const props = defineProps({
  season: { type: Object, required: true },
})

const SORTS = [
  { key: 'heat', label: '按热度' },
  { key: 'score', label: '按评分' },
]
const KINDS = [
  { key: 'all', label: '全部' },
  { key: 'tv', label: 'TV' },
  { key: 'web', label: '网络' },
  { key: 'movie', label: '剧场版' },
]

const sort = ref('heat')
const kind = ref('all')
const items = ref([])
const total = ref(0)
const nextOffset = ref(0)
const stale = ref(false)
const loading = ref(false)
const loadingMore = ref(false)
const error = ref('')

const hasMore = computed(() => nextOffset.value < total.value)

// 每次重新加载加一；快速切换季度时，晚到的旧结果直接丢掉
let requestId = 0

function show(state) {
  items.value = state.items
  total.value = state.total
  nextOffset.value = state.nextOffset
  stale.value = state.stale
}

async function load({ append = false } = {}) {
  const id = ++requestId
  const memoKey = `season:${seasonKey(props.season)}:${kind.value}:${sort.value}`
  error.value = ''
  loadingMore.value = append
  loading.value = !append
  if (!append) {
    show({ items: [], total: 0, nextOffset: 0, stale: false })
    const cached = peek(memoKey)
    if (cached) {
      show(cached.value)
      loading.value = false
      return
    }
  }
  try {
    const offset = nextOffset.value
    const res = await getSeason({ ...props.season, sort: sort.value, kind: kind.value, offset })
    if (id !== requestId) return
    // 翻页之间排名可能变动，同一部番会重复出现，去掉重复的
    const seen = new Set(items.value.map((item) => item.id))
    const state = {
      items: [...items.value, ...res.items.filter((item) => !seen.has(item.id))],
      total: res.total,
      nextOffset: offset + res.limit,
      stale: stale.value || res.stale,
    }
    show(state)
    if (!state.stale) remember(memoKey, state)
  } catch (e) {
    if (id === requestId) error.value = e.message
  } finally {
    if (id === requestId) {
      loading.value = false
      loadingMore.value = false
    }
  }
}

watch([() => seasonKey(props.season), sort, kind], () => load(), { immediate: true })

const groupClass =
  'inline-flex shrink-0 rounded-lg border border-slate-200 bg-white p-0.5 dark:border-slate-800 dark:bg-slate-900'
function optionClass(active) {
  return active
    ? 'bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900'
    : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100'
}
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-2.5">
      <div :class="groupClass" role="group" aria-label="类型">
        <button
          v-for="option in KINDS"
          :key="option.key"
          type="button"
          :aria-pressed="kind === option.key"
          class="rounded-md px-2.5 py-1 text-xs font-medium transition"
          :class="optionClass(kind === option.key)"
          @click="kind = option.key"
        >
          {{ option.label }}
        </button>
      </div>
      <div :class="groupClass" role="group" aria-label="排序方式">
        <button
          v-for="option in SORTS"
          :key="option.key"
          type="button"
          :aria-pressed="sort === option.key"
          class="rounded-md px-2.5 py-1 text-xs font-medium transition"
          :class="optionClass(sort === option.key)"
          @click="sort = option.key"
        >
          {{ option.label }}
        </button>
      </div>
    </div>

    <p
      v-if="stale"
      class="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300"
    >
      Bangumi 暂时无法连接，当前显示本地缓存数据。
    </p>

    <div
      v-if="loading"
      class="grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 md:grid-cols-4 lg:grid-cols-5"
      aria-label="加载中"
    >
      <div
        v-for="n in 10"
        :key="n"
        class="overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"
      >
        <div class="aspect-[3/4] animate-pulse bg-slate-200 dark:bg-slate-800" />
        <div class="space-y-2 p-2.5">
          <div class="h-4 w-4/5 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
          <div class="h-3 w-1/2 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
        </div>
      </div>
    </div>

    <div
      v-else-if="error && items.length === 0"
      class="rounded-xl border border-rose-200 bg-white p-8 text-center dark:border-rose-900/60 dark:bg-slate-900"
    >
      <p class="text-sm font-medium text-rose-600 dark:text-rose-400">{{ error }}</p>
      <button
        type="button"
        class="mt-4 inline-flex items-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500"
        @click="load()"
      >
        重试
      </button>
    </div>

    <div
      v-else-if="items.length === 0"
      class="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400"
    >
      这一季没有找到这类番剧。
    </div>

    <template v-else>
      <div class="grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 md:grid-cols-4 lg:grid-cols-5">
        <AnimeCard v-for="anime in items" :key="anime.id" :anime="anime" show-collected />
      </div>

      <p v-if="error" class="text-center text-xs text-rose-600 dark:text-rose-400">{{ error }}</p>

      <div v-if="hasMore" class="flex justify-center pt-2">
        <button
          type="button"
          :disabled="loadingMore"
          class="rounded-lg border border-slate-200 bg-white px-5 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          @click="load({ append: true })"
        >
          {{ loadingMore ? '加载中…' : `加载更多（已显示 ${items.length} / ${total}）` }}
        </button>
      </div>
    </template>
  </div>
</template>
