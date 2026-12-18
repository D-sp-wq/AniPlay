<!-- 顶栏下面的提醒条：一切正常时完全不显示，出问题时告诉你“什么坏了、有什么后果、去哪处理” -->
<script setup>
import { useStatus } from '../utils/status'

const { issues } = useStatus()
</script>

<template>
  <div v-if="issues.length" class="border-b border-slate-200/80 dark:border-slate-800/80" role="status">
    <ul class="mx-auto max-w-6xl space-y-px">
      <li
        v-for="item in issues"
        :key="item.id"
        class="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 text-sm"
        :class="
          item.level === 'error'
            ? 'bg-rose-50 text-rose-800 dark:bg-rose-950/50 dark:text-rose-200'
            : 'bg-amber-50 text-amber-900 dark:bg-amber-950/40 dark:text-amber-200'
        "
      >
        <span aria-hidden="true">{{ item.level === 'error' ? '⛔' : '⚠️' }}</span>
        <span class="min-w-0 flex-1">{{ item.text }}</span>
        <RouterLink
          v-if="item.to"
          :to="item.to"
          class="shrink-0 rounded-md px-2 py-0.5 text-xs font-semibold underline underline-offset-2 hover:bg-black/5 dark:hover:bg-white/10"
        >
          {{ item.action }}
        </RouterLink>
      </li>
    </ul>
  </div>
</template>
