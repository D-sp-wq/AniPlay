// 后端接口列表。每个函数对应一个后端接口，返回后端给的 JSON 数据。
// 接口的详细字段可以在后端启动后打开 http://127.0.0.1:8000/docs 查看。
import { apiGet } from './client'

// 服务状态：{ status, version, schema_version }
export function getHealth(options = {}) {
  return apiGet('/api/health', {}, options)
}

// 本季新番每周放送表：{ days: [{ weekday, name, items: [...] }], fetched_at, stale }
// refresh 为 true 时忽略缓存，让后端立即从 Bangumi 重新获取
export function getCalendar({ refresh = false } = {}) {
  return apiGet('/api/calendar', refresh ? { refresh: 'true' } : {})
}

// 按关键词搜索番剧：{ items: [...], total, limit, offset }
export function searchAnime(q, { limit = 20, offset = 0 } = {}) {
  return apiGet('/api/anime/search', { q, limit, offset })
}

// 获取单部番剧详情：{ id, title, name, name_cn, summary, ..., tags, fetched_at, stale }
export function getAnimeDetail(id, { refresh = false } = {}) {
  return apiGet(`/api/anime/${id}`, refresh ? { refresh: 'true' } : {})
}
