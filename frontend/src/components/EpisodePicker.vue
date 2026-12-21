<!-- 选集下载：按集显示格子，每集按偏好（字幕、画质、字幕组）推荐一个版本，一点就下；其他版本和原始标题默认收起 -->
<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { createDownload, getAnimeProgress, getAppSettings, getPlayLink, updateAppSettings } from '../api'
import {
  episodeNumber,
  groupByEpisode,
  mismatchNote,
  taskState,
  topSubgroups,
  versionSummary,
} from '../utils/episodes'
import { isMacComputer, openInIina } from '../utils/player'

const props = defineProps({
  bangumiId: { type: Number, required: true },
  showTitle: { type: String, default: '' },
  totalEpisodes: { type: Number, default: 0 },
  resources: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
  subscriptionId: { type: Number, default: null },
})

// ---- 偏好：存在后端设置里，iPad 和电脑共用 ----
const prefs = ref({ subtitle: '简体', resolution: '1080p', subgroup: '' })
const prefError = ref('')

async function loadPrefs() {
  try {
    const s = await getAppSettings()
    prefs.value = {
      subtitle: s.pref_subtitle || '简体',
      resolution: s.pref_resolution || '1080p',
      subgroup: s.pref_subgroup || '',
    }
  } catch {
    // 读不到就用默认偏好，不影响选集
  }
}

async function setPref(key, value) {
  const previous = { ...prefs.value }
  prefs.value = { ...prefs.value, [key]: value }
  prefError.value = ''
  try {
    await updateAppSettings({ [`pref_${key}`]: value })
  } catch (e) {
    prefs.value = previous
    prefError.value = `偏好没保存上：${e.message}`
  }
}

// ---- 下载进度：这部番已经有哪些集在下载/下好了 ----
const tasks = ref([])
let pollTimer = null

async function loadProgress() {
  try {
    const data = await getAnimeProgress(props.bangumiId)
    tasks.value = data.episodes || []
  } catch {
    // 进度读不到时格子只显示"可下载"，不挡住下载
  }
}

const taskByEpisode = computed(() => {
  const map = new Map()
  const rank = { done: 3, queued: 2, failed: 1 }
  for (const task of tasks.value) {
    const ep = episodeNumber({ parsed: { episode: task.episode } })
    if (ep == null) continue
    const state = taskState(task)
    const current = map.get(ep)
    if (!current || rank[state] > rank[current.state]) map.set(ep, { state, task })
  }
  return map
})

const hasActive = computed(() => [...taskByEpisode.value.values()].some((t) => t.state === 'queued'))

watch(
  hasActive,
  (active) => {
    clearInterval(pollTimer)
    pollTimer = active ? setInterval(loadProgress, 15000) : null
  },
)

onMounted(() => {
  loadPrefs()
  loadProgress()
})
onBeforeUnmount(() => clearInterval(pollTimer))

// ---- 按集分组 ----
const grouped = computed(() => groupByEpisode(props.resources, prefs.value))
const subgroupChoices = computed(() => {
  const list = topSubgroups(props.resources)
  if (prefs.value.subgroup && !list.includes(prefs.value.subgroup)) list.push(prefs.value.subgroup)
  return list
})

const pushing = ref(new Set()) // 正在提交下载的集数
const pushError = ref('')

function stateOf(ep) {
  if (pushing.value.has(ep)) return 'queued'
  const task = taskByEpisode.value.get(ep)
  if (task) return task.state
  return grouped.value.byEpisode.has(ep) ? 'ready' : 'none'
}

// 下载过的最大集数：资源检索失败或查不到时，已下载的集也要有格子（才能播放）
const maxTaskEpisode = computed(() => Math.max(0, ...taskByEpisode.value.keys()))

const episodeCount = computed(() =>
  Math.min(Math.max(props.totalEpisodes || 0, grouped.value.latest, maxTaskEpisode.value), 200),
)

const tiles = computed(() =>
  Array.from({ length: episodeCount.value }, (_, i) => {
    const ep = i + 1
    const state = stateOf(ep)
    const task = taskByEpisode.value.get(ep)?.task
    let tag
    if (state === 'done') tag = '已下载'
    else if (state === 'queued') tag = task && task.progress > 0 ? `${Math.round(task.progress * 100)}%` : '下载中'
    else if (state === 'failed') tag = '出错'
    else if (state === 'ready') tag = ep === grouped.value.latest ? '新' : '可下载'
    else tag = ep > grouped.value.latest ? '未出' : '没资源'
    return { ep, state, tag }
  }),
)

