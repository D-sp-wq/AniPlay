<!-- 设置页：配置后端服务器地址（桌面端默认连本机，也可切换为手机局域网或 Tailscale 地址） -->
<script setup>
import { computed, ref } from 'vue'

import { getHealth } from '../api'
import { getServerUrl, getStoredServerUrl, isDesktopApp, setServerUrl } from '../api/client'

const desktop = isDesktopApp()
const serverUrlInput = ref(getStoredServerUrl())

const testing = ref(false)
const testResult = ref(null) // { ok: boolean, message: string }
const savedNotice = ref(false)

const effectiveUrl = computed(() => {
  const input = serverUrlInput.value.trim().replace(/\/+$/, '')
  if (input) return input
  return desktop ? getServerUrl() : '当前网页同源地址'
})

const presets = [
  { label: '本机后端', url: 'http://127.0.0.1:8000' },
  { label: '手机局域网（示例）', url: 'http://192.168.1.100:8001' },
]

function applyPreset(url) {
  serverUrlInput.value = url
  testResult.value = null
  savedNotice.value = false
}

async function testConnection() {
  testing.value = true
  testResult.value = null
  savedNotice.value = false
  const target = serverUrlInput.value.trim().replace(/\/+$/, '')
  const baseUrl = target || (desktop ? getServerUrl() : '')
  try {
    const health = await getHealth({ baseUrl })
    testResult.value = {
      ok: true,
      message: `连接成功：AniPlay v${health.version}（数据库版本 ${health.schema_version}）`,
    }
  } catch (e) {
    testResult.value = {
      ok: false,
      message: e.message,
    }
  } finally {
    testing.value = false
  }
}

function saveSettings() {
  setServerUrl(serverUrlInput.value)
  savedNotice.value = true
  window.dispatchEvent(new Event('aniplay:server-url-changed'))
}
</script>

<template>
  <div class="mx-auto max-w-2xl space-y-5">
    <div>
      <h1 class="text-xl font-bold tracking-tight">设置</h1>
      <p class="mt-1 text-sm text-slate-500 dark:text-slate-400">
        配置桌面端或网页端连接的 AniPlay 后端服务器地址。
      </p>
    </div>

    <section
      class="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900 sm:p-6"
    >
      <div>
        <label
          for="server-url"
          class="block text-sm font-medium text-slate-800 dark:text-slate-200"
        >
          后端服务器地址
        </label>
        <input
          id="server-url"
          v-model="serverUrlInput"
          type="url"
          :placeholder="desktop ? '默认 http://127.0.0.1:8000' : '留空使用当前网页地址'"
          class="mt-2 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500"
          @input="savedNotice = false"
        />
        <p class="mt-1.5 text-xs text-slate-500 dark:text-slate-400">
          当前生效地址：<code class="rounded bg-slate-100 px-1.5 py-0.5 dark:bg-slate-800">{{ effectiveUrl }}</code>
        </p>
      </div>

      <!-- 快捷填充 -->
      <div class="flex flex-wrap items-center gap-2">
        <span class="text-xs text-slate-500 dark:text-slate-400">快捷填充：</span>
        <button
          v-for="preset in presets"
          :key="preset.url"
          type="button"
          class="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700 transition hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
          @click="applyPreset(preset.url)"
        >
          {{ preset.label }}
        </button>
        <button
          v-if="serverUrlInput"
          type="button"
          class="rounded-lg px-2 py-1 text-xs text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
          @click="applyPreset('')"
        >
          恢复默认
        </button>
      </div>

      <!-- 操作按钮 -->
      <div class="flex flex-wrap items-center gap-3 pt-1">
        <button
          type="button"
          :disabled="testing"
          class="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
          @click="testConnection"
        >
          {{ testing ? '测试中…' : '测试连接' }}
        </button>
        <button
          type="button"
          class="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500"
          @click="saveSettings"
        >
          保存设置
        </button>
        <span v-if="savedNotice" class="text-xs font-medium text-emerald-600 dark:text-emerald-400">
          ✓ 已保存
        </span>
      </div>

      <!-- 测试结果反馈 -->
      <div
        v-if="testResult"
        class="rounded-xl border px-3.5 py-2.5 text-xs"
        :class="
          testResult.ok
            ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300'
            : 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300'
        "
      >
        {{ testResult.message }}
      </div>
    </section>

    <section
      class="space-y-2 rounded-2xl border border-slate-200 bg-white/70 p-5 text-xs leading-relaxed text-slate-600 dark:border-slate-800 dark:bg-slate-900/70 dark:text-slate-400"
    >
      <h2 class="text-sm font-semibold text-slate-800 dark:text-slate-200">使用说明</h2>
      <p>
        • <strong>本机运行</strong>：在桌面端使用默认地址 <code class="rounded bg-slate-100 px-1 dark:bg-slate-800">http://127.0.0.1:8000</code> 时，软件会自动尝试启动本地后端（如有）。
      </p>
      <p>
        • <strong>连接手机服务器</strong>：在 homedroid 的部署设置里加上 <code class="rounded bg-slate-100 px-1 dark:bg-slate-800">ANIPLAY_HOST=0.0.0.0</code>（或使用手机的 Tailscale IP），然后把地址填到上方即可在电脑端远程管理。
      </p>
    </section>
  </div>
</template>
