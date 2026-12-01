// 等宽字体栈：xterm.js 的 fontFamily 选项要的是字面量字符串（不吃 CSS 变量），
// 所以这里导出唯一一份定义，DOM 侧通过 main.js 注入 --font-mono 复用同一份。
//
// 首选 'PymudMono SC' 是仓库自带的子集字体（英文 0.5em / 中文 1.0em，严格 2:1）。
// 后面的系统字体是兜底：它们同样满足 2:1 时列对齐不掉，比例中文字体则只影响子集外的生僻字。
export const MONO_FONT_STACK =
  "'PymudMono SC', 'Sarasa Term SC', 'Noto Sans Mono CJK SC', 'Sarasa Mono SC', Consolas, Menlo, 'DejaVu Sans Mono', monospace"

// 字体族名（不含 fallback），用于 document.fonts.load 预加载。
export const MONO_FONT_FAMILY = 'PymudMono SC'
