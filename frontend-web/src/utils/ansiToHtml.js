// ANSI 文本 → HTML 片段（触发器测试窗口的「终端预览」）。
//
// 用途：把用户输入的原始 ANSI 字节按终端的实际效果显示出来
// （颜色、粗体、下划线、背景色、闪烁 CSS 动画），换行保持真实换行，
// 而不是把 ESC 显形为 ␛。
//
// 解析交给成熟库 ansi_up（MIT，drudru/ansi_up）：SGR 状态机、16/256/真彩色、
// HTML 转义都由它负责，本文件只做「薄适配」——
//   1) 库里没覆盖的终端噪音（普通 OSC 序列、裸控制字符）在进库前先剥掉；
//   2) 闪烁（SGR 5/6）由本文件的子类捕获，输出 `.ansi-blink`（CSS 动画）；
//   3) 对外暴露一个与业务无关的小接口 ansiToHtml / hasAnsi。
//
// 换行不在这里处理：ansi_up 保留原始 \n，预览容器用 CSS `white-space: pre-wrap`
// 显示为真实换行。
import { AnsiUp } from 'ansi_up'
import { applyBoldBright } from './ansiBoldBright.js'

// ansi_up 只认 OSC 8 超链接序列，普通 OSC（标题设置等）会被漏出 "]" 及其后内容。
// 预览里这些序列没有意义，进库前先整段剥掉。
const OSC = /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g

// 裸控制字符：\r \a \b \f \v 在终端里不占显示位，预览中剔除；\n \t 保留。
const CONTROL = /[\r\x07\x08\x0c\x0b]/g

/**
 * 扫描一段 SGR 参数里的闪烁开关（5/6 开、25 关、0 复位）。
 *
 * 要跳过扩展色参数（38/48/58 后的 5;n 或 2;r;g;b），否则 `38;5;n` 里的 5
 * 会被误判成闪烁。
 *
 * @returns true/false 表示本段有明确开关；null 表示本段未涉及闪烁
 */
function scanBlinkSgr(params) {
  const parts = String(params ?? '').split(';')
  let blink = null
  for (let i = 0; i < parts.length; i += 1) {
    const part = parts[i]
    if (part === '') {
      blink = false // 空参数等同 0（复位）
      continue
    }
    const n = Number(part)
    if (!Number.isFinite(n)) continue
    if (n === 0) {
      blink = false
      continue
    }
    if (n === 5 || n === 6) {
      blink = true
      continue
    }
    if (n === 25) {
      blink = false
      continue
    }
    if (n === 38 || n === 48 || n === 58) {
      const mode = Number(parts[i + 1])
      if (mode === 5) {
        i += 2
        continue
      }
      if (mode === 2) {
        i += 4
        continue
      }
      if (parts[i + 1] !== undefined) i += 1
      continue
    }
  }
  return blink
}

/** 预览用 AnsiUp：继承颜色 / 样式处理，额外追踪 SGR 5/6 输出 `.ansi-blink`。 */
class PreviewAnsiUp extends AnsiUp {
  constructor() {
    super()
    this.blink = false
  }

  process_ansi(pkt) {
    const next = scanBlinkSgr(pkt.text)
    if (next !== null) this.blink = next
    super.process_ansi(pkt)
  }

  with_state(pkt) {
    return { ...super.with_state(pkt), blink: this.blink }
  }

  transform_to_html(fragment) {
    const html = super.transform_to_html(fragment)
    if (!fragment.blink || !fragment.text) return html
    return `<span class="ansi-blink">${html}</span>`
  }
}

const ansiUp = new PreviewAnsiUp()
// class 模式：16 色输出成 class="ansi-red-fg" 之类，色值由 CSS 变量给
//（--pymud-term-red …）。这样 DOM 侧的历史窗 / 预览与终端**同一套色板**，
// 且换主题时不必重算 HTML（历史窗的消息数组没变 → 组件不重渲染）。
// 256 色与真彩色仍是内联 rgb —— 与 xterm 一致：这两类不参与主题映射。
ansiUp.use_classes = true

/**
 * ANSI 文本 → HTML 片段。
 *
 * @param {string} text 原始文本（可能含 ANSI）
 * @returns {string} HTML 片段（内容已转义，可直接 v-html）
 */
export function ansiToHtml(text) {
  const src = String(text ?? '')
  if (!src) return ''
  // 粗体 + 基本色 → 亮色 class（复刻 xterm 的 drawBoldTextInBrightColors）
  return applyBoldBright(ansiUp.ansi_to_html(src.replace(OSC, '').replace(CONTROL, '')))
}

/** 文本里是否含有 ANSI 序列（决定要不要显示预览区）。 */
export function hasAnsi(text) {
  return /\x1b\[/.test(String(text ?? ''))
}
