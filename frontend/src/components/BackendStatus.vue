<!-- 导航栏右侧的状态小圆点：绿=一切正常，黄=有提醒，红=有问题。点开看详细状态 -->
<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'

import { formatBytes, startStatusPolling, timeAgo, useStatus } from '../utils/status'

const { state, issues, overall, refreshStatus } = useStatus()
const open = ref(false)
const root = ref(null)

const labels = { ok: '运行正常', warn: '需要注意', error: '有问题', checking: '检查中' }

function onDocClick(event) {
  if (open.value && root.value && !root.value.contains(event.target)) open.value = false
}

onMounted(() => {
  startStatusPolling()
  document.addEventListener('click', onDocClick)
})
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))

function diskText(disk) {
  if (!disk || disk.free_bytes == null) return '未知'
  return `剩余 ${formatBytes(disk.free_bytes)} / 共 ${formatBytes(disk.total_bytes)}`
}
</script>

<template>
  <div ref="root" class="relative">
    <button
      type="button"
      class="flex items-center gap-2 rounded-md px-2 py-1 text-xs text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
      :title="`${labels[overall]}（点击查看详情）`"
      :aria-expanded="open"
      @click="open = !open"
    >
      <span
        class="size-2.5 rounded-full"
        :class="{
          'animate-pulse bg-slate-400': overall === 'checking',
          'bg-emerald-500': overall === 'ok',
          'bg-amber-500': overall === 'warn',
          'bg-rose-500': overall === 'error',
        }"
      />
      <span class="hidden sm:inline">{{ labels[overall] }}</span>
    </button>

    <div
      v-if="open"
      class="absolute right-0 top-full z-30 mt-2 w-80 max-w-[90vw] rounded-2xl border border-slate-200 bg-white p-4 text-sm shadow-xl dark:border-slate-700 dark:bg-slate-900"
    >
      <div class="flex items-center justify-between">
        <h3 class="font-bold text-slate-900 dark:text-slate-100">系统状态</h3>
        <button
          type="button"
          class="rounded-md px-2 py-0.5 text-xs text-indigo-600 hover:bg-indigo-50 disabled:opacity-50 dark:text-indigo-300 dark:hover:bg-indigo-950/60"
          :disabled="state.loading"
          @click="refreshStatus"
        >
          {{ state.loading ? '刷新中…' : '立即刷新' }}
        </button>
      </div>

      <p v-if="state.error" class="mt-3 text-rose-600 dark:text-rose-300">连不上 AniPlay 服务：{{ state.error }}</p>
      <dl v-else-if="state.data" class="mt-3 space-y-2.5">
        <div class="flex justify-between gap-3">
          <dt class="text-slate-500 dark:text-slate-400">下载器</dt>
          <dd :class="state.data.qbittorrent.ok ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-300'">
            {{ state.data.qbittorrent.ok ? state.data.qbittorrent.detail : '连不上' }}
          </dd>
        </div>
        <div class="flex justify-between gap-3">
          <dt class="text-slate-500 dark:text-slate-400">Jellyfin</dt>
          <dd
            :class="
              !state.data.jellyfin.configured
                ? 'text-slate-500 dark:text-slate-400'
                : state.data.jellyfin.ok
                  ? 'text-emerald-600 dark:text-emerald-400'
                  : 'text-rose-600 dark:text-rose-300'
            "
          >
            {{ !state.data.jellyfin.configured ? '未连接' : state.data.jellyfin.ok ? state.data.jellyfin.detail : '连不上' }}
          </dd>
        </div>
        <div class="flex justify-between gap-3">
          <dt class="text-slate-500 dark:text-slate-400">自动检查新集</dt>
          <dd class="text-slate-800 dark:text-slate-200">
            {{ state.data.scheduler_enabled ? `上次 ${timeAgo(state.data.last_poll_at)}` : '已关闭' }}
          </dd>
        </div>
        <div class="flex justify-between gap-3">
          <dt class="text-slate-500 dark:text-slate-400">追番 / 下载中</dt>
          <dd class="text-slate-800 dark:text-slate-200">
            {{ state.data.subscriptions }} 部 / {{ state.data.active_downloads }} 个
          </dd>
        </div>
        <div class="flex justify-between gap-3">
          <dt class="text-slate-500 dark:text-slate-400">磁盘</dt>
          <dd class="text-right text-slate-800 dark:text-slate-200">{{ diskText(state.data.media_disk) }}</dd>
        </div>
        <div class="flex justify-between gap-3">
          <dt class="text-slate-500 dark:text-slate-400">数据备份</dt>
          <dd class="text-slate-800 dark:text-slate-200">{{ timeAgo(state.data.last_backup_at) }}</dd>
        </div>
        <div class="flex justify-between gap-3 border-t border-slate-100 pt-2.5 text-xs dark:border-slate-800">
          <dt class="text-slate-400">版本</dt>
          <dd class="text-slate-400">v{{ state.data.version }}</dd>
        </div>
      </dl>
      <p v-else class="mt-3 text-slate-500">正在检查…</p>

      <p v-if="!state.error && !issues.length && state.data" class="mt-3 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300">
        一切正常，新集数会自动检查并下载。
      </p>

      <div class="mt-3 border-t border-slate-100 pt-2.5 dark:border-slate-800">
        <RouterLink
          to="/activity"
          class="flex items-center justify-between rounded-lg px-2 py-1.5 text-xs font-medium text-indigo-600 transition hover:bg-indigo-50 dark:text-indigo-400 dark:hover:bg-indigo-950/50"
          @click="open = false"
        >
          <span>查看活动记录</span>
          <span aria-hidden="true">→</span>
        </RouterLink>
      </div>
    </div>
  </div>
</template>
