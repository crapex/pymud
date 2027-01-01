// 「关于」面板的四个数据源。
//
//   应用信息    GET /api/v1/pymud/about        （后端，免鉴权）
//   系统信息    GET /api/v1/pymud/systeminfo   （后端，需登录）
//   后端依赖包  GET /api/v1/pymud/about/packages（后端，需登录）
//   更新检查    GET /api/v1/pymud/update/check  （后端，需登录；仅探查 PyPI）
//   前端依赖包  GET /dep-info.json             （前端构建产物，免鉴权）
//
// 最后一项是**构建期生成**的静态文件（scripts/gen-dep-info.mjs），
// 随 dist 一起发布——它描述的是前端自己的依赖，与后端无关，
// 因此不走 API、也不带后端地址前缀。
import { fetchJSON } from './client.js'

/** 应用信息（appname / version / …）。 */
export function fetchAppInfo() {
  return fetchJSON('/api/v1/pymud/about', { auth: false })
}

/** 系统信息（system / node / python …）。 */
export function fetchSystemInfo() {
  return fetchJSON('/api/v1/pymud/systeminfo')
}

/** 后端 Python 依赖清单：{ runtime: [...], dev: [...], optional: [...] }。 */
export function fetchAboutPackages() {
  return fetchJSON('/api/v1/pymud/about/packages')
}

/**
 * 前端依赖清单（构建期生成的静态文件）。
 *
 * 形状：`{ generated_at?, packages: [...], components: [...] }`
 *   - packages：npm 依赖（包名 / 版本 / LICENSE / group）
 *   - components：前端内置组件（如 libghostty-vt：组件 / 版本 / LICENSE）
 *
 * 没构建 / 生成失败时会 404 —— 这里不抛错，交给调用方降级显示。
 * @returns {Promise<{generated_at?: string, packages: Array, components?: Array}>}
 */
export async function fetchFrontendPackages() {
  const response = await fetch('/dep-info.json')
  if (!response.ok) throw new Error(`dep-info.json 不可用（HTTP ${response.status}）`)
  const data = await response.json()
  return data && typeof data === 'object' ? data : { packages: [] }
}

/**
 * 检查 PyPI 是否有新版本。
 * 返回 { current_version, latest_version, has_update, url, project_url }。
 */
export function checkForUpdates() {
  return fetchJSON('/api/v1/pymud/update/check')
}
