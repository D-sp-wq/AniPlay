<!-- 番剧详情页：展示番剧信息、一键追番订阅，并集成 Mikan/DMHY 资源搜索与一键下载 -->
<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import {
  checkSubscription,
  createDownload,
  createSubscription,
  deleteSubscription,
  getAnimeDetail,
  getSubscriptions,
  searchResources,
} from '../api'

const route = useRoute()
const router = useRouter()

const detail = ref(null)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const refreshError = ref('')
const imageFailed = ref(false)

// 订阅状态
const subscription = ref(null)
const subBusy = ref(false)
const subMessage = ref('')
const showRules = ref(false)
// 追番规则（订阅时一并保存；留空表示不限制）
const subRules = ref(emptyRules())

function emptyRules() {
  return {
    season: 1,
    episode_offset: 0,
    search_keyword: '',
    subgroup_filter: '',
    resolution_filter: '',
    include_keywords: '',
    exclude_keywords: '',
  }
}

const CHINESE_DIGITS = { 一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 }

// 中文数字（一～九十九）转成数字：十二 → 12，二十三 → 23；认不出返回 0
function chineseToNumber(text) {
  if (!text.includes('十')) return text.length === 1 ? CHINESE_DIGITS[text] || 0 : 0
  const [tens, ones] = text.split('十')
  const tensValue = tens === '' ? 1 : CHINESE_DIGITS[tens] || 0
  const onesValue = ones === '' ? 0 : CHINESE_DIGITS[ones] || 0
  return tensValue && (ones === '' || onesValue) ? tensValue * 10 + onesValue : 0
}

// Bangumi 的续作是单独的条目，标题里常带“第二季”。资源标题里的季度必须和订阅的季度一致，这里先猜一个
function guessSeason(title) {
  const match =
    /第\s*([一二三四五六七八九十\d]{1,3})\s*[季期]|(\d{1,2})(?:st|nd|rd|th)\s+Season|Season\s*(\d{1,2})|\bS(\d{1,2})\b/i.exec(
      title || '',
    )
  if (!match) return 1
  const raw = match[1] || match[2] || match[3] || match[4]
  const value = /^\d+$/.test(raw) ? Number(raw) : chineseToNumber(raw)
  return value >= 1 && value <= 99 ? value : 1
}

// 资源检索状态
const resourceQuery = ref('')
const resourceSource = ref('all') // 'all' | 'mikan' | 'dmhy'
const resourceLoading = ref(false)
const resourceError = ref('')
const resourceWarnings = ref([])
const resources = ref([])
const allSubgroups = ref([])
const allResolutions = ref([])
const selectedSubgroup = ref('')
const selectedResolution = ref('')

// 单条资源下载状态：key 为 info_hash 或 title
const downloadStates = ref({}) // { [key]: { status: 'loading'|'done'|'dup'|'error', label: '' } }
const downloadError = ref('')
const copiedKey = ref('')

async function loadSubscriptionState(bangumiId) {
  try {
    const list = await getSubscriptions()
    subscription.value = list.find((s) => s.bangumi_id === Number(bangumiId)) || null
  } catch {
    subscription.value = null
  }
}

async function runResourceSearch() {
  const q = resourceQuery.value.trim()
  if (!q) return
  resourceLoading.value = true
  resourceError.value = ''
  downloadError.value = ''
  resourceWarnings.value = []
  try {
    const res = await searchResources(q, { source: resourceSource.value, limit: 50 })
    resources.value = res.items
    resourceWarnings.value = res.warnings || []
    allSubgroups.value = res.subgroups || []
    allResolutions.value = res.resolutions || []
    selectedSubgroup.value = ''
    selectedResolution.value = ''
  } catch (e) {
    resourceError.value = e.message
  } finally {
    resourceLoading.value = false
  }
}

