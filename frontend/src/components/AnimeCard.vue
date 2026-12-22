<!-- 单部番剧卡片：用于新番日历和搜索结果，点击直接进入番剧详情页 -->
<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  anime: {
    type: Object,
    required: true,
  },
  // 在「全部」Tab 下传入星期标签（如「周一」），单日 Tab 下为空
  weekdayLabel: {
    type: String,
    default: '',
  },
  // 往季列表里显示“看过”的人数（早就播完的番，“在看”没什么意义）
  showCollected: {
    type: Boolean,
    default: false,
  },
})

const audience = computed(() => {
  if (props.showCollected) return `${(props.anime.collected || 0).toLocaleString()} 看过`
  return props.anime.watching > 0 ? `${props.anime.watching.toLocaleString()} 在看` : '待播'
})

// 顺带把标题和封面交给详情页（放在浏览器历史记录里），详情页数据到之前就能先显示出来
const detailLink = computed(() => ({
  path: `/anime/${props.anime.id}`,
  state: {
    anime: {
      id: props.anime.id,
      title: props.anime.title,
      name: props.anime.name || '',
      cover: props.anime.cover || '',
    },
  },
}))

const imageFailed = ref(false)

watch(
  () => props.anime.cover,
  () => {
    imageFailed.value = false
  },
)
</script>

<template>
  <RouterLink
    :to="detailLink"
    class="group flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white text-left shadow-xs transition hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-md focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:outline-none dark:border-slate-800 dark:bg-slate-900 dark:hover:border-slate-700"
  >
    <div class="relative aspect-[3/4] w-full overflow-hidden bg-slate-100 dark:bg-slate-800">
      <img
        v-if="anime.cover && !imageFailed"
        :src="anime.cover"
        :alt="anime.title"
        loading="lazy"
        referrerpolicy="no-referrer"
        class="h-full w-full object-cover transition duration-300 group-hover:scale-105"
        @error="imageFailed = true"
      />
      <div
        v-else
        class="flex h-full w-full items-center justify-center px-3 text-center text-xs text-slate-400 dark:text-slate-500"
      >
        暂无封面
      </div>

      <span
        v-if="weekdayLabel"
        class="absolute top-2 left-2 rounded-md bg-slate-900/75 px-1.5 py-0.5 text-[11px] font-medium text-white backdrop-blur-xs"
      >
        {{ weekdayLabel }}
      </span>

      <span
        v-if="anime.score != null"
        class="absolute top-2 right-2 rounded-md bg-slate-900/75 px-1.5 py-0.5 text-[11px] font-semibold text-amber-300 backdrop-blur-xs"
      >
        ★ {{ anime.score.toFixed(1) }}
      </span>
    </div>

    <div class="flex flex-1 flex-col justify-between gap-1.5 p-2.5">
      <h2
        class="line-clamp-2 text-sm font-medium leading-snug text-slate-900 dark:text-slate-100"
        :title="anime.title"
      >
        {{ anime.title }}
      </h2>

      <div class="flex items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
        <span>{{ audience }}</span>
        <span v-if="anime.air_date" class="shrink-0">{{ anime.air_date }}</span>
      </div>
    </div>
  </RouterLink>
</template>
