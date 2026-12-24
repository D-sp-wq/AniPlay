<!-- 设置页：服务器地址、外观主题、qBittorrent 下载器连接与媒体库目录配置 -->
<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import {
  createJellyfinLibrary,
  getAppSettings,
  getHealth,
  getJellyfinStatus,
  refreshJellyfin,
  removeJellyfinLibrary,
  testQbConnection,
  updateAppSettings,
} from '../api'
import { getServerUrl, getStoredServerUrl, isDesktopApp, setServerUrl } from '../api/client'
import {
  MODE_LABELS,
  addProfile,
  deleteProfile,
  getActiveProfileId,
  getProfiles,
  setActiveProfile,
  validateServerUrl,
} from '../utils/profiles'
import PasscodeSettings from '../components/PasscodeSettings.vue'
import { PLAYER_OPTIONS, getPlayerPreference, setPlayerPreference } from '../utils/player'
import { getTheme, setTheme } from '../utils/theme'

const desktop = isDesktopApp()
// 页面本身就是由后端（手机上的 AniPlay）提供的：连接地址就是当前网址，没有“选服务器”这回事
const servedByBackend = ['http:', 'https:'].includes(window.location.protocol)
const backendOrigin = window.aniplayDesktop?.remoteServerUrl || window.location.origin
const serverUrlInput = ref(getStoredServerUrl())
const theme = ref(getTheme())
const externalPlayer = ref(getPlayerPreference())

function selectExternalPlayer(playerId) {
  externalPlayer.value = setPlayerPreference(playerId)
}

const testingServer = ref(false)
const serverTestResult = ref(null)
const serverSaved = ref(false)

// 服务器档案（多端自由切换）
const profiles = ref(getProfiles())
const activeProfileId = ref(getActiveProfileId())
const showAddProfile = ref(false)
const newProfile = ref({ name: '', mode: 'docker', url: '' })
const addProfileError = ref('')

// qBittorrent 与媒体库设置（存储在后端 SQLite）
const appForm = ref({
  qb_url: 'http://127.0.0.1:8081',
  qb_username: 'admin',
  qb_password: '',
  download_dir: '/media/Downloads',
  media_dir: '/media/Anime',
  upload_limit_kbps: 0,
  auto_organize: true,
  rename_template: '{title} - S{season}E{episode}',
  jellyfin_url: 'http://127.0.0.1:8096',
  jellyfin_api_key: '',
})
const qbPasswordSet = ref(false)
const jellyfinKeySet = ref(false)

// Jellyfin 联动状态
const jellyfin = ref(null) // /api/jellyfin/status 的结果
const jellyfinBusy = ref('') // 正在进行的操作：'status' | 'create' | 'refresh' | 库名（移除中）
const jellyfinMessage = ref('')
const jellyfinError = ref('')
const loadingAppSettings = ref(true)
const appSettingsError = ref('')
const savingAppSettings = ref(false)
const appSaved = ref(false)
const testingQb = ref(false)
const qbTestResult = ref(null)

// 重命名模板的预览：用示例番名和第 5 集套一遍，和后端规则一致
const templatePreview = computed(() => {
  const t = appForm.value.rename_template.trim()
  if (!t.includes('{season}') || !t.includes('{episode}')) return null
  return t.replaceAll('{title}', '葬送的芙莉莲').replaceAll('{season}', '02').replaceAll('{episode}', '05') + '.mkv'
})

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
  // 留空表示用默认地址，不需要校验
  const urlError = serverUrlInput.value.trim() ? validateServerUrl(serverUrlInput.value) : ''
  if (urlError) {
    serverTestResult.value = { ok: false, message: urlError }
    serverSaved.value = false
    return
  }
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
    appForm.value.auto_organize = s.auto_organize
    appForm.value.rename_template = s.rename_template
    appForm.value.jellyfin_url = s.jellyfin_url
    appForm.value.jellyfin_api_key = ''
    qbPasswordSet.value = s.qb_password_set
    jellyfinKeySet.value = s.jellyfin_api_key_set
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

