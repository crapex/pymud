// 鉴权 token 存储：access 只在内存（短生命周期），refresh 落 localStorage。
// 只供 api/client.js 的 401 续期路径与 useMudSocket 的重连路径使用。
//
// 续期契约（2026-12-14 修「聊天途中忽然退出登录」，2026-12-26 补多标签同步）：
// - 没有定时刷新，access 过期后由 401 懒刷新；
// - 后端 /auth/refresh 是**严格轮转**（用一次即吊销旧 refresh），所以并发 401
//   必须共用同一次刷新，否则后到的请求拿旧牌去换 → 10210 → 误清登录态；
// - 只有「服务端判定令牌失效」才是终局失败；网络错误 / 5xx 只是暂时失败，
//   必须保留 refresh，否则一次断网就等于永久登出。
// - 多个标签页/窗口共享同一个 localStorage refresh：任一标签轮转后其它标签
//   必须同步新令牌；刷新本身用跨标签锁串行，且拿旧牌换到 10210 时要先复查
//   存储里是否已有别标签写入的新牌，避免把并发轮转误判成登录失效。
import { defineStore } from 'pinia'
import { fetchJSON } from '../api/client.js'

const REFRESH_STORAGE_KEY = 'pymud.refresh'
const LOCAL_LOGIN_DISMISS_KEY = 'pymud.localLoginDismissed'

// 跨标签刷新互斥：优先 Web Locks（同源跨标签生效）；非安全上下文（如局域网
// HTTP）没有 navigator.locks 时退回 localStorage 租约锁。
const REFRESH_LOCK_NAME = 'pymud.auth.refresh'
const REFRESH_LOCK_STORAGE_KEY = 'pymud.auth.refresh.lock'
const LOCK_LEASE_MS = 15000
const LOCK_WAIT_MS = 8000
const LOCK_SETTLE_MIN_MS = 12
const LOCK_SETTLE_JITTER_MS = 18
// 终局失败后给别标签刚落盘的新牌留一点时间，再决定是否真的清登录态。
const TERMINAL_RECHECK_DELAY_MS = 60
const TERMINAL_RECHECK_TIMES = 2
// 一次刷新最多换牌重试次数（只用于「旧牌已被别标签轮转」的并发情形）。
const MAX_REFRESH_ATTEMPTS = 3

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
// storage 事件监听同一时刻只绑定当前 store 实例（重复 initFromStorage 时先解绑旧的）。
let storageListener = null

function isTerminalRefreshFailure(error) {
  return Boolean(error) && typeof error === 'object' && TERMINAL_REFRESH_CODES.has(error.code)
}

function readStoredRefresh() {
  try {
    if (typeof localStorage === 'undefined') return { ok: false, value: null }
    return { ok: true, value: localStorage.getItem(REFRESH_STORAGE_KEY) }
  } catch {
    return { ok: false, value: null }
  }
}

function writeStoredRefresh(token) {
  try {
    if (typeof localStorage !== 'undefined') localStorage.setItem(REFRESH_STORAGE_KEY, token)
  } catch {
    // 存不下时仍保留内存态；下次刷新会再尝试写回
  }
}

function removeStoredRefresh() {
  try {
    if (typeof localStorage !== 'undefined') localStorage.removeItem(REFRESH_STORAGE_KEY)
  } catch {
    // 忽略存储不可用
  }
}

/** 用户显式退出后当前标签页不再自动尝试本机免密登录（刷新页面仍生效）。 */
export function markLocalLoginDismissed() {
  try {
    if (typeof sessionStorage !== 'undefined') sessionStorage.setItem(LOCAL_LOGIN_DISMISS_KEY, '1')
  } catch {
    // 忽略存储不可用
  }
}

export function clearLocalLoginDismissed() {
  try {
    if (typeof sessionStorage !== 'undefined') sessionStorage.removeItem(LOCAL_LOGIN_DISMISS_KEY)
  } catch {
    // 忽略存储不可用
  }
}

