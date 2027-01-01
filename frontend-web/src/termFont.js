// 终端字体 / 字号的全局选择：「视图」菜单写、XtermView 读，localStorage 持久化。
//
// 做成普通模块而不是 Pinia store：它只被这两个组件共享，没有网络与异步流程，
// 与 src/fonts.js 同一层级（xterm 的 fontFamily 要字面量字符串，也在那里拼）。
import { ref } from 'vue'
import { MONO_FONT_FAMILY, MONO_FONT_STACK } from './fonts.js'
import { fetchFonts } from './api/fonts.js'
import { backendBase } from './api/backend.js'
import { clearGlyphMeasureCache } from './terminal/view/canvas2d/measure.ts'

// 默认档 = 终端构造用的字号，两者必须同源，否则菜单勾选会对不上。
//
// ⚠️ **默认档必须是偶数**（known-defects.md D5）：格宽 = 'M' 的实测 advance
// （**不取整**，D-R1）→ 自托管等宽字体的 advance = 0.5em → 字号 13px → 格宽
// **6.5px（半像素格）** → 每隔一列的字形原点在 ±0.5px → canvas 的笔画被摊到
// 两个像素上（canvas 只有灰度抗锯齿，没有 xterm.js 那样的次像素定位）→
// **字形发毛**；偶数档（14px → 格宽 7.0px）则笔画落在像素栅格上 → 干净。
export const TERM_FONT_SIZE_DEFAULT = 14
// 字号范围 6–20（默认 14），步长 1px；连续的人工输入与步进都按此范围钳制
export const TERM_FONT_SIZE_MIN = 6
export const TERM_FONT_SIZE_MAX = 20
export const TERM_FONT_SIZE_STEP = 1
export const TERM_FONT_SIZE_OPTIONS = Object.freeze(
  Array.from(
    { length: TERM_FONT_SIZE_MAX - TERM_FONT_SIZE_MIN + 1 },
    (_, index) => TERM_FONT_SIZE_MIN + index,
  ),
)

/**
 * 归一化字号：取整并钳制到 6–20；空值 / 非数字回退 fallback。
 *
 * @param {unknown} value 待归一化值（数字 / 数字字符串）
 * @param {number} [fallback] 非法值回落字号（缺省默认 14）
 * @returns {number}
 */
export function normalizeTermFontSize(value, fallback = TERM_FONT_SIZE_DEFAULT) {
  if (typeof value === 'boolean' || value === null || value === undefined) return fallback
  const raw = typeof value === 'string' ? value.trim() : value
  if (raw === '') return fallback
  const number = Number(raw)
  if (!Number.isFinite(number)) return fallback
  const rounded = Math.round(number)
  return Math.min(TERM_FONT_SIZE_MAX, Math.max(TERM_FONT_SIZE_MIN, rounded))
}

/**
 * 字号档的**菜单文案**：只显示原始数字（2026-12-26 用户裁定）。
 *
 * @param size 字号档
 */
export function termFontSizeLabel(size) {
  return String(size)
}

/**
 * 「往宽回落」目标字体的族名。
 *
 * 必须与内核 `src/terminal/view/canvas2d/fontSpec.ts` 的 `DEFAULT_WIDE_FONT`
 * 首选族名一致 —— 那是四象限「span = 2 格、当前字体字形不足 2 格 → 改用
 * defaultFont 的 2 格字形直绘铺满」这条分支的**目标**。
 *
 * ⚠️ 目标字体**必须真的加载**（注册进 document.fonts）：没加载 → 量到的
 * 是系统回退字体的宽度 → 判据失效 → 框线退成「居中」→ 被画成断续虚线。
 * ⚠️ **2026-12-26 变更**：随包字体只保存在后端 `fonts/`，由后端
 * `/fonts/default/*` 静态托管；前端构建产物不再携带字体文件，也不再写静态
 * `@font-face` —— 由 `ensureDefaultFontLoaded()` 按 `backendBase()` 拼 URL
 * 并用 FontFace API 注册三个 face（切换后端时自动重载）。
 *
 * 该字体由 `ensureDefaultFontLoaded()` **动态注册**提供 → 前端不拉
 * `GET /api/v1/pymud/fonts` 清单、也不由清单决定默认字体（默认项固定写死第一项）。
 *
 * ⚠️ **2026-12-25 用户裁定**：目标从「后端托管的 Noto Sans Mono CJK SC」
 *   改成「**合并字体 PymudMono SC**」（Sarasa Term SC 主体 + Noto 的
 *   2 格宽符号字形，见渲染层规范 D-R20）：
 *   ① **回落能力不降级** —— D-R20 的合并集判据（引擎跨度 = 2 ∧ 当前字体字形
 *      < 1.5 格 ∧ Noto 字形 ≥ 1.5 格）**恰好**就是四象限「往宽回落」的触发
 *      集合 → 合并字体在这些码位上**就是 2 格** → 目标仍然成立；
 *   ② **不经清单** —— 目标字体按 `backendBase()` 动态拼出 `/fonts/default/*`
 *      并用 FontFace 注册（`src/fonts.css` 不再写死根相对 `@font-face`），
 *      不拉 `GET /api/v1/pymud/fonts` 清单（清单只列运行目录自定义字体）。
 */
