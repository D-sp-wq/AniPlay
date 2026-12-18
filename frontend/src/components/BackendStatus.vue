<!-- 导航栏右侧的小圆点：显示能否连上后端。绿色=正常，红色=连不上 -->
<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'

import { getHealth } from '../api'

const state = ref('checking') // checking / ok / error
const message = ref('正在检查后端…')

async function check() {
  state.value = 'checking'
  message.value = '正在检查后端…'
  try {
    const health = await getHealth()
    state.value = 'ok'
    message.value = `后端正常（v${health.version}）`
  } catch (error) {
    state.value = 'error'
    message.value = error.message
  }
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
  <button
    type="button"
    class="flex items-center gap-2 rounded-md px-2 py-1 text-xs text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
    :title="`${message}（点击重新检查）`"
    @click="check"
  >
    <span
      class="size-2.5 rounded-full"
      :class="{
        'animate-pulse bg-slate-400': state === 'checking',
        'bg-emerald-500': state === 'ok',
        'bg-rose-500': state === 'error',
      }"
    />
    <span class="hidden sm:inline">{{ state === 'ok' ? '已连接' : state === 'error' ? '未连接' : '检查中' }}</span>
  </button>
</template>
