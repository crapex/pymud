// 粗体 → 亮色联动（复刻 xterm 的 drawBoldTextInBrightColors）。
//
// xterm 默认 `drawBoldTextInBrightColors = true`：粗体的字符若用 0-7 基本色，
// 画出来是**对应的亮色**（8-15）。DOM 侧要跟终端一致，就得复刻这条联动 ——
// 否则同一段粗体红字在终端里是亮红、在历史窗里是暗红，上下两屏观感对不上。
//
// 做法：ansi_up 切到 class 模式后，16 色输出成 `class="ansi-red-fg"`，
// 粗体则是**内联** `style="font-weight:bold"`（ansi_up 的 boldStyle 是内联的，
// 不走 class）。本模块在 HTML 生成后把「粗体 + 基本色 class」换成亮色 class。
//
// 为什么用 class 而不是写死 hex：主题切换时历史窗的 HTML 不会重算
// （消息数组没变 → 组件不重渲染），颜色必须靠 CSS 变量即时生效。
// 亮色 class 指向的变量（--pymud-term-bright-red）在换主题时自然跟着变。

// ansi_up 的 class 名：ansi-black / ansi-red / … / ansi-bright-black / ansi-bright-white，
// 前景加 -fg、背景加 -bg。联动只作用于**前景**。
const BASIC_FG_CLASS = /^ansi-(black|red|green|yellow|blue|magenta|cyan|white)-fg$/

const SPAN_TAG = /<span\b[^>]*>/g

/**
 * 把「粗体 + 基本色前景」的 span 换成对应的亮色 class。
 *
 * @param {string} html ansi_up 生成的 HTML
 * @returns {string} 处理后的 HTML
 */
export function applyBoldBright(html) {
  const src = String(html ?? '')
  if (!src) return ''
  return src.replace(SPAN_TAG, (tag) => {
    // 粗体是内联样式（ansi_up 的 boldStyle），不在 class 里
    if (!/font-weight:\s*bold/.test(tag)) return tag
    return tag.replace(/class="([^"]*)"/, (_m, cls) => {
      const next = String(cls)
        .split(/\s+/)
        .filter(Boolean)
        .map((c) => {
          const hit = BASIC_FG_CLASS.exec(c)
          return hit ? `ansi-bright-${hit[1]}-fg` : c
        })
      return `class="${next.join(' ')}"`
    })
  })
}
