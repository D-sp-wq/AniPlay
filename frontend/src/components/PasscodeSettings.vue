<!-- 设置页里的“访问口令”区块：修改口令、退出登录 -->
<script setup>
import { onMounted, ref } from 'vue'

import { changePasscode, getAuthStatus, setupPasscode } from '../api'
import { setAuthToken } from '../api/client'

const status = ref(null)
const current = ref('')
const next = ref('')
const confirmNext = ref('')
const saving = ref(false)
const message = ref('')
const error = ref('')

onMounted(async () => {
  try {
    status.value = await getAuthStatus()
  } catch {
    status.value = null
  }
})

async function submit() {
  message.value = ''
  error.value = ''
  const adding = Boolean(status.value?.open_mode) // 现在没有口令：这次是第一次设置
  if (next.value.length < 6) {
    error.value = '新口令至少需要 6 个字符'
    return
  }
  if (next.value !== confirmNext.value) {
    error.value = '两次输入的新口令不一致'
    return
  }
  saving.value = true
  try {
    const result = adding
      ? await setupPasscode(next.value)
      : await changePasscode(current.value, next.value)
    setAuthToken(result.token)
    current.value = ''
    next.value = ''
    confirmNext.value = ''
    if (adding) {
      window.location.reload()
      return
    }
    message.value = '口令已修改。其他浏览器需要用新口令重新登录。'
  } catch (err) {
    error.value = err.message
  } finally {
    saving.value = false
  }
}

function logout() {
  setAuthToken('')
  window.location.reload()
}
</script>

<template>
  <section
    class="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900 sm:p-6"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h2 class="text-base font-bold text-slate-900 dark:text-slate-100">访问口令</h2>
      <button
        v-if="status && !status.disabled && !status.open_mode"
        type="button"
        class="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
        @click="logout"
      >
        退出登录
      </button>
    </div>

    <p v-if="status?.open_mode" class="text-sm text-amber-700 dark:text-amber-400">
      现在没有口令保护：同一网络里的任何人打开页面都能用。想加口令，在下面设置一个。
    </p>
    <p v-if="status?.disabled && !status?.open_mode" class="text-sm text-amber-700 dark:text-amber-400">
      当前已关闭口令校验（ANIPLAY_AUTH_DISABLED），仅限开发使用。
    </p>
    <p v-else-if="status?.from_env" class="text-sm text-slate-500 dark:text-slate-400">
      口令由服务器的环境变量 ANIPLAY_PASSCODE 设置。如需修改，请改环境变量后重启后端。
    </p>
    <form v-else class="space-y-3" @submit.prevent="submit">
      <p class="text-sm text-slate-500 dark:text-slate-400">
        修改后，已登录的其他浏览器会被要求重新输入新口令。
      </p>
      <div class="grid gap-3" :class="status?.open_mode ? 'sm:grid-cols-2' : 'sm:grid-cols-3'">
        <input
          v-if="!status?.open_mode"
          v-model="current"
          type="password"
          autocomplete="current-password"
          placeholder="当前口令"
          class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
        />
        <input
          v-model="next"
          type="password"
          autocomplete="new-password"
          placeholder="新口令（至少 6 位）"
          class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
        />
        <input
          v-model="confirmNext"
          type="password"
          autocomplete="new-password"
          placeholder="再输入一次新口令"
          class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
        />
      </div>
      <p v-if="error" class="text-sm text-rose-600 dark:text-rose-400" role="alert">{{ error }}</p>
      <p v-if="message" class="text-sm text-emerald-600 dark:text-emerald-400">{{ message }}</p>
      <button
        type="submit"
        :disabled="saving || (!status?.open_mode && !current) || !next"
        class="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
      >
        {{ saving ? '保存中…' : status?.open_mode ? '设置口令' : '修改口令' }}
      </button>
    </form>
  </section>
</template>
