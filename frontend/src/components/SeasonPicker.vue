<!-- 季度选择：上一季 / 年份 / 月份 / 下一季，以及“回到本季” -->
<script setup>
import { computed } from 'vue'

import {
  FIRST_YEAR,
  SEASON_MONTHS,
  SEASON_NAMES,
  currentSeason,
  isAfter,
  seasonKey,
  shiftSeason,
} from '../utils/seasons'

const props = defineProps({
  // 当前显示的季度 { year, month }
  season: { type: Object, required: true },
})
const emit = defineEmits(['change'])

const latest = currentSeason()
const years = Array.from({ length: latest.year - FIRST_YEAR + 1 }, (_, i) => latest.year - i)

const isLatest = computed(() => seasonKey(props.season) === seasonKey(latest))
const isFirst = computed(() => seasonKey(props.season) === seasonKey({ year: FIRST_YEAR, month: 1 }))
const months = computed(() =>
  SEASON_MONTHS.filter((month) => !isAfter({ year: props.season.year, month }, latest)),
)

function select(season) {
  // 从往年切到今年时，可能选中还没到的季度，这时退回本季
  emit('change', isAfter(season, latest) ? latest : season)
}

const controlClass =
  'h-8 rounded-lg border border-slate-200 bg-white px-2 text-sm text-slate-700 transition hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800'
</script>

<template>
  <div class="flex flex-wrap items-center gap-1.5" role="group" aria-label="选择季度">
    <button
      type="button"
      :class="controlClass"
      :disabled="isFirst"
      title="上一季"
      aria-label="上一季"
      @click="select(shiftSeason(season, -1))"
    >
      ‹
    </button>
    <select
      :class="controlClass"
      aria-label="年份"
      :value="season.year"
      @change="select({ year: Number($event.target.value), month: season.month })"
    >
      <option v-for="year in years" :key="year" :value="year">{{ year }} 年</option>
    </select>
    <select
      :class="controlClass"
      aria-label="月份"
      :value="season.month"
      @change="select({ year: season.year, month: Number($event.target.value) })"
    >
      <option v-for="month in months" :key="month" :value="month">{{ SEASON_NAMES[month] }}</option>
    </select>
    <button
      type="button"
      :class="controlClass"
      :disabled="isLatest"
      title="下一季"
      aria-label="下一季"
      @click="select(shiftSeason(season, 1))"
    >
      ›
    </button>
    <button
      v-if="!isLatest"
      type="button"
      class="h-8 rounded-lg px-2 text-sm font-medium text-indigo-600 transition hover:bg-indigo-50 dark:text-indigo-300 dark:hover:bg-indigo-950/70"
      @click="select(latest)"
    >
      回到本季
    </button>
  </div>
</template>