export const WIDE_FALLBACK_FAMILY = 'PymudMono SC'

/** 随包默认的三个 face（400 normal / 700 normal / 400 italic）。 */
export const DEFAULT_FONT_FACES = [
  { file: 'pymud-mono.woff2', weight: '400', style: 'normal' },
  { file: 'pymud-mono-bold.woff2', weight: '700', style: 'normal' },
  { file: 'pymud-mono-italic.woff2', weight: '400', style: 'italic' },
]

/** 目标字体是否已就位（响应式）。迟到时组件据此重算格宽并重绘。 */
export const wideFallbackReady = ref(false)

const STORAGE_KEY = 'pymud.termFont'

// GET /api/v1/pymud/fonts 的结果（接口失败为 []）
export const termFonts = ref([])
// null = 默认（Pymud Mono SC）
export const termFont = ref(null)
export const termFontSize = ref(TERM_FONT_SIZE_DEFAULT)

/** xterm 的 fontFamily：选了字体就把它放最前，后面仍接默认等宽栈兜底（缺字形也不掉列）。 */
export function termFontStack(font = termFont.value) {
  return font && font.family ? `'${font.family}', ${MONO_FONT_STACK}` : MONO_FONT_STACK
}

/**
 * 当前字体的**首个族名**（用户选的，或默认的 PymudMono SC）。
 *
 * 用它做 `document.fonts.load()` —— 栈形式在 FontFaceSet.load() 里匹配不到
 * 已注册的 FontFace（它只认单个族名）。
 */
export function termFontPrimaryFamily(font = termFont.value) {
  return font && font.family ? font.family : MONO_FONT_FAMILY
}

function sameFont(a, b) {
  if (!a || !b) return a === b
  return a.family === b.family && a.subfamily === b.subfamily && a.url === b.url
}

/**
 * 从 localStorage 恢复选择。值没变就不动 ref —— 每个分栏挂载都改一次会触发
 * 一轮无谓的 xterm 重测量。内容损坏一律回退默认，绝不抛错。
 */
export function readStoredTermFont() {
  let font = null
  let size = TERM_FONT_SIZE_DEFAULT
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null')
    if (saved && saved.font && typeof saved.font.family === 'string') font = saved.font
    if (saved && saved.size !== undefined && saved.size !== null) {
      size = normalizeTermFontSize(saved.size)
    }
  } catch {
    // localStorage 被写坏 / 隐私模式读不到：按默认处理
  }
  if (!sameFont(termFont.value, font)) termFont.value = font
  if (termFontSize.value !== size) termFontSize.value = size
}

function persistTermFont() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ font: termFont.value, size: termFontSize.value }))
  } catch {
    // 存不下就只在内存里生效，本次会话照样能用
  }
}

/** 拉字体清单。接口挂了只影响菜单条目，不能把调用方的挂载流程带崩。 */
export async function loadTermFontList() {
  try {
    const fonts = await fetchFonts()
    termFonts.value = Array.isArray(fonts) ? fonts : []
  } catch {
    termFonts.value = []
  }
  return termFonts.value
}

