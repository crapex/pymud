// 终端字体 / 字号的全局选择：「视图」菜单写、XtermView 读，localStorage 持久化。
//
// 做成普通模块而不是 Pinia store：它只被这两个组件共享，没有网络与异步流程，
// 与 src/fonts.js 同一层级（xterm 的 fontFamily 要字面量字符串，也在那里拼）。
import { ref } from 'vue'
import { MONO_FONT_STACK } from './fonts.js'
import { fetchFonts } from './api/fonts.js'
import { backendBase } from './api/backend.js'

// 默认档 = XtermView 构造 Terminal 用的字号，两者必须同源，否则菜单勾选会对不上
export const TERM_FONT_SIZE_DEFAULT = 13
// 档位覆盖 12–20（含默认档 13）
export const TERM_FONT_SIZE_OPTIONS = [12, 13, 14, 15, 16, 17, 18, 19, 20]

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
    if (saved && TERM_FONT_SIZE_OPTIONS.includes(saved.size)) size = saved.size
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
 * CSS 带引号形式（实测 face.family === '"X"'），而 @font-face 注册的是不带引号的 X。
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
    return true
  } catch {
    return false
  }
}

/** 选中字体：加载成功才切换，失败保持原样（调用方回退默认）。 */
export async function selectTermFont(font) {
  if (font && !(await ensureTermFontLoaded(font))) return false
  termFont.value = font || null
  persistTermFont()
  return true
}

/** 选字号档：不在档位表的一律回落默认档。 */
export function selectTermFontSize(size) {
  termFontSize.value = TERM_FONT_SIZE_OPTIONS.includes(size) ? size : TERM_FONT_SIZE_DEFAULT
  persistTermFont()
}
