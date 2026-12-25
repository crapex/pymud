// 字体规格（CSS font-family 片段）—— 终端内核的字体相关小工具。
//
// **为什么需要它**：画布的 `ctx.font` 要的是一段**合法的 CSS font-family**，
// 而本项目要处理三种「字体名」形态：
//   ① 单个族名（`PymudMono SC`）—— 含空格，**必须加引号**；
//   ② 通用族名（`monospace`）—— 加不加引号都行；
//   ③ **字体栈**（`'PymudMono SC', 'Sarasa Term SC', monospace`）—— 里面已经
//      各自带引号，**整体原样用**，再包一层引号就是非法 CSS（浏览器会**静默
//      忽略**这次 `ctx.font` 赋值 → 字体没换 → 测量与绘制错位）。
//
// 之前 `measure.ts` / `cell.ts` 一律写成 `px "${name}"` → 传字体栈进去就成了
// `px "'PymudMono SC', ..."` → 非法 → `ctx.font` 赋值被浏览器忽略。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/**
 * 把字体族名 / 字体栈规范成合法的 CSS font-family 片段。
 *
 * @param spec 单个族名 或 字体栈（逗号分隔）
 */
export function cssFontFamily(spec: string): string {
  const trimmed = spec.trim()
  if (!trimmed) return 'monospace'
  // 字体栈：各项自带引号 → 原样用
  if (trimmed.includes(',')) return trimmed
  // 已经带引号的族名 → 原样用（再包一层就成了 ""X"" → 非法 CSS）
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"')) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'"))
  ) {
    return trimmed
  }
  // 合法标识符形式（monospace / PymudMonoSC）→ 不加引号也行
  if (/^[A-Za-z_][A-Za-z0-9_-]*$/.test(trimmed)) return trimmed
  // 含空格等 → 必须加引号
  return `"${trimmed}"`
}

/**
 * 归一化族名：**去掉首尾引号**。
 *
 * ⚠️ Chromium 把 `new FontFace('X', …)` 注册的 family 规范化成 CSS 带引号形式
 *   （实测 `face.family === '"X"'`），而 `@font-face` 注册的是**不带引号**的 X
 *   → 直接 `===` 比较两边永不相等 → 判重失效。
 */
function normalizeFamily(family: string): string {
  const s = family.trim()
  if (
    s.length >= 2 &&
    ((s.startsWith('"') && s.endsWith('"')) || (s.startsWith("'") && s.endsWith("'")))
  ) {
    return s.slice(1, -1)
  }
  return s
}

/** 归一化字重：CSS 的 `'normal'` / `'bold'` 字面量与数字字符串等价。 */
function normalizeWeight(weight: string | number | undefined): string {
  if (weight === undefined || weight === null) return '400'
  const s = String(weight).trim().toLowerCase()
  if (!s || s === 'normal') return '400'
  if (s === 'bold') return '700'
  return s
}

/**
 * 字体栈的**首个族名**（primary family）—— 真正会被用来画字的那个族。
 *
 * 栈里后面的族只是**缺字形时的兜底** → 「这个族有没有 700 face」只看首个族。
 *
 * @param spec 单个族名 或 字体栈（逗号分隔）
 */
export function primaryFamily(spec: string): string {
  const trimmed = spec.trim()
  if (!trimmed) return ''
  const first = trimmed.split(',')[0] ?? ''
  return normalizeFamily(first)
}

/** face 判定的缓存（键 = 族名|字重|字形）。 */
const faceCache = new Map<string, boolean>()
/** 缓存对应的 face 集合规模 —— 规模变了（字体刚注册 / 刚加载完）→ 缓存作废。 */
let faceCacheSize = -1

/**
 * 字体族是否**真的提供**某个字重 / 字形的 face。
 *
 * **为什么需要**（D-R6 v1.8）：CSS font shorthand 里写 `bold` / `italic` 之后，
 *   浏览器**找不到**对应 face 时会**合成**（faux bold / faux italic）——
 *   合成斜体把满高的 `│` 变成斜杠 → 框线全毁；合成粗体在本就偏粗的字体上
 *   更糟。所以「要不要写」必须由**字体族真的有没有那个 face** 决定。
 *
 * **数据来源**：`document.fonts` —— `@font-face` 注册的与 `FontFace` API 注册的
 *   都在这个集合里（真浏览器）。**系统安装**的字体不在里面 → 判定为「没有」
 *   → 不写粗斜（宁可不粗，也不要 faux bold）。
 *
 * @param spec   单个族名 或 字体栈（只看首个族）
 * @param weight 字重（400 = 常规，700 = 粗体）
 * @param style  字形（`'normal'` / `'italic'`）
 */
