// 广播历史（app.db）查询接口。
import { fetchJSON } from './client.js'

/** 构造查询串（空值剔除；参数名与后端保持一致）。 */
export function buildBroadcastQuery(params = {}) {
  const sp = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    sp.set(key, String(value))
  }
  const qs = sp.toString()
  return qs ? `?${qs}` : ''
}

/** 查询广播历史（倒序分页）；失败返回 null（调用方可显示错误）。 */
export async function fetchBroadcastHistory(params = {}) {
  try {
    return await fetchJSON(`/api/v1/pymud/broadcast/history${buildBroadcastQuery(params)}`)
  } catch (e) {
    console.warn('广播历史不可用：', e?.message || e)
    return null
  }
}

/** 按筛选条件删除广播历史（后端要求至少一个条件）；返回 { deleted }。 */
export async function deleteBroadcastHistory(params = {}) {
  return fetchJSON(`/api/v1/pymud/broadcast/history${buildBroadcastQuery(params)}`, {
    method: 'DELETE',
  })
}

/** 清空全部广播历史（仅数据库行，不影响内存广播缓存）；返回 { deleted }。 */
export async function clearBroadcastHistory() {
  return fetchJSON('/api/v1/pymud/broadcast/history/all', { method: 'DELETE' })
}

/** 广播历史中出现过的会话 / 面板（后端 SELECT DISTINCT），供筛选下拉。 */
export async function fetchBroadcastFacets(params = {}) {
  try {
    const data = await fetchJSON(`/api/v1/pymud/broadcast/facets${buildBroadcastQuery(params)}`)
    return {
      sessions: Array.isArray(data?.sessions) ? data.sessions : [],
      panels: Array.isArray(data?.panels) ? data.panels : [],
    }
  } catch (e) {
    console.warn('广播历史筛选项不可用：', e?.message || e)
    return { sessions: [], panels: [] }
  }
}
