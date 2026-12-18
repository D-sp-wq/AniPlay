// 后端接口列表。每个函数对应一个后端接口，返回后端给的 JSON 数据。
import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from './client'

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

// 按关键词搜索番剧
export function searchAnime(q, { limit = 20, offset = 0 } = {}) {
  return apiGet('/api/anime/search', { q, limit, offset })
}

// 获取单部番剧详情
export function getAnimeDetail(id, { refresh = false } = {}) {
  return apiGet(`/api/anime/${id}`, refresh ? { refresh: 'true' } : {})
}

// 检索 Mikan / DMHY 资源
export function searchResources(q, { source = 'all', limit = 40 } = {}) {
  return apiGet('/api/resources/search', { q, source, limit })
}

// 下载管理
export function getDownloads() {
  return apiGet('/api/downloads')
}

export function createDownload(payload) {
  return apiPost('/api/downloads', payload)
}

export function pauseDownload(taskId) {
  return apiPost(`/api/downloads/${taskId}/pause`)
}

export function resumeDownload(taskId) {
  return apiPost(`/api/downloads/${taskId}/resume`)
}

// 立即整理（下载完成后会自动整理；失败时可点这里重试）。返回 { status, message, moved, skipped }
export function organizeDownload(taskId) {
  return apiPost(`/api/downloads/${taskId}/organize`)
}

export function deleteDownload(taskId, { deleteFiles = false } = {}) {
  return apiDelete(`/api/downloads/${taskId}`, { delete_files: deleteFiles ? 'true' : 'false' })
}

// 追番订阅
export function getSubscriptions() {
  return apiGet('/api/subscriptions')
}

export function createSubscription(payload) {
  return apiPost('/api/subscriptions', payload)
}

export function updateSubscription(subId, payload) {
  return apiPatch(`/api/subscriptions/${subId}`, payload)
}

export function deleteSubscription(subId) {
  return apiDelete(`/api/subscriptions/${subId}`)
}

// 立即检查某个订阅有没有新集（符合规则的会自动推送下载）。返回 { status, message, downloaded, found, matched }
export function checkSubscription(subId) {
  return apiPost(`/api/subscriptions/${subId}/check`)
}

// 立即检查所有开启中的订阅。返回 { checked, downloaded, errors }
export function checkAllSubscriptions() {
  return apiPost('/api/subscriptions/check-all')
}

// 系统配置（qBittorrent 与目录设置）
export function getAppSettings() {
  return apiGet('/api/settings')
}

export function updateAppSettings(payload) {
  return apiPut('/api/settings', payload)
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
  return apiPost('/api/jellyfin/refresh')
}
