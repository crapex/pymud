// 日志查询与管理：打框架端点 /api/v1/logs（受 log_enabled 开关控制，需登录）。
//
// 空值必须剔除：logger/request_id 是精确匹配、since/until 是 datetime，
// 传空串过去要么永远匹配不到、要么直接 422 code=10001。
import { fetchJSON } from './client.js'

/** 后端支持的 6 个筛选参数（level/logger 精确、keyword 模糊、since/until 含端点） */
export const LOG_FILTER_KEYS = ['level', 'logger', 'keyword', 'request_id', 'since', 'until']

export const LOG_LEVELS = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']

export const DEFAULT_LOG_LIMIT = 50

/**
 * 把筛选参数拼成 query：空值一律剔除（见文件头注释）。
 * @param {object} filters
 * @returns {URLSearchParams}
 */
function filterParams(filters = {}) {
  const params = new URLSearchParams()
  for (const key of LOG_FILTER_KEYS) {
    const value = filters[key]
    if (value == null) continue
    const text = String(value).trim()
    if (text) params.set(key, text)
  }
  return params
}

/**
 * @param {object} filters { level, logger, keyword, request_id, since, until, limit, offset }
 * @returns {Promise<{items: Array, total: number, limit: number, offset: number, db_size_bytes: number}>}
 */
export async function fetchLogs(filters = {}) {
  const params = filterParams(filters)

  // 分页恒定发送：日志页靠它翻页，缺省会让请求永远停在第一页
  params.set('limit', String(filters.limit ?? DEFAULT_LOG_LIMIT))
  params.set('offset', String(filters.offset ?? 0))

  const query = params.toString()
  return fetchJSON(query ? `/api/v1/logs?${query}` : '/api/v1/logs')
}

/**
 * 按筛选条件删除日志行。后端要求**至少给出一个筛选条件**，
 * 否则返回 10050（防误删全库）。
 * @param {object} filters { level, logger, keyword, request_id, since, until }
 * @returns {Promise<{deleted: number}>}
 */
export async function deleteLogs(filters = {}) {
  const query = filterParams(filters).toString()
  return fetchJSON(query ? `/api/v1/logs?${query}` : '/api/v1/logs', { method: 'DELETE' })
}

/**
 * 清空全部日志行。
 * @returns {Promise<{deleted: number}>}
 */
export async function clearLogs() {
  return fetchJSON('/api/v1/logs/all', { method: 'DELETE' })
}

/**
 * 回收日志库空间（SQLite VACUUM）。
 * @returns {Promise<{size_before: number, size_after: number, reclaimed: number}>}
 */
export async function compactLogs() {
  return fetchJSON('/api/v1/logs/compact', { method: 'POST' })
}
