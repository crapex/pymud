// API 客户端：统一 fetch 封装。
// - 自动附带 Authorization: Bearer <access> header
// - 401 自动 refresh 续期并重试一次；refresh 也失败则清登录态
// - 成功时拆统一信封 {code, message, data}，code != 0 视为失败
import { backendBase } from './backend.js'

export class ApiError extends Error {
  constructor(status, body) {
    // 消息三级回退：信封 message（我们的错误体）→ detail（FastAPI 默认错误体，
    // 如 405 {"detail": "Method Not Allowed"}）→ HTTP 状态兜底。
    // detail 可能是 list（校验错误），只取字符串，否则回落状态码文案。
    const detail =
      body && typeof body === 'object' && typeof body.detail === 'string' ? body.detail : ''
    const message =
      (body && typeof body === 'object' && body.message) || detail || `请求失败（HTTP ${status}）`
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = body && typeof body === 'object' ? body.code : null
    this.body = body
  }
}

/**
 * 发起请求并解析统一信封。
 * @param {string} path 接口路径（如 /api/v1/ui/menu）
 * @param {object} opts { method, body, auth, headers }
 * @returns {Promise<any>} 成功时返回信封的 data 字段
 */
export function fetchJSON(path, opts = {}) {
  return request(path, opts)
}

export function fetchForm(path, formData, opts = {}) {
  return request(path, { method: 'POST', ...opts, body: formData }, true)
}

async function request(path, opts = {}, multipart = false) {
  const { method = 'GET', body, auth = true, retried = false } = opts

  const headers = { ...(!multipart && { 'Content-Type': 'application/json' }), ...(opts.headers || {}) }

  if (auth) {
    const { useAuthStore } = await import('../stores/auth.js')
    const access = useAuthStore().access
    if (access) headers.Authorization = `Bearer ${access}`
  }

  const fetchOpts = { method, headers, ...(opts.keepalive && { keepalive: true }) }
  if (body !== undefined) fetchOpts.body = multipart ? body : JSON.stringify(body)

  let res
  try {
    res = await fetch(backendBase() + path, fetchOpts)
  } catch {
    throw new ApiError(0, { message: '网络错误，请检查后端服务是否已启动' })
  }

  const text = await res.text()
  let parsed = null
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      parsed = null
    }
  }

  // 401：refresh 续期后重试原请求一次（retried 防无限递归；重试仍带新的 access）
  //
  // 这里**不再**在刷新失败后 clear()：清登录态是终局动作，只能由 refreshNow 按
  // 「令牌是否被服务端吊销」决定。网络错误 / 后端重启中同样会刷新失败，若在这里
  // 补一刀 clear()，一次断网就会把可恢复的 refresh 永久删掉（表现为聊天中忽然登出）。
  if (res.status === 401 && auth && !retried) {
    const { useAuthStore } = await import('../stores/auth.js')
    const authStore = useAuthStore()
    if (await authStore.refreshNow()) {
      return request(path, { ...opts, auth, retried: true }, multipart)
    }
    throw new ApiError(401, parsed || { message: '登录已过期' })
  }

  if (!res.ok) throw new ApiError(res.status, parsed)

  if (parsed && typeof parsed === 'object' && 'code' in parsed) {
    if (parsed.code !== 0) throw new ApiError(res.status, parsed)
    return parsed.data
  }
  return parsed
}
