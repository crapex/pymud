// xterm 终端宿主公用部分：构造参数、字体等待、重测格宽。
// 实时终端（XtermView）与回放终端（ReplayTerminal）共用，保证外观/字体/渲染器同源。
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { Unicode11Addon } from '@xterm/addon-unicode11'
import { CanvasAddon } from '@xterm/addon-canvas'
import { MONO_FONT_FAMILY } from '../fonts.js'
import { DEFAULT_TERMINAL_THEME } from '../terminalTheme.js'
import {
  TERM_FONT_SIZE_DEFAULT,
  termFontSize,
  termFontStack,
} from '../termFont.js'

//: 终端默认配色（实际运行时会被 config store 的主题覆盖）
export const TERMINAL_THEME = { ...DEFAULT_TERMINAL_THEME }

/** 等页面样式表就位（prod 构建里 @font-face 在独立 CSS 中，可能晚于 JS 执行）。 */
export function whenStylesheetsReady() {
  const pending = Array.from(document.querySelectorAll('link[rel="stylesheet"]')).filter((l) => !l.sheet)
  return Promise.all(
    pending.map(
      (l) =>
        new Promise((resolve) => {
          l.addEventListener('load', resolve, { once: true })
          l.addEventListener('error', resolve, { once: true })
        })
    )
  )
}

/**
 * 等等宽字体就位。返回 true = 字体确实加载完；false = 环境不支持 / 失败 / 超时。
 * 永不抛错 —— 字体加载失败就退回系统字体。
 */
export async function waitForMonoFont(fontSize = TERM_FONT_SIZE_DEFAULT) {
  if (typeof document === 'undefined') return false
  try {
    await whenStylesheetsReady()
    const fonts = document.fonts
    if (!fonts || typeof fonts.load !== 'function') return false
    await fonts.load(`${fontSize}px "${MONO_FONT_FAMILY}"`)
    return true
  } catch (e) {
    return false
  }
}

/**
 * 字体姗姗来迟时重新量一次格宽（xterm 的 clearMeasurements 只在 option 变化时触发，
 * 所以先把 fontFamily 改成别的值再改回来，逼它重测）。
 */
export function remeasureTerminal(term) {
  if (!term) return
  try {
    const cur = term.options.fontFamily
    term.options.fontFamily = `${cur}, sans-serif`
    term.options.fontFamily = cur
    term.refresh(0, term.rows - 1)
  } catch (e) {
    // 终端已销毁时忽略
  }
}

/**
 * 构造终端并挂载基础 addon（Fit / Unicode11 / Canvas）。
 *
 * @param {{scrollback?: number, disableStdin?: boolean, linkHandler?: object|null, logPrefix?: string}} opts
 * @returns {{term: Terminal, fit: FitAddon}}
 */
export function buildTerminal(opts = {}) {
  const { scrollback = 5000, disableStdin = false, linkHandler = null, logPrefix = '[xterm]' } = opts
  const term = new Terminal({
    fontFamily: termFontStack(),
    fontSize: termFontSize.value,
    cursorInactiveStyle: 'none',
    scrollback,
    disableStdin,
    ...(linkHandler ? { linkHandler } : {}),
    // \n 按 CR+LF 处理：与 terminalAdvance.advance 的走位口径一致
    convertEol: true,
    // term.unicode 是 proposed API（换 Unicode 宽度表要用）
    allowProposedApi: true,
    theme: { ...TERMINAL_THEME },
  })
  const fit = new FitAddon()
  term.loadAddon(fit)
  // emoji 等非 BMP 字符按 Unicode 11 表判 2 格（xterm 默认表会错位）
  term.loadAddon(new Unicode11Addon())
  term.unicode.activeVersion = '11'
  // 像素级 box-drawing 绘制只在 canvas renderer 里；拿不到 2D context 时回退 DOM renderer
  try {
    term.loadAddon(new CanvasAddon())
  } catch (e) {
    console.warn(`${logPrefix} canvas renderer 不可用，回退 DOM renderer：`, e?.message || e)
  }
  return { term, fit }
}
