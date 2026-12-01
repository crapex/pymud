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
    clear() {
      this.access = null
      this.refresh = null
      localStorage.removeItem(REFRESH_STORAGE_KEY)
    },
  },
})
