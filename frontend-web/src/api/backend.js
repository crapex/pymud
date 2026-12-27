// 远程后端地址：单 key localStorage + 内存暂存态。
// host 为空 = 本地后端：backendBase()/wsBase() 返回空串，所有出口继续用相对路径。
const STORAGE_KEY = 'pymud.backend'
const DEFAULT = { host: '', port: '8000', https: false }

let current = null

function defaultBackend() {
  return { ...DEFAULT }
}

/** 宽容归一：host 去两头空格与尾斜杠；空 port 按协议取默认；不抛错。 */
export function normalizeBackend(b) {
  const source = b && typeof b === 'object' ? b : {}
  const https = !!source.https
  const host = String(source.host ?? '').trim().replace(/[\s/]+$/, '')
  const hasPort = Object.prototype.hasOwnProperty.call(source, 'port')
  const port = hasPort
    ? (String(source.port ?? '').trim() || (https ? '443' : '80'))
    : DEFAULT.port
  return { host, port, https }
}

export function readBackend() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null')
    if (saved && typeof saved === 'object' && !Array.isArray(saved)) return normalizeBackend(saved)
  } catch {
    // 损坏值按默认处理
  }
  return defaultBackend()
}

function memoryBackend() {
  if (!current) current = readBackend()
  return current
}

function base(scheme) {
  const { host, port, https } = memoryBackend()
  if (!host) return ''
  return `${scheme}://${host}:${port}`
}

export function backendBase() {
  const { https } = memoryBackend()
  return base(https ? 'https' : 'http')
}

export function wsBase() {
  const { https } = memoryBackend()
  return base(https ? 'wss' : 'ws')
}

/** 只改内存态：登录 POST 要打到新地址，但失败时地址不得落盘。 */
export function stageBackend(b) {
  current = normalizeBackend(b)
}

export function commitBackend(b) {
  current = normalizeBackend(b)
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(current))
  } catch {
    // 存不下就只在本次会话生效
  }
}

/** 丢弃 stage，恢复为 localStorage 中的值。 */
export function revertBackend() {
  current = readBackend()
  return current
}

export function sameBackend(a, b) {
  const one = normalizeBackend(a)
  const other = normalizeBackend(b)
  return one.host === other.host && one.port === other.port && one.https === other.https
}

/** 是否为本地回环 / 同源后端地址（空 host = 同源本地，localhost、127.*、::1、0.0.0.0）。 */
export function isLocalBackendHost(host) {
  const raw = String(host ?? '').trim().toLowerCase()
  if (!raw) return true
  const normalized =
    raw.startsWith('[') && raw.endsWith(']') ? raw.slice(1, -1) : raw
  return (
    normalized === 'localhost' ||
    normalized.endsWith('.localhost') ||
    normalized === '::1' ||
    normalized === '0.0.0.0' ||
    /^127(?:\.\d{1,3}){3}$/.test(normalized)
  )
}

/** 状态栏展示用后端标识：本地回环统一为「本地」，远程显示完整 scheme://host:port。 */
export function backendLabel(backend = memoryBackend()) {
  const { host, port, https } = normalizeBackend(backend)
  if (isLocalBackendHost(host)) return '本地'
  return `${https ? 'https' : 'http'}://${host}:${port}`
}
