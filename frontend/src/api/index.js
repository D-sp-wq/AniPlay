// 后端接口列表。每个函数对应一个后端接口，返回后端给的 JSON 数据。
import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from './client'

// 会改变整体状态（下载、整理、订阅、设置）的操作成功后，通知顶栏状态条马上刷新，不用等下一个 30 秒
function thenRefreshStatus(promise) {
  return promise.then((result) => {
    if (typeof window !== 'undefined') window.dispatchEvent(new Event('aniplay:status-changed'))
    return result
  })
}

// 服务状态：{ status, version, schema_version }
export function getHealth(options = {}) {
  return apiGet('/api/health', {}, options)
}

// 访问口令：状态、首次设置、登录、修改。登录/设置成功后返回令牌 { token }
export function getAuthStatus(options = {}) {
  return apiGet('/api/auth/status', {}, options)
}

export function setupPasscode(passcode, options = {}) {
  return apiPost('/api/auth/setup', { passcode }, options)
}

// 不设口令（只在还没设置口令时可用）；之后随时可以在设置页设置
export function skipPasscode(options = {}) {
  return apiPost('/api/auth/skip', {}, options)
}

export function loginWithPasscode(passcode, options = {}) {
  return apiPost('/api/auth/login', { passcode }, options)
}

export function changePasscode(currentPasscode, newPasscode) {
  return apiPut('/api/auth/passcode', {
    current_passcode: currentPasscode,
    new_passcode: newPasscode,
  })
}

// 本季新番每周放送表
export function getCalendar({ refresh = false } = {}) {
  return apiGet('/api/calendar', refresh ? { refresh: 'true' } : {})
}

// 某一季开播的番剧（每页 20 部）。month 是 1 / 4 / 7 / 10；sort 是 heat / score；kind 是 all / tv / web / movie
export function getSeason({ year, month, sort = 'heat', kind = 'all', offset = 0 }) {
  return apiGet('/api/calendar/season', { year, month, sort, kind, offset })
}

// 按关键词搜索番剧
export function searchAnime(q, { limit = 20, offset = 0 } = {}) {
  return apiGet('/api/anime/search', { q, limit, offset })
}

// 获取单部番剧详情
export function getAnimeDetail(id, { refresh = false } = {}) {
  return apiGet(`/api/anime/${id}`, refresh ? { refresh: 'true' } : {})
}

// 检索 Mikan / DMHY 资源。后端会把结果缓存几分钟；refresh 为 true 时跳过缓存重新查
export function searchResources(q, { source = 'all', limit = 40, refresh = false, bangumiId = null, title = '' } = {}) {
  const params = { q, source, limit }
  // 告诉后端是哪部番：去掉同系列别的作品，并把连续编号换算成本季集数
  if (bangumiId && title) Object.assign(params, { bangumi_id: bangumiId, title })
  if (refresh) params.refresh = 'true'
  return apiGet('/api/resources/search', params)
}

// 下载管理
export function getDownloads(params = {}) {
  return apiGet('/api/downloads', params)
}

export function createDownload(payload) {
  return thenRefreshStatus(apiPost('/api/downloads', payload))
}

export function pauseDownload(taskId) {
  return apiPost(`/api/downloads/${taskId}/pause`)
}

export function resumeDownload(taskId) {
  return apiPost(`/api/downloads/${taskId}/resume`)
}

// 立即整理（下载完成后会自动整理；失败时可点这里重试）。返回 { status, message, moved, skipped }
export function organizeDownload(taskId) {
  return thenRefreshStatus(apiPost(`/api/downloads/${taskId}/organize`))
}

export function deleteDownload(taskId, { deleteFiles = false } = {}) {
  return thenRefreshStatus(apiDelete(`/api/downloads/${taskId}`, { delete_files: deleteFiles ? 'true' : 'false' }))
}

// 获取外部播放器直连地址：{ task_id, filename, stream_path }
export function getPlayInfo(taskId, episode) {
  return apiGet(`/api/downloads/${taskId}/play-info`, Number.isInteger(episode) ? { episode } : {})
}

// 追番订阅
export function getSubscriptions() {
  return apiGet('/api/subscriptions')
}

export function createSubscription(payload) {
  return thenRefreshStatus(apiPost('/api/subscriptions', payload))
}

export function updateSubscription(subId, payload) {
  return thenRefreshStatus(apiPatch(`/api/subscriptions/${subId}`, payload))
}

export function deleteSubscription(subId) {
  return thenRefreshStatus(apiDelete(`/api/subscriptions/${subId}`))
}

// 立即检查某个订阅有没有新集（符合规则的会自动推送下载）。返回 { status, message, downloaded, found, matched }
export function checkSubscription(subId) {
  // 检查要去资源站检索，慢的时候可能超过 30 秒，这里多等一会儿
  return thenRefreshStatus(apiPost(`/api/subscriptions/${subId}/check`, undefined, { timeoutMs: 120_000 }))
}

// 立即检查所有开启中的订阅。返回 { checked, downloaded, errors }
export function checkAllSubscriptions() {
  return thenRefreshStatus(apiPost('/api/subscriptions/check-all', undefined, { timeoutMs: 300_000 }))
}

// 系统配置（qBittorrent 与目录设置）
export function getAppSettings() {
  return apiGet('/api/settings')
}

export function updateAppSettings(payload) {
  return thenRefreshStatus(apiPut('/api/settings', payload))
}

export function testQbConnection(payload = {}) {
  return apiPost('/api/settings/test-qb', payload)
}

// Jellyfin 联动：状态与媒体库检查、创建 Anime 媒体库、移除指向下载目录的媒体库、立即扫描
export function getJellyfinStatus() {
  return apiGet('/api/jellyfin/status')
}

export function createJellyfinLibrary() {
  return apiPost('/api/jellyfin/library')
}

export function removeJellyfinLibrary(name) {
  return apiPost('/api/jellyfin/library/remove', { name })
}

export function refreshJellyfin() {
  return thenRefreshStatus(apiPost('/api/jellyfin/refresh'))
}

// 整体状态：下载器/Jellyfin 是否在线、后台任务最近运行、磁盘剩余、待处理事项数量
export function getStatus() {
  return apiGet('/api/status')
}

// 最近的活动记录（新的在前）。level 可选 info / warn / error；beforeId 用来翻页
export function getEvents({ limit = 50, level, beforeId } = {}) {
  const params = { limit }
  if (level) params.level = level
  if (beforeId) params.before_id = beforeId
  return apiGet('/api/events', params)
}

// 这部番我追到哪了：{ subscribed, subscription_id, enabled, episodes: [...], downloaded, needs_attention }
export function getAnimeProgress(bangumiId) {
  return apiGet(`/api/anime/${bangumiId}/progress`)
}

// 我的库（已订阅或有下载记录的番剧汇总）：{ items: [...] }
export function getLibrary() {
  return apiGet('/api/anime/library')
}
