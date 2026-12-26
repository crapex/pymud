// 菜单子项宽度估算：视图子菜单按最长标签撑开，避免字体名被折成两三行。
//
// 主页面 UI 用所选等宽字体（英文 / 数字约 0.5em，中日韩宽字符 1em），
// 所以统一用 ch 计数：西文 1ch、宽字符 2ch；再留出左右内边距、
// 勾选标记列与 gap-6 的余量。

const WIDE_RANGES = [
  [0x1100, 0x115f],
  [0x2e80, 0xa4cf],
  [0xac00, 0xd7a3],
  [0xf900, 0xfaff],
  [0xfe30, 0xfe4f],
  [0xff00, 0xff60],
  [0xffe0, 0xffe6],
  [0x1f300, 0x1faff],
  [0x20000, 0x3fffd],
]

/** 子菜单项除文字外的额外宽度（ch）：px-3 两侧 + gap-6 + 右侧勾选列。 */
export const SUBMENU_EXTRA_CH = 8

/** 估算一段文案占多少 ch（宽字符按 2ch）。 */
export function textWidthCh(text) {
  let width = 0
  for (const ch of String(text ?? '')) {
    const cp = ch.codePointAt(0) ?? 0
    width += WIDE_RANGES.some(([start, end]) => cp >= start && cp <= end) ? 2 : 1
  }
  return width
}

/**
 * 按最长标签计算子菜单最小宽度（ch）。
 *
 * @param items 子菜单项数组（字符串或 `{ label }` 对象）
 */
export function submenuWidthCh(items) {
  let longest = 0
  for (const item of items || []) {
    const label = typeof item === 'string' ? item : item?.label ?? ''
    longest = Math.max(longest, textWidthCh(label))
  }
  return longest + SUBMENU_EXTRA_CH
}
