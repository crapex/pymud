// 终端字体清单：GET /api/v1/pymud/fonts（后端 FontsProvider，带鉴权）。
import { fetchJSON } from './client.js'

/**
 * 拉取可用终端字体列表。
 *
 * 失败返回 **[]** 而不是抛错 —— 菜单退回「默认」一项、终端继续用默认字体栈，
 * 字体接口挂了不能影响主窗口。
 */
export async function fetchFonts() {
  try {
    const data = await fetchJSON('/api/v1/pymud/fonts')
    return Array.isArray(data?.fonts) ? data.fonts : []
  } catch (e) {
    console.warn('字体列表不可用：', e?.message || e)
    return []
  }
}
