<!-- 首页（新番日历）。目前只是占位，1.5 会在这里做出完整的每周放送日历。 -->
<script setup>
import { onMounted, ref } from 'vue'

import { getCalendar } from '../api'

const loading = ref(true)
const error = ref('')
const total = ref(0)

onMounted(async () => {
  try {
    const calendar = await getCalendar()
    total.value = calendar.days.reduce((sum, day) => sum + day.items.length, 0)
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <section class="rounded-xl border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900">
    <h1 class="text-xl font-bold">新番日历</h1>
    <p class="mt-2 text-slate-600 dark:text-slate-400">前端骨架已就绪，每周放送日历页面正在开发中。</p>

    <p class="mt-4 text-sm">
      <span v-if="loading" class="text-slate-500">正在获取本季新番…</span>
      <span v-else-if="error" class="text-rose-600 dark:text-rose-400">{{ error }}</span>
      <span v-else class="text-emerald-600 dark:text-emerald-400">已从后端获取到本季 {{ total }} 部新番。</span>
    </p>
  </section>
</template>
