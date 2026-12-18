<!-- 追番管理页：查看、启用/暂停、编辑过滤规则（字幕组/清晰度/关键词）或取消追番订阅 -->
<script setup>
import { onMounted, ref } from 'vue'

import {
  checkAllSubscriptions,
  checkSubscription,
  deleteSubscription,
  getSubscriptions,
  updateSubscription,
} from '../api'

const loading = ref(true)
const error = ref('')
const subscriptions = ref([])
const editingId = ref(null)
const editForm = ref({
  search_keyword: '',
  source: 'all',
  subgroup_filter: '',
  resolution_filter: '',
  include_keywords: '',
  exclude_keywords: '',
  season: 1,
  episode_offset: 0,
  max_episode: 0,
})
const saving = ref(false)
const checkingId = ref(null) // 正在检查的订阅 id；'all' 表示全部
const checkMessages = ref({}) // { [订阅 id]: 刚刚检查的结果说明 }
const checkAllMessage = ref('')

async function loadList() {
  loading.value = true
  error.value = ''
  try {
    subscriptions.value = await getSubscriptions()
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function toggleEnabled(sub) {
  try {
    const updated = await updateSubscription(sub.id, { enabled: !sub.enabled })
    const idx = subscriptions.value.findIndex((s) => s.id === sub.id)
    if (idx !== -1) subscriptions.value[idx] = updated
  } catch (e) {
    error.value = e.message
  }
}

function startEdit(sub) {
  editingId.value = sub.id
  editForm.value = {
    search_keyword: sub.search_keyword || '',
    source: sub.source || 'all',
    subgroup_filter: sub.subgroup_filter || '',
    resolution_filter: sub.resolution_filter || '',
    include_keywords: sub.include_keywords || '',
    exclude_keywords: sub.exclude_keywords || '',
    season: sub.season || 1,
    episode_offset: sub.episode_offset || 0,
    max_episode: sub.max_episode || 0,
  }
}

async function saveEdit(sub) {
  saving.value = true
  error.value = ''
  try {
    // 数字框被清空时是 ''，转成合法的数字再提交
    const payload = {
      ...editForm.value,
      season: Math.max(1, Math.floor(Number(editForm.value.season)) || 1),
      episode_offset: Math.max(0, Math.floor(Number(editForm.value.episode_offset)) || 0),
      max_episode: Math.max(0, Math.floor(Number(editForm.value.max_episode)) || 0),
    }
    const updated = await updateSubscription(sub.id, payload)
    const idx = subscriptions.value.findIndex((s) => s.id === sub.id)
    if (idx !== -1) subscriptions.value[idx] = updated
    editingId.value = null
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
  }
}

// 把数据库里的 UTC 时间（2026-12-18 08:55:30）显示成本地时间
function formatTime(value) {
  if (!value) return ''
  const date = new Date(value.replace(' ', 'T') + 'Z')
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString([], { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

async function checkNow(sub) {
  if (checkingId.value) return
  checkingId.value = sub.id
  error.value = ''
  try {
    const result = await checkSubscription(sub.id)
    checkMessages.value = { ...checkMessages.value, [sub.id]: result.message }
    await loadList()
  } catch (e) {
    error.value = e.message
  } finally {
    checkingId.value = null
  }
}

async function checkAll() {
  if (checkingId.value) return
  checkingId.value = 'all'
  error.value = ''
  checkAllMessage.value = ''
  try {
    const result = await checkAllSubscriptions()
    checkAllMessage.value = `已检查 ${result.checked} 部，新推送 ${result.downloaded} 集下载${
      result.errors ? `，${result.errors} 部出错（见各卡片说明）` : ''
    }`
    checkMessages.value = {}
    await loadList()
  } catch (e) {
    error.value = e.message
  } finally {
    checkingId.value = null
  }
}

async function removeSub(sub) {
  try {
    await deleteSubscription(sub.id)
    subscriptions.value = subscriptions.value.filter((s) => s.id !== sub.id)
  } catch (e) {
    error.value = e.message
  }
}

onMounted(loadList)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-xl font-bold tracking-tight">追番管理</h1>
        <p class="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
          在番剧详情页点击「+ 一键追番」即可加入这里，支持配置偏好字幕组与清晰度规则。
        </p>
      </div>
      <div v-if="!loading" class="flex items-center gap-2">
        <button
          v-if="subscriptions.length"
          type="button"
          :disabled="checkingId !== null"
          class="rounded-lg border border-slate-200 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
          @click="checkAll"
        >
          {{ checkingId === 'all' ? '检查中…' : '立即检查全部' }}
        </button>
        <span
          class="rounded-full bg-slate-200/80 px-2.5 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300"
        >
          共 {{ subscriptions.length }} 部
        </span>
      </div>
    </div>

    <p v-if="checkAllMessage" class="text-xs font-medium text-indigo-600 dark:text-indigo-400">
      {{ checkAllMessage }}
    </p>

    <div
      v-if="error"
      class="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
    >
      {{ error }}
    </div>

    <div v-if="loading" class="grid gap-4 sm:grid-cols-2">
      <div v-for="n in 4" :key="n" class="h-36 animate-pulse rounded-2xl bg-slate-200/70 dark:bg-slate-800/70" />
    </div>

    <div
      v-else-if="subscriptions.length === 0"
      class="rounded-2xl border border-slate-200 bg-white p-10 text-center dark:border-slate-800 dark:bg-slate-900"
    >
      <p class="text-sm text-slate-500 dark:text-slate-400">还没有订阅任何番剧。</p>
      <RouterLink
        to="/"
        class="mt-4 inline-flex items-center rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500"
      >
        浏览本季新番
      </RouterLink>
    </div>

    <div v-else class="grid gap-4 md:grid-cols-2">
      <article
        v-for="sub in subscriptions"
        :key="sub.id"
        class="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900"
      >
        <div class="flex gap-4">
          <RouterLink
            :to="`/anime/${sub.bangumi_id}`"
            class="aspect-[3/4] w-20 shrink-0 overflow-hidden rounded-xl bg-slate-100 dark:bg-slate-800"
          >
            <img
              v-if="sub.poster_url"
              :src="sub.poster_url"
              :alt="sub.title"
              referrerpolicy="no-referrer"
              class="h-full w-full object-cover"
            />
          </RouterLink>

          <div class="min-w-0 flex-1 space-y-2">
            <div class="flex items-start justify-between gap-2">
              <RouterLink
                :to="`/anime/${sub.bangumi_id}`"
                class="line-clamp-2 text-sm font-bold text-slate-900 hover:text-indigo-600 dark:text-slate-100 dark:hover:text-indigo-400"
              >
                {{ sub.title }}
              </RouterLink>
              <button
                type="button"
                class="shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-medium transition"
                :class="
                  sub.enabled
                    ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                    : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
                "
                @click="toggleEnabled(sub)"
              >
                {{ sub.enabled ? '追番中' : '已暂停' }}
              </button>
            </div>

            <div class="flex flex-wrap gap-1.5 text-[11px] text-slate-600 dark:text-slate-400">
              <span class="rounded bg-slate-100 px-1.5 py-0.5 dark:bg-slate-800">第 {{ sub.season }} 季</span>
              <span v-if="sub.subgroup_filter" class="rounded bg-violet-100 px-1.5 py-0.5 text-violet-700 dark:bg-violet-950/60 dark:text-violet-300">
                字幕组：{{ sub.subgroup_filter }}
              </span>
              <span v-if="sub.resolution_filter" class="rounded bg-indigo-100 px-1.5 py-0.5 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">
                清晰度：{{ sub.resolution_filter }}
              </span>
            </div>

            <p
              class="text-[11px] leading-relaxed"
              :class="
                sub.last_check_status === 'error'
                  ? 'text-rose-600 dark:text-rose-400'
                  : 'text-slate-500 dark:text-slate-400'
              "
            >
              <template v-if="sub.last_checked_at">
                最近检查 {{ formatTime(sub.last_checked_at) }}：{{
                  checkMessages[sub.id] || sub.last_check_message || '完成'
                }}
              </template>
              <template v-else>还没有检查过，保存后会自动检查，也可以点「立即检查」。</template>
            </p>

            <div class="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                :disabled="checkingId !== null"
                class="rounded-lg border border-indigo-200 px-2.5 py-1 text-xs text-indigo-700 hover:bg-indigo-50 disabled:opacity-60 dark:border-indigo-900/60 dark:text-indigo-300 dark:hover:bg-indigo-950/40"
                @click="checkNow(sub)"
              >
                {{ checkingId === sub.id ? '检查中…' : '立即检查' }}
              </button>
              <button
                type="button"
                class="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                @click="editingId === sub.id ? (editingId = null) : startEdit(sub)"
              >
                {{ editingId === sub.id ? '收起规则' : '编辑规则' }}
              </button>
              <button
                type="button"
                class="rounded-lg border border-rose-200 px-2.5 py-1 text-xs text-rose-600 hover:bg-rose-50 dark:border-rose-900/60 dark:text-rose-400 dark:hover:bg-rose-950/40"
                @click="removeSub(sub)"
              >
                取消追番
              </button>
            </div>
          </div>
        </div>

        <!-- 行内规则编辑表单 -->
        <form
          v-if="editingId === sub.id"
          class="mt-4 grid gap-3 border-t border-slate-100 pt-3 text-xs dark:border-slate-800 sm:grid-cols-2"
          @submit.prevent="saveEdit(sub)"
        >
          <label class="space-y-1">
            <span class="text-slate-500 dark:text-slate-400">搜索关键词（留空用番名）</span>
            <input
              v-model="editForm.search_keyword"
              type="text"
              :placeholder="sub.title"
              class="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label class="space-y-1">
            <span class="text-slate-500 dark:text-slate-400">资源站</span>
            <select
              v-model="editForm.source"
              class="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="all">全部（Mikan + DMHY）</option>
              <option value="mikan">仅 Mikan</option>
              <option value="dmhy">仅 DMHY</option>
            </select>
          </label>
          <label class="space-y-1">
            <span class="text-slate-500 dark:text-slate-400">季度（资源标题里的季度要一致）</span>
            <input
              v-model.number="editForm.season"
              type="number"
              min="1"
              max="99"
              class="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label class="space-y-1">
            <span class="text-slate-500 dark:text-slate-400">本季总话数（0 不限制；超过的集数不自动下载）</span>
            <input
              v-model.number="editForm.max_episode"
              type="number"
              min="0"
              max="999"
              class="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label class="space-y-1">
            <span class="text-slate-500 dark:text-slate-400">集数偏移（连续编号的续作填前作总集数，如 28）</span>
            <input
              v-model.number="editForm.episode_offset"
              type="number"
              min="0"
              max="999"
              class="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label class="space-y-1">
            <span class="text-slate-500 dark:text-slate-400">偏好字幕组（可写多个，逗号隔开）</span>
            <input
              v-model="editForm.subgroup_filter"
              type="text"
              placeholder="如 ANi、LoliHouse"
              class="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label class="space-y-1">
            <span class="text-slate-500 dark:text-slate-400">偏好清晰度（可写多个）</span>
            <input
              v-model="editForm.resolution_filter"
              type="text"
              placeholder="如 1080p、2160p"
              class="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label class="space-y-1">
            <span class="text-slate-500 dark:text-slate-400">必须包含关键词</span>
            <input
              v-model="editForm.include_keywords"
              type="text"
              placeholder="如 简日"
              class="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label class="space-y-1">
            <span class="text-slate-500 dark:text-slate-400">排除关键词</span>
            <input
              v-model="editForm.exclude_keywords"
              type="text"
              placeholder="如 HEVC"
              class="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <p class="text-slate-500 dark:text-slate-400 sm:col-span-2">
            改完规则后，下次检查只会下载当前最新的一集，不会补下旧集数。每集只会下载一次，同一集不同字幕组的版本按偏好顺序选一个。
          </p>
          <div class="flex items-center gap-2 sm:col-span-2">
            <button
              type="submit"
              :disabled="saving"
              class="rounded-lg bg-indigo-600 px-3.5 py-1.5 font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
            >
              {{ saving ? '保存中…' : '保存规则' }}
            </button>
            <button
              type="button"
              class="rounded-lg border border-slate-200 px-3 py-1.5 dark:border-slate-700"
              @click="editingId = null"
            >
              取消
            </button>
          </div>
        </form>
      </article>
    </div>
  </div>
</template>
