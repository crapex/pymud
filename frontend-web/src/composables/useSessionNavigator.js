// 会话跳转公共逻辑：右侧面板消息点击、顶部 Overview 行点击共用。
//
// 目标：按来源会话当前所在位置，把 UI 切到该会话：
//   1) 已在前端某个分栏的标签里 → 聚焦该分栏并激活标签；
//   2) 不在前端标签，但后端存在 → 在焦点分栏打开标签并设为当前（订阅由 Home 的
//      activeSessionId watch 统一触发）；
//   3) 前端与后端都没有 → 刷新一次后端会话列表再判断，仍没有则提示并返回 false。
import { ElMessage } from 'element-plus'
import { usePanesStore } from '../stores/panes.js'
import { useSessionStore } from '../stores/session.js'

export function useSessionNavigator({ activeView, refreshServerSessions } = {}) {
  const session = useSessionStore()
  const panes = usePanesStore()

  function hasBackendSession(id) {
    if (Array.isArray(session.serverSessionIds) && session.serverSessionIds.includes(id)) return true
    return (session.sessions || []).some((entry) => entry && entry.id === id)
  }

  function focusTerminalView() {
    if (activeView && typeof activeView === 'object' && 'value' in activeView) {
      activeView.value = 'terminal'
    }
  }

  /**
   * 切换到指定会话（已有标签则激活，不存在前端标签则按后端会话打开）。
   *
   * @param rawId 会话 id
   * @returns {Promise<boolean>} 是否成功切换
   */
  async function activateOrOpenSession(rawId) {
    const id = typeof rawId === 'string' ? rawId.trim() : ''
    if (!id) return false

    const owner = (panes.panes || []).find(
      (pane) => Array.isArray(pane.tabs) && pane.tabs.includes(id),
    )
    if (owner) {
      panes.activateTab(owner.id, id)
      focusTerminalView()
      return true
    }

    let exists = hasBackendSession(id)
    if (!exists && typeof refreshServerSessions === 'function') {
      try {
        await refreshServerSessions()
      } catch {
        // 刷新失败按「不存在」处理，下面统一提示；不阻塞已有界面
      }
      exists = hasBackendSession(id)
    }
    if (!exists) {
      ElMessage.warning(`来源会话不存在或已断开：${id}`)
      return false
    }

    panes.ensureTab(id)
    focusTerminalView()
    return true
  }

  return { activateOrOpenSession }
}
