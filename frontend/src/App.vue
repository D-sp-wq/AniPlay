<!-- 整体布局：顶部导航栏 + 下方页面内容（由路由决定显示哪个页面） -->
<script setup>
import BackendStatus from './components/BackendStatus.vue'

// 导航栏上的链接。新增页面后在这里加一项
const navLinks = [
  { to: '/', label: '新番日历' },
  { to: '/search', label: '搜索' },
  { to: '/settings', label: '设置' },
]
</script>

<template>
  <div class="min-h-dvh bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
    <header
      class="sticky top-0 z-10 border-b border-slate-200 bg-white/80 backdrop-blur dark:border-slate-800 dark:bg-slate-900/80"
    >
      <div class="mx-auto flex h-14 max-w-6xl items-center gap-6 px-4">
        <RouterLink to="/" class="flex items-center gap-2 text-lg font-bold">
          <img src="/favicon.svg" alt="" class="size-7" />
          AniPlay
        </RouterLink>

        <nav class="flex gap-1">
          <RouterLink
            v-for="link in navLinks"
            :key="link.to"
            :to="link.to"
            class="rounded-md px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            exact-active-class="bg-slate-100 font-medium text-slate-900 dark:bg-slate-800 dark:text-white"
          >
            {{ link.label }}
          </RouterLink>
        </nav>

        <BackendStatus class="ml-auto" />
      </div>
    </header>

    <main class="mx-auto max-w-6xl px-4 py-6">
      <RouterView />
    </main>
  </div>
</template>
