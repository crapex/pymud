// 保留键登记册：与应用/浏览器冲突的按键组合（前端判定）。
import { SHORTCUTS, isMac } from './shortcuts.js'

const RESERVED = new Set([
  // 浏览器 / 系统保留键：F1 帮助、F3 查找下一个、F5 重载、F6 地址栏、F7 插入符浏览、
  // F10 菜单、F11 全屏、F12 开发者工具（部分不可拦截或拦截不可靠）。
  'F1', 'F3', 'F5', 'F6', 'F7', 'F10', 'F11', 'F12',
  'Ctrl+F5',
  'Ctrl+Shift+I', 'Ctrl+Shift+J', 'Ctrl+Shift+C',
  'Ctrl+P', 'Ctrl+Tab',
  'Ctrl+1', 'Ctrl+2', 'Ctrl+3', 'Ctrl+4', 'Ctrl+5', 'Ctrl+6', 'Ctrl+7', 'Ctrl+8', 'Ctrl+9',
  'Alt+Tab', 'Alt+F4',
])

const MAC_RESERVED = new Set([
  'Meta+Q', 'Meta+W', 'Meta+T', 'Meta+N', 'Meta+Space', 'Meta+Tab',
  'Meta+1', 'Meta+2', 'Meta+3', 'Meta+4', 'Meta+5', 'Meta+6', 'Meta+7', 'Meta+8', 'Meta+9',
])

export function buildReservedChordKeys(opts = {}) {
  const mac = opts.mac ?? isMac()
  const out = new Set(RESERVED)
  if (mac) for (const k of MAC_RESERVED) out.add(k)
  // 应用快捷键：按显示语义登记（Mod+字母）；虽不在白名单，也用于将来放开时自动生效
  for (const s of SHORTCUTS) {
    const mod = mac ? 'Meta' : 'Ctrl'
    const key = String(s.key || '')
    if (/^[a-z]$/.test(key)) out.add(`${mod}+${key.toUpperCase()}`)
    else out.add(`${mod}+${key}`)
  }
  return out
}

export function isReservedChordKey(chordKeyStr, opts = {}) {
  return buildReservedChordKeys(opts).has(chordKeyStr)
}
