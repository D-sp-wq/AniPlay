<!-- 番剧详情页：展示番剧信息、一键追番订阅，并按集挑选下载（EpisodePicker） -->
<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import EpisodePicker from '../components/EpisodePicker.vue'
import { isMovieEntry } from '../utils/episodes'
import {
  checkSubscription,
  createSubscription,
  deleteSubscription,
  getAnimeDetail,
  getSubscriptions,
  searchResources,
} from '../api'
import { isOlderThan, peek, remember } from '../utils/memo'
import { SOURCE_LABELS, mergeResourceLists } from '../utils/resources'

// 资源检索结果在这次打开网页期间记 5 分钟（和后端的缓存一样长），来回切换番剧时直接显示
const RESOURCE_MEMO_MS = 5 * 60 * 1000
// "全部资源站"时把两个站分开查：动漫花园 1 秒左右就回来，Mikan 常要 5～15 秒，
// 先回来的先显示集数，慢的回来后再补进去。Mikan 排在前面（合并去重时优先留 Mikan 的那条）。
const RESOURCE_SOURCES = ['mikan', 'dmhy']
const PER_SOURCE_LIMIT = 50 // 和后端预检索的参数一致，才能用上它提前查好的结果

const route = useRoute()
const router = useRouter()

const detail = ref(null)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const refreshError = ref('')
const imageFailed = ref(false)
// 点击中文标题 / 简介时切换日文原文
const showJpTitle = ref(false)
const showJpSummary = ref(false)
// 从卡片点进来时带的标题和封面，详情数据到之前先显示，不让用户对着空白等
const preview = ref(null)

const SUMMARY_ORIG_SPLIT_RE = /(?:\r?\n)+\s*(?:\[简介原文\]|【简介原文】|\[原文\]|【原文】|简介原文[:：]?)\s*(?:\r?\n)*/

const summaryParts = computed(() => {
  const raw = detail.value?.summary || ''
  if (!raw) return { zh: '', jp: '' }
  const match = SUMMARY_ORIG_SPLIT_RE.exec(raw)
  if (!match) return { zh: raw.trim(), jp: '' }
  const zh = raw.slice(0, match.index).trim()
  const jp = raw.slice(match.index + match[0].length).trim()
  return { zh: zh || raw.trim(), jp: zh ? jp : '' }
})

const hasAltTitle = computed(() => Boolean(detail.value?.name && detail.value.name !== detail.value.title))

const isMovie = computed(() => {
  if (!detail.value) return false
  return isMovieEntry({
    title: detail.value.title || detail.value.name || '',
    totalEpisodes: detail.value.eps || detail.value.total_episodes || 0,
    tags: detail.value.tags || [],
  })
})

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
const hiddenOtherWorks = ref(0) // 搜到了、但属于同系列别的作品，没有显示的条数
const pendingSources = ref([]) // 还在查的资源站（已经有结果显示时，提示"正在从 Mikan 补充…"）

// 每次加载详情加一；旧请求回来时如果已经换了番，就不再改界面
let detailSeq = 0
const subscriptionReady = ref(false) // 订阅状态确认前不能点追番、也不显示选集，免得动到上一部番

async function loadSubscriptionState(bangumiId, seq) {
  try {
    const list = await getSubscriptions()
    if (seq !== detailSeq) return
    subscriptionReady.value = true
    subscription.value = list.find((s) => s.bangumi_id === Number(bangumiId)) || null
  } catch {
    if (seq === detailSeq) subMessage.value = "无法读取订阅，请刷新重试"
  }
}

// 每次检索加一；结果回来时如果已经有更新的检索（比如换了一部番），就丢掉旧结果
let resourceSearchSeq = 0

