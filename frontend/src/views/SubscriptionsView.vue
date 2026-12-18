<!-- 追番管理页：查看、启用/暂停、编辑过滤规则（字幕组/清晰度/关键词）或取消追番订阅 -->
<script setup>
import { onMounted, ref } from 'vue'

import { deleteSubscription, getSubscriptions, updateSubscription } from '../api'

const loading = ref(true)
const error = ref('')
const subscriptions = ref([])
const editingId = ref(null)
const editForm = ref({
  subgroup_filter: '',
  resolution_filter: '',
  include_keywords: '',
  exclude_keywords: '',
  season: 1,
})
const saving = ref(false)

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
    subgroup_filter: sub.subgroup_filter || '',
    resolution_filter: sub.resolution_filter || '',
    include_keywords: sub.include_keywords || '',
    exclude_keywords: sub.exclude_keywords || '',
    season: sub.season || 1,
  }
}

async function saveEdit(sub) {
  saving.value = true
  error.value = ''
  try {
    const updated = await updateSubscription(sub.id, editForm.value)
    const idx = subscriptions.value.findIndex((s) => s.id === sub.id)
    if (idx !== -1) subscriptions.value[idx] = updated
    editingId.value = null
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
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
      <span
        v-if="!loading"
        class="rounded-full bg-slate-200/80 px-2.5 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300"
      >
        共 {{ subscriptions.length }} 部
      </span>
    </div>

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

            <div class="flex flex-wrap items-center gap-2 pt-1">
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
            <span class="text-slate-500 dark:text-slate-400">偏好字幕组</span>
            <input
              v-model="editForm.subgroup_filter"
              type="text"
              placeholder="如 ANi、LoliHouse"
              class="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label class="space-y-1">
            <span class="text-slate-500 dark:text-slate-400">偏好清晰度</span>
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
