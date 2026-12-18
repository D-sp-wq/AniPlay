<!-- 访问口令弹窗：第一次使用时设置口令，之后每个浏览器只需登录一次 -->
<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import { getAuthStatus, loginWithPasscode, setupPasscode, skipPasscode } from '../api'
import { setAuthToken } from '../api/client'

const open = ref(false)
const mode = ref('login') // login = 输入口令；setup = 第一次设置口令
const passcode = ref('')
const confirmPasscode = ref('')
const submitting = ref(false)
const error = ref('')

const isSetup = computed(() => mode.value === 'setup')

async function refreshStatus() {
  try {
    const status = await getAuthStatus()
    if (status.disabled || status.authenticated) {
      open.value = false
      return
    }
    mode.value = status.configured ? 'login' : 'setup'
    open.value = true
  } catch {
    // 连不上后端时由右上角的状态圆点提示，这里不弹口令窗口
  }
}

function showAgain() {
  // 窗口已经开着时（比如下载页每 5 秒轮询一次触发 401），不要清掉用户正在输入的内容
  if (open.value) return
  passcode.value = ''
  confirmPasscode.value = ''
  error.value = ''
  refreshStatus()
}

async function skip() {
  error.value = ''
  submitting.value = true
  try {
    await skipPasscode()
    open.value = false
    window.location.reload()
  } catch (err) {
    error.value = err.message
  } finally {
    submitting.value = false
  }
}

async function submit() {
  error.value = ''
  if (!passcode.value) {
    error.value = '请输入口令'
    return
  }
  if (isSetup.value) {
    if (passcode.value.length < 6) {
      error.value = '口令至少需要 6 个字符'
      return
    }
    if (passcode.value !== confirmPasscode.value) {
      error.value = '两次输入的口令不一致'
      return
    }
  }

  submitting.value = true
  try {
    const result = isSetup.value
      ? await setupPasscode(passcode.value)
      : await loginWithPasscode(passcode.value)
    setAuthToken(result.token)
    open.value = false
    passcode.value = ''
    confirmPasscode.value = ''
    // 重新加载页面，让所有页面用新令牌重新取数据
    window.location.reload()
  } catch (err) {
    error.value = err.message
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  refreshStatus()
  window.addEventListener('aniplay:auth-required', showAgain)
  window.addEventListener('aniplay:server-url-changed', showAgain)
})

onBeforeUnmount(() => {
  window.removeEventListener('aniplay:auth-required', showAgain)
  window.removeEventListener('aniplay:server-url-changed', showAgain)
})
</script>

<template>
  <div
    v-if="open"
    class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm"
    role="dialog"
    aria-modal="true"
    aria-labelledby="auth-title"
  >
    <form
      class="w-full max-w-sm space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900"
      @submit.prevent="submit"
    >
      <div>
        <h2 id="auth-title" class="text-lg font-bold text-slate-900 dark:text-slate-100">
          {{ isSetup ? '设置访问口令' : '输入访问口令' }}
        </h2>
        <p class="mt-1 text-sm text-slate-500 dark:text-slate-400">
          {{
            isSetup
              ? '第一次使用，请先设置一个口令。以后每个浏览器第一次打开时需要输入它。'
              : '这台服务受口令保护，输入后才能查看和操作下载。'
          }}
        </p>
      </div>

      <label class="block space-y-1">
        <span class="text-xs font-medium text-slate-600 dark:text-slate-300">口令</span>
        <input
          v-model="passcode"
          type="password"
          autocomplete="current-password"
          autofocus
          class="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
        />
      </label>

      <label v-if="isSetup" class="block space-y-1">
        <span class="text-xs font-medium text-slate-600 dark:text-slate-300">再输入一次</span>
        <input
          v-model="confirmPasscode"
          type="password"
          autocomplete="new-password"
          class="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
        />
      </label>

      <p v-if="error" class="text-sm text-rose-600 dark:text-rose-400" role="alert">{{ error }}</p>

      <button
        type="submit"
        :disabled="submitting"
        class="w-full rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
      >
        {{ submitting ? '请稍候…' : isSetup ? '保存并进入' : '登录' }}
      </button>

      <button
        v-if="isSetup"
        type="button"
        :disabled="submitting"
        class="w-full rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
        @click="skip"
      >
        不设口令，直接使用（只在家里用）
      </button>
      <p v-if="isSetup" class="-mt-2 text-xs text-slate-500 dark:text-slate-400">
        选这个就不会再要输入任何东西；以后想加口令，在「设置 → 访问口令」里加。
      </p>
    </form>
  </div>
</template>
