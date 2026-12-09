// 脚本重载：POST /api/v1/pymud/reloadscript（后端 PyMudProvider）。
// path = 当前编辑的 .py 文件的相对路径（相对于沙箱根目录）。
import { fetchJSON } from './client.js'

/**
 * 请求后端重载指定脚本文件。
 * @param {string} path 当前编辑文件的相对路径
 */
export function reloadScript(path) {
  return fetchJSON('/api/v1/pymud/reloadscript', {
    method: 'POST',
    body: { path },
  })
}
