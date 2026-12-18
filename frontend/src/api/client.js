// 所有后端请求都通过这里发出：统一处理服务器地址、超时和错误信息。
// 页面里不要直接写 fetch，而是调用 src/api/index.js 里的函数。

const TIMEOUT_MS = 30_000 // 后端去 Bangumi 拿数据最多等 15 秒，这里留足余量
const SERVER_URL_KEY = 'aniplay:serverUrl'

export function isDesktopApp() {
  return typeof window !== 'undefined' && Boolean(window.aniplayDesktop)
}

export function getStoredServerUrl() {
  if (typeof localStorage === 'undefined') return ''
  return (localStorage.getItem(SERVER_URL_KEY) || '').trim().replace(/\/+$/, '')
}

export function getServerUrl() {
  const stored = getStoredServerUrl()
  if (stored) return stored
  if (isDesktopApp()) {
    return (window.aniplayDesktop.defaultServerUrl || 'http://127.0.0.1:8000').replace(/\/+$/, '')
  }
  return ''
}

export function setServerUrl(url) {
  if (typeof localStorage === 'undefined') return ''
  const normalized = (url || '').trim().replace(/\/+$/, '')
  if (normalized) {
    localStorage.setItem(SERVER_URL_KEY, normalized)
  } else {
    localStorage.removeItem(SERVER_URL_KEY)
  }
  return normalized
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

export async function apiGet(path, params = {}, options = {}) {
  const query = new URLSearchParams(params).toString()
  const resolvedPath = resolveApiUrl(path, options.baseUrl)
  const url = query ? `${resolvedPath}?${query}` : resolvedPath

  let response
  try {
    response = await fetch(url, {
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
  } catch (error) {
    if (error.name === 'TimeoutError') {
      throw new ApiError('请求超时，请稍后再试')
    }
    throw new ApiError('连不上 AniPlay 后端，请确认后端已经启动或检查服务器地址')
  }

  if (!response.ok) {
    throw new ApiError(await readErrorMessage(response), response.status)
  }
  try {
    return await response.json()
  } catch {
    throw new ApiError('后端返回的数据格式不正确', response.status)
  }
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
    // 开发时后端没启动，Vite 转发失败会返回内容为空的 5xx
    return `连不上 AniPlay 后端（${response.status}），请确认后端已经启动`
  }
  if (response.status >= 500) return `后端出错了（${response.status}），请查看后端日志`
  return `请求失败（${response.status}）`
}
