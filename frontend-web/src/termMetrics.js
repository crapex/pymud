// 终端行高 / 格宽倍数（用户偏好，localStorage 持久化）。
//
// 与「字体 / 字号」（src/termFont.js）是同一类东西，但**作用面不同**：
//   · 字体 / 字号同时作用于终端、状态面板（LinkedSessionStatus）与右侧面板
//     （RightSidebar）三处 —— 那三处都是普通 HTML 排版；
//   · 行高 / 格宽只作用于**终端网格**（canvas 的格子）—— 面板是流式排版，
//     没有「格子」这个概念，套不上行高/格宽。
//
// 口径（与 src/terminal/view/canvas2d/geometry.ts 同源）：
//   · **格高 = max(字号 × 行高倍数, 字体行框高)**（D-R4：行框高 = 实测的
//     ascent + descent，默认字体下 = 1.25em）—— 倍数 1.0 **不是** 1em，
//     而是「不额外放大」：格高仍被行框高托底；
//   · **格宽 = 参考字形实测 advance × 格宽倍数**（1.0 = 'M' 的 advance，= 原口径）。
// 倍数只放大**格子**，不放大**字形** —— 放大的是格与格之间的留白。
//
// 做成普通模块而不是 Pinia store：与 termFont.js 同一层级（模块级单例 +
// localStorage），没有网络与异步流程。
import { ref } from 'vue'

/** 行高倍数档位：以字体行框标准值为基准做 0.8–1.2 倍缩放。 */
export const TERM_LINE_HEIGHT_OPTIONS = [0.8, 0.9, 1, 1.1, 1.2]

/**
 * 格高的**行框下限**（D-R4 / D-R7）：**1.25em**。
 *
 * = PymudMono SC 的行框高（fontTools 权威值：hhea ascent 965 / descent 215 /
 * lineGap 70 → (965 + 215 + 70) / 1000 = 1.25em）。
 *
 * ⚠️ **终端侧是实测的**（`canvas2d/geometry.ts` 的 `measureFontMetrics` ——
 *   换字体后行框高会变）；这里是**冻结的缺省值**，给 **HTML 侧**用
 *   （状态面板的 `line-height`，D-R7）—— 同一份字体 → 同一个行框 ✓。
 *
 * ⚠️ 用户选了**别的**字体时，HTML 侧仍按 1.25em 走（终端侧按实测）→
 *   两者会差一点点（面板只是显示面，不影响终端网格）。
 */
export const TERM_LINE_BOX_EM = 1.25

/** 默认档（= 原口径，不改变现有观感）。 */
export const TERM_LINE_HEIGHT_DEFAULT = 1
export const TERM_CELL_WIDTH_DEFAULT = 1

/**
 * 状态面板的行高（em）—— **行框标准值 × 行高倍数**（D-R7 同源口径）。
 *
 * 与终端的格高口径**同源**：格高 = 字体行框标准值 × 行高倍数；
 * 面板是 HTML，没有「格子」，但**行距必须与终端一致** → 行框标准 1.25em × 倍数。
 *
 * **为什么抽成纯函数**（而不是留在组件的 computed 里）：行高是**视觉**属性，
 * 组件把它写进 DOM 的 inline style → 测试只能去读 `el.style.lineHeight` ——
 * 那是**视觉断言**（改一次样式就红，与行为无关），已被 M7 / S7.1 的出口判据
 * 「没有一条断言 DOM 结构」排除。抽成纯函数后，测试直接断言**同源口径本身**，
 * 组件侧再用 `defineExpose` 把生效值暴露出来（组件契约）→ 断言不再碰 DOM。
 */
export function statusPanelLineHeightEm() {
  return TERM_LINE_BOX_EM * termLineHeight.value
}

const STORAGE_KEY = 'pymud.termMetrics'

/** 当前行高倍数。 */
export const termLineHeight = ref(TERM_LINE_HEIGHT_DEFAULT)
/**
 * 当前格宽倍数：**固定为 1**（用户 2026-12-25 裁定取消格宽的前端设置界面与
 * 持久化；渲染内核 `cellWidthFor()` 的缩放能力保留）。
 */
export const termCellWidth = ref(TERM_CELL_WIDTH_DEFAULT)

function persistTermMetrics() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ lineHeight: termLineHeight.value }))
  } catch {
    // 存不下就只在内存里生效，本次会话照样能用
  }
}

/**
 * 从 localStorage 恢复行高选择。值不合法一律回退默认，绝不抛错。
 * 旧版本残留的 `cellWidth` 字段被忽略，格宽恒为 1。
 */
export function readStoredTermMetrics() {
  let lineHeight = TERM_LINE_HEIGHT_DEFAULT
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null')
    if (saved && TERM_LINE_HEIGHT_OPTIONS.includes(saved.lineHeight)) lineHeight = saved.lineHeight
  } catch {
    // localStorage 被写坏 / 隐私模式读不到：按默认处理
  }
  if (termLineHeight.value !== lineHeight) termLineHeight.value = lineHeight
  if (termCellWidth.value !== TERM_CELL_WIDTH_DEFAULT) termCellWidth.value = TERM_CELL_WIDTH_DEFAULT
}

/** 选行高倍数档：不在档位表的一律回落默认档。 */
export function selectTermLineHeight(value) {
  termLineHeight.value = TERM_LINE_HEIGHT_OPTIONS.includes(value) ? value : TERM_LINE_HEIGHT_DEFAULT
  persistTermMetrics()
}
