<!-- 番剧搜索页：调用后端 Bangumi 搜索接口，支持分页加载与点击进入详情页 -->
<script setup>
// 名字给 App.vue 里的 KeepAlive 用（离开后保留页面）；打包后不会自动带上文件名，所以要写明
defineOptions({ name: 'SearchView' })

import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { searchAnime } from '../api'
import AnimeCard from '../components/AnimeCard.vue'

const PAGE_SIZE = 20

const route = useRoute()
const router = useRouter()

const keywordInput = ref('')
const activeQuery = ref('')
const items = ref([])
const total = ref(0)
const loading = ref(false)
const loadingMore = ref(false)
const error = ref('')

async function runSearch(query, { append = false } = {}) {
  const trimmed = query.trim()
  activeQuery.value = trimmed
  if (!trimmed) {
    items.value = []
    total.value = 0
    error.value = ''
    return
  }

  if (append) {
    loadingMore.value = true
  } else {
    loading.value = true
    items.value = []
    total.value = 0
  }
  error.value = ''

  try {
    const offset = append ? items.value.length : 0
    const res = await searchAnime(trimmed, { limit: PAGE_SIZE, offset })
    items.value = append ? [...items.value, ...res.items] : res.items
    total.value = res.total
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
    loadingMore.value = false
  }
}

function submitSearch() {
  const trimmed = keywordInput.value.trim()
  if (!trimmed) return
  if (route.query.q === trimmed) {
    runSearch(trimmed)
  } else {
    router.push({ path: '/search', query: { q: trimmed } })
  }
}

watch(
  () => route.query.q,
  (q) => {
    // 搜索页离开后是保留着的，去别的页面时地址变了也不要清空搜索结果
    if (route.name !== 'search') return
    const query = typeof q === 'string' ? q : ''
    // 从详情页返回同一个搜索时，结果还在，不用重新搜
    if (query && query === activeQuery.value && items.value.length && !error.value) return
    keywordInput.value = query
    runSearch(query)
  },
  { immediate: true },
)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="text-xl font-bold tracking-tight">番剧搜索</h1>
      <span
        v-if="activeQuery && !loading && !error"
        class="text-xs text-slate-500 dark:text-slate-400"
      >
        共找到 {{ total }} 条结果
      </span>
    </div>

    <!-- 搜索框 -->
    <form class="flex gap-2.5" @submit.prevent="submitSearch">
      <div class="relative flex-1">
        <input
          v-model="keywordInput"
          type="text"
          placeholder="输入番剧中文名或日文原名，例如：芙莉莲、孤独摇滚…"
          class="w-full rounded-xl border border-slate-200 bg-white py-2.5 pr-9 pl-4 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 focus:outline-none dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100 dark:placeholder:text-slate-500"
        />
        <button
          v-if="keywordInput"
          type="button"
          aria-label="清空输入"
          class="absolute top-1/2 right-2.5 -translate-y-1/2 rounded p-1 text-xs text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
          @click="keywordInput = ''"
        >
          ✕
        </button>
      </div>
      <button
        type="submit"
        :disabled="loading || !keywordInput.trim()"
        class="shrink-0 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
      >
        {{ loading ? '搜索中…' : '搜索' }}
      </button>
    </form>

    <!-- 尚未输入关键词的引导 -->
    <div
      v-if="!activeQuery && !loading"
      class="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400"
    >
      输入番名关键词，从 Bangumi 搜索全部动画条目。
    </div>

    <!-- 首次加载骨架屏 -->
    <div
      v-else-if="loading"
      class="grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 md:grid-cols-4 lg:grid-cols-5"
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

    <!-- 搜索出错 -->
    <div
      v-else-if="error && items.length === 0"
      class="rounded-xl border border-rose-200 bg-white p-8 text-center dark:border-rose-900/60 dark:bg-slate-900"
    >
      <p class="text-sm font-medium text-rose-600 dark:text-rose-400">{{ error }}</p>
      <button
        type="button"
        class="mt-4 inline-flex items-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500"
        @click="runSearch(activeQuery)"
      >
        重试
      </button>
    </div>

    <!-- 无结果 -->
    <div
      v-else-if="items.length === 0"
      class="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400"
    >
      没有找到与「{{ activeQuery }}」相关的动画条目。
    </div>

    <!-- 搜索结果网格 -->
    <template v-else>
      <div class="grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 md:grid-cols-4 lg:grid-cols-5">
        <AnimeCard
          v-for="anime in items"
          :key="anime.id"
          :anime="anime"
        />
      </div>

      <div v-if="error" class="text-center text-xs text-rose-600 dark:text-rose-400">
        {{ error }}
      </div>

      <div v-if="items.length < total" class="flex justify-center pt-2">
        <button
          type="button"
          :disabled="loadingMore"
          class="rounded-lg border border-slate-200 bg-white px-5 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          @click="runSearch(activeQuery, { append: true })"
        >
          {{ loadingMore ? '加载中…' : `加载更多（已显示 ${items.length} / ${total}）` }}
        </button>
      </div>
    </template>
  </div>
</template>
