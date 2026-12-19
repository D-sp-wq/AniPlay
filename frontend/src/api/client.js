import { preferenceStore } from '../utils/storage.js'
// 所有后端请求都通过这里发出：统一处理服务器地址、超时和错误信息。
// 页面里不要直接写 fetch，而是调用 src/api/index.js 里的函数。

const TIMEOUT_MS = 30_000 // 后端去 Bangumi/资源站拿数据最多等 15 秒，这里留足余量
const SERVER_URL_KEY = 'aniplay:serverUrl'

export function isDesktopApp() {
  return typeof window !== 'undefined' && Boolean(window.aniplayDesktop)
}

export function getStoredServerUrl() {
  if (typeof preferenceStore === 'undefined') return ''
  return (preferenceStore.getItem(SERVER_URL_KEY) || '').trim().replace(/\/+$/, '')
}

export function getServerUrl() {
  if (isDesktopApp() && window.aniplayDesktop.proxyMode) {
    return ''
  }
  const stored = getStoredServerUrl()
  if (stored) return stored
  if (isDesktopApp()) {
    return (window.aniplayDesktop.defaultServerUrl || 'http://127.0.0.1:8000').replace(/\/+$/, '')
  }
  return ''
}

export function setServerUrl(url) {
  if (typeof preferenceStore === 'undefined') return ''
  const normalized = (url || '').trim().replace(/\/+$/, '')
  if (normalized) {
    preferenceStore.setItem(SERVER_URL_KEY, normalized)
  } else {
    preferenceStore.removeItem(SERVER_URL_KEY)
  }
  return normalized
}

// 访问口令令牌：按服务器地址分开保存，切换服务器档案时各用各的
const TOKEN_KEY_PREFIX = 'aniplay:token:'

function tokenKey(baseUrl) {
  const base = baseUrl !== undefined ? (baseUrl || '').trim().replace(/\/+$/, '') : getServerUrl()
  return `${TOKEN_KEY_PREFIX}${base || 'same-origin'}`
}

export function getAuthToken(baseUrl) {
  if (typeof preferenceStore === 'undefined') return ''
  return preferenceStore.getItem(tokenKey(baseUrl)) || ''
}

export function setAuthToken(token, baseUrl) {
  if (typeof preferenceStore === 'undefined') return
  if (token) {
    preferenceStore.setItem(tokenKey(baseUrl), token)
  } else {
    preferenceStore.removeItem(tokenKey(baseUrl))
  }
}

export function resolveApiUrl(path, overrideBaseUrl) {
  const base =
    overrideBaseUrl !== undefined
      ? (overrideBaseUrl || '').trim().replace(/\/+$/, '')
      : getServerUrl()
  if (!base) return path
  return `${base}${path}`
}

// 请求失败时抛出的错误，message 是可以直接显示给用户的中文说明
export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message)
    this.name = 'ApiError'
    this.status = status // HTTP 状态码；连不上后端时为 0
  }
}

export async function apiRequest(method, path, { params = {}, body, baseUrl, timeoutMs } = {}) {
  const query = new URLSearchParams(params).toString()
  const resolvedPath = resolveApiUrl(path, baseUrl)
  const url = query ? `${resolvedPath}?${query}` : resolvedPath

  const headers = { Accept: 'application/json' }
  const token = getAuthToken(baseUrl)
  if (token) headers.Authorization = `Bearer ${token}`
  const init = {
    method,
    headers,
    signal: AbortSignal.timeout(timeoutMs || TIMEOUT_MS),
  }
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }

  let response
  try {
    response = await fetch(url, init)
  } catch (error) {
    if (error.name === 'TimeoutError') {
      throw new ApiError('请求超时，请稍后再试')
    }
    throw new ApiError('连不上 AniPlay 后端，请确认后端已经启动或检查服务器地址')
  }

  if (!response.ok) {
    const message = await readErrorMessage(response)
    // 口令缺失或失效：通知界面弹出输入口令的窗口（登录/设置口令接口自己处理错误，不触发）
    if (response.status === 401 && !path.startsWith('/api/auth/')) {
      setAuthToken('', baseUrl)
      window.dispatchEvent(new CustomEvent('aniplay:auth-required'))
    }
    throw new ApiError(message, response.status)
  }
  if (response.status === 204) return null
  try {
    return await response.json()
  } catch {
    throw new ApiError('后端返回的数据格式不正确', response.status)
  }
}

export function apiGet(path, params = {}, options = {}) {
  return apiRequest('GET', path, { params, baseUrl: options.baseUrl })
}

export function apiPost(path, body, options = {}) {
  return apiRequest('POST', path, {
    params: options.params,
    body,
    baseUrl: options.baseUrl,
    timeoutMs: options.timeoutMs,
  })
}

export function apiPatch(path, body, options = {}) {
  return apiRequest('PATCH', path, { params: options.params, body, baseUrl: options.baseUrl })
}

export function apiPut(path, body, options = {}) {
  return apiRequest('PUT', path, { params: options.params, body, baseUrl: options.baseUrl })
}

export function apiDelete(path, params = {}, options = {}) {
  return apiRequest('DELETE', path, { params, baseUrl: options.baseUrl })
}

// FastAPI 的错误格式是 {"detail": "..."}；读不到时根据情况给一个通用说明
async function readErrorMessage(response) {
  const text = await response.text().catch(() => '')
  try {
    const body = JSON.parse(text)
    if (typeof body.detail === 'string') return body.detail
  } catch {
    // 不是 JSON，继续往下
  }
  if (response.status >= 500 && !text) {
    return `连不上 AniPlay 后端（${response.status}），请确认后端已经启动`
  }
  if (response.status >= 500) return `后端出错了（${response.status}），请查看后端日志`
  return `请求失败（${response.status}）`
}
