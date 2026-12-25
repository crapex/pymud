// 等待字体就位（终端内核）。
//
// **为什么要有超时**：字体是**网络资源**（自托管 woff2）→ 可能慢、可能失败、
// 可能永远 pending。等它是为了量准格宽（'M' 的 advance，D-R1），
// 但**绝不能因为它把终端的挂载卡死** —— 宁可先用口径兜底值（0.5em）挂上，
// 也不要让终端区一片空白。
//
// 这条是 2026-12-22「完全看不到任何渲染」事故的**结构性**防线：
// 那次的直接原因是 `termFont.js` 少 import 一个常量，但真正让它变成
// 「什么都没渲染」的是 —— 字体相关的异常**中断了整个挂载流程**。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import { clearGlyphMeasureCache } from './canvas2d/measure.ts'

/** 默认等待上限（毫秒）。 */
export const DEFAULT_FONT_READY_TIMEOUT_MS = 3000

/**
 * 等字体就位。
 *
 * ⚠️ **三个 face 都要预加载**（D-R6 v1.8）：合并字体 PymudMono SC 有
 *   Regular 400 / Bold 700 / Italic 400-italic 三个 face。只加载 400 那个 →
 *   粗体 / 斜体格在 face 就位前**回落 400 face** → 首帧的粗体根本不粗
 *   （而粗体格常常是标题 / 边框 → 一眼可见）。
 *   字体族**没有**某个 face 时，`load()` 匹配不到 → 返回空数组 → 无副作用。
 *
 * @param family     字体族名
 * @param fontSize   字号（像素）
 * @param fonts      document.fonts（缺省取全局的；传 null = 明确表示没有）
 * @param timeoutMs  等待上限（毫秒）
 * @returns true = 字体已就位；false = 超时 / 加载失败 / 环境不支持
 */
export async function waitForFontReady(
  family: string,
  fontSize: number,
  fonts?: FontFaceSet | null,
  timeoutMs: number = DEFAULT_FONT_READY_TIMEOUT_MS,
): Promise<boolean> {
  const set =
    fonts !== undefined
      ? fonts
      : typeof document !== 'undefined'
        ? document.fonts
        : null
  if (!set || typeof set.load !== 'function') return false
  try {
    // CSS font shorthand 的语法顺序：font-style → font-weight → font-size → font-family
    const specs = [
      `${fontSize}px "${family}"`,
      `bold ${fontSize}px "${family}"`,
      `italic ${fontSize}px "${family}"`,
    ]
    const loaded = Promise.all(
      specs.map((spec) => Promise.resolve(set.load(spec))),
    ).then(() => set.ready)
    const timeout = new Promise<'timeout'>((resolve) => {
      setTimeout(() => resolve('timeout'), timeoutMs)
    })
    const result = await Promise.race([loaded.then(() => 'ready' as const), timeout])
    if (result !== 'ready') return false
    // 字体是**晚加载**的：就位前量过的字形宽度是「回退字体」的宽度 → 全部作废。
    // 不清的话四象限的判据一直按回退字体算 → 框线被画成断续虚线
    // （见 tests/render/wide-fallback-font.test.ts）。
    clearGlyphMeasureCache()
    return true
  } catch {
    // 加载失败（网络错误等）→ 不抛，交给调用方用兜底值
    return false
  }
}