async function runJellyfin(kind, action) {
  if (jellyfinBusy.value) return
  jellyfinBusy.value = kind
  jellyfinMessage.value = ''
  jellyfinError.value = ''
  try {
    const result = await action()
    if (result?.message) jellyfinMessage.value = result.message
    if (kind !== 'status') jellyfin.value = await getJellyfinStatus()
    else jellyfin.value = result
  } catch (e) {
    jellyfinError.value = e.message
  } finally {
    jellyfinBusy.value = ''
  }
}

const checkJellyfin = () => runJellyfin('status', getJellyfinStatus)
const makeJellyfinLibrary = () => runJellyfin('create', createJellyfinLibrary)
const scanJellyfin = () => runJellyfin('refresh', refreshJellyfin)
function dropJellyfinLibrary(name) {
  if (!window.confirm(`移除 Jellyfin 里的媒体库「${name}」？只是不再在 Jellyfin 里显示它，磁盘上的文件不会动。`)) return
  runJellyfin(name, () => removeJellyfinLibrary(name))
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
      auto_organize: Boolean(appForm.value.auto_organize),
      rename_template: appForm.value.rename_template,
      jellyfin_url: appForm.value.jellyfin_url,
    }
    if (appForm.value.qb_password) {
      payload.qb_password = appForm.value.qb_password
    }
    if (appForm.value.jellyfin_api_key) {
      payload.jellyfin_api_key = appForm.value.jellyfin_api_key
    }
    const updated = await updateAppSettings(payload)
    qbPasswordSet.value = updated.qb_password_set
    jellyfinKeySet.value = updated.jellyfin_api_key_set
    appForm.value.qb_password = ''
    appForm.value.jellyfin_api_key = ''
    appSaved.value = true
  } catch (e) {
    appSettingsError.value = e.message
  } finally {
    savingAppSettings.value = false
  }
}

function syncProfileState() {
  profiles.value = getProfiles()
  activeProfileId.value = getActiveProfileId()
  serverUrlInput.value = getStoredServerUrl()
}

async function switchProfile(id) {
  setActiveProfile(id)
  serverTestResult.value = null
  serverSaved.value = false
  syncProfileState()
  await loadBackendSettings()
}

function handleDeleteProfile(id) {
  const wasActive = activeProfileId.value === id
  if (!deleteProfile(id)) return
  syncProfileState()
  if (wasActive) {
    loadBackendSettings()
  }
}

function handleAddProfile() {
  const name = newProfile.value.name.trim()
  const url = newProfile.value.url.trim().replace(/\/+$/, '')
  if (!name) {
    addProfileError.value = '请填写档案名称'
    return
  }
  const urlError = validateServerUrl(url)
  if (urlError) {
    addProfileError.value = urlError
    return
  }
  addProfileError.value = ''
  addProfile({ name, mode: newProfile.value.mode, url })
  newProfile.value = { name: '', mode: 'docker', url: '' }
  showAddProfile.value = false
  syncProfileState()
}

function reopenOnboarding() {
  window.dispatchEvent(new Event('aniplay:open-onboarding'))
}

onMounted(() => {
  loadBackendSettings()
  window.addEventListener('aniplay:server-url-changed', syncProfileState)
})

