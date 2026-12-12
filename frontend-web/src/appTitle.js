// 网页标题：应用名大写 + 后端版本号。
//
// 原先 index.html 里写死小写「pymud」。用户要求（2026-12-12）：大写，
// 并带上后端版本号 —— 形如「PYMUD - 0.27.dev+55」。
// 多开几个后端（远程 / 本地）时，标签页上一眼能分清连的是哪个。
import { fetchAppInfo } from './api/appinfo.js'

const 缺省应用名 = 'PYMUD'

/** 把后端给的应用信息写进网页标题。 */
export function applyAppTitle(info) {
  const name = String(info?.appname || 缺省应用名).toUpperCase()
  const version = String(info?.version || '').trim()
  document.title = version ? `${name} - ${version}` : name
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
