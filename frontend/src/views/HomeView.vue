<!-- 首页：本季每周新番日历（也可切到以前的季度，见 SeasonBrowser），支持按星期切换、搜索筛选、按热度/评分排序，点卡片进入详情页 -->
<script setup>
// 名字给 App.vue 里的 KeepAlive 用（离开后保留页面）；打包后不会自动带上文件名，所以要写明
defineOptions({ name: 'HomeView' })

import { computed, onActivated, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { getCalendar } from '../api'
import AnimeCard from '../components/AnimeCard.vue'
import SeasonBrowser from '../components/SeasonBrowser.vue'
import SeasonPicker from '../components/SeasonPicker.vue'
import { isOlderThan, peek, remember } from '../utils/memo'
import { currentSeason, parsePastSeason, seasonKey } from '../utils/seasons'

const route = useRoute()
const router = useRouter()

// 正在看的以前的季度，写在网址里（/#/?season=2024-07），刷新和返回都不会丢；null 表示本季日历
const pastSeason = ref(null)
const shownSeason = computed(() => pastSeason.value || currentSeason())

watch(
  () => route.query.season,
  (text) => {
    // 首页离开后是保留着的，去别的页面时网址变了也不要跳回本季
    if (route.name === 'home') pastSeason.value = parsePastSeason(text)
  },
  { immediate: true },
)

function changeSeason(season) {
  const key = seasonKey(season)
  const query = parsePastSeason(key) ? { season: key } : {}
  // 第一次离开本季时留一条历史，按“返回”能回来；之后连续翻季度不堆历史
  if (pastSeason.value) router.replace({ path: '/', query })
  else router.push({ path: '/', query })
}

const CALENDAR_MEMO = 'calendar'
const QUIET_REFRESH_AFTER_MS = 10 * 60 * 1000 // 回到首页时，数据超过 10 分钟才悄悄刷新

// JS getDay() 返回 0(周日)~6(周六)，转换为后端约定的 1(周一)~7(周日)
const todayWeekday = ref(new Date().getDay() || 7)

const SHORT_WEEKDAYS = {
  1: '周一',
  2: '周二',
  3: '周三',
  4: '周四',
  5: '周五',
  6: '周六',
  7: '周日',
}

const calendarData = ref(null)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const refreshError = ref('')

const selectedTab = ref(todayWeekday.value) // 1..7 或 'all'
const userSelectedWeekday = ref(false)
const sortBy = ref('watching') // 'watching' | 'score'
const searchQuery = ref('')

async function loadCalendar({ refresh = false, quiet = false } = {}) {
  if (quiet) {
    // 后台悄悄刷新：界面上已经有数据了，不显示转圈，失败也不打扰
    try {
      calendarData.value = remember(CALENDAR_MEMO, await getCalendar(), { persist: true })
    } catch {
      // 保留现有内容
    }
    return
  }
  if (refresh && calendarData.value) {
    refreshing.value = true
    refreshError.value = ''
  } else {
    loading.value = true
    error.value = ''
    refreshError.value = ''
  }

  try {
    calendarData.value = remember(CALENDAR_MEMO, await getCalendar({ refresh }), { persist: true })
  } catch (e) {
    if (calendarData.value) {
      refreshError.value = e.message
    } else {
      error.value = e.message
    }
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

function refreshToday() {
  const weekday = new Date().getDay() || 7
  if (weekday === todayWeekday.value) return
  todayWeekday.value = weekday
  if (!userSelectedWeekday.value) selectedTab.value = weekday
}

function selectTab(key) {
  selectedTab.value = key
  userSelectedWeekday.value = true
}

function onVisibilityChange() {
  if (document.visibilityState === 'visible') refreshToday()
}

onMounted(() => {
  document.addEventListener('visibilitychange', onVisibilityChange)
  // 上次看过的日历先显示出来（关掉网页再打开也有），再到后端拿最新的
  const cached = peek(CALENDAR_MEMO, { persist: true })
  if (cached) {
    calendarData.value = cached.value
    loading.value = false
    loadCalendar({ quiet: true })
  } else {
    loadCalendar()
  }
})

// 从别的页面返回首页时（页面是保留着的），先校正“今天”，数据放久了再悄悄刷新
let firstActivation = true
onActivated(() => {
  refreshToday()
  if (firstActivation) {
    firstActivation = false
    return
  }
  if (calendarData.value && isOlderThan(peek(CALENDAR_MEMO), QUIET_REFRESH_AFTER_MS)) {
    loadCalendar({ quiet: true })
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', onVisibilityChange)
})

const totalCount = computed(() => {
  if (!calendarData.value) return 0
  return calendarData.value.days.reduce((sum, day) => sum + day.items.length, 0)
})

const tabs = computed(() => {
  const days = calendarData.value?.days ?? []
  const weekdayTabs = days.map((day) => ({
    key: day.weekday,
    label: SHORT_WEEKDAYS[day.weekday] || day.name,
    count: day.items.length,
    isToday: day.weekday === todayWeekday.value,
  }))
  return [
    ...weekdayTabs,
    {
      key: 'all',
      label: '全部',
      count: totalCount.value,
      isToday: false,
    },
  ]
})

function matchesQuery(item, keyword) {
  if (!keyword) return true
  return (
    item.title.toLowerCase().includes(keyword) ||
    item.name.toLowerCase().includes(keyword) ||
    item.name_cn.toLowerCase().includes(keyword)
  )
}

function sortItems(items) {
  return [...items].sort((a, b) => {
    if (sortBy.value === 'score') {
      const diff = (b.score ?? -1) - (a.score ?? -1)
      if (diff !== 0) return diff
      return b.watching - a.watching
    }
    const diff = b.watching - a.watching
    if (diff !== 0) return diff
    return (b.score ?? -1) - (a.score ?? -1)
  })
}

const visibleItems = computed(() => {
  if (!calendarData.value) return []
  const rawItems =
    selectedTab.value === 'all'
      ? calendarData.value.days.flatMap((day) => day.items)
      : (calendarData.value.days.find((day) => day.weekday === selectedTab.value)?.items ?? [])

  const keyword = searchQuery.value.trim().toLowerCase()
  const filtered = keyword ? rawItems.filter((item) => matchesQuery(item, keyword)) : rawItems
  return sortItems(filtered)
})

// 当在单日 Tab 中输入关键词搜索时，统计全周匹配数量，方便一键切到「全部」
const allSearchMatchCount = computed(() => {
  if (!calendarData.value || selectedTab.value === 'all') return 0
  const keyword = searchQuery.value.trim().toLowerCase()
  if (!keyword) return 0
  return calendarData.value.days.reduce(
    (sum, day) => sum + day.items.filter((item) => matchesQuery(item, keyword)).length,
    0,
  )
})

const updatedAtFull = computed(() => {
  const iso = calendarData.value?.fetched_at
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
})

const updatedAtLabel = computed(() => {
  const iso = calendarData.value?.fetched_at
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const diffMinutes = Math.floor((Date.now() - date.getTime()) / 60_000)
  if (diffMinutes < 1) return '刚刚'
  if (diffMinutes < 60) return `${diffMinutes} 分钟前`
  const diffHours = Math.floor(diffMinutes / 60)
  if (diffHours < 24) return `${diffHours} 小时前`
  return updatedAtFull.value
})
</script>

<template>
  <div class="space-y-5">
    <!-- 顶部标题与刷新栏 -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="flex flex-wrap items-center gap-2.5">
        <h1 class="text-xl font-bold tracking-tight">{{ pastSeason ? '往季番剧' : '新番日历' }}</h1>
        <span
          v-if="calendarData && !pastSeason"
          class="rounded-full bg-slate-200/80 px-2.5 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300"
        >
          本季共 {{ totalCount }} 部
        </span>
        <SeasonPicker :season="shownSeason" @change="changeSeason" />
      </div>

      <div v-if="!pastSeason" class="flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400">
        <span v-if="updatedAtLabel" :title="`数据获取时间：${updatedAtFull}`">
          更新于 {{ updatedAtLabel }}
        </span>
        <button
          type="button"
          :disabled="loading || refreshing"
          class="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-2xs transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          @click="loadCalendar({ refresh: true })"
        >
          <span :class="{ 'animate-spin': refreshing }">↻</span>
          <span>{{ refreshing ? '刷新中…' : '刷新' }}</span>
        </button>
      </div>
    </div>

    <SeasonBrowser v-if="pastSeason" :season="pastSeason" />

    <!-- 本季日历（看往季时整块不显示） -->
    <template v-else>
      <!-- 降级提示条（Bangumi 暂时不可达，展示旧缓存） -->
      <div
        v-if="calendarData?.stale"
        class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300"
      >
        <span>Bangumi 暂时无法连接，当前显示本地缓存数据。</span>
        <button
          type="button"
          :disabled="refreshing"
          class="font-medium underline underline-offset-2 hover:opacity-80 disabled:opacity-50"
          @click="loadCalendar({ refresh: true })"
        >
          重新刷新
        </button>
      </div>

      <!-- 手动刷新失败提示（保留当前已加载数据） -->
      <div
        v-if="refreshError"
        class="flex items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
      >
        <span>刷新失败：{{ refreshError }}</span>
        <button
          type="button"
          class="shrink-0 font-medium hover:opacity-75"
          aria-label="关闭提示"
          @click="refreshError = ''"
        >
          ✕
        </button>
      </div>

      <!-- 星期切换 Tab + 筛选与排序栏 -->
      <div v-if="calendarData" class="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
        <div class="flex min-w-0 gap-1.5 overflow-x-auto pb-1" role="tablist" aria-label="星期切换">
          <button
            v-for="tab in tabs"
            :key="tab.key"
            type="button"
            role="tab"
            :aria-selected="selectedTab === tab.key"
            class="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm transition"
            :class="
              selectedTab === tab.key
                ? 'bg-indigo-600 font-medium text-white shadow-xs'
                : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800'
            "
            @click="selectTab(tab.key)"
          >
            <span>{{ tab.label }}</span>
            <span
              v-if="tab.isToday"
              class="rounded px-1 text-[10px] font-semibold"
              :class="
                selectedTab === tab.key
                  ? 'bg-white/20 text-white'
                  : 'bg-indigo-50 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300'
              "
            >
              今
            </span>
            <span
              class="text-xs"
              :class="
                selectedTab === tab.key
                  ? 'text-indigo-100'
                  : 'text-slate-400 dark:text-slate-500'
              "
            >
              {{ tab.count }}
            </span>
          </button>
        </div>

        <div class="flex shrink-0 flex-wrap items-center gap-2.5">
          <div class="relative min-w-0 flex-1 sm:w-56 sm:flex-none">
            <input
              v-model="searchQuery"
              type="text"
              placeholder="筛选番剧名称…"
              class="w-full rounded-lg border border-slate-200 bg-white py-1.5 pr-8 pl-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 focus:outline-none dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100 dark:placeholder:text-slate-500"
            />
            <button
              v-if="searchQuery"
              type="button"
              aria-label="清空筛选"
              class="absolute top-1/2 right-2 -translate-y-1/2 rounded p-0.5 text-xs text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
              @click="searchQuery = ''"
            >
              ✕
            </button>
          </div>

          <div
            class="inline-flex shrink-0 rounded-lg border border-slate-200 bg-white p-0.5 dark:border-slate-800 dark:bg-slate-900"
            role="group"
            aria-label="排序方式"
          >
            <button
              type="button"
              class="rounded-md px-2.5 py-1 text-xs font-medium transition"
              :class="
                sortBy === 'watching'
                  ? 'bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900'
                  : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100'
              "
              @click="sortBy = 'watching'"
            >
              按热度
            </button>
            <button
              type="button"
              class="rounded-md px-2.5 py-1 text-xs font-medium transition"
              :class="
                sortBy === 'score'
                  ? 'bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900'
                  : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100'
              "
              @click="sortBy = 'score'"
            >
              按评分
            </button>
          </div>
        </div>
      </div>

      <!-- 首次加载骨架屏 -->
      <div
        v-if="loading && !calendarData"
        class="grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 md:grid-cols-4 lg:grid-cols-5"
      >
        <div
          v-for="n in 10"
          :key="n"
          class="overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"
        >
          <div class="aspect-[3/4] animate-pulse bg-slate-200 dark:bg-slate-800" />
          <div class="space-y-2 p-2.5">
            <div class="h-4 w-4/5 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
            <div class="h-3 w-1/2 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
          </div>
        </div>
      </div>

      <!-- 首次加载失败 -->
      <div
        v-else-if="!loading && error && !calendarData"
        class="rounded-xl border border-rose-200 bg-white p-8 text-center dark:border-rose-900/60 dark:bg-slate-900"
      >
        <p class="text-sm font-medium text-rose-600 dark:text-rose-400">{{ error }}</p>
        <button
          type="button"
          class="mt-4 inline-flex items-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500"
          @click="loadCalendar()"
        >
          重试
        </button>
      </div>

      <!-- 空状态 -->
      <div
        v-else-if="calendarData && visibleItems.length === 0"
        class="rounded-xl border border-slate-200 bg-white p-10 text-center dark:border-slate-800 dark:bg-slate-900"
      >
        <template v-if="searchQuery.trim()">
          <p class="text-sm text-slate-600 dark:text-slate-300">
            当前分组下没有找到匹配「{{ searchQuery.trim() }}」的番剧
          </p>
          <div class="mt-4 flex flex-wrap items-center justify-center gap-2.5">
            <button
              v-if="allSearchMatchCount > 0"
              type="button"
              class="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500"
              @click="selectTab('all')"
            >
              在全部中查看（{{ allSearchMatchCount }} 部）
            </button>
            <button
              type="button"
              class="rounded-lg border border-slate-200 px-3.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
              @click="searchQuery = ''"
            >
              清除筛选
            </button>
          </div>
        </template>
        <p v-else class="text-sm text-slate-500 dark:text-slate-400">这一天暂无新番放送</p>
      </div>

      <!-- 番剧海报卡片网格 -->
      <div
        v-else-if="calendarData"
        class="grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 md:grid-cols-4 lg:grid-cols-5"
      >
        <AnimeCard
          v-for="anime in visibleItems"
          :key="anime.id"
          :anime="anime"
          :weekday-label="selectedTab === 'all' ? SHORT_WEEKDAYS[anime.weekday] || '' : ''"
        />
      </div>
    </template>
  </div>
</template>
