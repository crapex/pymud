// 当前活跃 WebSocket 客户端连接信息（只读，状态栏连接数提示用）。
import { fetchJSON } from './client.js'

export function fetchConnections() {
  return fetchJSON('/api/v1/pymud/connections')
}