const doneCount = computed(() => tiles.value.filter((t) => t.state === 'done').length)
const queuedCount = computed(() => tiles.value.filter((t) => t.state === 'queued').length)
const readyEpisodes = computed(() => tiles.value.filter((t) => t.state === 'ready').map((t) => t.ep))

// ---- 选中的一集 ----
const selectedEp = ref(null)
const showOthers = ref(false)
const showRaw = ref(false)
const userPicked = ref(false) // 用户自己点过某一集后，就不再自动跳到最新一集

// 默认选中最新的一集（没有资源时选下载过的最新一集）；资源是后来才加载完的，所以要跟着更新
watch(
  () => grouped.value.latest || maxTaskEpisode.value,
  (latest) => {
    if (!userPicked.value) selectedEp.value = latest || null
  },
  { immediate: true },
)

function selectEpisode(ep) {
  userPicked.value = true
  selectedEp.value = ep
  showOthers.value = false
  showRaw.value = false
  playError.value = ''
}

const selected = computed(() => {
  const ep = selectedEp.value
  const versions = grouped.value.byEpisode.get(ep) || []
  const best = versions[0] || null
  return {
    ep,
    state: stateOf(ep),
    versions,
    best,
    others: versions.slice(1),
    note: mismatchNote(best, prefs.value),
    taskNote: taskByEpisode.value.get(ep)?.task?.note || '',
    task: taskByEpisode.value.get(ep)?.task || null,
  }
})

// ---- 播放（目前只支持 Mac 上的 IINA）----
const canUseIina = isMacComputer()
const playing = ref(false)
const playError = ref('')
// 整理进媒体库后才能播放（下载完还没整理时文件还在下载目录里）
const playableTask = computed(() =>
  selected.value.task && selected.value.task.organize_status === 'done' ? selected.value.task : null,
)

async function playInIina() {
  if (!playableTask.value || playing.value) return
  playing.value = true
  playError.value = ''
  try {
    const link = await getPlayLink(playableTask.value.task_id)
    openInIina(link.url)
  } catch (e) {
    playError.value = e.message
  } finally {
    playing.value = false
  }
}

// ---- 下载 ----
async function pushVersion(item, ep) {
  const target = item.magnet || item.torrent_url
  if (!target) return
  pushError.value = ''
  pushing.value = new Set(pushing.value).add(ep)
  try {
    await createDownload({
      raw_title: item.title,
      magnet_or_torrent: target,
      bangumi_id: props.bangumiId,
      episode: item.parsed?.episode ?? null,
      info_hash: item.info_hash ?? null,
      subscription_id: props.subscriptionId,
      show_title: props.showTitle || null,
    })
  } catch (e) {
    if (e.status !== 409) pushError.value = `第 ${ep} 话没能开始下载：${e.message}`
  } finally {
    await loadProgress()
    const next = new Set(pushing.value)
    next.delete(ep)
    pushing.value = next
  }
}

const filling = ref(false)
async function fillAll() {
  filling.value = true
  try {
    for (const ep of readyEpisodes.value) {
      const best = grouped.value.byEpisode.get(ep)?.[0]
      if (best) await pushVersion(best, ep)
      if (pushError.value) break
    }
  } finally {
    filling.value = false
  }
}

const TILE_CLASS = {
  done: 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-200',
  queued: 'border-indigo-300 bg-indigo-50 text-indigo-800 dark:border-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-200',
  failed: 'border-rose-300 bg-rose-50 text-rose-700 dark:border-rose-700 dark:bg-rose-950/50 dark:text-rose-300',
  ready: 'border-slate-300 bg-white text-slate-900 hover:border-indigo-400 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100 dark:hover:border-indigo-500',
  none: 'border-dashed border-slate-300 bg-slate-50 text-slate-500 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-400',
}

function chipClass(on) {
  return on
    ? 'border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-200'
    : 'border-slate-200 text-slate-600 hover:border-slate-300 dark:border-slate-700 dark:text-slate-300 dark:hover:border-slate-500'
}
</script>

