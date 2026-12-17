// 鉴权 token 存储：access 只在内存（短生命周期），refresh 落 localStorage。
// 只供 api/client.js 的 401 续期路径与 useMudSocket 的重连路径使用。
//
// 续期契约（2026-12-14 修「聊天途中忽然退出登录」）：
// - 没有定时刷新，access 过期后由 401 懒刷新；
// - 后端 /auth/refresh 是**严格轮转**（用一次即吊销旧 refresh），所以并发 401
//   必须共用同一次刷新，否则后到的请求拿旧牌去换 → 10210 → 误清登录态；
// - 只有「服务端判定令牌失效」才是终局失败；网络错误 / 5xx 只是暂时失败，
//   必须保留 refresh，否则一次断网就等于永久登出。
import { defineStore } from 'pinia'
import { fetchJSON } from '../api/client.js'

const REFRESH_STORAGE_KEY = 'pymud.refresh'

// 需要重新登录的终局错误码（框架 auth 段）：
// 40002 refresh 无效 / 40003 令牌类型不对 / 40004 已被吊销 / 40005 用户不存在（16 位 LAMSS 新码）；
// 兼容旧码 10208/10209/10210/10211。
// 其余（网络错误 code=null、5xx、40001 参数缺失）一律按暂时失败处理。
const TERMINAL_REFRESH_CODES = new Set([
  40002, 40003, 40004, 40005,
  10208, 10209, 10210, 10211,
])

// single-flight：并发 401 共用同一个 Promise，结束后置空（下一次 401 才重新发起）。
// 放模块级而不是 Pinia state —— 它是调度状态，不该被响应式追踪或持久化。
let pendingRefresh = null

function isTerminalRefreshFailure(error) {
  return Boolean(error) && typeof error === 'object' && TERMINAL_REFRESH_CODES.has(error.code)
}

export const useAuthStore = defineStore('auth', {
  state: () => ({ access: null, refresh: null }),
  actions: {
    initFromStorage() {
      this.refresh = localStorage.getItem(REFRESH_STORAGE_KEY)
    },
    /**
     * 页面刷新后的静默续期：有 refresh 无 access → 先换回 access 再放其余请求。
     *
     * main.js 在挂载前调用。没有它，Home 挂载时的一批带鉴权请求会同时 401、
     * 同时发起 refresh，轮转互斥之下登录态被清。
     */
    async bootstrap() {
      if (this.access) return true
      if (!this.refresh) return false
      return this.refreshNow()
    },
    async login(username, password) {
      const data = await fetchJSON('/api/v1/auth/login', {
        method: 'POST',
        body: { username, password },
        auth: false,
      })
      this.access = data.access_token
      this.refresh = data.refresh_token
      localStorage.setItem(REFRESH_STORAGE_KEY, data.refresh_token)
      return data
    },
    /**
     * 用 refresh 换新双令牌。
     *
     * 并发调用合并成一次 HTTP（返回同一个 Promise），避免自己吊销自己：
     * 后端轮转后旧 refresh 立即失效，第二个请求必然 10210。
     *
     * @returns {Promise<boolean>} true = 已拿到新 access，可以重试原请求
     */
    async refreshNow() {
      if (!this.refresh) {
        this.clear()
        return false
      }
      if (!pendingRefresh) {
        pendingRefresh = this.performRefresh().finally(() => {
          pendingRefresh = null
        })
      }
      return pendingRefresh
    },
    /** 真正的刷新请求：成功后换牌，失败按错误类型决定是否清登录态。 */
    async performRefresh() {
      try {
        const data = await fetchJSON('/api/v1/auth/refresh', {
          method: 'POST',
          body: { refresh_token: this.refresh },
          auth: false,
        })
        this.access = data.access_token
        this.refresh = data.refresh_token
        localStorage.setItem(REFRESH_STORAGE_KEY, data.refresh_token)
        return true
      } catch (error) {
        // 暂时失败（断网 / 后端重启 / 5xx）：保留 refresh 与内存 access，
        // 交回调用方提示错误，下一次 401 会再试。清掉才是真的把人踢下线。
        if (isTerminalRefreshFailure(error)) this.clear()
        return false
      }
    },
    /**
     * 重设**默认账号**的用户名 / 密码（框架 PUT /api/v1/auth/default-account）。
     *
     * body 由调用方组装（只带真正要改的字段）：
     *   { current_username, current_password, new_username?, new_password? }
     *
     * 关键：**必须 auth:false**。授权走请求体里的当前凭据，不需要 Bearer；
     * 而 client 的 401 路径会「自动 refresh → 仍失败则抛错」——若带 auth，
     * 用户只是输错当前密码就可能白跑一次刷新。
     *
     * 成功后框架会吊销旧 refresh 并换发新双令牌（JWT 的 sub 是用户名，
     * 改名后旧令牌必然失效），这里立刻换上新令牌，登录态无缝续上。
     *
     * headers 固定带 Accept-Language: zh-CN —— 框架按该头本地化错误文案，
     * 而本项目界面是全中文，不该随浏览器语言漂成英文。
     */
    async resetDefaultAccount(body) {
      const data = await fetchJSON('/api/v1/auth/default-account', {
        method: 'PUT',
        body,
        auth: false,
        headers: { 'Accept-Language': 'zh-CN' },
      })
      this.access = data.access_token
      this.refresh = data.refresh_token
      localStorage.setItem(REFRESH_STORAGE_KEY, data.refresh_token)
      return data
    },
    clear() {
      this.access = null
      this.refresh = null
      localStorage.removeItem(REFRESH_STORAGE_KEY)
    },
  },
})
