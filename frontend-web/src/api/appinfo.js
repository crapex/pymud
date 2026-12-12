// 后端应用信息：GET /api/v1/pymud/about（免鉴权）。
//
// 返回 { appname, appdesc, version, release, ... }：
// appname 是应用名（如 "PYMUD"），version 是后端包版本（如 "0.27.dev+55"）。
// 网页标题用它拼出「PYMUD - 0.27.dev+55」。
import { fetchJSON } from './client.js'

export async function fetchAppInfo() {
  // 免鉴权：切到别的后端时也别把旧 token 发过去
  const data = await fetchJSON('/api/v1/pymud/about', { auth: false })
  return data && typeof data === 'object' ? data : {}
}
