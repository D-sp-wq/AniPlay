<!-- 整体布局：顶部导航栏（品牌、页面导航、快捷搜索、主题切换、后端状态） + 页面内容 -->
<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { isDesktopApp } from './api/client'
import AuthModal from './components/AuthModal.vue'
import BackendStatus from './components/BackendStatus.vue'
import OnboardingModal from './components/OnboardingModal.vue'
import StatusBanner from './components/StatusBanner.vue'
import { isOnboarded } from './utils/profiles'
import { getTheme, setTheme } from './utils/theme'

const router = useRouter()
const quickQuery = ref('')
const theme = ref(getTheme())
const showOnboarding = ref(false)

function openOnboarding() {
  showOnboarding.value = true
}

onMounted(() => {
  if (!isOnboarded() && isDesktopApp()) {
    showOnboarding.value = true
  }
  window.addEventListener('aniplay:open-onboarding', openOnboarding)
})

onBeforeUnmount(() => {
  window.removeEventListener('aniplay:open-onboarding', openOnboarding)
})

const navLinks = [
  { to: '/', label: '新番日历' },
  { to: '/search', label: '搜索' },
  { to: '/subscriptions', label: '追番' },
  { to: '/downloads', label: '下载' },
  { to: '/settings', label: '设置' },
]

function submitQuickSearch() {
  const q = quickQuery.value.trim()
  if (!q) return
  router.push({ path: '/search', query: { q } })
  quickQuery.value = ''
}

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
      <div class="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4">
        <RouterLink to="/" class="flex shrink-0 items-center gap-2 text-lg font-bold tracking-tight">
          <img src="/favicon.svg" alt="" class="size-7" />
          <span class="bg-linear-to-r from-indigo-600 to-violet-600 bg-clip-text text-transparent dark:from-indigo-400 dark:to-violet-400">
            AniPlay
          </span>
        </RouterLink>

        <nav class="flex items-center gap-0.5 overflow-x-auto sm:gap-1">
          <RouterLink
            v-for="link in navLinks"
            :key="link.to"
            :to="link.to"
            class="shrink-0 rounded-lg px-2.5 py-1.5 text-sm text-slate-600 transition hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 sm:px-3"
            exact-active-class="bg-indigo-50 font-semibold text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300"
          >
            {{ link.label }}
          </RouterLink>
        </nav>

        <form class="ml-auto hidden md:block" @submit.prevent="submitQuickSearch">
          <input
            v-model="quickQuery"
            type="search"
            placeholder="快速搜番…"
            class="w-44 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:w-56 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
          />
        </form>

        <div class="ml-auto flex shrink-0 items-center gap-1 md:ml-0">
          <button
            type="button"
            :title="`外观：${themeLabels[theme]}（点击切换）`"
            class="flex size-8 items-center justify-center rounded-lg text-sm text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            @click="cycleTheme"
          >
            {{ themeIcons[theme] }}
          </button>
          <BackendStatus />
        </div>
      </div>
    </header>

    <StatusBanner />

    <main class="mx-auto max-w-6xl px-4 py-6">
      <RouterView />
    </main>

    <AuthModal />
    <OnboardingModal :open="showOnboarding" @close="showOnboarding = false" />
  </div>
</template>
