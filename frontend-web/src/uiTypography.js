// 主页面 UI 排版变量：字号跟随「视图 → 字号」，字体固定为系统 UI 字体栈。
//
// 口径（2026-12-26 用户确认）：
//   · 主页面所有 UI 文字使用系统 UI 字体栈，不跟随终端字体；
//   · 「视图 → 字体」只影响终端、状态窗口（LinkedSessionStatus）与回放终端；
//   · 所有显示只有字号与终端字号绑定：以**所选字号为基准档**（原 13px 档 =
//     所选字号），保留现有 12 / 11 / 10 三档的相对层级（12/13、11/13、10/13）；
//   · 布局高度/控件最小高度随字号增长，但默认档（14）下保持现有 32/24px。
//
// 本模块保持纯函数（无 Vue import），变量由 composables/useTypographyVars.js
// 注入 Home 根节点与 body（后者供 Element Plus teleport 弹层继承）。

/** 主页面 UI 字号下限 / 上限：终端字号可以降到 6，但菜单等 UI 文字停在可读下限。 */
export const UI_FONT_SIZE_MIN = 10
export const UI_FONT_SIZE_MAX = 20

/** 主页面 UI 的系统 UI 字体栈（与 style.css `:root` 默认值同源）。 */
export const UI_FONT_FAMILY =
  "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Microsoft YaHei', 'PingFang SC', 'Hiragino Sans GB', sans-serif"

/** 主页面 UI 的分级字号档位（以基础档 13 归一化）。 */
export const UI_FONT_TIERS = Object.freeze({
  base: 1,
  sm: 12 / 13,
  xs: 11 / 13,
  '2xs': 10 / 13,
})

/** 保留两位小数（CSS px 字符串）。 */
function px(value) {
  return `${Number(value.toFixed(2))}px`
}

/**
 * 所选字号 → 主页面 UI 基础字号（钳制到 10–20；非法值回落 14）。
 *
 * @param {number} fontSize 终端所选字号（px）
 * @returns {number}
 */
export function uiFontBaseSize(fontSize) {
  const n = Number(fontSize)
  if (!Number.isFinite(n) || n <= 0) return 14
  return Math.min(UI_FONT_SIZE_MAX, Math.max(UI_FONT_SIZE_MIN, n))
}

/**
 * 生成主页面 UI 排版 CSS 变量表。
 *
 * @param {number} fontSize 所选字号（px；UI 基础字号钳制在 10–20，非法回落 14）
 * @returns {Record<string, string>}
 */
export function uiTypographyStyle(fontSize) {
  const base = uiFontBaseSize(fontSize)
  const statusHeight = Math.max(24, Math.ceil(base * 1.5))
  return {
    '--pymud-ui-font-family': UI_FONT_FAMILY,
    '--pymud-ui-font-size': px(base),
    '--pymud-ui-font-size-sm': px(base * UI_FONT_TIERS.sm),
    '--pymud-ui-font-size-xs': px(base * UI_FONT_TIERS.xs),
    '--pymud-ui-font-size-2xs': px(base * UI_FONT_TIERS['2xs']),
    // 固定行高下限：默认字号 14 时保持现有 32 / 24px，不会一上来就跳高
    '--pymud-ui-menu-height': `${Math.max(32, Math.ceil(base * 2))}px`,
    // 标签条与底部状态栏等高；右侧活动条也复用 --pymud-ui-status-height
    '--pymud-ui-tab-height': `${statusHeight}px`,
    '--pymud-ui-status-height': `${statusHeight}px`,
    '--pymud-ui-control-height': `${statusHeight}px`,
  }
}
