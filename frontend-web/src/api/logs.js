// 日志查询：打框架端点 GET /api/v1/logs（受 log_query_enabled 开关控制，需登录）。
//
// 空值必须剔除：logger/request_id 是精确匹配、since/until 是 datetime，
// 传空串过去要么永远匹配不到、要么直接 422 code=10001。
import { fetchJSON } from './client.js'

/** 后端支持的 6 个筛选参数（level/logger 精确、keyword 模糊、since/until 含端点） */
const FILTER_KEYS = ['level', 'logger', 'keyword', 'request_id', 'since', 'until']

export const LOG_LEVELS = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']

export const DEFAULT_LOG_LIMIT = 50

/**
 * @param {object} filters { level, logger, keyword, request_id, since, until, limit, offset }
 * @returns {Promise<{items: Array, total: number, limit: number, offset: number}>}
 */
export async function fetchLogs(filters = {}) {
  const params = new URLSearchParams()

  for (const key of FILTER_KEYS) {
    const value = filters[key]
    if (value == null) continue
    const text = String(value).trim()
    if (text) params.set(key, text)
  }

  // 分页恒定发送：日志页靠它翻页，缺省会让请求永远停在第一页
  params.set('limit', String(filters.limit ?? DEFAULT_LOG_LIMIT))
  params.set('offset', String(filters.offset ?? 0))

  const query = params.toString()
  return fetchJSON(query ? `/api/v1/logs?${query}` : '/api/v1/logs')
}