async function runResourceSearch({ refresh = false } = {}) {
  const q = resourceQuery.value.trim()
  if (!q) return
  const seq = ++resourceSearchSeq
  const bangumiId = detail.value?.id || preview.value?.id || null
  const title = detail.value?.title || preview.value?.title || ''
  // 手动填的集数偏移会影响后端怎么换算集数，所以也算进来
  const memoKey = `resources:${bangumiId}:${subscription.value?.episode_offset || 0}:${resourceSource.value}:${q}`
  const cached = peek(memoKey)
  if (!refresh && cached && !isOlderThan(cached, RESOURCE_MEMO_MS)) {
    resources.value = cached.value.items
    resourceWarnings.value = cached.value.warnings || []
    hiddenOtherWorks.value = cached.value.hidden || 0
    resourceError.value = ''
    resourceLoading.value = false
    pendingSources.value = []
    return
  }
  const sources = resourceSource.value === 'all' ? RESOURCE_SOURCES : [resourceSource.value]
  const found = {} // 资源站 → 查到的资源
  const warnings = []
  const failures = []
  resources.value = []
  resourceLoading.value = true
  resourceError.value = ''
  resourceWarnings.value = []
  hiddenOtherWorks.value = 0
  pendingSources.value = [...sources]

  await Promise.all(
    sources.map(async (source) => {
      try {
        const res = await searchResources(q, { source, limit: PER_SOURCE_LIMIT, refresh, bangumiId, title })
        if (seq !== resourceSearchSeq) return
        found[source] = res.items
        hiddenOtherWorks.value += res.hidden_other_works || 0
        warnings.push(...(res.warnings || []))
      } catch (e) {
        if (seq === resourceSearchSeq) failures.push(`${SOURCE_LABELS[source] || source}：${e.message}`)
      } finally {
        if (seq === resourceSearchSeq) {
          // 每个站回来就把目前已有的结果合起来显示，不等别的站
          pendingSources.value = pendingSources.value.filter((s) => s !== source)
          resources.value = mergeResourceLists(sources.map((s) => found[s]))
          resourceWarnings.value = [...warnings, ...failures]
        }
      }
    }),
  )
  if (seq !== resourceSearchSeq) return
  resourceLoading.value = false
  if (failures.length === sources.length) {
    // 所有站都失败才算出错；只有一个站失败时，上面的提示条会说明结果可能不全
    resourceError.value = failures.join('；')
    resourceWarnings.value = warnings
    return
  }
  if (!failures.length && !warnings.length) {
    remember(memoKey, { items: resources.value, warnings: [], hidden: hiddenOtherWorks.value })
  }
}

// 追番规则默认值是按哪个标题猜的；同一个标题不重复覆盖（免得冲掉正在填的规则）
let rulesTitle = ''
// 番剧信息到了以后要做的事：填好检索关键词和追番规则的默认值
function applyDetail(data) {
  detail.value = data
  const title = data.title || data.name
  if (resourceQuery.value !== title) {
    resourceQuery.value = title
    runResourceSearch()
  }
  if (rulesTitle !== title) {
    rulesTitle = title
    subRules.value = { ...emptyRules(), season: guessSeason(title) }
  }
}

async function loadDetail(id, { refresh = false } = {}) {
  if (!id) return
  const memoKey = `detail:${id}`
  const seq = ++detailSeq
  refresh = refresh && Boolean(detail.value)
  if (refresh && detail.value) {
    refreshing.value = true
    refreshError.value = ''
  } else {
    loading.value = true
    detail.value = null
    subscription.value = null
    subscriptionReady.value = false
    subBusy.value = false
    error.value = ''
    const fromCard = window.history.state?.anime
    preview.value = fromCard && String(fromCard.id) === String(id) ? fromCard : null
    refreshError.value = ''
    imageFailed.value = false
    showJpTitle.value = false
    showJpSummary.value = false
    resources.value = []
    resourceQuery.value = ''
    rulesTitle = ''
    resourceError.value = ''
    resourceWarnings.value = []
    hiddenOtherWorks.value = 0
    resourceSearchSeq++ // 上一部番还没回来的检索结果作废
    resourceLoading.value = false
    pendingSources.value = []
    subMessage.value = ''
    showRules.value = false
    // 订阅状态只需要番剧编号，不用等番剧信息
    loadSubscriptionState(id, seq)

    // 这次打开网页后看过这部番：先把上次的信息显示出来，下面再到后端拿最新的
    const cached = peek(memoKey)
    if (cached) {
      applyDetail(cached.value)
      loading.value = false
    } else if (preview.value?.title) {
      // 资源检索最慢（手机要去资源站查，要好几秒），先用卡片上的标题开始查，不等番剧信息
      resourceQuery.value = preview.value.title
      runResourceSearch()
    }
  }

  try {
    const data = remember(memoKey, await getAnimeDetail(id, { refresh }))
    if (seq !== detailSeq) return // 已经换到别的番了
    // 点"刷新信息"时，上次没读到订阅状态就再读一次
    if (refresh && !subscriptionReady.value) loadSubscriptionState(id, seq)
    if (refresh) {
      detail.value = data
    } else {
      // 番剧信息到了就先显示页面；标题和卡片上的不一样时才重新检索资源
      applyDetail(data)
    }
  } catch (e) {
    if (seq !== detailSeq) return
    if (detail.value) {
      refreshError.value = e.message
    } else {
      error.value = e.message
    }
  } finally {
    if (seq === detailSeq) {
      loading.value = false
      refreshing.value = false
    }
  }
}