async function loadDetail(id, { refresh = false } = {}) {
  if (!id) return
  if (refresh && detail.value) {
    refreshing.value = true
    refreshError.value = ''
  } else {
    loading.value = true
    detail.value = null
    error.value = ''
    refreshError.value = ''
    imageFailed.value = false
    resources.value = []
    resourceError.value = ''
    resourceWarnings.value = []
    subMessage.value = ''
  }

  try {
    const data = await getAnimeDetail(id, { refresh })
    detail.value = data
    if (!refresh) {
      resourceQuery.value = data.title || data.name
      subRules.value = { ...emptyRules(), season: guessSeason(data.title || data.name) }
      showRules.value = false
      await Promise.all([loadSubscriptionState(data.id), runResourceSearch()])
    }
  } catch (e) {
    if (detail.value) {
      refreshError.value = e.message
    } else {
      error.value = e.message
    }
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

async function toggleSubscription() {
  if (!detail.value || subBusy.value) return
  subBusy.value = true
  subMessage.value = ''
  try {
    if (subscription.value) {
      await deleteSubscription(subscription.value.id)
      subscription.value = null
      subMessage.value = '已取消追番'
    } else {
      const rules = subRules.value
      subscription.value = await createSubscription({
        bangumi_id: detail.value.id,
        title: detail.value.title,
        poster_url: detail.value.cover_large || detail.value.cover,
        season: Math.max(1, Math.floor(Number(rules.season)) || 1),
        // 本季总话数（Bangumi 里的话数）：超过它的集数不会自动下载，防止把连续编号当成本季集数
        max_episode: detail.value.eps || detail.value.total_episodes || 0,
        episode_offset: Math.max(0, Math.floor(Number(rules.episode_offset)) || 0),
        search_keyword: rules.search_keyword,
        // 规则没填时，沿用下面资源列表里点选的字幕组 / 清晰度
        subgroup_filter: rules.subgroup_filter || selectedSubgroup.value,
        resolution_filter: rules.resolution_filter || selectedResolution.value,
        include_keywords: rules.include_keywords,
        exclude_keywords: rules.exclude_keywords,
      })
      showRules.value = false
      subMessage.value = '已加入追番列表，正在检查资源…'
      // 马上检查一次：符合规则的最新一集会自动开始下载，之后每集自动下载
      try {
        const result = await checkSubscription(subscription.value.id)
        subMessage.value = `已加入追番列表。${result.message}`
      } catch (e) {
        subMessage.value = `已加入追番列表，但检查失败：${e.message}（稍后会自动重试）`
      }
    }
  } catch (e) {
    subMessage.value = e.message
  } finally {
    subBusy.value = false
  }
}

function resourceKey(item) {
  return item.info_hash || item.magnet || item.torrent_url || item.title
}

async function pushDownload(item) {
  const key = resourceKey(item)
  const target = item.magnet || item.torrent_url
  if (!target) return

  downloadError.value = ''
  downloadStates.value = {
    ...downloadStates.value,
    [key]: { status: 'loading', label: '推送中…' },
  }
  try {
    await createDownload({
      raw_title: item.title,
      magnet_or_torrent: target,
      bangumi_id: detail.value?.id ?? null,
      episode: item.parsed?.episode ?? null,
      info_hash: item.info_hash ?? null,
      subscription_id: subscription.value?.id ?? null,
      show_title: detail.value?.title ?? null,
    })
    downloadStates.value = {
      ...downloadStates.value,
      [key]: { status: 'done', label: '✓ 已推送' },
    }
  } catch (e) {
    const isDup = e.status === 409
    if (!isDup) {
      downloadError.value = e.message
    }
    downloadStates.value = {
      ...downloadStates.value,
      [key]: {
        status: isDup ? 'dup' : 'error',
        label: isDup ? '已在队列' : '重试',
      },
    }
  }
}

async function copyLink(item) {
  const link = item.magnet || item.torrent_url
  if (!link || !navigator.clipboard) return
  try {
    await navigator.clipboard.writeText(link)
    const key = resourceKey(item)
    copiedKey.value = key
    setTimeout(() => {
      if (copiedKey.value === key) copiedKey.value = ''
    }, 1500)
  } catch {
    // 剪贴板不可用时静默忽略
  }
}

const filteredResources = computed(() => {
  return resources.value.filter((item) => {
    if (selectedSubgroup.value && item.parsed?.subgroup !== selectedSubgroup.value) return false
    if (selectedResolution.value && item.parsed?.resolution !== selectedResolution.value) return false
    return true
  })
})

function goBack() {
  if (window.history.length > 1) {
    router.back()
  } else {
    router.push('/')
  }
}

watch(
  () => route.params.id,
  (id) => {
    if (id) loadDetail(id)
  },
  { immediate: true },
)
</script>

<template>
  <div class="space-y-5">
    <!-- 顶部返回与刷新 -->
    <div class="flex items-center justify-between gap-3">
      <button
        type="button"
        class="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
        @click="goBack"
      >
        ← 返回
      </button>

      <button
        v-if="detail"
        type="button"
        :disabled="refreshing"
        class="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
        @click="loadDetail(route.params.id, { refresh: true })"
      >
        <span :class="{ 'animate-spin': refreshing }">↻</span>
        <span>{{ refreshing ? '刷新中…' : '刷新信息' }}</span>
      </button>
    </div>

    <div
      v-if="detail?.stale"
      class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300"
    >
      <span>Bangumi 暂时无法连接，当前显示本地缓存数据。</span>
      <button
        type="button"
        :disabled="refreshing"
        class="font-medium underline underline-offset-2"
        @click="loadDetail(route.params.id, { refresh: true })"
      >
        重新刷新
      </button>
    </div>

    <div
      v-if="refreshError"
      class="flex items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
    >
      <span>刷新失败：{{ refreshError }}</span>
      <button type="button" class="shrink-0 font-medium" @click="refreshError = ''">✕</button>
    </div>

    <!-- 加载骨架 -->
    <div
      v-if="loading"
      class="rounded-2xl border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900"
    >
      <div class="flex flex-col gap-6 sm:flex-row">
        <div class="mx-auto aspect-[3/4] w-44 shrink-0 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800 sm:mx-0" />
        <div class="flex-1 space-y-3">
          <div class="h-7 w-2/3 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
          <div class="h-4 w-1/3 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
          <div class="h-24 w-full animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
        </div>
      </div>
    </div>

    <!-- 加载失败 -->
    <div
      v-else-if="error"
      class="rounded-2xl border border-rose-200 bg-white p-8 text-center dark:border-rose-900/60 dark:bg-slate-900"
    >
      <p class="text-sm font-medium text-rose-600 dark:text-rose-400">{{ error }}</p>
      <button
        type="button"
        class="mt-4 inline-flex items-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500"
        @click="loadDetail(route.params.id)"
      >
        重试
      </button>
    </div>

    <!-- 详情卡片 + 资源检索面板 -->
    <template v-else-if="detail">
      <section
        class="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900 sm:p-6"
      >
        <div class="flex flex-col gap-6 sm:flex-row">
          <div
            class="mx-auto aspect-[3/4] w-44 shrink-0 overflow-hidden rounded-xl bg-slate-100 dark:bg-slate-800 sm:mx-0 sm:w-52"
          >
            <img
              v-if="(detail.cover_large || detail.cover) && !imageFailed"
              :src="detail.cover_large || detail.cover"
              :alt="detail.title"
              referrerpolicy="no-referrer"
              class="h-full w-full object-cover"
              @error="imageFailed = true"
            />
            <div
              v-else
              class="flex h-full w-full items-center justify-center px-3 text-center text-xs text-slate-400 dark:text-slate-500"
            >
              暂无封面
            </div>
          </div>

          <div class="min-w-0 flex-1 space-y-4">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h1 class="text-xl font-bold leading-snug text-slate-900 dark:text-slate-100 sm:text-2xl">
                  {{ detail.title }}
                </h1>
                <p
                  v-if="detail.name && detail.name !== detail.title"
                  class="mt-1 text-sm text-slate-500 dark:text-slate-400"
                >
                  {{ detail.name }}
                </p>
              </div>

              <div class="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  :disabled="subBusy"
                  class="inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-sm font-medium transition disabled:opacity-60"
                  :class="
                    subscription
                      ? 'border border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                      : 'bg-indigo-600 text-white hover:bg-indigo-500'
                  "
                  @click="toggleSubscription"
                >
                  <span>{{ subscription ? '✓ 已在追番' : '+ 一键追番' }}</span>
                </button>
                <a
                  :href="detail.url"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="inline-flex items-center rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                >
                  Bangumi ↗
                </a>
              </div>
            </div>

            <p v-if="subMessage" class="text-xs font-medium text-indigo-600 dark:text-indigo-400">
              {{ subMessage }}
            </p>

            <!-- 追番规则：订阅前设置；订阅后到「追番」页修改 -->
            <div v-if="!subscription" class="text-xs">
              <button
                type="button"
                class="font-medium text-slate-500 hover:text-indigo-600 dark:text-slate-400 dark:hover:text-indigo-400"
                @click="showRules = !showRules"
              >
                {{ showRules ? '收起追番规则 ▴' : '设置追番规则（字幕组、清晰度、关键词）▾' }}
              </button>
              <form
                v-if="showRules"
                class="mt-2 grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-950 sm:grid-cols-2"
                @submit.prevent
              >
                <label class="space-y-1">
                  <span class="text-slate-500 dark:text-slate-400">季度（资源标题里的季度要和它一致）</span>
                  <input
                    v-model.number="subRules.season"
                    type="number"
                    min="1"
                    max="99"
                    class="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                  />
                </label>
                <label class="space-y-1">
                  <span class="text-slate-500 dark:text-slate-400">集数偏移（续作的资源用连续编号时填，如前作 28 集就填 28；一般留 0）</span>
                  <input
                    v-model.number="subRules.episode_offset"
                    type="number"
                    min="0"
                    max="999"
                    class="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                  />
                </label>
                <label class="space-y-1">
                  <span class="text-slate-500 dark:text-slate-400">搜索关键词（留空用番名）</span>
                  <input
                    v-model="subRules.search_keyword"
                    type="text"
                    :placeholder="detail.title"
                    class="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                  />
                </label>
                <label class="space-y-1">
                  <span class="text-slate-500 dark:text-slate-400">字幕组（可写多个，逗号隔开，靠前的优先）</span>
                  <input
                    v-model="subRules.subgroup_filter"
                    type="text"
                    placeholder="如 ANi，LoliHouse"
                    class="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                  />
                </label>
                <label class="space-y-1">
                  <span class="text-slate-500 dark:text-slate-400">清晰度（可写多个）</span>
                  <input
                    v-model="subRules.resolution_filter"
                    type="text"
                    placeholder="如 1080p"
                    class="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                  />
                </label>
                <label class="space-y-1">
                  <span class="text-slate-500 dark:text-slate-400">必须包含（每个词都要有）</span>
                  <input
                    v-model="subRules.include_keywords"
                    type="text"
                    placeholder="如 简日"
                    class="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                  />
                </label>
                <label class="space-y-1">
                  <span class="text-slate-500 dark:text-slate-400">排除（出现任一个就不要）</span>
                  <input
                    v-model="subRules.exclude_keywords"
                    type="text"
                    placeholder="如 HEVC"
                    class="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                  />
                </label>
                <p class="text-slate-500 dark:text-slate-400 sm:col-span-2">
                  点「一键追番」后会先下载当前最新的一集，之后每集更新时自动下载；更早的集数不会补下，需要的话在下面手动选。合集和认不出集数的资源不会自动下载。
                </p>
              </form>
            </div>

            <dl class="flex flex-wrap gap-x-6 gap-y-2 text-sm">
              <div>
                <dt class="text-xs text-slate-400 dark:text-slate-500">评分</dt>
                <dd class="font-semibold text-amber-600 dark:text-amber-400">
                  {{ detail.score != null ? `★ ${detail.score.toFixed(1)}` : '暂无评分' }}
                </dd>
              </div>
              <div v-if="detail.rank">
                <dt class="text-xs text-slate-400 dark:text-slate-500">排名</dt>
                <dd class="font-medium">#{{ detail.rank }}</dd>
              </div>
              <div>
                <dt class="text-xs text-slate-400 dark:text-slate-500">在看</dt>
                <dd class="font-medium">{{ detail.watching.toLocaleString() }} 人</dd>
              </div>
              <div v-if="detail.eps || detail.total_episodes">
                <dt class="text-xs text-slate-400 dark:text-slate-500">话数</dt>
                <dd class="font-medium">{{ detail.eps || detail.total_episodes }} 话</dd>
              </div>
              <div v-if="detail.air_date">
                <dt class="text-xs text-slate-400 dark:text-slate-500">首播</dt>
                <dd class="font-medium">{{ detail.air_date }}</dd>
              </div>
            </dl>

            <div v-if="detail.tags.length > 0" class="flex flex-wrap gap-1.5">
              <RouterLink
                v-for="tag in detail.tags"
                :key="tag.name"
                :to="{ path: '/search', query: { q: tag.name } }"
                class="rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-700 transition hover:bg-indigo-50 hover:text-indigo-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-indigo-950 dark:hover:text-indigo-300"
              >
                {{ tag.name }}
              </RouterLink>
            </div>

            <p
              v-if="detail.summary"
              class="whitespace-pre-line text-sm leading-relaxed text-slate-600 dark:text-slate-300"
            >
              {{ detail.summary }}
            </p>
            <p v-else class="text-sm text-slate-400 dark:text-slate-500">暂无简介</p>
          </div>
        </div>
      </section>

      <!-- 资源检索与一键下载面板 -->
      <section
        class="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900 sm:p-6"
      >
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 class="text-base font-bold text-slate-900 dark:text-slate-100">资源检索与下载</h2>
            <p class="text-xs text-slate-500 dark:text-slate-400">
              聚合 Mikan（蜜柑计划）与 DMHY（动漫花园），自动解析字幕组与清晰度并推送到 qBittorrent。
            </p>
          </div>
          <RouterLink
            to="/downloads"
            class="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
          >
            前往下载管理 →
          </RouterLink>
        </div>

        <!-- 搜索关键词与来源选择 -->
        <form class="flex flex-wrap gap-2" @submit.prevent="runResourceSearch">
          <input
            v-model="resourceQuery"
            type="text"
            placeholder="资源搜索关键词…"
            class="min-w-48 flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          />
          <select
            v-model="resourceSource"
            class="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
            @change="runResourceSearch"
          >
            <option value="all">全部来源</option>
            <option value="mikan">仅 Mikan</option>
            <option value="dmhy">仅 DMHY</option>
          </select>
          <button
            type="submit"
            :disabled="resourceLoading || !resourceQuery.trim()"
            class="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:opacity-60"
          >
            {{ resourceLoading ? '检索中…' : '搜索资源' }}
          </button>
        </form>

        <!-- 部分源警告 -->
        <div
          v-if="resourceWarnings.length > 0"
          class="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300"
        >
          {{ resourceWarnings.join('；') }}
        </div>

        <!-- 推送下载失败提示条（避免长报错撑爆按钮） -->
        <div
          v-if="downloadError"
          class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
        >
          <span>下载推送失败：{{ downloadError }}</span>
          <div class="flex items-center gap-3">
            <RouterLink to="/settings" class="font-semibold underline underline-offset-2">
              前往设置配置下载器 →
            </RouterLink>
            <button
              type="button"
              aria-label="关闭错误提示"
              class="font-medium hover:opacity-75"
              @click="downloadError = ''"
            >
              ✕
            </button>
          </div>
        </div>

        <!-- 字幕组与分辨率快速筛选 -->
        <div v-if="allSubgroups.length > 0 || allResolutions.length > 0" class="flex flex-wrap items-center gap-2">
          <button
            type="button"
            class="rounded-lg px-2.5 py-1 text-xs transition"
            :class="
              !selectedSubgroup && !selectedResolution
                ? 'bg-slate-900 font-medium text-white dark:bg-slate-100 dark:text-slate-900'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300'
            "
            @click="selectedSubgroup = ''; selectedResolution = ''"
          >
            全部 ({{ resources.length }})
          </button>
          <button
            v-for="res in allResolutions"
            :key="res"
            type="button"
            class="rounded-lg px-2.5 py-1 text-xs transition"
            :class="
              selectedResolution === res
                ? 'bg-indigo-600 font-medium text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300'
            "
            @click="selectedResolution = selectedResolution === res ? '' : res"
          >
            {{ res }}
          </button>
          <button
            v-for="sub in allSubgroups.slice(0, 10)"
            :key="sub"
            type="button"
            class="rounded-lg px-2.5 py-1 text-xs transition"
            :class="
              selectedSubgroup === sub
                ? 'bg-violet-600 font-medium text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300'
            "
            @click="selectedSubgroup = selectedSubgroup === sub ? '' : sub"
          >
            {{ sub }}
          </button>
        </div>

        <!-- 资源列表状态 -->
        <div v-if="resourceLoading" class="space-y-2.5">
          <div
            v-for="n in 4"
            :key="n"
            class="h-16 animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800/70"
          />
        </div>

        <div
          v-else-if="resourceError"
          class="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
        >
          {{ resourceError }}
        </div>

        <div
          v-else-if="filteredResources.length === 0"
          class="rounded-xl border border-slate-200 bg-slate-50/70 p-6 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-950/50 dark:text-slate-400"
        >
          暂无匹配的资源，可以尝试缩短或修改上方搜索关键词（如改用日文原名或简短关键词）。
        </div>

        <ul v-else class="divide-y divide-slate-100 dark:divide-slate-800">
          <li
            v-for="item in filteredResources"
            :key="resourceKey(item)"
            class="flex flex-col justify-between gap-3 py-3 sm:flex-row sm:items-center"
          >
            <div class="min-w-0 space-y-1.5">
              <p class="break-all text-sm font-medium text-slate-900 dark:text-slate-100">
                {{ item.title }}
              </p>
              <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
                <span
                  class="rounded px-1.5 py-0.5 font-medium uppercase"
                  :class="
                    item.source === 'mikan'
                      ? 'bg-orange-100 text-orange-700 dark:bg-orange-950/60 dark:text-orange-300'
                      : 'bg-sky-100 text-sky-700 dark:bg-sky-950/60 dark:text-sky-300'
                  "
                >
                  {{ item.source }}
                </span>
                <span
                  v-if="item.parsed?.subgroup"
                  class="rounded bg-violet-100 px-1.5 py-0.5 font-medium text-violet-700 dark:bg-violet-950/60 dark:text-violet-300"
                >
                  {{ item.parsed.subgroup }}
                </span>
                <span
                  v-if="item.parsed?.episode"
                  class="rounded bg-indigo-100 px-1.5 py-0.5 font-medium text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300"
                >
                  第 {{ item.parsed.episode }} 话
                </span>
                <span
                  v-else-if="item.parsed?.is_collection"
                  class="rounded bg-emerald-100 px-1.5 py-0.5 font-medium text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                >
                  合集
                </span>
                <span
                  v-if="item.parsed?.resolution"
                  class="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                >
                  {{ item.parsed.resolution }}
                </span>
                <span
                  v-if="item.parsed?.codec"
                  class="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                >
                  {{ item.parsed.codec }}
                </span>
                <span
                  v-if="item.parsed?.subtitle"
                  class="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                >
                  {{ item.parsed.subtitle }}
                </span>
                <span v-if="item.size" class="text-slate-500 dark:text-slate-400">
                  {{ item.size }}
                </span>
              </div>
            </div>

            <div class="flex shrink-0 items-center gap-2">
              <button
                type="button"
                class="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-600 transition hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                @click="copyLink(item)"
              >
                {{ copiedKey === resourceKey(item) ? '已复制' : '复制链接' }}
              </button>
              <button
                type="button"
                :disabled="downloadStates[resourceKey(item)]?.status === 'loading'"
                class="shrink-0 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium text-white transition disabled:opacity-60"
                :class="{
                  'bg-indigo-600 hover:bg-indigo-500': !downloadStates[resourceKey(item)] || downloadStates[resourceKey(item)]?.status === 'loading',
                  'bg-rose-600 hover:bg-rose-500': downloadStates[resourceKey(item)]?.status === 'error',
                  'bg-emerald-600': downloadStates[resourceKey(item)]?.status === 'done',
                  'bg-slate-500': downloadStates[resourceKey(item)]?.status === 'dup',
                }"
                @click="pushDownload(item)"
              >
                {{ downloadStates[resourceKey(item)]?.label || '一键下载' }}
              </button>
            </div>
          </li>
        </ul>
      </section>
    </template>
  </div>
</template>