/**
 * 清单条目 → FontFace 的 descriptors。
 *
 * weight 必须来自后端清单（OS/2.usWeightClass），style 由 subfamily 推断：
 * xterm 渲染粗体时发的是 `ctx.font = 'bold Npx …'`，浏览器要按 weight 去挑 face，
 * 这里不传 descriptors 就全落到默认 400 —— 真 Bold 文件永远选不上，
 * 只能靠浏览器合成粗体，拷多少变体文件都白搭。
 */
function fontDescriptors(font) {
  return {
    weight: font.weight ? String(font.weight) : '400',
    style: /italic/i.test(font.subfamily || '') ? 'italic' : 'normal',
  }
}

/** 归一化 face.weight：CSS 的 'normal'/'bold' 字面量与数字字符串等价。 */
function normWeight(w) {
  if (!w || w === 'normal') return '400'
  if (w === 'bold') return '700'
  return String(w)
}

/**
 * 归一化 family：Chromium 把 `new FontFace('X', …)` 注册的 family 规范化成
 * CSS 带引号形式（实测 face.family === '"X"'），而 CSS `@font-face` 注册的是
 * 不带引号的 X。
 * 直接 === 比较两边永不相等 → 判重失效 → 每次选中都重复 load 一遍十几 MB 的字体。
 */
function normFamily(f) {
  const s = String(f ?? '').trim()
  if (s.length >= 2 && s.startsWith('"') && s.endsWith('"')) return s.slice(1, -1)
  return s
}

/**
 * 把字体真正加载进 document.fonts，成功返回 true。永不抛错。
 * 已在 document.fonts 里的（自带的 Pymud Mono SC 等）直接算加载过。
 */
export async function ensureTermFontLoaded(font) {
  if (!font || !font.family || !font.url) return false
  if (typeof document === 'undefined' || !document.fonts) return false
  const desc = fontDescriptors(font)
  try {
    for (const face of document.fonts) {
      // 判重要比 family + weight + style 三元组：只比 family 的话，
      // 选 Bold 时会因「family 已存在」直接跳过，字重全卡在 400。
      if (
        normFamily(face.family) === normFamily(font.family) &&
        normWeight(face.weight) === desc.weight &&
        (face.style || 'normal') === desc.style
      ) {
        return true
      }
    }
  } catch {
    // FontFaceSet 不可迭代（测试替身 / 老环境）→ 当作没加载过，继续走 FontFace
  }
  if (typeof FontFace !== 'function') return false
  try {
    const face = new FontFace(font.family, `url(${backendBase()}${font.url})`, desc)
    await face.load()
    document.fonts.add(face)
    // 字体是**晚加载**的：就位前量过的字形宽度是「回退字体」的宽度 → 全部作废。
    // 不清的话四象限的判据会一直按回退字体算（框线 → 断续虚线）。
    clearGlyphMeasureCache()
    return true
  } catch {
    return false
  }
}

/**
 * 把「往宽回落 / 默认终端」字体（PymudMono SC）的三个 face 按当前
 * `backendBase()` 动态注册进 document.fonts。
 *
 * 为什么必须动态：本地 `npm run dev`（5173）登录远端后端时，页面 origin 仍是
 * dev server；根相对 URL `/fonts/default/*` 会被 Vite 代理到默认的
 * `http://127.0.0.1:8000` 而不是用户登录的远端 → 字体加载失败 → 系统字体
 * 回退 → 框线断线。这里按 `backendBase()` 拼绝对/同源 URL，切换后端时删除旧
 * face 并重新加载。
 *
 * 三个 face 都要加载（400 / 700 / italic）—— 只加载 400 会让粗体 / 斜体格的
 * 度量落到合成 face，与绘制不同源。
 */
let defaultLoadedBase = null
let defaultLoadedFaces = []
let defaultPendingFaces = []
let defaultInFlight = null
let defaultGeneration = 0

function deleteFaces(set, faces) {
  for (const face of faces) {
    try {
      if (typeof set.delete === 'function') set.delete(face)
      else if (typeof set.remove === 'function') set.remove(face)
    } catch {
      // 删除失败不阻断重载
    }
  }
}

