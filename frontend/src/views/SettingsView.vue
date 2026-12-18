<!-- 设置页：服务器地址、外观主题、qBittorrent 下载器连接与媒体库目录配置 -->
<script setup>
import { computed, onMounted, ref } from 'vue'

import { getAppSettings, getHealth, testQbConnection, updateAppSettings } from '../api'
import { getServerUrl, getStoredServerUrl, isDesktopApp, setServerUrl } from '../api/client'
import { getTheme, setTheme } from '../utils/theme'

const desktop = isDesktopApp()
const serverUrlInput = ref(getStoredServerUrl())
const theme = ref(getTheme())

const testingServer = ref(false)
const serverTestResult = ref(null)
const serverSaved = ref(false)

// qBittorrent 与媒体库设置（存储在后端 SQLite）
const appForm = ref({
  qb_url: 'http://127.0.0.1:8081',
  qb_username: 'admin',
  qb_password: '',
  download_dir: '/media/Downloads',
  media_dir: '/media/Anime',
  upload_limit_kbps: 0,
})
const qbPasswordSet = ref(false)
const loadingAppSettings = ref(true)
const appSettingsError = ref('')
const savingAppSettings = ref(false)
const appSaved = ref(false)
const testingQb = ref(false)
const qbTestResult = ref(null)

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
  serverTestResult.value = null
  serverSaved.value = false
}

function selectTheme(next) {
  theme.value = next
  setTheme(next)
}

async function testServerConnection() {
  testingServer.value = true
  serverTestResult.value = null
  serverSaved.value = false
  const target = serverUrlInput.value.trim().replace(/\/+$/, '')
  const baseUrl = target || (desktop ? getServerUrl() : '')
  try {
    const health = await getHealth({ baseUrl })
    serverTestResult.value = {
      ok: true,
      message: `连接成功：AniPlay v${health.version}（数据库版本 ${health.schema_version}）`,
    }
  } catch (e) {
    serverTestResult.value = { ok: false, message: e.message }
  } finally {
    testingServer.value = false
  }
}

async function saveServerSettings() {
  setServerUrl(serverUrlInput.value)
  serverSaved.value = true
  window.dispatchEvent(new Event('aniplay:server-url-changed'))
  await loadBackendSettings()
}

async function loadBackendSettings() {
  loadingAppSettings.value = true
  appSettingsError.value = ''
  try {
    const s = await getAppSettings()
    appForm.value.qb_url = s.qb_url
    appForm.value.qb_username = s.qb_username
    appForm.value.qb_password = ''
    appForm.value.download_dir = s.download_dir
    appForm.value.media_dir = s.media_dir
    appForm.value.upload_limit_kbps = s.upload_limit_kbps
    qbPasswordSet.value = s.qb_password_set
  } catch (e) {
    appSettingsError.value = e.message
  } finally {
    loadingAppSettings.value = false
  }
}

async function handleTestQb() {
  testingQb.value = true
  qbTestResult.value = null
  try {
    const payload = {
      qb_url: appForm.value.qb_url,
      qb_username: appForm.value.qb_username,
    }
    if (appForm.value.qb_password) {
      payload.qb_password = appForm.value.qb_password
    }
    qbTestResult.value = await testQbConnection(payload)
  } catch (e) {
    qbTestResult.value = { ok: false, message: e.message }
  } finally {
    testingQb.value = false
  }
}

async function handleSaveAppSettings() {
  savingAppSettings.value = true
  appSaved.value = false
  appSettingsError.value = ''
  try {
    const payload = {
      qb_url: appForm.value.qb_url,
      qb_username: appForm.value.qb_username,
      download_dir: appForm.value.download_dir,
      media_dir: appForm.value.media_dir,
      upload_limit_kbps: Number(appForm.value.upload_limit_kbps) || 0,
    }
    if (appForm.value.qb_password) {
      payload.qb_password = appForm.value.qb_password
    }
    const updated = await updateAppSettings(payload)
    qbPasswordSet.value = updated.qb_password_set
    appForm.value.qb_password = ''
    appSaved.value = true
  } catch (e) {
    appSettingsError.value = e.message
  } finally {
    savingAppSettings.value = false
  }
}

onMounted(loadBackendSettings)
</script>

