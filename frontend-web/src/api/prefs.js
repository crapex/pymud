import { ApiError, fetchJSON } from './client.js'
import { getClientId } from '../utils/clientId.js'

// 后端按框架统一约定返回业务错误：HTTP 200 + 统一信封（错误由 code 表达），
// 「配置不存在」是业务码 23203（见 docs/error-code-spec.md），不是 HTTP 404。
const PREF_NOT_FOUND_CODE = 23203

// 后端以 X-Pymud-Client-Id 区分设备级配置（用户级旧客户端不带该头）。
function deviceHeaders() {
  return { 'X-Pymud-Client-Id': getClientId() }
}

export async function fetchPref(key) {
  try {
    return await fetchJSON(`/api/v1/user/prefs/${encodeURIComponent(key)}`, {
      headers: deviceHeaders(),
    })
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.code === PREF_NOT_FOUND_CODE)) return null
    throw error
  }
}

export async function savePref(key, value) {
  return fetchJSON(`/api/v1/user/prefs/${encodeURIComponent(key)}`, {
    method: 'PUT',
    body: { value },
    headers: deviceHeaders(),
  })
}