/**
 * 按 `backendBase()` 动态注册并加载默认字体三个 face。
 *
 * - 同一后端且已就绪 → 复用，不重复创建 face；
 * - 后端切换 → 删除旧 face 并重新注册；
 * - 失败清理本次注册的 face，返回 false（可重试）；
 * - 成功置 `wideFallbackReady = true` 并清字形度量缓存。
 *
 * @returns Promise<boolean> true = 三个 face 均已就绪
 */
export function ensureDefaultFontLoaded() {
  const set = typeof document !== 'undefined' ? document.fonts : null
  if (
    !set ||
    typeof set.load !== 'function' ||
    typeof set.add !== 'function' ||
    typeof FontFace !== 'function'
  ) {
    return Promise.resolve(false)
  }
  const base = backendBase()
  if (defaultLoadedBase === base && wideFallbackReady.value) return Promise.resolve(true)
  if (defaultInFlight && defaultInFlight.base === base) return defaultInFlight.promise

  const gen = ++defaultGeneration
  if (defaultPendingFaces.length) {
    deleteFaces(set, defaultPendingFaces)
    defaultPendingFaces = []
  }
  if (defaultLoadedFaces.length) {
    deleteFaces(set, defaultLoadedFaces)
    defaultLoadedFaces = []
  }
  defaultLoadedBase = null
  if (wideFallbackReady.value) wideFallbackReady.value = false

  const faces = []
  defaultPendingFaces = faces
  const promise = (async () => {
    try {
      for (const spec of DEFAULT_FONT_FACES) {
        const url = `${base}/fonts/default/${spec.file}`
        const face = new FontFace(WIDE_FALLBACK_FAMILY, `url("${url}")`, {
          weight: spec.weight,
          style: spec.style,
        })
        faces.push(face)
        set.add(face)
      }
    } catch {
      deleteFaces(set, faces)
      if (defaultPendingFaces === faces) defaultPendingFaces = []
      return false
    }
    try {
      await Promise.all(faces.map((face) => Promise.resolve(face.load())))
      if (gen !== defaultGeneration) {
        deleteFaces(set, faces)
        return false
      }
      if (defaultPendingFaces === faces) defaultPendingFaces = []
      defaultLoadedFaces = faces
      defaultLoadedBase = base
      wideFallbackReady.value = true
      clearGlyphMeasureCache()
      return true
    } catch {
      deleteFaces(set, faces)
      if (defaultPendingFaces === faces) defaultPendingFaces = []
      if (gen === defaultGeneration) {
        defaultLoadedFaces = []
        defaultLoadedBase = null
      }
      return false
    }
  })()
  defaultInFlight = { base, promise }
  const clear = () => {
    if (defaultInFlight && defaultInFlight.promise === promise) defaultInFlight = null
  }
  promise.then(clear, clear)
  return promise
}

/** 旧导出别名（往宽回落目标与默认终端字体是同一份 PymudMono SC）。 */
export function ensureWideFallbackFontLoaded() {
  return ensureDefaultFontLoaded()
}

/** 选中字体：加载成功才切换，失败保持原样（调用方回退默认）。 */
export async function selectTermFont(font) {
  if (font && !(await ensureTermFontLoaded(font))) return false
  termFont.value = font || null
  persistTermFont()
  return true
}

/** 选字号：取整并钳制到 6–20；非法值回退默认 14。 */
export function selectTermFontSize(size) {
  termFontSize.value = normalizeTermFontSize(size)
  persistTermFont()
}

/**
 * 按步长增减字号（缺省 ±1），到达边界后停住；返回应用后的字号。
 *
 * 只有字号真正变化时才写 localStorage。
 */
export function stepTermFontSize(delta = 1) {
  const direction = Number(delta) > 0 ? 1 : Number(delta) < 0 ? -1 : 0
  if (!direction) return termFontSize.value
  const next = normalizeTermFontSize(termFontSize.value + direction * TERM_FONT_SIZE_STEP, termFontSize.value)
  if (next !== termFontSize.value) {
    selectTermFontSize(next)
  }
  return termFontSize.value
}
