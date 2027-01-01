import { fetchJSON } from './client.js'

export function fetchConfigValues(keys) {
  return fetchJSON(`/api/v1/pymud/config?keys=${keys.join(',')}`)
}

export function postConfigValues(patch) {
  return fetchJSON('/api/v1/pymud/config', { method: 'POST', body: patch })
}

// ── 配置页（/config）专用通道 ─────────────────────────────────────────
//
// 与上面那对「只改内存」的旧端点并存：配置页这一组会**落盘**到用户配置文件，
// 并在成功后广播 mud.app.config.reload。

/** 取字段元数据树（类型 / 当前值 / 默认值 / 来源 / 可写性）。 */
export function fetchConfigSchema() {
  return fetchJSON('/api/v1/pymud/config/schema')
}

/** 按点号路径读单个值（调试 / 校验用）。 */
export function fetchConfigValue(path) {
  return fetchJSON(`/api/v1/pymud/config/value?path=${encodeURIComponent(path)}`)
}

/** 批量写入（点号路径 → 值）：校验 → 落盘 → 生效 → 广播。 */
export function saveConfigValues(patch) {
  return fetchJSON('/api/v1/pymud/config/values', { method: 'POST', body: patch })
}

/** 删除一个配置项（只作用于用户配置层）。 */
export function removeConfigValue(path) {
  return fetchJSON(`/api/v1/pymud/config/value?path=${encodeURIComponent(path)}`, { method: 'DELETE' })
}

/** 重新加载配置（重读文件 → 合并 → 校验 → 写回内存 → 广播）。 */
export function postConfigReload() {
  return fetchJSON('/api/v1/pymud/config/reload', { method: 'POST' })
}

/** 配置文件格式转换（yaml ↔ json）：目标文件名固定为 pymud.yaml / pymud.cfg。 */
export function convertConfigFormat(format) {
  return fetchJSON('/api/v1/pymud/config/convert', { method: 'POST', body: { format } })
}
