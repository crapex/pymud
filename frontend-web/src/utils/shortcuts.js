// 快捷键统一表：一份数据同时驱动「键盘事件是否命中」与「菜单上显示什么标签」，
// 菜单上写的和实际生效的永远是同一套，不会漂移。
//
// 平台语义与 CodeMirror 的 Mod-* 一致：macOS 用 ⌘（meta），其它平台用 Ctrl。

/**
 * 当前是否 macOS。
 * 优先 navigator.userAgentData?.platform（'macOS' / 'Windows' / 'Linux'），
 * 不可用时降级 navigator.platform（/^Mac/i），再降级 navigator.userAgent。
 * 没有 navigator（SSR / node）或读取抛错时一律返回 false，绝不抛异常。
 */
export function isMac() {
  try {
    if (typeof navigator === 'undefined' || !navigator) return false
    const 平台 = navigator.userAgentData?.platform
    if (typeof 平台 === 'string' && 平台) return /^mac/i.test(平台)
    if (typeof navigator.platform === 'string' && /^Mac/i.test(navigator.platform)) return true
    if (typeof navigator.userAgent === 'string' && /Mac|iPhone|iPad|iPod/i.test(navigator.userAgent)) return true
    return false
  } catch {
    return false
  }
}

/** 快捷键表：id 是查表键，key 是小写单字母，mod 固定为平台修饰键。 */
export const SHORTCUTS = [
  { id: 'copyText', key: 'c', mod: 'mod', label: '复制文本' },
  { id: 'copyAnsi', key: 'r', mod: 'mod', label: '复制 ANSI' },
  { id: 'save', key: 's', mod: 'mod', label: '保存' },
  { id: 'reload', key: 'l', mod: 'mod', label: '重新加载当前脚本' },
  { id: 'find', key: 'f', mod: 'mod', label: '查找' },
  { id: 'replace', key: 'h', mod: 'mod', label: '替换' },
  { id: 'triggerTest', key: '/', mod: 'mod', label: '触发器测试' },
]

const 按Id = new Map(SHORTCUTS.map((项) => [项.id, 项]))

/** 按 id 查表；查不到返回 null（不抛）。 */
export function shortcut(id) {
  return 按Id.get(id) || null
}

/**
 * 当前平台应该显示的标签：mac → '⌘S'（U+2318，无空格），其它 → 'Ctrl+S'。
 * 查不到 id 返回 null，由调用方决定怎么显示。
 */
export function shortcutLabel(id) {
  const 项 = shortcut(id)
  if (!项) return null
  const 键 = 项.key.toUpperCase()
  return isMac() ? `⌘${键}` : `Ctrl+${键}`
}

/**
 * 事件是否命中某个快捷键（平台感知）：
 * mac 上必须 metaKey、其它平台必须 ctrlKey；带 Alt 一律不命中，shift 不影响。
 */
export function matchesShortcut(event, id) {
  const 项 = shortcut(id)
  if (!项 || !event) return false
  const 键 = typeof event.key === 'string' ? event.key.toLowerCase() : ''
  if (!键 || 键 !== 项.key) return false
  if (event.altKey) return false
  return isMac() ? !!event.metaKey && !event.ctrlKey : !!event.ctrlKey && !event.metaKey
}

/**
 * 事件是否发生在 CodeMirror 编辑器内部（编辑器聚焦时快捷键归 CodeMirror 独占处理，
 * 避免全局监听与 keymap 双触发）。closest 不存在时安全降级为「不在编辑器内」。
 */
export function isInEditor(event) {
  const target = event?.target
  if (typeof target?.closest !== 'function') return false
  return !!target.closest('.cm-editor')
}