<template>
  <div class="space-y-4">
    <!-- 进度与"补齐" -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="min-w-48 flex-1 space-y-1.5">
        <p class="text-sm text-slate-600 dark:text-slate-300">
          已下载 <b class="text-slate-900 dark:text-slate-100">{{ doneCount }}</b> 集
          <template v-if="queuedCount"> · 下载中 {{ queuedCount }} 集</template>
          <template v-if="grouped.latest"> · 资源已出到第 {{ grouped.latest }} 集</template>
        </p>
        <div v-if="episodeCount" class="flex h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
          <div class="bg-emerald-500" :style="{ width: `${(doneCount / episodeCount) * 100}%` }" />
          <div class="bg-indigo-500" :style="{ width: `${(queuedCount / episodeCount) * 100}%` }" />
        </div>
      </div>
      <button
        type="button"
        :disabled="!readyEpisodes.length || filling || loading"
        class="h-11 rounded-xl bg-indigo-600 px-4 text-sm font-semibold text-white transition hover:bg-indigo-500 disabled:bg-slate-300 disabled:text-slate-600 dark:disabled:bg-slate-700 dark:disabled:text-slate-300"
        @click="fillAll"
      >
        {{ filling ? '正在加入…' : readyEpisodes.length ? `补齐 ${readyEpisodes.length} 集（按偏好）` : '没有可补的集' }}
      </button>
    </div>

    <!-- 偏好 -->
    <div
      class="flex flex-wrap items-center gap-x-6 gap-y-2.5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 dark:border-slate-800 dark:bg-slate-950"
    >
      <span class="text-xs font-medium text-slate-500 dark:text-slate-400">我的偏好</span>
      <div class="flex items-center gap-1.5">
        <span class="mr-0.5 text-xs text-slate-500 dark:text-slate-400">字幕</span>
        <button
          v-for="v in ['简体', '繁体']"
          :key="v"
          type="button"
          class="h-8 rounded-full border px-3 text-xs transition"
          :class="chipClass(prefs.subtitle === v)"
          @click="setPref('subtitle', v)"
        >
          {{ v }}
        </button>
      </div>
      <div class="flex items-center gap-1.5">
        <span class="mr-0.5 text-xs text-slate-500 dark:text-slate-400">画质</span>
        <button
          v-for="v in ['1080p', '720p']"
          :key="v"
          type="button"
          class="h-8 rounded-full border px-3 text-xs transition"
          :class="chipClass(prefs.resolution === v)"
          @click="setPref('resolution', v)"
        >
          {{ v }}
        </button>
      </div>
      <div class="flex flex-wrap items-center gap-1.5">
        <span class="mr-0.5 text-xs text-slate-500 dark:text-slate-400">字幕组</span>
        <button
          type="button"
          class="h-8 rounded-full border px-3 text-xs transition"
          :class="chipClass(!prefs.subgroup)"
          @click="setPref('subgroup', '')"
        >
          自动挑
        </button>
        <button
          v-for="g in subgroupChoices"
          :key="g"
          type="button"
          class="h-8 rounded-full border px-3 text-xs transition"
          :class="chipClass(prefs.subgroup === g)"
          @click="setPref('subgroup', g)"
        >
          {{ g }}
        </button>
      </div>
    </div>
    <p v-if="prefError" class="text-xs text-rose-600 dark:text-rose-400">{{ prefError }}</p>

    <!-- 资源站出错：只是提示，已下载的集照样显示格子、照样能播放 -->
    <div
      v-if="error"
      class="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
    >
      资源站暂时连不上：{{ error }}。可以稍后在下方"换个关键词搜索"里重试。<template v-if="tiles.length">已下载的集照样可以播放。</template>
    </div>

    <!-- 集数格子 -->
    <div v-if="loading && !resources.length && !tasks.length" class="grid grid-cols-[repeat(auto-fill,minmax(4.5rem,1fr))] gap-2.5">
      <div v-for="n in 12" :key="n" class="h-[4.5rem] animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800/70" />
    </div>
    <p
      v-else-if="!tiles.length && !error"
      class="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500 dark:border-slate-700 dark:text-slate-400"
    >
      还没有找到这部番的资源。可能还没开播，或者资源站用的是别的名字，可以在下方换个关键词试试。
    </p>
    <template v-else-if="tiles.length">
      <div class="grid grid-cols-[repeat(auto-fill,minmax(4.5rem,1fr))] gap-2.5">
        <button
          v-for="t in tiles"
          :key="t.ep"
          type="button"
          class="flex h-[4.5rem] flex-col items-center justify-center gap-0.5 rounded-xl border transition"
          :class="[TILE_CLASS[t.state], t.ep === selectedEp ? 'ring-2 ring-indigo-500 ring-offset-2 ring-offset-white dark:ring-offset-slate-900' : '']"
          :aria-pressed="t.ep === selectedEp"
          @click="selectEpisode(t.ep)"
        >
          <span class="text-lg font-bold leading-none">{{ t.ep }}</span>
          <span class="text-xs opacity-90">{{ t.tag }}</span>
        </button>
      </div>

      <div class="flex flex-wrap gap-4 text-xs text-slate-500 dark:text-slate-400">
        <span class="inline-flex items-center gap-1.5"><i class="inline-block h-2.5 w-2.5 rounded-sm bg-emerald-500" />已下载</span>
        <span class="inline-flex items-center gap-1.5"><i class="inline-block h-2.5 w-2.5 rounded-sm bg-indigo-500" />下载中</span>
        <span class="inline-flex items-center gap-1.5"><i class="inline-block h-2.5 w-2.5 rounded-sm border border-slate-400" />可下载</span>
        <span class="inline-flex items-center gap-1.5"><i class="inline-block h-2.5 w-2.5 rounded-sm border border-dashed border-slate-400" />还没有资源</span>
      </div>

      <!-- 选中这一集 -->
      <div v-if="selectedEp" class="space-y-3 border-t border-slate-100 pt-4 dark:border-slate-800">
        <h3 class="text-base font-bold text-slate-900 dark:text-slate-100">
          第 {{ selected.ep }} 话
          <span v-if="selected.versions.length" class="ml-2 text-xs font-normal text-slate-500 dark:text-slate-400">
            {{ selected.versions.length }} 个版本
          </span>
        </h3>

        <p v-if="selected.state === 'failed' && selected.taskNote" class="text-sm text-rose-600 dark:text-rose-400">
          上次下载出错：{{ selected.taskNote }}。可以换个版本重新下，或到下载页处理。
        </p>

        <!-- 已整理进媒体库：直接用 IINA 播放 -->
        <div
          v-if="selected.state === 'done' && canUseIina"
          class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3.5 dark:border-emerald-800 dark:bg-emerald-950/40"
        >
          <p class="text-sm text-slate-700 dark:text-slate-200">
            {{
              playableTask
                ? '这一集已经在媒体库里了，用 IINA 直接播放（可以拖动进度条）。'
                : '这一集下载好了，正在整理进媒体库，整理好后就能播放。'
            }}
          </p>
          <button
            type="button"
            :disabled="!playableTask || playing"
            class="h-11 min-w-28 rounded-xl bg-emerald-600 px-5 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:bg-slate-300 disabled:text-slate-600 dark:disabled:bg-slate-700 dark:disabled:text-slate-300"
            @click="playInIina"
          >
            {{ playing ? '正在打开…' : '▶ 用 IINA 播放' }}
          </button>
        </div>
        <p v-if="playError" class="text-sm text-rose-600 dark:text-rose-400">播放失败：{{ playError }}</p>

        <div
          v-if="selected.best"
          class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3.5 dark:border-indigo-800 dark:bg-indigo-950/50"
        >
          <div class="min-w-0 space-y-0.5">
            <p class="text-xs text-indigo-700 dark:text-indigo-300">按你的偏好推荐</p>
            <p class="text-base font-semibold text-slate-900 dark:text-slate-100">
              {{ selected.best.parsed?.subgroup || '未知字幕组' }}
            </p>
            <p class="text-sm text-slate-600 dark:text-slate-300">{{ versionSummary(selected.best) }}</p>
            <p v-if="selected.note" class="text-xs text-amber-700 dark:text-amber-400">{{ selected.note }}</p>
          </div>
          <button
            type="button"
            :disabled="selected.state === 'queued' || selected.state === 'done'"
            class="h-11 min-w-28 rounded-xl bg-indigo-600 px-5 text-sm font-semibold text-white transition hover:bg-indigo-500 disabled:bg-slate-300 disabled:text-slate-600 dark:disabled:bg-slate-700 dark:disabled:text-slate-300"
            @click="pushVersion(selected.best, selected.ep)"
          >
            {{ { done: '已下载', queued: '下载中…', failed: '重新下载' }[selected.state] || '下载这一集' }}
          </button>
        </div>
        <p
          v-else
          class="rounded-xl border border-dashed border-slate-300 px-4 py-3.5 text-sm text-slate-500 dark:border-slate-700 dark:text-slate-400"
        >
          {{
            selected.ep > grouped.latest
              ? '这一集还没有资源。追番后，资源一出来就会自动下载。'
              : '资源站里没找到这一集，可能被合并进合集了（见下方"合集和其他资源"）。'
          }}
        </p>

        <p v-if="pushError" class="text-sm text-rose-600 dark:text-rose-400">
          {{ pushError }}
          <RouterLink to="/settings" class="ml-1 underline underline-offset-2">检查下载器设置</RouterLink>
        </p>

        <div v-if="selected.others.length">
          <button
            type="button"
            class="h-9 text-sm font-medium text-indigo-600 hover:underline dark:text-indigo-400"
            @click="showOthers = !showOthers"
          >
            {{ showOthers ? '收起' : '换个版本' }}（另外 {{ selected.others.length }} 个）
          </button>
          <div v-if="showOthers" class="space-y-2">
            <ul class="divide-y divide-slate-100 rounded-xl border border-slate-200 dark:divide-slate-800 dark:border-slate-800">
              <li
                v-for="item in selected.others"
                :key="item.info_hash || item.title"
                class="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5"
              >
                <div class="min-w-0 space-y-0.5">
                  <p class="text-sm text-slate-800 dark:text-slate-200">
                    {{ item.parsed?.subgroup || '未知字幕组' }}
                    <span class="text-slate-500 dark:text-slate-400">· {{ versionSummary(item) }}</span>
                  </p>
                  <p v-if="showRaw" class="break-all text-xs text-slate-500 dark:text-slate-400">{{ item.title }}</p>
                </div>
                <button
                  type="button"
                  :disabled="selected.state === 'queued'"
                  class="h-9 shrink-0 rounded-lg border border-slate-200 px-3 text-xs text-slate-700 transition hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                  @click="pushVersion(item, selected.ep)"
                >
                  用这个版本
                </button>
              </li>
            </ul>
            <button
              type="button"
              class="h-8 text-xs text-slate-500 hover:underline dark:text-slate-400"
              @click="showRaw = !showRaw"
            >
              {{ showRaw ? '隐藏原始标题' : '显示原始标题（排查用）' }}
            </button>
          </div>
        </div>
      </div>
    </template>

    <!-- 合集、认不出集数的资源：少用，收起来 -->
    <details v-if="grouped.others.length" class="rounded-xl border border-slate-200 px-4 py-2 dark:border-slate-800">
      <summary class="cursor-pointer py-1 text-sm text-slate-600 dark:text-slate-300">
        合集和其他资源（{{ grouped.others.length }}）
      </summary>
      <ul class="mt-2 divide-y divide-slate-100 dark:divide-slate-800">
        <li
          v-for="item in grouped.others"
          :key="item.info_hash || item.title"
          class="flex flex-wrap items-center justify-between gap-2 py-2.5"
        >
          <div class="min-w-0 space-y-0.5">
            <p class="text-sm text-slate-800 dark:text-slate-200">
              {{ item.parsed?.subgroup || '未知字幕组' }}
              <span class="text-slate-500 dark:text-slate-400">
                · {{ item.parsed?.is_collection ? '合集' : '集数认不出' }} · {{ versionSummary(item) }}
              </span>
            </p>
            <p class="break-all text-xs text-slate-500 dark:text-slate-400">{{ item.title }}</p>
          </div>
          <button
            type="button"
            :disabled="!(item.magnet || item.torrent_url)"
            class="h-9 shrink-0 rounded-lg border border-slate-200 px-3 text-xs text-slate-700 transition hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            @click="pushVersion(item, 0)"
          >
            下载
          </button>
        </li>
      </ul>
    </details>
  </div>
</template>
