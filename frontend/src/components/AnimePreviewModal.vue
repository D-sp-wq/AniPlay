<!-- 番剧轻量预览弹窗：展示大图、原名、评分、在看人数与 Bangumi 外部链接 -->
<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps({
  anime: {
    type: Object,
    default: null,
  },
  weekdayName: {
    type: String,
    default: '',
  },
})

const emit = defineEmits(['close'])

const imageFailed = ref(false)
let previousOverflow = ''
let isLocked = false

function handleKeydown(event) {
  if (event.key === 'Escape') {
    emit('close')
  }
}

function lockScroll() {
  if (isLocked) return
  previousOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  window.addEventListener('keydown', handleKeydown)
  isLocked = true
}

function unlockScroll() {
  if (!isLocked) return
  document.body.style.overflow = previousOverflow
  window.removeEventListener('keydown', handleKeydown)
  isLocked = false
}

watch(
  () => props.anime?.id,
  () => {
    imageFailed.value = false
  },
)

watch(
  () => props.anime,
  (val) => {
    if (val) {
      lockScroll()
    } else {
      unlockScroll()
    }
  },
  { immediate: true },
)

onBeforeUnmount(unlockScroll)
</script>

<template>
  <Teleport to="body">
    <div
      v-if="anime"
      class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      :aria-label="anime.title"
      @click.self="emit('close')"
    >
      <div
        class="relative max-h-[90dvh] w-full max-w-xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-5 shadow-xl dark:border-slate-800 dark:bg-slate-900 sm:p-6"
      >
        <button
          type="button"
          aria-label="关闭"
          class="absolute top-3.5 right-3.5 flex size-8 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
          @click="emit('close')"
        >
          ✕
        </button>

        <div class="flex flex-col gap-5 sm:flex-row">
          <div
            class="mx-auto aspect-[3/4] w-40 shrink-0 overflow-hidden rounded-xl bg-slate-100 dark:bg-slate-800 sm:mx-0 sm:w-44"
          >
            <img
              v-if="(anime.cover_large || anime.cover) && !imageFailed"
              :src="anime.cover_large || anime.cover"
              :alt="anime.title"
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

          <div class="flex min-w-0 flex-1 flex-col justify-between gap-4 pr-0 sm:pr-6">
            <div>
              <h2 class="text-lg font-bold leading-snug text-slate-900 dark:text-slate-100">
                {{ anime.title }}
              </h2>
              <p
                v-if="anime.name && anime.name !== anime.title"
                class="mt-1 text-sm text-slate-500 dark:text-slate-400"
              >
                {{ anime.name }}
              </p>

              <dl class="mt-4 grid grid-cols-2 gap-x-4 gap-y-2.5 text-sm">
                <div>
                  <dt class="text-xs text-slate-400 dark:text-slate-500">评分</dt>
                  <dd class="mt-0.5 font-medium text-amber-600 dark:text-amber-400">
                    {{ anime.score != null ? `★ ${anime.score.toFixed(1)}` : '暂无评分' }}
                  </dd>
                </div>

                <div v-if="anime.rank">
                  <dt class="text-xs text-slate-400 dark:text-slate-500">排名</dt>
                  <dd class="mt-0.5 font-medium text-slate-800 dark:text-slate-200">
                    #{{ anime.rank }}
                  </dd>
                </div>

                <div>
                  <dt class="text-xs text-slate-400 dark:text-slate-500">在看</dt>
                  <dd class="mt-0.5 font-medium text-slate-800 dark:text-slate-200">
                    {{ anime.watching.toLocaleString() }} 人
                  </dd>
                </div>

                <div v-if="weekdayName">
                  <dt class="text-xs text-slate-400 dark:text-slate-500">放送</dt>
                  <dd class="mt-0.5 font-medium text-slate-800 dark:text-slate-200">
                    {{ weekdayName }}
                  </dd>
                </div>

                <div v-if="anime.air_date">
                  <dt class="text-xs text-slate-400 dark:text-slate-500">首播</dt>
                  <dd class="mt-0.5 font-medium text-slate-800 dark:text-slate-200">
                    {{ anime.air_date }}
                  </dd>
                </div>
              </dl>
            </div>

            <div class="flex flex-wrap items-center gap-2.5 pt-1">
              <RouterLink
                :to="`/anime/${anime.id}`"
                class="inline-flex items-center justify-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500"
                @click="emit('close')"
              >
                查看详情
              </RouterLink>
              <a
                :href="anime.url"
                target="_blank"
                rel="noopener noreferrer"
                class="inline-flex items-center justify-center rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              >
                Bangumi ↗
              </a>
              <button
                type="button"
                class="inline-flex items-center justify-center rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                @click="emit('close')"
              >
                关闭
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
