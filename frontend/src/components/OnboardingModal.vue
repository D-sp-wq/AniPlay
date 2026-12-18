<!-- 首次启动引导弹窗：3 步完成运行方式选择、后端连接测试与档案保存 -->
<script setup>
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { getHealth } from '../api'
import { addProfile, getProfiles, markOnboarded, saveProfiles, setActiveProfile } from '../utils/profiles'

const props = defineProps({
  open: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['close'])

const router = useRouter()

const modes = [
  {
    id: 'local',
    title: '本机一体模式',
    badge: '推荐',
    desc: '就在这台 Mac/Windows 电脑使用，零配置推荐',
    defaultName: '本机一体',
    defaultUrl: 'http://127.0.0.1:8000',
    placeholder: 'http://127.0.0.1:8000',
  },
  {
    id: 'docker',
    title: 'Docker / NAS 服务器',
    badge: '',
    desc: '群晖、飞牛 fnOS、Linux 小主机',
    defaultName: 'NAS / Docker',
    defaultUrl: '',
    placeholder: 'http://<NAS-IP>:8000',
  },
  {
    id: 'lan',
    title: '闲置电脑局域网',
    badge: '',
    desc: '家里另一台 Windows / Mac',
    defaultName: '局域网电脑',
    defaultUrl: '',
    placeholder: 'http://192.168.1.100:8000',
  },
  {
    id: 'android',
    title: '旧安卓手机（homedroid）',
    badge: '',
    desc: '24小时低功耗挂机',
    defaultName: '旧安卓手机',
    defaultUrl: '',
    placeholder: 'http://192.168.1.100:8001',
  },
]

const step = ref(1)
const selectedMode = ref('local')
const profileName = ref('本机一体')
const serverUrl = ref('http://127.0.0.1:8000')
const testing = ref(false)
const testResult = ref(null)
const savingError = ref('')

const currentModeMeta = computed(() => modes.find((m) => m.id === selectedMode.value) || modes[0])

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      step.value = 1
      selectedMode.value = 'local'
      profileName.value = '本机一体'
      serverUrl.value = 'http://127.0.0.1:8000'
      testing.value = false
      testResult.value = null
      savingError.value = ''
    }
  },
)

function selectMode(modeId) {
  selectedMode.value = modeId
}

function goToStep2() {
  const meta = currentModeMeta.value
  profileName.value = meta.defaultName
  serverUrl.value = meta.defaultUrl
  testResult.value = null
  savingError.value = ''
  step.value = 2
}

async function handleTestConnection() {
  testing.value = true
  testResult.value = null
  const baseUrl = serverUrl.value.trim().replace(/\/+$/, '')
  try {
    const health = await getHealth({ baseUrl })
    testResult.value = {
      ok: true,
      message: `连接成功：AniPlay v${health.version}（数据库版本 ${health.schema_version}）`,
    }
  } catch (e) {
    testResult.value = {
      ok: false,
      message: e.message || '连接失败，请检查地址与后端状态',
    }
  } finally {
    testing.value = false
  }
}

function saveAndFinishStep() {
  const normalizedUrl = serverUrl.value.trim().replace(/\/+$/, '')
  const trimmedName = profileName.value.trim() || currentModeMeta.value.defaultName

  if (selectedMode.value !== 'local' && !normalizedUrl) {
    savingError.value = '请填写服务端地址，或点击上一步切换为本机一体模式'
    return
  }

  savingError.value = ''

  if (selectedMode.value === 'local') {
    const list = getProfiles()
    const updated = list.map((item) =>
      item.id === 'local'
        ? { ...item, name: trimmedName, mode: 'local', url: normalizedUrl || 'http://127.0.0.1:8000' }
        : item,
    )
    saveProfiles(updated)
    setActiveProfile('local')
  } else {
    const created = addProfile({
      name: trimmedName,
      mode: selectedMode.value,
      url: normalizedUrl,
    })
    setActiveProfile(created.id)
  }

  markOnboarded()
  step.value = 3
}

function skipOnboarding() {
  markOnboarded()
  emit('close')
}