<template>
  <div class="mx-auto max-w-3xl space-y-6">
    <div>
      <h1 class="text-xl font-bold tracking-tight">设置</h1>
      <p class="mt-1 text-sm text-slate-500 dark:text-slate-400">
        管理后端服务器连接、界面外观，以及手机/本机 qBittorrent 下载器与媒体库目录。
      </p>
    </div>

    <!-- 1. 后端连接与外观 -->
    <section
      class="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900 sm:p-6"
    >
      <h2 class="text-base font-bold text-slate-900 dark:text-slate-100">连接与外观</h2>

      <div>
        <label for="server-url" class="block text-sm font-medium text-slate-800 dark:text-slate-200">
          AniPlay 后端地址
        </label>
        <input
          id="server-url"
          v-model="serverUrlInput"
          type="url"
          :placeholder="desktop ? '默认 http://127.0.0.1:8000' : '留空使用当前网页地址'"
          class="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          @input="serverSaved = false"
        />
        <p class="mt-1 text-xs text-slate-500 dark:text-slate-400">
          当前生效：<code class="rounded bg-slate-100 px-1.5 py-0.5 dark:bg-slate-800">{{ effectiveUrl }}</code>
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <span class="text-xs text-slate-500 dark:text-slate-400">快捷填充：</span>
        <button
          v-for="preset in presets"
          :key="preset.url"
          type="button"
          class="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
          @click="applyPreset(preset.url)"
        >
          {{ preset.label }}
        </button>
        <button
          v-if="serverUrlInput"
          type="button"
          class="rounded-lg px-2 py-1 text-xs text-slate-500 hover:text-slate-800 dark:text-slate-400"
          @click="applyPreset('')"
        >
          恢复默认
        </button>
      </div>

      <div class="flex flex-wrap items-center gap-2.5">
        <button
          type="button"
          :disabled="testingServer"
          class="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
          @click="testServerConnection"
        >
          {{ testingServer ? '测试中…' : '测试后端连接' }}
        </button>
        <button
          type="button"
          class="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500"
          @click="saveServerSettings"
        >
          保存地址
        </button>
        <span v-if="serverSaved" class="text-xs font-medium text-emerald-600 dark:text-emerald-400">
          ✓ 已保存
        </span>
      </div>

      <div
        v-if="serverTestResult"
        class="rounded-xl border px-3.5 py-2 text-xs"
        :class="
          serverTestResult.ok
            ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300'
            : 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300'
        "
      >
        {{ serverTestResult.message }}
      </div>

      <div class="border-t border-slate-100 pt-4 dark:border-slate-800">
        <span class="block text-sm font-medium text-slate-800 dark:text-slate-200">界面主题</span>
        <div class="mt-2 inline-flex rounded-xl border border-slate-200 bg-slate-50 p-1 dark:border-slate-700 dark:bg-slate-950">
          <button
            v-for="opt in [
              { id: 'system', label: '跟随系统' },
              { id: 'light', label: '浅色' },
              { id: 'dark', label: '深色' },
            ]"
            :key="opt.id"
            type="button"
            class="rounded-lg px-3 py-1.5 text-xs font-medium transition"
            :class="
              theme === opt.id
                ? 'bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-white'
                : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'
            "
            @click="selectTheme(opt.id)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>
    </section>

    <!-- 2. qBittorrent 下载器与媒体库设置 -->
    <section
      class="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900 sm:p-6"
    >
      <div>
        <h2 class="text-base font-bold text-slate-900 dark:text-slate-100">qBittorrent 与媒体库</h2>
        <p class="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
          推送下载时自动设置分类为 aniplay、分享率上限 0、做种时间上限 0（下完即停做种）。
        </p>
      </div>

      <div v-if="loadingAppSettings" class="h-32 animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800/70" />

      <template v-else>
        <div
          v-if="appSettingsError"
          class="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
        >
          {{ appSettingsError }}
        </div>

        <form class="grid gap-4 sm:grid-cols-2" @submit.prevent="handleSaveAppSettings">
          <label class="space-y-1 sm:col-span-2">
            <span class="text-xs font-medium text-slate-700 dark:text-slate-300">qBittorrent WebUI 地址</span>
            <input
              v-model="appForm.qb_url"
              type="url"
              placeholder="http://127.0.0.1:8081"
              class="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>

          <label class="space-y-1">
            <span class="text-xs font-medium text-slate-700 dark:text-slate-300">用户名</span>
            <input
              v-model="appForm.qb_username"
              type="text"
              placeholder="admin"
              class="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>

          <label class="space-y-1">
            <span class="text-xs font-medium text-slate-700 dark:text-slate-300">
              密码
              <span v-if="qbPasswordSet" class="font-normal text-emerald-600 dark:text-emerald-400">（已设置，留空则保持不变）</span>
            </span>
            <input
              v-model="appForm.qb_password"
              type="password"
              :placeholder="qbPasswordSet ? '••••••••' : '输入 qBittorrent 密码'"
              class="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>

          <label class="space-y-1">
            <span class="text-xs font-medium text-slate-700 dark:text-slate-300">下载目录</span>
            <input
              v-model="appForm.download_dir"
              type="text"
              class="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>

          <label class="space-y-1">
            <span class="text-xs font-medium text-slate-700 dark:text-slate-300">Jellyfin 媒体库目录</span>
            <input
              v-model="appForm.media_dir"
              type="text"
              class="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>

          <label class="space-y-1 sm:col-span-2">
            <span class="text-xs font-medium text-slate-700 dark:text-slate-300">下载时上传限速（KB/s，0 表示不限速）</span>
            <input
              v-model.number="appForm.upload_limit_kbps"
              type="number"
              min="0"
              class="w-48 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>

          <div class="flex flex-wrap items-center gap-2.5 sm:col-span-2">
            <button
              type="button"
              :disabled="testingQb"
              class="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
              @click="handleTestQb"
            >
              {{ testingQb ? '测试中…' : '测试 qBittorrent 连接' }}
            </button>
            <button
              type="submit"
              :disabled="savingAppSettings"
              class="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
            >
              {{ savingAppSettings ? '保存中…' : '保存下载器设置' }}
            </button>
            <span v-if="appSaved" class="text-xs font-medium text-emerald-600 dark:text-emerald-400">
              ✓ 已保存到后端数据库
            </span>
          </div>
        </form>

        <div
          v-if="qbTestResult"
          class="rounded-xl border px-3.5 py-2 text-xs"
          :class="
            qbTestResult.ok
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300'
              : 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300'
          "
        >
          {{ qbTestResult.message }}
        </div>
      </template>
    </section>
  </div>
</template>