async function toggleSubscription() {
  if (!detail.value || subBusy.value || !subscriptionReady.value) return
  if (subscription.value && subscription.value.bangumi_id !== detail.value.id) return
  const subject = detail.value.id
  subBusy.value = true
  subMessage.value = ''
  try {
    if (subscription.value) {
      await deleteSubscription(subscription.value.id)
      if (subject !== detail.value?.id) return
      subscription.value = null
      subMessage.value = '已取消追番'
    } else {
      const rules = subRules.value
      const created = await createSubscription({
        bangumi_id: detail.value.id,
        title: detail.value.title,
        poster_url: detail.value.cover_large || detail.value.cover,
        season: Math.max(1, Math.floor(Number(rules.season)) || 1),
        // 本季总话数（Bangumi 里的话数）：超过它的集数不会自动下载，防止把连续编号当成本季集数
        max_episode: detail.value.eps || detail.value.total_episodes || 0,
        episode_offset: Math.max(0, Math.floor(Number(rules.episode_offset)) || 0),
        search_keyword: rules.search_keyword,
        subgroup_filter: rules.subgroup_filter,
        resolution_filter: rules.resolution_filter,
        include_keywords: rules.include_keywords,
        exclude_keywords: rules.exclude_keywords,
      })
      if (subject !== detail.value?.id) return
      subscription.value = created
      showRules.value = false
      // 手动填了集数偏移：集数改按它换算，重新取一次资源
      if (created.episode_offset) runResourceSearch()
      subMessage.value = '已加入追番列表，正在检查资源…'
      // 马上检查一次：符合规则的最新一集会自动开始下载，之后每集自动下载
      try {
        const result = await checkSubscription(subscription.value.id)
        if (subject === detail.value?.id) subMessage.value = `已加入追番列表。${result.message}`
      } catch (e) {
        if (subject === detail.value?.id) subMessage.value = `已加入追番列表，但检查失败：${e.message}（稍后会自动重试）`
      }
    }
  } catch (e) {
    if (subject === detail.value?.id) subMessage.value = e.message
  } finally {
    if (subject === detail.value?.id) subBusy.value = false
  }
}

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
      <div class="flex flex-col gap-6 sm:flex-row sm:items-start">
        <!-- 从卡片点进来时，先用卡片上已经加载好的封面和标题顶上 -->
        <div
          class="mx-auto aspect-[3/4] w-44 shrink-0 self-start overflow-hidden rounded-xl bg-slate-200 dark:bg-slate-800 sm:mx-0 sm:w-52"
          :class="{ 'animate-pulse': !preview?.cover }"
        >
          <img
            v-if="preview?.cover"
            :src="preview.cover"
            :alt="preview.title"
            referrerpolicy="no-referrer"
            class="h-full w-full object-cover"
          />
        </div>
        <div class="flex-1 space-y-3">
          <template v-if="preview">
            <h1 class="text-xl font-bold leading-snug text-slate-900 dark:text-slate-100 sm:text-2xl">
              {{ preview.title }}
            </h1>
          </template>
          <template v-else>
            <div class="h-7 w-2/3 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
            <div class="h-4 w-1/3 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
          </template>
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
        <div class="flex flex-col gap-6 sm:flex-row sm:items-start">
          <div
            class="mx-auto aspect-[3/4] w-44 shrink-0 self-start overflow-hidden rounded-xl bg-slate-100 dark:bg-slate-800 sm:mx-0 sm:w-52"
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
                <h1
                  class="text-xl font-bold leading-snug text-slate-900 dark:text-slate-100 sm:text-2xl"
                  :class="hasAltTitle ? 'cursor-pointer select-none transition hover:text-indigo-600 dark:hover:text-indigo-400' : ''"
                  :title="hasAltTitle ? '点击切换日文原名 / 中文名' : ''"
                  @click="hasAltTitle && (showJpTitle = !showJpTitle)"
                >
                  {{ showJpTitle && hasAltTitle ? detail.name : detail.title }}
                </h1>
              </div>

              <div class="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  :disabled="subBusy || !subscriptionReady"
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
                  <span class="text-slate-500 dark:text-slate-400">集数偏移（一般留 0，会按 Bangumi 的编号自动换算；换算不对时才填，如前作 28 集就填 28）</span>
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

            <div v-if="summaryParts.zh" class="space-y-1.5">
              <p
                class="whitespace-pre-line text-sm leading-relaxed text-slate-600 dark:text-slate-300"
                :class="summaryParts.jp ? 'cursor-pointer transition hover:text-slate-900 dark:hover:text-slate-100' : ''"
                :title="summaryParts.jp ? '点击切换中文简介 / 日文原文' : ''"
                @click="summaryParts.jp && (showJpSummary = !showJpSummary)"
              >
                {{ showJpSummary && summaryParts.jp ? summaryParts.jp : summaryParts.zh }}
              </p>
              <button
                v-if="summaryParts.jp"
                type="button"
                class="text-xs text-slate-400 transition hover:text-indigo-600 dark:text-slate-500 dark:hover:text-indigo-400"
                @click="showJpSummary = !showJpSummary"
              >
                {{ showJpSummary ? '当前显示日文原文 · 点击切回中文' : '点击简介可切换日文原文' }}
              </button>
            </div>
            <p v-else class="text-sm text-slate-400 dark:text-slate-500">暂无简介</p>
          </div>
        </div>
      </section>

      <!-- 选集下载 -->
      <section
        class="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900 sm:p-6"
      >
        <div class="flex flex-wrap items-center justify-between gap-3">
          <h2 class="text-base font-bold text-slate-900 dark:text-slate-100">
            {{ isMovie ? '资源下载' : '选集下载' }}
          </h2>
          <RouterLink to="/downloads" class="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400">
            下载管理 →
          </RouterLink>
        </div>

        <div
          v-if="resourceWarnings.length > 0"
          class="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300"
        >
          部分资源站没连上，结果可能不全：{{ resourceWarnings.join('；') }}
        </div>

        <p
          v-if="pendingSources.length && resources.length"
          class="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400"
        >
          <span class="inline-block size-3 animate-spin rounded-full border-2 border-slate-300 border-t-indigo-500" />
          正在从 {{ pendingSources.map((s) => SOURCE_LABELS[s] || s).join('、') }} 补充更多资源…
        </p>

        <p v-if="hiddenOtherWorks" class="text-xs text-slate-500 dark:text-slate-400">
          搜到的资源里有 {{ hiddenOtherWorks }} 条是同系列其他作品的，没有显示
        </p>

        <p v-if="!subscriptionReady" class="text-sm text-slate-500">{{ subMessage || '正在核对订阅与季度…' }}</p>
        <EpisodePicker
          v-else
          :key="detail.id"
          :bangumi-id="detail.id"
          :show-title="detail.title"
          :total-episodes="detail.eps || detail.total_episodes || 0"
          :tags="detail.tags || []"
          :resources="resources"
          :loading="resourceLoading"
          :error="resourceError"
          :season="subscription?.season || subRules.season || 1"
          :offset="subscription?.episode_offset || 0"
          :subscription-id="subscription?.id ?? null"
        />

        <!-- 资源站用的名字和番名不一样时，手动换关键词 -->
        <details class="text-sm">
          <summary class="cursor-pointer text-slate-500 hover:text-indigo-600 dark:text-slate-400 dark:hover:text-indigo-400">
            找不到想要的集？换个关键词搜索
          </summary>
          <form class="mt-3 flex flex-wrap gap-2" @submit.prevent="runResourceSearch({ refresh: true })">
            <input
              v-model="resourceQuery"
              type="text"
              aria-label="资源搜索关键词"
              placeholder="如日文原名或简短的名字"
              class="min-w-48 flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
            <select
              v-model="resourceSource"
              aria-label="资源站"
              class="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
              @change="runResourceSearch()"
            >
              <option value="all">全部资源站</option>
              <option value="mikan">只搜 Mikan</option>
              <option value="dmhy">只搜动漫花园</option>
            </select>
            <button
              type="submit"
              :disabled="resourceLoading || !resourceQuery.trim()"
              class="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:opacity-60"
            >
              {{ resourceLoading ? '搜索中…' : '搜索' }}
            </button>
          </form>
        </details>
      </section>
    </template>
  </div>
</template>
