// 后端进程资源指标（全局 WS 帧 mud.app.resource.usage 驱动，不绑定会话）。
//
// 后端只推语义值：rss_bytes（字节）、cpu_percent（进程口径：100 = 1 逻辑核）、
// cpu_count（逻辑核数）、ws_client_count（活跃 WebSocket 客户端连接数）、
// sampled_at（Unix 毫秒）。前端按收到数据刷新状态栏；
// 断线/重连期间保留上一次值，畸形帧整帧忽略。
import { defineStore } from 'pinia'

function nullableNonNegative(value) {
  if (value === null) return { ok: true, value: null }
  if (typeof value === 'number' && Number.isFinite(value) && value >= 0) {
    return { ok: true, value }
  }
  return { ok: false, value: null }
}

function positiveInteger(value) {
  if (typeof value === 'number' && Number.isInteger(value) && value >= 1) {
    return { ok: true, value }
  }
  return { ok: false, value: null }
}

function nonNegativeNumber(value) {
  if (typeof value === 'number' && Number.isFinite(value) && value >= 0) {
    return { ok: true, value }
  }
  return { ok: false, value: null }
}

function nonNegativeInteger(value) {
  if (typeof value === 'number' && Number.isInteger(value) && value >= 0) {
    return { ok: true, value }
  }
  return { ok: false, value: null }
}

/**
 * 纯函数：把一帧 mud.app.resource.usage 校验后写入目标状态。
 * 任一字段类型非法则整帧忽略（不覆盖已有值），返回 false。
 */
export function applyResourceUsage(state, frame) {
  if (!state || !frame || typeof frame !== 'object' || Array.isArray(frame)) {
    return false
  }
  const cpu = nullableNonNegative(frame.cpu_percent)
  const rss = nullableNonNegative(frame.rss_bytes)
  const cores = positiveInteger(frame.cpu_count)
  const wsClients = nonNegativeInteger(frame.ws_client_count)
  const sampled = nonNegativeNumber(frame.sampled_at)
  if (!cpu.ok || !rss.ok || !cores.ok || !wsClients.ok || !sampled.ok) return false
  state.cpuPercent = cpu.value
  state.cpuCount = cores.value
  state.rssBytes = rss.value
  state.wsClientCount = wsClients.value
  state.sampledAt = sampled.value
  return true
}

export const useResourceStore = defineStore('resource', {
  state: () => ({
    cpuPercent: null,
    cpuCount: null,
    rssBytes: null,
    wsClientCount: null,
    sampledAt: null,
  }),
  actions: {
    applyUsage(frame) {
      return applyResourceUsage(this, frame)
    },
    reset() {
      this.cpuPercent = null
      this.cpuCount = null
      this.rssBytes = null
      this.wsClientCount = null
      this.sampledAt = null
    },
  },
})
