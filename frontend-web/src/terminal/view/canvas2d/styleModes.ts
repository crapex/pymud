// 粗体（SGR 1）/ 斜体（SGR 3）的**显示形态**（terminal.bold_mode / terminal.italic_mode）。
//
// 口径（用户 2026-12-25 裁定）：
//   · bold_mode = none / bold / bright / bright_bold（缺省 bright_bold，保持现观感）；
//   · italic_mode = none / italic（缺省 italic）。
//
// 本模块只做「属性 → 是否生效」的纯函数判定，供调色板（亮色映射）与渲染器
// （字体规格）共用，避免两处口径分叉（测量与绘制同源，D-R15）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 粗体显示形态。 */
export type BoldMode = 'none' | 'bold' | 'bright' | 'bright_bold'

/** 斜体显示形态。 */
export type ItalicMode = 'none' | 'italic'

export const DEFAULT_BOLD_MODE: BoldMode = 'bright_bold'
export const DEFAULT_ITALIC_MODE: ItalicMode = 'italic'

/** 归一化粗体形态：未知值回落到缺省（高亮粗体）。 */
export function normalizeBoldMode(value: unknown): BoldMode {
  return value === 'none' || value === 'bold' || value === 'bright' || value === 'bright_bold'
    ? value
    : DEFAULT_BOLD_MODE
}

/** 归一化斜体形态：未知值回落到缺省（斜体）。 */
export function normalizeItalicMode(value: unknown): ItalicMode {
  return value === 'none' || value === 'italic' ? value : DEFAULT_ITALIC_MODE
}

/** 该粗体格是否应使用**粗体字形**（真 700 face）。 */
export function boldUsesFace(bold: boolean, mode: BoldMode): boolean {
  return !!bold && (mode === 'bold' || mode === 'bright_bold')
}

/** 该粗体格是否应做**亮色映射**（16 色普通前景 → 亮色槽位）。 */
export function boldUsesBright(bold: boolean, mode: BoldMode): boolean {
  return !!bold && (mode === 'bright' || mode === 'bright_bold')
}

/** 该斜体格是否应使用**斜体字形**（真 italic face）。 */
export function italicUsesFace(italic: boolean, mode: ItalicMode): boolean {
  return !!italic && mode === 'italic'
}
