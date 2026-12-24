<!-- 桌面端提示条：当前选中的服务器档案连不上时，提示一键切回「本机一体」 -->
<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'

import { getHealth } from '../api'
import { isDesktopApp } from '../api/client'
import { getActiveProfileId, getProfiles, setActiveProfile } from '../utils/profiles'

const show = ref(false)
const profileName = ref('')
const localReachable = ref(false)

async function check() {
  show.value = false
  // 已在桌面端 config.json 指定远程服务时（直连模式），本机后端不会启动，不由本条处理
  if (!isDesktopApp() || window.aniplayDesktop?.configured) return
  const activeId = getActiveProfileId()
  if (activeId === 'local') return

  try {
    await getHealth()
    return // 当前档案能连上，不用提示
  } catch {
    // 连不上，继续看本机后端是否可用
  }

  const local = getProfiles().find((p) => p.id === 'local')
  localReachable.value = false
  try {
    await getHealth({ baseUrl: local?.url || 'http://127.0.0.1:8000' })
    localReachable.value = true
  } catch {
    // 本机后端也连不上，只提示当前档案有问题
  }
  profileName.value = getProfiles().find((p) => p.id === activeId)?.name || '当前服务器'
  show.value = true
}

function switchToLocal() {
  setActiveProfile('local') // 内部会触发 aniplay:server-url-changed，页面会自动刷新连接状态
  show.value = false
}

onMounted(() => {
  check()
  window.addEventListener('aniplay:server-url-changed', check)
})

onBeforeUnmount(() => {
  window.removeEventListener('aniplay:server-url-changed', check)
})
</script>

<template>
  <div
    v-if="show"
    class="border-b border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/60 dark:text-amber-200"
  >
    <div class="mx-auto flex max-w-6xl flex-wrap items-center gap-x-3 gap-y-1">
      <span>连不上「{{ profileName }}」。请检查它的地址，或者先回到本机。</span>
      <button
        v-if="localReachable"
        type="button"
        class="rounded-md bg-amber-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-amber-700"
        @click="switchToLocal"
      >
        切回本机一体
      </button>
      <span v-else class="text-xs">本机后端也没有启动，请重启应用。</span>
      <button
        type="button"
        class="ml-auto text-xs underline"
        @click="show = false"
      >
        忽略
      </button>
    </div>
  </div>
</template>
