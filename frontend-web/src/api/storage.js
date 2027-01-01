// 数据库维护：受管库盘点与全库空间回收。
import { fetchJSON } from './client.js'

/** 盘点受管数据库（app / 独立日志库 / 会话库）。 */
export function fetchStorage() {
  return fetchJSON('/api/v1/pymud/storage')
}

/** 回收全部受管数据库空间（逐库结果 + 汇总）。 */
export function compactAllStorage() {
  return fetchJSON('/api/v1/pymud/storage/compact', { method: 'POST' })
}
