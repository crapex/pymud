// 统一导出 API：/api/v1/pymud/export 单一入口覆盖 events / logger / logs / broadcast。
import { backendBase } from './backend.js'

/** 构造导出查询串（数组用逗号连接；空值剔除；参数名与后端一致）。 */
function buildExportQuery(params = {}) {
  const sp = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    if (Array.isArray(value)) {
      const parts = value.filter((item) => item !== undefined && item !== null && item !== '')
      if (parts.length) sp.set(key, parts.join(','))
      continue
    }
    sp.set(key, String(value))
  }
  const qs = sp.toString()
  return qs ? `?${qs}` : ''
}

/** 导出端点路径（统一单入口）。 */
export function exportPath(params = {}) {
  return `/api/v1/pymud/export${buildExportQuery(params)}`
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

function fallbackFilename(params = {}) {
  const source = params.source || 'export'
  const fmt = params.format || 'json'
  return `${source}-export.${fmt}`
}

/**
 * 下载统一导出结果。
 * 与 client.js 同样带 Authorization 与 401 刷新重试；成功返回 { blob, filename }。
 * JSON 导出成功体也是 application/json —— 只有带 code 且非 0 的对象才是错误信封。
 */
export async function downloadExport(params = {}) {
  const { useAuthStore } = await import('../stores/auth.js')
  const auth = useAuthStore()
  const url = backendBase() + exportPath(params)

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
  const isJson = contentType.includes('application/json')

  if (!res.ok) {
    let body = null
    try {
      body = await res.json()
    } catch {
      // 非 JSON 错误体
    }
    throw new Error(body?.message || `导出失败（HTTP ${res.status}）`)
  }

  let blob
  if (isJson) {
    const text = await res.text()
    let parsed = null
    try {
      parsed = text ? JSON.parse(text) : null
    } catch {
      parsed = null
    }
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed) && 'code' in parsed && parsed.code !== 0) {
      throw new Error(parsed.message || '导出失败')
    }
    blob = new Blob([text], { type: contentType })
  } else {
    blob = await res.blob()
  }

  const filename = parseFilename(res.headers.get('content-disposition')) || fallbackFilename(params)
  return { blob, filename }
}
