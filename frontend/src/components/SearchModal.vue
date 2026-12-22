<!-- Spotlight 全局搜番弹窗：支持 ⌘K / '/' 唤起、300ms 防抖、最近搜索记录与分页加载 -->
<script setup>
import { preferenceStore } from '../utils/storage.js'

import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { searchAnime } from '../api'

const RECENT_KEY = 'aniplay_recent_searches'
const MAX_RECENT = 8
const PAGE_SIZE = 20

const props = defineProps({
  open: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['close'])
const router = useRouter()

const inputRef = ref(null)
const query = ref('')
const activeQuery = ref('')
const items = ref([])
const total = ref(0)
const loading = ref(false)
const loadingMore = ref(false)
const error = ref('')
const failedCovers = ref({})
const recentSearches = ref(loadRecentSearches())

let debounceTimer = null
let requestSeq = 0

function loadRecentSearches() {
  try {
    const raw = preferenceStore.getItem(RECENT_KEY)
    const parsed = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed.filter((item) => typeof item === 'string' && item.trim()) : []
  } catch {
    return []
  }
}

function saveRecentSearch(term) {
  const clean = term.trim()
  if (!clean) return
  const next = [clean, ...recentSearches.value.filter((item) => item !== clean)].slice(0, MAX_RECENT)
  recentSearches.value = next
  try {
    preferenceStore.setItem(RECENT_KEY, JSON.stringify(next))
  } catch {
    // 忽略无痕模式或存储受限
  }
}

function clearRecentSearches() {
  recentSearches.value = []
  try {
    preferenceStore.removeItem(RECENT_KEY)
  } catch {
    // 忽略存储错误
  }
}

function closeModal() {
  emit('close')
}

function resetSearchState() {
  clearTimeout(debounceTimer)
  requestSeq += 1
  activeQuery.value = ''
  items.value = []
  total.value = 0
  loading.value = false
  loadingMore.value = false
  error.value = ''
}

async function runSearch(rawQuery, { append = false, recordRecent = false } = {}) {
  const trimmed = rawQuery.trim()
  if (!trimmed) {
    resetSearchState()
    return
  }

  const seq = ++requestSeq
  activeQuery.value = trimmed
  error.value = ''

  if (append) {
    loadingMore.value = true
  } else {
    loading.value = true
    items.value = []
    total.value = 0
    failedCovers.value = {}
  }

  try {
    const offset = append ? items.value.length : 0
    const res = await searchAnime(trimmed, { limit: PAGE_SIZE, offset })
    if (seq !== requestSeq) return
    const nextItems = Array.isArray(res?.items) ? res.items : []
    items.value = append ? [...items.value, ...nextItems] : nextItems
    total.value = Number(res?.total) || 0
    if (recordRecent) saveRecentSearch(trimmed)
  } catch (e) {
    if (seq !== requestSeq) return
    error.value = e?.message || '搜索失败，请稍后重试'
  } finally {
    if (seq === requestSeq) {
      loading.value = false
      loadingMore.value = false
    }
  }
}

function onInput() {
  clearTimeout(debounceTimer)
  const trimmed = query.value.trim()
  if (!trimmed) {
    resetSearchState()
    return
  }
  debounceTimer = setTimeout(() => {
    runSearch(trimmed)
  }, 300)
}

function submitImmediate() {
  clearTimeout(debounceTimer)
  const trimmed = query.value.trim()
  if (!trimmed) return
  runSearch(trimmed, { recordRecent: true })
}

function pickRecent(term) {
  query.value = term
  submitImmediate()
}

function openAnime(item) {
  const trimmed = query.value.trim()
  if (trimmed) saveRecentSearch(trimmed)
  closeModal()
  router.push({
    path: `/anime/${item.id}`,
    state: {
      anime: {
        id: item.id,
        title: item.title,
        name: item.name || '',
        cover: item.cover || '',
      },
    },
  })
}

function clearInput() {
  query.value = ''
  resetSearchState()
  nextTick(() => inputRef.value?.focus())
}

function onGlobalKeydown(event) {
  if (props.open && event.key === 'Escape') {
    event.preventDefault()
    closeModal()
  }
}

watch(
  () => props.open,
  async (isOpen) => {
    if (isOpen) {
      recentSearches.value = loadRecentSearches()
      window.addEventListener('keydown', onGlobalKeydown)
      await nextTick()
      inputRef.value?.focus()
      inputRef.value?.select()
    } else {
      window.removeEventListener('keydown', onGlobalKeydown)
      clearTimeout(debounceTimer)
    }
  },
)

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
  clearTimeout(debounceTimer)
})
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 z-50 flex items-start justify-center bg-slate-950/55 px-3 pt-12 pb-6 backdrop-blur-xs sm:px-4 sm:pt-20"
      role="dialog"
      aria-modal="true"
      aria-label="搜索番剧"
      @click.self="closeModal"
    >
      <div
        class="flex max-h-[82vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900"
      >
        <!-- 顶部输入栏 -->
        <form
          class="flex items-center gap-2.5 border-b border-slate-200/80 px-4 py-3 dark:border-slate-800"
          @submit.prevent="submitImmediate"
        >
          <svg
            class="size-5 shrink-0 text-slate-400 dark:text-slate-500"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            aria-hidden="true"
          >
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.5-3.5" stroke-linecap="round" />
          </svg>

          <input
            ref="inputRef"
            v-model="query"
            type="text"
            placeholder="搜索番剧中文名、日文原名…"
            class="min-w-0 flex-1 bg-transparent text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none sm:text-base dark:text-slate-100 dark:placeholder:text-slate-500"
            @input="onInput"
          />

          <button
            v-if="query"
            type="button"
            aria-label="清空搜索词"
            class="rounded-md px-1.5 py-0.5 text-xs text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            @click="clearInput"
          >
            清空
          </button>

          <button
            type="button"
            class="rounded-lg border border-slate-200 px-2 py-1 text-xs text-slate-500 transition hover:bg-slate-100 dark:border-slate-700 dark:text-slate-400 dark:hover:bg-slate-800"
            @click="closeModal"
          >
            Esc
          </button>
        </form>

        <!-- 内容区 -->
        <div class="flex-1 overflow-y-auto p-4">
          <!-- 空输入：最近搜索与快捷提示 -->
          <div v-if="!query.trim()" class="space-y-5">
            <div v-if="recentSearches.length" class="space-y-2.5">
              <div class="flex items-center justify-between">
                <span class="text-xs font-medium text-slate-500 dark:text-slate-400">最近搜索</span>
                <button
                  type="button"
                  class="text-xs text-slate-400 transition hover:text-slate-600 dark:hover:text-slate-300"
                  @click="clearRecentSearches"
                >
                  清除记录
                </button>
              </div>
              <div class="flex flex-wrap gap-2">
                <button
                  v-for="term in recentSearches"
                  :key="term"
                  type="button"
                  class="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-700 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:border-indigo-700 dark:hover:bg-indigo-950/60 dark:hover:text-indigo-300"
                  @click="pickRecent(term)"
                >
                  {{ term }}
                </button>
              </div>
            </div>

            <div
              class="rounded-xl border border-dashed border-slate-200 bg-slate-50/70 px-4 py-5 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-800/40 dark:text-slate-400"
            >
              <p class="font-medium text-slate-600 dark:text-slate-300">从 Bangumi 检索全部动画条目</p>
              <p class="mt-1.5">
                输入关键词自动搜索，按
                <kbd class="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[11px] dark:border-slate-600 dark:bg-slate-800">Enter</kbd>
                立即查找，按
                <kbd class="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[11px] dark:border-slate-600 dark:bg-slate-800">Esc</kbd>
                关闭窗口
              </p>
            </div>
          </div>

          <!-- 加载中 -->
          <div v-else-if="loading" class="space-y-3 py-4">
            <div
              v-for="n in 4"
              :key="n"
              class="flex items-center gap-3 rounded-xl border border-slate-100 p-2.5 dark:border-slate-800"
            >
              <div class="aspect-[3/4] w-12 shrink-0 animate-pulse rounded-lg bg-slate-200 dark:bg-slate-800" />
              <div class="flex-1 space-y-2">
                <div class="h-4 w-2/3 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
                <div class="h-3 w-1/3 animate-pulse rounded bg-slate-100 dark:bg-slate-800/70" />
              </div>
            </div>
          </div>

          <!-- 错误 -->
          <div
            v-else-if="error"
            class="rounded-xl border border-rose-200 bg-rose-50 px-4 py-6 text-center text-sm text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
          >
            <p>{{ error }}</p>
            <button
              type="button"
              class="mt-3 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500"
              @click="submitImmediate"
            >
              重试
            </button>
          </div>

          <!-- 无结果 -->
          <div
            v-else-if="activeQuery && !items.length"
            class="py-10 text-center text-sm text-slate-500 dark:text-slate-400"
          >
            没有找到与「{{ activeQuery }}」相关的番剧
          </div>

          <!-- 搜索结果列表 -->
          <div v-else class="space-y-2">
            <div class="mb-2 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
              <span>找到 {{ total }} 条结果</span>
              <span>点击条目进入详情</span>
            </div>

            <button
              v-for="item in items"
              :key="item.id"
              type="button"
              class="group flex w-full items-center gap-3.5 rounded-xl border border-slate-200/80 bg-white p-2.5 text-left transition hover:border-indigo-300 hover:bg-indigo-50/40 focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:outline-none dark:border-slate-800 dark:bg-slate-900 dark:hover:border-indigo-700 dark:hover:bg-indigo-950/30"
              @click="openAnime(item)"
            >
              <div class="aspect-[3/4] w-12 shrink-0 overflow-hidden rounded-lg bg-slate-100 dark:bg-slate-800">
                <img
                  v-if="item.cover && !failedCovers[item.id]"
                  :src="item.cover"
                  :alt="item.title"
                  loading="lazy"
                  referrerpolicy="no-referrer"
                  class="h-full w-full object-cover transition duration-200 group-hover:scale-105"
                  @error="failedCovers[item.id] = true"
                />
                <div
                  v-else
                  class="flex h-full w-full items-center justify-center px-1 text-center text-[10px] text-slate-400 dark:text-slate-500"
                >
                  无封面
                </div>
              </div>

              <div class="min-w-0 flex-1">
                <div class="truncate text-sm font-semibold text-slate-900 group-hover:text-indigo-700 dark:text-slate-100 dark:group-hover:text-indigo-300">
                  {{ item.title }}
                </div>
                <div
                  v-if="item.name && item.name !== item.title"
                  class="mt-0.5 truncate text-xs text-slate-500 dark:text-slate-400"
                >
                  {{ item.name }}
                </div>
                <div class="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                  <span
                    v-if="item.score != null"
                    class="inline-flex items-center rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-semibold text-amber-700 dark:bg-amber-950/50 dark:text-amber-300"
                  >
                    ★ {{ Number(item.score).toFixed(1) }}
                  </span>
                  <span v-if="item.air_date">开播 {{ item.air_date }}</span>
                  <span v-else>待定</span>
                </div>
              </div>

              <span class="shrink-0 text-xs text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-indigo-500">
                →
              </span>
            </button>

            <div v-if="items.length < total" class="pt-3 text-center">
              <button
                type="button"
                :disabled="loadingMore"
                class="rounded-xl border border-slate-200 bg-slate-50 px-4 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                @click="runSearch(activeQuery, { append: true })"
              >
                {{ loadingMore ? '加载中…' : `加载更多（已显示 ${items.length} / ${total}）` }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
