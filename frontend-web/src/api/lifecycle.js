// 进程生命周期控制：POST /api/v1/lifecycle/restart。
//
// 端点受 default.yaml 的 fastapi.lifecycle_enabled 开关控制，且有
// get_current_user 依赖 —— 调用方（菜单）必须先确保已登录，否则会拿到 401。
//
// 成功后服务端用 os.execv 原地替换进程映像：本请求能正常收到响应，
// 但随后 WS 必然断开，重连由 useMudSocket 的 3s 自动重连负责。
import { fetchJSON } from './client.js'

/**
 * @returns {Promise<{shutdown: boolean, restart: boolean}>}
 * @throws {ApiError} 未登录 / 开关未开 / 后端异常
 */
export function restartServer() {
  return fetchJSON('/api/v1/lifecycle/restart', { method: 'POST' })
}
