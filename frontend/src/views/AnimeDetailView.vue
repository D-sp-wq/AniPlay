<!-- 番剧详情页：展示封面、简介、评分、标签，后续 Phase 2/3 将在这里集成资源检索与追番订阅 -->
<script setup>
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { getAnimeDetail } from '../api'

const route = useRoute()
const router = useRouter()

const detail = ref(null)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const refreshError = ref('')
const imageFailed = ref(false)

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
  }

  try {
    detail.value = await getAnimeDetail(id, { refresh })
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
    if (id) {
      loadDetail(id)
    }
  },
  { immediate: true },
)
</script>

<template>
  <div class="space-y-5">
    <!-- 顶部返回与刷新栏 -->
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

    <!-- 降级提示 -->
    <div
      v-if="detail?.stale"
      class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300"
    >
      <span>Bangumi 暂时无法连接，当前显示本地缓存数据。</span>
      <button
        type="button"
        :disabled="refreshing"
        class="font-medium underline underline-offset-2 hover:opacity-80 disabled:opacity-50"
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

    <!-- 详情内容 -->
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

            <div class="pt-1">
              <a
                :href="detail.url"
                target="_blank"
                rel="noopener noreferrer"
                class="inline-flex items-center rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              >
                去 Bangumi 查看 ↗
              </a>
            </div>
          </div>
        </div>
      </section>

      <!-- Phase 2/3 资源与追番占位区 -->
      <section
        class="rounded-2xl border border-dashed border-slate-300 bg-white/60 p-6 dark:border-slate-700 dark:bg-slate-900/60"
      >
        <h2 class="text-base font-semibold text-slate-900 dark:text-slate-100">资源检索与追番订阅</h2>
        <p class="mt-1.5 text-sm text-slate-500 dark:text-slate-400">
          下一阶段（Phase 2～3）将在这里接入 Mikan / DMHY 资源检索、字幕组与清晰度筛选、一键推送到 qBittorrent 下载以及自动追番订阅。
        </p>
      </section>
    </template>
  </div>
</template>
