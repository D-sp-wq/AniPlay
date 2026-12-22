// 季度换算：一年四季，用第一个月（1、4、7、10）表示，写成 '2024-07' 这样的文字
export const SEASON_MONTHS = [1, 4, 7, 10]
export const SEASON_NAMES = { 1: '1 月 · 冬', 4: '4 月 · 春', 7: '7 月 · 夏', 10: '10 月 · 秋' }
export const FIRST_YEAR = 1960

export function currentSeason(now = new Date()) {
  return { year: now.getFullYear(), month: Math.floor(now.getMonth() / 3) * 3 + 1 }
}

export function seasonKey({ year, month }) {
  return `${year}-${String(month).padStart(2, '0')}`
}

const order = ({ year, month }) => year * 12 + month

// 读网址里的季度；格式不对、太早，或者就是本季 / 还没到的季度，都返回 null（显示本季日历）
export function parsePastSeason(text, now = new Date()) {
  const match = /^(\d{4})-(\d{2})$/.exec(typeof text === 'string' ? text : '')
  if (!match) return null
  const season = { year: Number(match[1]), month: Number(match[2]) }
  if (season.year < FIRST_YEAR || !SEASON_MONTHS.includes(season.month)) return null
  return order(season) < order(currentSeason(now)) ? season : null
}

// 往前（-1）或往后（1）一季
export function shiftSeason({ year, month }, step) {
  const index = year * 4 + (month - 1) / 3 + step
  return { year: Math.floor(index / 4), month: (index % 4) * 3 + 1 }
}

export function isAfter(a, b) {
  return order(a) > order(b)
}
