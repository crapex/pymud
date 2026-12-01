// 终端注册表：XtermView 按会话登记自己的复制 API，Home / 快捷键按 sid 取。
// 与 useMudSocket 的 setCloseRequestHandler 同样的模块级单例风格。
const terminals = new Map()

export function registerTerminal(sessionId, api) {
  if (!sessionId || !api) return
  terminals.set(sessionId, api)
}

export function unregisterTerminal(sessionId, api) {
  if (!sessionId) return
  // 传入 api 时只删自己，避免新组件被旧组件的卸载误删（切会话时两个实例会短暂共存）
  if (api && terminals.get(sessionId) !== api) return
  terminals.delete(sessionId)
}

export function getTerminal(sessionId) {
  return sessionId ? terminals.get(sessionId) : undefined
}
