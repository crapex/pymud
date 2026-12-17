// ANSI 文本 → HTML 片段（触发器测试窗口的「终端预览」）。
//
// 用途：把用户输入的原始 ANSI 字节按终端的实际效果显示出来
// （颜色、粗体、下划线、背景色），换行保持真实换行，而不是把 ESC 显形为 ␛。
//
// 解析交给成熟库 ansi_up（MIT，drudru/ansi_up）：SGR 状态机、16/256/真彩色、
// HTML 转义都由它负责，本文件只做「薄适配」——
//   1) 库里没覆盖的终端噪音（普通 OSC 序列、裸控制字符）在进库前先剥掉；
//   2) 对外暴露一个与业务无关的小接口 ansiToHtml / hasAnsi。
//
// 换行不在这里处理：ansi_up 保留原始 \n，预览容器用 CSS `white-space: pre-wrap`
// 显示为真实换行。
import { AnsiUp } from 'ansi_up'
import { createBlinkMapper } from './blinkStyle.js'

// ansi_up 只认 OSC 8 超链接序列，普通 OSC（标题设置等）会被漏出 "]" 及其后内容。
// 预览里这些序列没有意义，进库前先整段剥掉。
const OSC = /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g

// 裸控制字符：\r \a \b \f \v 在终端里不占显示位，预览中剔除；\n \t 保留。
const CONTROL = /[\r\x07\x08\x0c\x0b]/g

const ansiUp = new AnsiUp()

let blinkMapper = createBlinkMapper([], 'dom')

export function setAnsiBlinkStyle(styles) {
  blinkMapper = createBlinkMapper(styles, 'dom')
}

export function resetAnsiBlinkState() {
  blinkMapper.reset?.()
}

/**
 * ANSI 文本 → HTML 片段。
 *
 * @param {string} text 原始文本（可能含 ANSI）
 * @returns {string} HTML 片段（内容已转义，可直接 v-html）
 */
export function ansiToHtml(text) {
  const src = String(text ?? '')
  if (!src) return ''
  return ansiUp.ansi_to_html(blinkMapper(src.replace(OSC, '').replace(CONTROL, '')))
}

/** 文本里是否含有 ANSI 序列（决定要不要显示预览区）。 */
export function hasAnsi(text) {
  return /\x1b\[/.test(String(text ?? ''))
}
