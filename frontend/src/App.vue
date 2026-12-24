<!-- 整体布局：精简顶部导航栏（品牌、我的库/下载、全局搜索弹窗、主题切换、设置、后端状态） + 页面内容 -->
<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import { isDesktopApp } from './api/client'
import AuthModal from './components/AuthModal.vue'
import BackendStatus from './components/BackendStatus.vue'
import LocalFallbackBanner from './components/LocalFallbackBanner.vue'
import OnboardingModal from './components/OnboardingModal.vue'
import SearchModal from './components/SearchModal.vue'
import StatusBanner from './components/StatusBanner.vue'
import { isOnboarded } from './utils/profiles'
import { useStatus } from './utils/status'
import { getTheme, setTheme } from './utils/theme'

// 要保留的页面（名字就是 views 里的文件名）
const KEEP_ALIVE_PAGES = ['HomeView', 'LibraryView', 'SearchView']

const { state } = useStatus()
const theme = ref(getTheme())
const showOnboarding = ref(false)
const showSearch = ref(false)

const needsAttentionCount = computed(() => Number(state.data?.needs_attention) || 0)
const activeDownloadsCount = computed(() => Number(state.data?.active_downloads) || 0)

function openOnboarding() {
  showOnboarding.value = true
}

function isEditableTarget(target) {
  if (!target) return false
  const tag = target.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable
}

function onGlobalKeydown(event) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    showSearch.value = true
    return
  }
  if (event.key === '/' && !event.metaKey && !event.ctrlKey && !event.altKey) {
    if (showSearch.value || isEditableTarget(event.target)) return
    event.preventDefault()
    showSearch.value = true
  }
}

onMounted(() => {
  if (!isOnboarded() && isDesktopApp()) {
    showOnboarding.value = true
  }
  window.addEventListener('aniplay:open-onboarding', openOnboarding)
  window.addEventListener('keydown', onGlobalKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('aniplay:open-onboarding', openOnboarding)
  window.removeEventListener('keydown', onGlobalKeydown)
})

function cycleTheme() {
  const order = ['system', 'light', 'dark']
  const next = order[(order.indexOf(theme.value) + 1) % order.length]
  theme.value = next
  setTheme(next)
}

const themeLabels = {
  system: '跟随系统',
  light: '浅色模式',
  dark: '深色模式',
}

const themeIcons = {
  system: '◐',
  light: '☀',
  dark: '☾',
}
</script>

<template>
  <div class="min-h-dvh bg-slate-50 text-slate-900 transition-colors dark:bg-slate-950 dark:text-slate-100">
    <header
      class="sticky top-0 z-20 border-b border-slate-200/80 bg-white/85 backdrop-blur-md dark:border-slate-800/80 dark:bg-slate-900/85"
    >
      <div class="mx-auto flex h-14 max-w-6xl items-center justify-between gap-2 px-4 sm:gap-4">
        <!-- 左上角品牌：直接跳新番日历 -->
        <RouterLink to="/" class="flex shrink-0 items-center gap-2 text-lg font-bold tracking-tight">
          <img src="/favicon.svg" alt="" class="size-7" />
          <span class="bg-linear-to-r from-indigo-600 to-violet-600 bg-clip-text text-transparent dark:from-indigo-400 dark:to-violet-400">
            AniPlay
          </span>
        </RouterLink>

        <!-- 中间主导航：只保留 我的库 与 下载 -->
        <nav class="flex items-center gap-1 sm:gap-1.5" aria-label="主导航">
          <RouterLink
            to="/library"
            class="shrink-0 rounded-lg px-3 py-1.5 text-sm text-slate-600 transition hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            active-class="bg-indigo-50 font-semibold text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300"
          >
            我的库
          </RouterLink>

          <RouterLink
            to="/downloads"
            class="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm text-slate-600 transition hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            active-class="bg-indigo-50 font-semibold text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300"
          >
            <span>下载</span>
            <span
              v-if="needsAttentionCount > 0"
              class="inline-flex min-w-4.5 items-center justify-center rounded-full bg-rose-500 px-1.5 py-0.2 text-[11px] font-semibold leading-tight text-white"
              :title="`${needsAttentionCount} 项需要处理`"
            >
              {{ needsAttentionCount }}
            </span>
            <span
              v-else-if="activeDownloadsCount > 0"
              class="inline-flex min-w-4.5 items-center justify-center rounded-full bg-indigo-600 px-1.5 py-0.2 text-[11px] font-semibold leading-tight text-white"
              :title="`${activeDownloadsCount} 个任务下载中`"
            >
              {{ activeDownloadsCount }}
            </span>
          </RouterLink>
        </nav>

        <!-- 右侧工具区 -->
        <div class="flex shrink-0 items-center gap-1">
          <button
            type="button"
            title="搜索番剧（⌘K 或 /）"
            aria-label="搜索番剧"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200/80 bg-slate-50/90 px-2 text-slate-500 transition hover:border-slate-300 hover:bg-slate-100 hover:text-slate-800 dark:border-slate-700/80 dark:bg-slate-800/70 dark:text-slate-400 dark:hover:border-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-200 sm:px-2.5"
            @click="showSearch = true"
          >
            <svg
              class="size-4 shrink-0"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              aria-hidden="true"
            >
              <circle cx="11" cy="11" r="7" />
              <path d="m20 20-3.5-3.5" stroke-linecap="round" />
            </svg>
            <kbd
              class="hidden rounded border border-slate-200 bg-white px-1 py-0.2 text-[10px] font-medium text-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-500 md:inline-block"
            >
              ⌘K
            </kbd>
          </button>

          <button
            type="button"
            :title="`外观：${themeLabels[theme]}（点击切换）`"
            :aria-label="`外观：${themeLabels[theme]}`"
            class="flex size-8 items-center justify-center rounded-lg text-sm text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            @click="cycleTheme"
          >
            {{ themeIcons[theme] }}
          </button>

          <RouterLink
            to="/settings"
            title="设置"
            aria-label="设置"
            class="flex size-8 items-center justify-center rounded-lg text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            active-class="bg-indigo-50 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300"
          >
            <svg
              class="size-4.5"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.9"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path
                d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"
              />
              <circle cx="12" cy="12" r="3" />
            </svg>
          </RouterLink>

          <BackendStatus />
        </div>
      </div>
    </header>

    <LocalFallbackBanner />
    <StatusBanner />

    <main class="mx-auto max-w-6xl px-4 py-6">
      <!-- 首页、我的库、搜索页离开后先保留着：返回时内容和滚动位置都在，不用重新加载 -->
      <RouterView v-slot="{ Component }">
        <KeepAlive :include="KEEP_ALIVE_PAGES">
          <component :is="Component" />
        </KeepAlive>
      </RouterView>
    </main>

    <SearchModal :open="showSearch" @close="showSearch = false" />
    <AuthModal />
    <OnboardingModal :open="showOnboarding" @close="showOnboarding = false" />
  </div>
</template>
