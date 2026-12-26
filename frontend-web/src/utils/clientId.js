// 客户端设备标识：为当前浏览器客户端生成并持久化一个随机 ID。
//
// 用途仅限**偏好命名空间**（后端按 user_id + device_id 隔离布局等配置），
// 不参与登录鉴权；localStorage 为主、cookie 为兜底（localStorage 被清时还能找回），
// 两者都无效（首次 / 清站点数据）时重新生成。格式与后端 `_validate_device_id` 一致：
// 首字符字母或数字，后续允许字母、数字及 ._:-，总长 8–64。

const STORAGE_KEY = 'pymud.clientId'
const COOKIE_NAME = 'pymud_client_id'
const COOKIE_MAX_AGE = 60 * 60 * 24 * 365
const ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:-]{7,63}$/

function isValid(value) {
  return typeof value === 'string' && ID_PATTERN.test(value)
}

function readStorage() {
  try {
    return localStorage.getItem(STORAGE_KEY) ?? ''
  } catch {
    return ''
  }
}

function writeStorage(id) {
  try {
    localStorage.setItem(STORAGE_KEY, id)
  } catch {
    // 隐私模式 / 配额满：失败时仍由 cookie 或本次内存中的 ID 生效
  }
}

function readCookie() {
  if (typeof document === 'undefined') return ''
  const prefix = `${COOKIE_NAME}=`
  const cookie = String(document.cookie ?? '')
  for (const item of cookie.split(';')) {
    const part = item.trim()
    if (!part.startsWith(prefix)) continue
    try {
      return decodeURIComponent(part.slice(prefix.length))
    } catch {
      return ''
    }
  }
  return ''
}

function writeCookie(id) {
  if (typeof document === 'undefined') return
  try {
    document.cookie = `${COOKIE_NAME}=${encodeURIComponent(id)}; path=/; max-age=${COOKIE_MAX_AGE}; SameSite=Lax`
  } catch {
    // cookie 写入失败不影响 localStorage 主路径
  }
}

function generateId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  const bytes = new Uint8Array(16)
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(bytes)
  } else {
    for (let i = 0; i < bytes.length; i += 1) bytes[i] = Math.floor(Math.random() * 256)
  }
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}

/** 读取（必要时生成并持久化）当前浏览器客户端标识。 */
export function getClientId() {
  let id = readStorage()
  if (!isValid(id)) id = readCookie()
  if (!isValid(id)) id = generateId()
  writeStorage(id)
  writeCookie(id)
  return id
}
