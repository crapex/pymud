// 回放数据接口：会话事件回查 / 历史会话库列表 / 事件导出下载。
import { fetchJSON } from './client.js'
import { backendBase } from './backend.js'

/** 把参数对象拼成 query string（数组用逗号连接；空值剔除）。 */
export function buildEventQuery(params = {}) {
  const sp = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    if (Array.isArray(value)) {
      if (value.length) sp.set(key, value.join(','))
      continue
    }
    sp.set(key, String(value))
  }
  const query = sp.toString()
  return query ? `?${query}` : ''
}

/** 拉取会话事件（分页/筛选）；失败返回 null 不抛（沿用 sessions.js 风格）。 */
export async function fetchSessionEvents(name, params = {}) {
  if (!name) return null
  try {
    return await fetchJSON(`/api/v1/session/${encodeURIComponent(name)}/events${buildEventQuery(params)}`)
  } catch (e) {
    console.warn('会话事件不可用：', e?.message || e)
    return null
  }
}

/** 历史会话库列表；失败返回 null（调用方可区分「失败」与「没有历史库」）。 */
export async function fetchPersistedSessions() {
  try {
    const data = await fetchJSON('/api/v1/pymud/sessions/persisted')
    return Array.isArray(data) ? data : []
  } catch (e) {
    console.warn('历史会话库不可用：', e?.message || e)
    return null
  }
}

/** 导出端点的路径（用于测试 / 显示）。 */
export function eventsExportPath(name, params = {}, format = 'ansi') {
  return `/api/v1/session/${encodeURIComponent(name)}/events/export${buildEventQuery({ ...params, format })}`
}

function parseFilename(header) {
  if (!header) return null
  const star = /filename\*=UTF-8''([^;]+)/i.exec(header)
  if (star) {
    try {
      return decodeURIComponent(star[1])
    } catch {
      // 解码失败回退普通 filename
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header)
  return plain ? plain[1] : null
}

/**
 * 下载「当前筛选条件全量导出」。
 * 与 client.js 同样带 Authorization 与 401 刷新重试；成功返回 { blob, filename }。
 */
export async function downloadEventsExport(name, params = {}, format = 'ansi') {
  if (!name) throw new Error('缺少会话名')
  const { useAuthStore } = await import('../stores/auth.js')
  const auth = useAuthStore()
  const url = backendBase() + eventsExportPath(name, params, format)

  const doFetch = async () => {
    const headers = {}
    if (auth.access) headers.Authorization = `Bearer ${auth.access}`
    return fetch(url, { headers })
  }

  let res = await doFetch()
  if (res.status === 401) {
    if (await auth.refreshNow()) {
      res = await doFetch()
    }
  }
  const contentType = res.headers.get('content-type') || ''
  if (!res.ok || contentType.includes('application/json')) {
    let body = null
    try {
      body = await res.json()
    } catch {
      // 非 JSON 错误体
    }
    const message = body?.message || `导出失败（HTTP ${res.status}）`
    throw new Error(message)
  }
  const blob = await res.blob()
  const fallback = `${name}-events.${format}`
  return { blob, filename: parseFilename(res.headers.get('content-disposition')) || fallback }
}

/** 按当前筛选条件删除会话事件（后端要求至少一个条件）；返回 {deleted}。 */
export async function deleteSessionEvents(name, params = {}) {
  if (!name) throw new Error('缺少会话名')
  return fetchJSON(
    `/api/v1/session/${encodeURIComponent(name)}/events${buildEventQuery(params)}`,
    { method: 'DELETE' }
  )
}

/** 清空指定会话库全部事件；返回 {deleted}。 */
export async function clearSessionEvents(name) {
  if (!name) throw new Error('缺少会话名')
  return fetchJSON(`/api/v1/session/${encodeURIComponent(name)}/events/all`, { method: 'DELETE' })
}

/** 回收指定会话库空间（checkpoint + VACUUM）；返回 {size_before, size_after, reclaimed}。 */
export async function compactSessionEvents(name) {
  if (!name) throw new Error('缺少会话名')
  return fetchJSON(`/api/v1/session/${encodeURIComponent(name)}/events/compact`, { method: 'POST' })
}

// ── 会话 Logger 日志（logger_logs 表）────────────────────────────────────

/** 拉取会话命名 Logger 日志（分页/筛选）；失败返回 null。 */
export async function fetchSessionLoggerLogs(name, params = {}) {
  if (!name) return null
  try {
    return await fetchJSON(
      `/api/v1/session/${encodeURIComponent(name)}/logger_logs${buildEventQuery(params)}`
    )
  } catch (e) {
    console.warn('会话 Logger 日志不可用：', e?.message || e)
    return null
  }
}

/** 拉取 logger/run 概况索引；失败返回 []。 */
export async function fetchSessionLoggerLogIndex(name) {
  if (!name) return []
  try {
    const data = await fetchJSON(
      `/api/v1/session/${encodeURIComponent(name)}/logger_logs/index`
    )
    return Array.isArray(data) ? data : []
  } catch (e) {
    console.warn('会话 Logger 日志索引不可用：', e?.message || e)
    return []
  }
}

/** 按筛选条件删除 Logger 日志（后端要求至少一个条件）。 */
export async function deleteSessionLoggerLogs(name, params = {}) {
  if (!name) throw new Error('缺少会话名')
  return fetchJSON(
    `/api/v1/session/${encodeURIComponent(name)}/logger_logs${buildEventQuery(params)}`,
    { method: 'DELETE' }
  )
}

/** 清空当前会话 logger_logs 表。 */
export async function clearSessionLoggerLogs(name) {
  if (!name) throw new Error('缺少会话名')
  return fetchJSON(
    `/api/v1/session/${encodeURIComponent(name)}/logger_logs/all`,
    { method: 'DELETE' }
  )
}

/** Logger 日志导出路径。 */
export function loggerLogsExportPath(name, params = {}, format = 'ansi') {
  return `/api/v1/session/${encodeURIComponent(name)}/logger_logs/export${buildEventQuery({ ...params, format })}`
}

async function downloadWithAuth(url, fallbackName) {
  const { useAuthStore } = await import('../stores/auth.js')
  const auth = useAuthStore()
  const doFetch = async () => {
    const headers = {}
    if (auth.access) headers.Authorization = `Bearer ${auth.access}`
    return fetch(url, { headers })
  }
  let res = await doFetch()
  if (res.status === 401) {
    if (await auth.refreshNow()) res = await doFetch()
  }
  const contentType = res.headers.get('content-type') || ''
  if (!res.ok || contentType.includes('application/json')) {
    let body = null
    try {
      body = await res.json()
    } catch {
      // 非 JSON 错误体
    }
    const message = body?.message || `导出失败（HTTP ${res.status}）`
    throw new Error(message)
  }
  const blob = await res.blob()
  return { blob, filename: parseFilename(res.headers.get('content-disposition')) || fallbackName }
}

/** 下载 Logger 日志导出。 */
export async function downloadLoggerLogsExport(name, params = {}, format = 'ansi') {
  if (!name) throw new Error('缺少会话名')
  const url = backendBase() + loggerLogsExportPath(name, params, format)
  return downloadWithAuth(url, `${name}-logger-logs.${format}`)
}
