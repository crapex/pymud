// 鉴权 token 存储：access 只在内存（短生命周期），refresh 落 localStorage。
// 仅供 api/client.js 的 401 续期路径使用——pymud v0.1 前端还没登录页。
import { defineStore } from 'pinia'
import { fetchJSON } from '../api/client.js'

const REFRESH_STORAGE_KEY = 'pymud.refresh'

export const useAuthStore = defineStore('auth', {
  state: () => ({ access: null, refresh: null }),
  actions: {
    initFromStorage() {
      this.refresh = localStorage.getItem(REFRESH_STORAGE_KEY)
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
    async refreshNow() {
      if (!this.refresh) {
        this.clear()
        return false
      }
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
      } catch {
        this.clear()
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
     * 而 client 的 401 路径会「自动 refresh → 仍失败则 clear()」——若带 auth，
     * 用户只是输错当前密码就会被清掉登录态。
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