export function hasFontFace(spec: string, weight: number, style: 'normal' | 'italic'): boolean {
  const family = primaryFamily(spec)
  if (!family) return false
  const set = typeof document === 'undefined' ? null : (document as Document).fonts
  if (!set) return false
  // face 集合的规模变了 → 之前判定的结果可能过期（字体刚注册 / 刚加载完）
  const size = typeof set.size === 'number' ? set.size : -1
  if (size !== faceCacheSize) {
    faceCache.clear()
    faceCacheSize = size
  }
  const key = `${family}|${weight}|${style}`
  const cached = faceCache.get(key)
  if (cached !== undefined) return cached

  const want = normalizeWeight(weight)
  let found = false
  try {
    for (const face of set) {
      if (normalizeFamily(face.family) !== family) continue
      if (normalizeWeight(face.weight) !== want) continue
      if ((face.style || 'normal') !== style) continue
      found = true
      break
    }
  } catch {
    // FontFaceSet 不可迭代（测试替身 / 老环境）→ 当作「没有」
    found = false
  }
  faceCache.set(key, found)
  return found
}

/**
 * 拼 CSS font 简写（`font-style` → `font-weight` → `font-size` → `font-family`）。
 *
 * ⚠️ **D-R6 v1.8（2026-12-24 修订）**：粗 / 斜**只在字体族真的提供对应 face 时**
 *   才写进字体串：
 *   · 有真 700 face → 写 `bold`（**用真 face**，不是合成）；
 *   · 没有 → **不写**（浏览器会**合成** faux bold → 更糟）。
 *   斜体同理：合成斜体把满高的 `│` 变成斜杠 → 框线全毁。
 *
 * ⚠️ **测量与绘制必须走这一个函数**（D-R15 / D-R6）：两端各自拼一遍 →
 *   一旦某端漏了 face 判定 → 量到的 advance / ink 与画出来的字形**不是同一个**
 *   → 字距修正按错误差值算 → 长 run 逐字漂移（D24）。
 *
 * @param fontSize   字号（像素）
 * @param fontFamily 字体族名或字体栈
 * @param bold       要粗体吗（还要看有没有真 700 face）
 * @param italic     要斜体吗（还要看有没有真 italic face）
 */
export function cssFontSpec(
  fontSize: number,
  fontFamily: string,
  bold = false,
  italic = false,
): string {
  const style = italic && hasFontFace(fontFamily, 400, 'italic') ? 'italic ' : ''
  const weight = bold && hasFontFace(fontFamily, 700, 'normal') ? 'bold ' : ''
  return `${style}${weight}${fontSize}px ${cssFontFamily(fontFamily)}`
}

/**
 * 「往宽回落」的目标字体（专文 §7.2.4(6.1) 的 `defaultFont`）。
 *
 * 口径：框线 / 块元素**原生 2 格**、笔画均匀的宽体。
 *
 * ⚠️ **2026-12-25 用户裁定**：首选族名从「后端托管的 Noto Sans Mono CJK SC」
 *   改成「**自托管的合并字体 PymudMono SC**」（Sarasa Term SC 主体 + Noto 的
 *   2 格宽符号字形，见 D-R20）。
 *
 *   为什么**不降级**：D-R20 的合并集判据（引擎跨度 = 2 格 ∧ 当前字体字形
 *   < 1.5 格 ∧ Noto 字形 ≥ 1.5 格）**恰好**就是四象限「往宽回落」的触发集合
 *   → 合并字体在这些码位上**就是 2 格** → 回落的**目标**仍然成立；
 *   而且目标字体由 **CSS @font-face** 提供 → **不再拉后端清单、不再下 3MB**。
 *
 * 栈里兜底 Noto Sans Mono CJK SC（用户系统里可能装了）与 Sarasa Mono SC，
 * 最后 monospace。
 */
export const DEFAULT_WIDE_FONT =
  "'PymudMono SC', 'Noto Sans Mono CJK SC', 'Sarasa Mono SC', monospace"

/**
 * 「往窄回落」的目标字体（专文 §7.2.4(6.1) 的 `fallbackFont`）。
 *
 * 口径：1 格宽的窄体。
 *
 * ⚠️ 现状：自带的 `PymudMono SC` 的**符号区也是 1 格**，但它的**汉字是 2 格**
 * → 「跨度 1 格 × 字形 2 格」这一支（往窄回落）用它**并不总能装下**。
 * 专文 §7.2.4(6.1.1) 的实测：472 个该类码位里只有 139 个真正回落成功。
 * 真正的窄体（`pymud-narrow.woff2`）尚未构建 → 这里先退回当前字体，
 * 等窄体资产就位再替换（见渲染层规范 §8 待补清单）。
 */
export const DEFAULT_NARROW_FONT = "'PymudMono SC', 'Sarasa Term SC', monospace"
