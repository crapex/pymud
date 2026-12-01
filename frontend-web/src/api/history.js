// 会话命令历史与补全：GET /api/v1/pymud/session/{name}/history|complete。
// 失败返回 null 而不是抛（照 sessions.js 的既有写法），下游把 null 当“没有候选”。
import { fetchJSON } from './client.js'

export async function fetchHistory(sessionId, limit) {
  try {
    const base = `/api/v1/pymud/session/${encodeURIComponent(sessionId)}/history`
    const path = limit === undefined ? base : `${base}?limit=${encodeURIComponent(limit)}`
    return await fetchJSON(path)
  } catch (e) {
    console.warn('会话历史不可用：', e?.message || e)
    return null
  }
}

export async function fetchComplete(sessionId, prefix) {
  try {
    const path = `/api/v1/pymud/session/${encodeURIComponent(sessionId)}/complete?prefix=${encodeURIComponent(prefix)}`
    return await fetchJSON(path)
  } catch (e) {
    console.warn('命令补全不可用：', e?.message || e)
    return null
  }
}

/** 按条目文本删除命令历史（匹配到的全部移除）；失败返回 null 不抛。 */
export async function removeHistoryItem(sessionId, text) {
  try {
    const path = `/api/v1/pymud/session/${encodeURIComponent(sessionId)}/history/remove`
    return await fetchJSON(path, { method: 'POST', body: { text: String(text ?? '') } })
  } catch (e) {
    console.warn('历史条目删除不可用：', e?.message || e)
    return null
  }
}