export function isLocalLoginDismissed() {
  try {
    return typeof sessionStorage !== 'undefined' && sessionStorage.getItem(LOCAL_LOGIN_DISMISS_KEY) === '1'
  } catch {
    return false
  }
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function newLockOwner() {
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
}

/**
 * 同源跨标签互斥执行（Web Locks 优先）。
 *
 * 回调内部必须重新读取 localStorage 的最新 refresh 再请求 /auth/refresh，
 * 因为等锁期间别的标签可能已经完成轮转。
 */
async function withRefreshLock(fn) {
  const locks = typeof navigator !== 'undefined' ? navigator.locks : null
  if (locks && typeof locks.request === 'function') {
    return locks.request(REFRESH_LOCK_NAME, () => fn())
  }
  return withStorageLock(fn)
}

/**
 * localStorage 租约锁降级实现。
 *
 * localStorage 没有原子 CAS：写入后再做一次短随机等待并读回确认 owner，
 * 把「两个标签同时写入都以为自己拿到锁」的概率压低。极端撞锁时由
 * performRefresh 的「10210 后复查新牌重试」兜底；拿不到锁/等锁超时也
 * 不阻塞登录恢复（最终仍由服务端轮转结果与复查逻辑保证不误清）。
 */
async function withStorageLock(fn) {
  const owner = newLockOwner()
  const deadline = Date.now() + LOCK_WAIT_MS
  let acquired = false

  while (Date.now() < deadline) {
    const now = Date.now()
    let current = null
    try {
      const raw = localStorage.getItem(REFRESH_LOCK_STORAGE_KEY)
      current = raw ? JSON.parse(raw) : null
    } catch {
      break // 存储不可用时直接执行，依赖后续复查兜底
    }
    const expired = !current || !Number.isFinite(current.expiresAt) || current.expiresAt <= now
    if (expired) {
      try {
        localStorage.setItem(
          REFRESH_LOCK_STORAGE_KEY,
          JSON.stringify({ owner, expiresAt: now + LOCK_LEASE_MS }),
        )
      } catch {
        break // 同上：无法互斥时仍允许刷新，避免登录恢复被卡死
      }
      await sleep(LOCK_SETTLE_MIN_MS + Math.random() * LOCK_SETTLE_JITTER_MS)
      let confirmed = null
      try {
        const raw = localStorage.getItem(REFRESH_LOCK_STORAGE_KEY)
        confirmed = raw ? JSON.parse(raw) : null
      } catch {
        break
      }
      if (confirmed && confirmed.owner === owner) {
        acquired = true
        break
      }
    } else {
      await sleep(30 + Math.random() * 40)
    }
  }
  try {
    return await fn()
  } finally {
    if (acquired) {
      try {
        const raw = localStorage.getItem(REFRESH_LOCK_STORAGE_KEY)
        const current = raw ? JSON.parse(raw) : null
        if (current && current.owner === owner) localStorage.removeItem(REFRESH_LOCK_STORAGE_KEY)
      } catch {
        // 清理失败只会让锁等租约到期；不影响刷新结果
      }
    }
  }
}

function detachStorageListener() {
  if (storageListener && typeof window !== 'undefined') {
    window.removeEventListener('storage', storageListener)
  }
  storageListener = null
}

/**
 * 监听同源其它标签对 refresh key 的改动：
 * - 写入新 refresh（登录/轮转）：本标签同步到内存，后续刷新会用最新牌；
 *   已有 access 的标签不打断当前 WS / 请求。
 * - 移除（退出/终局清理）：本标签同步清空登录态。
 */
function attachStorageListener(store) {
  detachStorageListener()
  if (typeof window === 'undefined') return
  storageListener = (event) => {
    if (event.key !== REFRESH_STORAGE_KEY) return
    if (event.newValue === null) {
      store.clear()
      return
    }
    // 本标签本来就没登录时，不因别的标签登录而被动"复活"。
    if (!store.access && !store.refresh) return
    if (store.refresh !== event.newValue) store.refresh = event.newValue
  }
  window.addEventListener('storage', storageListener)
}

export const useAuthStore = defineStore('auth', {
  state: () => ({ access: null, refresh: null }),
  actions: {
    initFromStorage() {
      const stored = readStoredRefresh()
      this.refresh = stored.ok ? stored.value : null
      attachStorageListener(this)
    },
    /** 吸收 localStorage 中其它标签写入的最新 refresh（同步，不依赖 storage 事件）。 */
    syncRefreshFromStorage() {
      const stored = readStoredRefresh()
      if (stored.ok && stored.value && stored.value !== this.refresh) {
        this.refresh = stored.value
      }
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
      // 新会话不继承旧的在途刷新（旧响应的守卫在 performRefresh 内）。
      pendingRefresh = null
      this.access = data.access_token
      this.refresh = data.refresh_token
      writeStoredRefresh(data.refresh_token)
      clearLocalLoginDismissed()
      return data
    },
    /** 本机 loopback 免密登录（后端未开启或不满足条件时抛错，由调用方静默回落）。 */
    async localLogin() {
      const data = await fetchJSON('/api/v1/auth/local-login', {
        method: 'POST',
        auth: false,
      })
      pendingRefresh = null
      this.access = data.access_token
      this.refresh = data.refresh_token
      writeStoredRefresh(data.refresh_token)
      clearLocalLoginDismissed()
      return data
    },
    /** 启动期尝试本机免密登录：已显式退出或后端拒绝时返回 false（不抛错）。 */
    async tryLocalLogin() {
      if (this.access) return true
      if (isLocalLoginDismissed()) return false
      try {
        await this.localLogin()
        return true
      } catch {
        return false
      }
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
      // 先吸收 localStorage 中可能已更新的令牌，避免拿已被别标签轮转的旧牌。
      this.syncRefreshFromStorage()
      if (!this.refresh) {
        this.clear()
        return false
      }
      if (!pendingRefresh) {
        const current = this.performCrossTabRefresh().finally(() => {
          if (pendingRefresh === current) pendingRefresh = null
        })
        pendingRefresh = current
      }
      return pendingRefresh
    },
    /** 拿跨标签锁后再刷新：等锁期间别标签可能已完成轮转，进锁后重新同步一次。 */
    async performCrossTabRefresh() {
      return withRefreshLock(async () => {
        this.syncRefreshFromStorage()
        return this.performRefresh()
      })
    },
    /** 真正的刷新请求：成功后换牌，失败按错误类型决定是否清登录态。 */
    async performRefresh() {
      for (let attempt = 0; attempt < MAX_REFRESH_ATTEMPTS; attempt++) {
        const attempted = this.refresh
        if (!attempted) {
          this.clear()
          return false
        }
        try {
          const data = await fetchJSON('/api/v1/auth/refresh', {
            method: 'POST',
            body: { refresh_token: attempted },
            auth: false,
          })
          // 请求期间本标签已被重新登录/重设/其他标签同步替换：旧响应不得覆盖新令牌。
          if (this.refresh !== attempted) return Boolean(this.access)
          this.access = data.access_token
          this.refresh = data.refresh_token
          writeStoredRefresh(this.refresh)
          return true
        } catch (error) {
          // 暂时失败（断网 / 后端重启 / 5xx）：保留 refresh 与内存 access，
          // 交回调用方提示错误，下一次 401 会再试。清掉才是真的把人踢下线。
          if (!isTerminalRefreshFailure(error)) return false
          // 本标签已被新登录态或退出替换：这不是当前会话的终局失败。
          if (this.refresh !== attempted) return Boolean(this.access)
          // 并发标签页可能刚完成轮转并写入新牌：复查存储，有就换新牌重试。
          const hasNewer = await this.pickUpNewerRefresh(attempted)
          if (hasNewer && attempt + 1 < MAX_REFRESH_ATTEMPTS) continue
          // 复查后仍无更新令牌：确认是当前 session 的终局失败。
          if (this.refresh === attempted) this.clear()
          return false
        }
      }
      return false
    },
    /**
     * 终局失败复查：别标签刚完成的轮转可能还没被 storage 事件送达，
     * 直接读 localStorage 并在极短窗口内重试，避免把并发轮转误判成登出。
     */
    async pickUpNewerRefresh(attempted) {
      const readNewer = () => {
        const stored = readStoredRefresh()
        if (stored.ok && stored.value && stored.value !== attempted) return stored.value
        return null
      }
      let newer = readNewer()
      if (!newer) {
        for (let i = 0; i < TERMINAL_RECHECK_TIMES; i++) {
          await sleep(TERMINAL_RECHECK_DELAY_MS)
          newer = readNewer()
          if (newer) break
        }
      }
      if (newer) {
        this.refresh = newer
        return true
      }
      return false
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
      pendingRefresh = null
      this.access = data.access_token
      this.refresh = data.refresh_token
      writeStoredRefresh(data.refresh_token)
      clearLocalLoginDismissed()
      return data
    },
    clear() {
      pendingRefresh = null
      this.access = null
      this.refresh = null
      removeStoredRefresh()
    },
  },
})