function finishTo(path) {
  emit('close')
  router.push(path)
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="onboarding-title"
        class="w-full max-w-xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900"
      >
        <!-- 顶部进度与标题 -->
        <div class="flex items-center justify-between border-b border-slate-100 px-6 py-4 dark:border-slate-800">
          <div>
            <p class="text-xs font-medium text-indigo-600 dark:text-indigo-400">
              欢迎使用 AniPlay · 第 {{ step }} / 3 步
            </p>
            <h2 id="onboarding-title" class="mt-0.5 text-lg font-bold text-slate-900 dark:text-slate-100">
              {{ step === 1 ? '选择运行方式' : step === 2 ? '连接服务端' : '配置完成' }}
            </h2>
          </div>
          <button
            v-if="step < 3"
            type="button"
            class="rounded-lg px-2.5 py-1 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-700 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            @click="skipOnboarding"
          >
            跳过引导
          </button>
        </div>

        <!-- 进度条 -->
        <div class="grid grid-cols-3 gap-1 bg-slate-100 px-6 py-1.5 dark:bg-slate-950">
          <div
            v-for="idx in 3"
            :key="idx"
            class="h-1 rounded-full transition-colors"
            :class="idx <= step ? 'bg-indigo-600 dark:bg-indigo-500' : 'bg-slate-200 dark:bg-slate-800'"
          />
        </div>

        <!-- 内容区 -->
        <div class="p-6">
          <!-- Step 1: 选择运行方式 -->
          <div v-if="step === 1" class="space-y-4">
            <p class="text-sm text-slate-600 dark:text-slate-400">
              请选择 AniPlay 后端的运行位置，之后随时可以在「设置」中新增或切换多个服务器。
            </p>

            <div class="grid gap-3 sm:grid-cols-2">
              <button
                v-for="mode in modes"
                :key="mode.id"
                type="button"
                class="flex flex-col items-start rounded-xl border p-4 text-left transition"
                :class="
                  selectedMode === mode.id
                    ? 'border-indigo-600 bg-indigo-50/70 ring-1 ring-indigo-600 dark:border-indigo-500 dark:bg-indigo-950/40 dark:ring-indigo-500'
                    : 'border-slate-200 bg-slate-50/60 hover:border-slate-300 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-950/60 dark:hover:border-slate-700'
                "
                @click="selectMode(mode.id)"
              >
                <div class="flex w-full items-center justify-between gap-2">
                  <span class="text-sm font-semibold text-slate-900 dark:text-slate-100">
                    {{ mode.title }}
                  </span>
                  <span
                    v-if="mode.badge"
                    class="rounded-full bg-indigo-100 px-2 py-0.5 text-[11px] font-medium text-indigo-700 dark:bg-indigo-900/70 dark:text-indigo-300"
                  >
                    {{ mode.badge }}
                  </span>
                </div>
                <p class="mt-1.5 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                  {{ mode.desc }}
                </p>
              </button>
            </div>

            <div class="flex justify-end pt-2">
              <button
                type="button"
                class="rounded-xl bg-indigo-600 px-5 py-2 text-sm font-medium text-white hover:bg-indigo-500"
                @click="goToStep2"
              >
                下一步
              </button>
            </div>
          </div>

          <!-- Step 2: 连接服务端 -->
          <div v-else-if="step === 2" class="space-y-4">
            <div class="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-400">
              当前模式：<span class="font-semibold text-slate-800 dark:text-slate-200">{{ currentModeMeta.title }}</span>
            </div>

            <div class="space-y-3">
              <label class="block space-y-1">
                <span class="text-xs font-medium text-slate-700 dark:text-slate-300">档案名称</span>
                <input
                  v-model="profileName"
                  type="text"
                  placeholder="例如：本机一体 / 客厅 NAS"
                  class="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
              </label>

              <label class="block space-y-1">
                <span class="text-xs font-medium text-slate-700 dark:text-slate-300">服务端地址</span>
                <input
                  v-model="serverUrl"
                  type="url"
                  :placeholder="currentModeMeta.placeholder"
                  class="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  @input="testResult = null; savingError = ''"
                />
              </label>
            </div>

            <div class="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                :disabled="testing"
                class="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                @click="handleTestConnection"
              >
                {{ testing ? '测试中…' : '测试连接' }}
              </button>
              <span class="text-xs text-slate-400 dark:text-slate-500">
                可先测试确认连通性，或直接保存并继续
              </span>
            </div>

            <div
              v-if="testResult"
              class="rounded-xl border px-3.5 py-2 text-xs"
              :class="
                testResult.ok
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300'
                  : 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300'
              "
            >
              {{ testResult.message }}
            </div>

            <div
              v-if="savingError"
              class="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
            >
              {{ savingError }}
            </div>

            <div class="flex items-center justify-between pt-2">
              <button
                type="button"
                class="rounded-xl border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                @click="step = 1"
              >
                上一步
              </button>
              <button
                type="button"
                class="rounded-xl bg-indigo-600 px-5 py-2 text-sm font-medium text-white hover:bg-indigo-500"
                @click="saveAndFinishStep"
              >
                保存并继续
              </button>
            </div>
          </div>

          <!-- Step 3: 完成 -->
          <div v-else class="space-y-5 py-2 text-center">
            <div class="mx-auto flex size-12 items-center justify-center rounded-full bg-emerald-100 text-xl text-emerald-600 dark:bg-emerald-950/70 dark:text-emerald-400">
              ✓
            </div>
            <div>
              <h3 class="text-base font-bold text-slate-900 dark:text-slate-100">
                服务端档案已就绪
              </h3>
              <p class="mt-1 text-sm text-slate-500 dark:text-slate-400">
                已启用「{{ profileName.trim() || currentModeMeta.defaultName }}」
                <span v-if="serverUrl.trim()">（{{ serverUrl.trim().replace(/\/+$/, '') }}）</span>
              </p>
            </div>

            <div class="flex flex-wrap items-center justify-center gap-3 pt-1">
              <button
                type="button"
                class="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-indigo-500"
                @click="finishTo('/')"
              >
                开始逛新番
              </button>
              <button
                type="button"
                class="rounded-xl border border-slate-200 bg-white px-5 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                @click="finishTo('/settings')"
              >
                去配置下载器
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
