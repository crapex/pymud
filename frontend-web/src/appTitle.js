// 网页标题：应用名大写 + 后端版本号；独立页面再加「页面名（ - 会话名）」前缀。
//
// 原先 index.html 里写死小写「pymud」。用户要求（2026-12-12）：大写，
// 并带上后端版本号 —— 形如「PYMUD - 0.27.dev+55」，
// 多开几个后端（远程 / 本地）时标签页上一眼能分清连的是哪个。
// 2026-12-15：/editor、/config、/replay 等独立页面需与主页面区分，
// 形如「日志回放 - 会话名 - PYMUD - 0.27.dev+55」；
// 页面名先到、/about 后到（或反之）都要能拼出最终标题。
//
// 应用名与版本号都来自后端：GET /api/v1/pymud/about（免鉴权）返回
// { appname, version, ... }。
import { fetchAppInfo } from './api/appinfo.js'

const defaultAppName = 'PYMUD'

// 两段独立维护：基础标题（应用名 + 版本）与页面标题（由路由 / 页面动态设置）
let baseTitle = ''
let pageTitle = ''

function composeTitle() {
  const text = [pageTitle, baseTitle].filter(Boolean).join(' - ')
  if (text) document.title = text
}

/** 把后端给的应用信息写进基础标题。 */
export function applyAppTitle(info) {
  const name = String(info?.appname || defaultAppName).toUpperCase()
  const version = String(info?.version || '').trim()
  baseTitle = version ? `${name} - ${version}` : name
  composeTitle()
}

/** 设置当前页面标题前缀（空串 = 回落到只有基础标题，如主页面）。 */
export function setPageTitle(title) {
  pageTitle = String(title || '').trim()
  composeTitle()
}

/** 路由跳转后按 route.meta.title 同步页面标题前缀。 */
export function applyRouteTitle(route) {
  setPageTitle(route?.meta?.title || '')
}

/**
 * 拉后端 /about 并刷新标题。
 *
 * 后端还没起来时不该报错 —— 标题保持 index.html 里的静态值即可。
 */
export async function syncAppTitle() {
  try {
    const info = await fetchAppInfo()
    applyAppTitle(info)
  } catch {
    // 连不上后端：保留静态标题
  }
}