onBeforeUnmount(() => {
  window.removeEventListener('aniplay:server-url-changed', syncProfileState)
})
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
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h2 class="text-base font-bold text-slate-900 dark:text-slate-100">连接与外观</h2>
        <button
          v-if="!servedByBackend"
          type="button"
          class="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
          @click="reopenOnboarding"
        >
          重新打开新手引导
        </button>
      </div>

      <!-- 页面就是后端提供的：只说明当前连的是谁，不提供会误导人的“服务器档案” -->
      <div
        v-if="servedByBackend"
        class="rounded-xl border border-emerald-200 bg-emerald-50 p-4 dark:border-emerald-900/60 dark:bg-emerald-950/40"
      >
        <p class="text-sm font-semibold text-emerald-900 dark:text-emerald-200">已连接到 AniPlay 服务</p>
        <p class="mt-1 font-mono text-sm text-emerald-800 dark:text-emerald-300">{{ backendOrigin }}</p>
        <p class="mt-2 text-xs text-emerald-800/80 dark:text-emerald-300/80">
          这个页面就是由上面这个地址上的 AniPlay 提供的，不需要再设置服务器地址。想换一台设备？直接用浏览器或桌面端打开那台设备的地址即可。
        </p>
      </div>
      <template v-else>
      <!-- 服务器档案（多端自由切换） -->
      <div class="space-y-3 rounded-xl border border-slate-200/80 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/60">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 class="text-sm font-semibold text-slate-800 dark:text-slate-200">
              服务器档案（多端自由切换）
            </h3>
            <p class="text-xs text-slate-500 dark:text-slate-400">
              一键切换本机、NAS/Docker、局域网电脑或旧安卓手机后端。
            </p>
          </div>
          <button
            type="button"
            class="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-100 dark:border-indigo-900/60 dark:bg-indigo-950/60 dark:text-indigo-300 dark:hover:bg-indigo-950"
            @click="showAddProfile = !showAddProfile; addProfileError = ''"
          >
            {{ showAddProfile ? '收起表单' : '+ 添加服务器' }}
          </button>
        </div>

        <div class="space-y-2">
          <div
            v-for="p in profiles"
            :key="p.id"
            class="flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5"
            :class="
              p.id === activeProfileId
                ? 'border-indigo-300 bg-white dark:border-indigo-800 dark:bg-slate-900'
                : 'border-slate-200 bg-white/70 dark:border-slate-800 dark:bg-slate-900/50'
            "
          >
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-2">
                <span class="text-sm font-medium text-slate-900 dark:text-slate-100">
                  {{ p.name }}
                </span>
                <span class="rounded-md bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600 dark:bg-slate-800 dark:text-slate-400">
                  {{ MODE_LABELS[p.mode] || p.mode }}
                </span>
                <span
                  v-if="p.id === activeProfileId"
                  class="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:bg-emerald-950/70 dark:text-emerald-300"
                >
                  当前使用
                </span>
              </div>
              <p class="mt-0.5 truncate text-xs text-slate-500 dark:text-slate-400">
                {{ p.url || (desktop ? 'http://127.0.0.1:8000' : '当前网页同源地址') }}
              </p>
            </div>

            <div class="flex shrink-0 items-center gap-1.5">
              <button
                v-if="p.id !== activeProfileId"
                type="button"
                class="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-500"
                @click="switchProfile(p.id)"
              >
                切换
              </button>
              <button
                v-if="p.id !== 'local'"
                type="button"
                class="rounded-lg border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-600 hover:bg-rose-50 dark:border-rose-900/60 dark:text-rose-400 dark:hover:bg-rose-950/40"
                @click="handleDeleteProfile(p.id)"
              >
                删除
              </button>
            </div>
          </div>
        </div>

        <!-- 内联添加服务器表单 -->
        <form
          v-if="showAddProfile"
          class="space-y-3 rounded-xl border border-slate-200 bg-white p-3.5 dark:border-slate-800 dark:bg-slate-900"
          @submit.prevent="handleAddProfile"
        >
          <div class="grid gap-3 sm:grid-cols-3">
            <label class="space-y-1">
              <span class="text-xs font-medium text-slate-700 dark:text-slate-300">档案名称</span>
              <input
                v-model="newProfile.name"
                type="text"
                placeholder="例如：客厅 NAS"
                class="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
            </label>
            <label class="space-y-1">
              <span class="text-xs font-medium text-slate-700 dark:text-slate-300">运行方式</span>
              <select
                v-model="newProfile.mode"
                class="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              >
                <option value="docker">Docker / NAS</option>
                <option value="lan">闲置电脑局域网</option>
                <option value="android">旧安卓手机</option>
                <option value="local">本机一体</option>
              </select>
            </label>
            <label class="space-y-1">
              <span class="text-xs font-medium text-slate-700 dark:text-slate-300">服务端地址</span>
              <input
                v-model="newProfile.url"
                type="url"
                placeholder="http://192.168.1.100:8001"
                class="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
            </label>
          </div>

          <p v-if="addProfileError" class="text-xs text-rose-600 dark:text-rose-400">
            {{ addProfileError }}
          </p>

          <div class="flex justify-end gap-2">
            <button
              type="button"
              class="rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              @click="showAddProfile = false"
            >
              取消
            </button>
            <button
              type="submit"
              class="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
            >
              添加档案
            </button>
          </div>
        </form>
      </div>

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
      </template>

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
      <div class="border-t border-slate-100 pt-4 dark:border-slate-800">
        <span class="block text-sm font-medium text-slate-800 dark:text-slate-200">外部播放器（仅本机生效）</span>
        <p class="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
          在番剧详情页或下载页点「▶ 播放」时，自动拉起选中的播放器直连原画流播放。
        </p>
        <div class="mt-2 flex flex-wrap gap-1.5">
          <button
            v-for="opt in PLAYER_OPTIONS"
            :key="opt.id"
            type="button"
            class="rounded-lg border px-3 py-1.5 text-xs font-medium transition"
            :class="
              externalPlayer === opt.id
                ? 'border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-200'
                : 'border-slate-200 text-slate-600 hover:border-slate-300 dark:border-slate-700 dark:text-slate-300 dark:hover:border-slate-500'
            "
            :title="opt.hint"
            @click="selectExternalPlayer(opt.id)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>
    </section>

    <!-- 2. qBittorrent 下载器与媒体库设置 -->
    <PasscodeSettings />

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

          <label class="flex cursor-pointer items-start gap-2 sm:col-span-2">
            <input v-model="appForm.auto_organize" type="checkbox" class="mt-0.5 rounded border-slate-300 text-indigo-600" />
            <span class="text-xs text-slate-700 dark:text-slate-300">
              下载完成后自动整理
              <span class="block text-slate-500 dark:text-slate-400">
                停止做种，并把视频改名移动到「Jellyfin 媒体库目录」下的 番名/Season 01/ 里。每 30 秒检查一次。
              </span>
            </span>
          </label>

          <label class="space-y-1 sm:col-span-2">
            <span class="text-xs font-medium text-slate-700 dark:text-slate-300">整理后的文件名模板</span>
            <input
              v-model="appForm.rename_template"
              type="text"
              class="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 font-mono text-sm dark:border-slate-700 dark:bg-slate-950"
            />
            <span class="block text-xs text-slate-500 dark:text-slate-400">
              可用 {title} 番名、{season} 季（两位）、{episode} 集（两位），必须同时含 {season} 和 {episode}，Jellyfin 靠它们认集数。
              <span v-if="templatePreview">效果：<span class="font-mono">{{ templatePreview }}</span></span>
              <span v-else class="text-rose-600 dark:text-rose-400">模板里缺少 {season} 或 {episode}，保存会被拒绝。</span>
            </span>
          </label>

          <p class="text-xs text-slate-500 dark:text-slate-400 sm:col-span-2">
            保存后立即生效，不需要重启；已经整理好的文件不会被改名，只影响之后整理的。
          </p>

          <label class="space-y-1">
            <span class="text-xs font-medium text-slate-700 dark:text-slate-300">Jellyfin 地址</span>
            <input
              v-model="appForm.jellyfin_url"
              type="url"
              placeholder="http://127.0.0.1:8096"
              class="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>

          <label class="space-y-1">
            <span class="text-xs font-medium text-slate-700 dark:text-slate-300">
              Jellyfin API 密钥
              <span v-if="jellyfinKeySet" class="ml-1 font-normal text-emerald-600 dark:text-emerald-400">已设置（留空表示不修改）</span>
            </span>
            <input
              v-model="appForm.jellyfin_api_key"
              type="password"
              autocomplete="off"
              placeholder="在 Jellyfin 控制台 → API 密钥 里创建"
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

        <!-- Jellyfin 联动：整理完成后自动通知 Jellyfin 扫描；这里检查媒体库是否配置对 -->
        <div class="space-y-3 border-t border-slate-100 pt-4 dark:border-slate-800">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="text-sm font-bold text-slate-900 dark:text-slate-100">Jellyfin 联动</h3>
              <p class="text-xs text-slate-500 dark:text-slate-400">
                设好密钥并保存后，每集整理完成会自动通知 Jellyfin 扫描，不需要手动刷新。
              </p>
            </div>
            <div class="flex flex-wrap gap-2">
              <button
                type="button"
                :disabled="jellyfinBusy !== ''"
                class="rounded-xl border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                @click="checkJellyfin"
              >
                {{ jellyfinBusy === 'status' ? '检查中…' : '检查 Jellyfin（请先保存设置）' }}
              </button>
              <button
                v-if="jellyfin?.connected"
                type="button"
                :disabled="jellyfinBusy !== ''"
                class="rounded-xl border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                @click="scanJellyfin"
              >
                {{ jellyfinBusy === 'refresh' ? '通知中…' : '立即扫描媒体库' }}
              </button>
            </div>
          </div>

          <p v-if="jellyfinMessage" class="text-xs font-medium text-emerald-600 dark:text-emerald-400">{{ jellyfinMessage }}</p>
          <p v-if="jellyfinError" class="text-xs font-medium text-rose-600 dark:text-rose-400">{{ jellyfinError }}</p>

          <div v-if="jellyfin" class="space-y-2 text-xs">
            <p :class="jellyfin.connected ? 'text-emerald-700 dark:text-emerald-300' : 'text-rose-600 dark:text-rose-400'">
              {{ jellyfin.message }}
            </p>

            <template v-if="jellyfin.connected">
              <ul class="space-y-1.5">
                <li
                  v-for="lib in jellyfin.libraries"
                  :key="lib.name"
                  class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2 dark:border-slate-700"
                >
                  <div class="min-w-0">
                    <span class="font-medium text-slate-800 dark:text-slate-200">{{ lib.name }}</span>
                    <span class="ml-2 break-all text-slate-500 dark:text-slate-400">{{ lib.paths.join('，') }}</span>
                    <span
                      v-if="lib.covers_media_dir"
                      class="ml-2 rounded bg-emerald-100 px-1.5 py-0.5 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                    >
                      整理目录 ✓
                    </span>
                    <span
                      v-if="lib.inside_download_dir"
                      class="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300"
                    >
                      指向下载目录
                    </span>
                  </div>
                  <button
                    v-if="lib.inside_download_dir && !lib.covers_media_dir"
                    type="button"
                    :disabled="jellyfinBusy !== ''"
                    class="rounded-lg border border-rose-200 px-2.5 py-1 text-rose-600 hover:bg-rose-50 disabled:opacity-60 dark:border-rose-900/60 dark:text-rose-400 dark:hover:bg-rose-950/40"
                    @click="dropJellyfinLibrary(lib.name)"
                  >
                    {{ jellyfinBusy === lib.name ? '移除中…' : '移除这个媒体库' }}
                  </button>
                </li>
              </ul>

              <div v-if="!jellyfin.media_library_ready" class="rounded-lg bg-amber-50 px-3 py-2 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
                还没有媒体库包含整理目录 {{ jellyfin.media_dir }}，整理好的番剧 Jellyfin 看不到。
                <button
                  type="button"
                  :disabled="jellyfinBusy !== ''"
                  class="ml-1 rounded-lg bg-indigo-600 px-2.5 py-1 font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
                  @click="makeJellyfinLibrary"
                >
                  {{ jellyfinBusy === 'create' ? '创建中…' : '创建「Anime」媒体库' }}
                </button>
              </div>
              <p
                v-if="jellyfin.libraries.some((l) => l.inside_download_dir)"
                class="text-slate-500 dark:text-slate-400"
              >
                指向下载目录的媒体库会把还没整理的文件也列出来，整理后可能出现重复条目，建议移除（只是不在 Jellyfin 里显示，文件不会被删）。
              </p>
            </template>
          </div>
        </div>
      </template>
    </section>
  </div>
</template>
