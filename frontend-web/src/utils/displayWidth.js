// UI 布局用的宽度测量（帮助菜单 / 变量面板 / 触发器面板的标题留白）。
//
// ⚠️ **这不是终端网格的宽度裁决。**
// 终端网格的宽度只有一个权威：引擎的 `ghostty_unicode_codepoint_width`
// （见 docs/design/terminal/web-frontend-rewrite.md §7.2.2「引擎唯一裁决」）。
// 本文件只回答一个次要问题：「这个菜单标题后面补几个空格好看」——
// 差一格不影响任何语义，也不会进入终端字节流。
//
// M0 期为什么还没有引擎：引擎绑定在 M1 才落地。本文件先用一份**紧凑规则**
// 顶上（控制符 → -1、组合记号 → 0、CJK / 全角 → 2、其余 → 1）。
// M2 S2.4 引擎接上之后，本文件改为直接调用引擎的宽度函数并删除这份规则表 ——
// 那时全前端就只剩**一套**宽度口径。
//
// 语义口径：
//   - 串里含控制符 → 返回 -1（调用方一律用 Math.max(0, …) 兜底）
//   - 零宽字符（组合记号 / 变体选择符 / ZWJ）→ 0
//   - 宽字符（CJK 统一表意文字、假名、谚文、全角形式、CJK 符号与标点、emoji）→ 2
//   - 其余 → 1

/** ANSI CSI 转义序列（不占显示宽度）。 */
const ANSI_RE = /\x1b\[[0-9;]*[a-zA-Z]/g

/** 零宽：组合记号 / 变体选择符 / ZWJ / ZWNJ 等。 */
const ZERO_WIDTH_RANGES = [
  [0x0300, 0x036f], // 组合附加符号
  [0x0483, 0x0489],
  [0x0591, 0x05bd],
  [0x0610, 0x061a],
  [0x064b, 0x065f],
  [0x0670, 0x0670],
  [0x06d6, 0x06dc],
  [0x0730, 0x074a],
  [0x07a6, 0x07b0],
  [0x0900, 0x0903], // 天城文（含 virama）
  [0x093a, 0x094f],
  [0x0951, 0x0957],
  [0x1ab0, 0x1aff],
  [0x1dc0, 0x1dff],
  [0x200b, 0x200f], // 零宽空格 / ZWNJ / ZWJ / 方向标记
  [0x20d0, 0x20f0],
  [0xfe00, 0xfe0f], // 变体选择符
  [0xfe20, 0xfe2f],
  [0xe0100, 0xe01ef], // 变体选择符补充
]

/** 宽字符：CJK 统一表意文字及其扩展、假名、谚文、全角形式、CJK 符号标点、emoji。 */
const WIDE_RANGES = [
  [0x1100, 0x115f], // 谚文字母
  [0x2e80, 0x303e], // CJK 部首 / 康熙部首 / CJK 符号与标点
  [0x3041, 0x33ff], // 平假名 / 片假名 / 谚文兼容 / CJK 兼容
  [0x3400, 0x4dbf], // CJK 扩展 A
  [0x4e00, 0x9fff], // CJK 统一表意文字
  [0xa000, 0xa4cf], // 彝文
  [0xa960, 0xa97f], // 谚文扩展 A
  [0xac00, 0xd7a3], // 谚文音节
  [0xf900, 0xfaff], // CJK 兼容表意文字
  [0xfe10, 0xfe19], // 竖排标点
  [0xfe30, 0xfe6f], // CJK 兼容形式
  [0xff01, 0xff60], // 全角 ASCII
  [0xffe0, 0xffe6], // 全角符号
  [0x16fe0, 0x16fe4],
  [0x17000, 0x18aff], // 谚文扩展 B
  [0x1b000, 0x1b2ff], // 假名补充 / 音符
  [0x1f004, 0x1f004],
  [0x1f0cf, 0x1f0cf],
  [0x1f18e, 0x1f18e],
  [0x1f191, 0x1f19a],
  [0x1f200, 0x1f320],
  [0x1f32d, 0x1f335],
  [0x1f337, 0x1f37c],
  [0x1f37e, 0x1f393],
  [0x1f3a0, 0x1f3ca],
  [0x1f3cf, 0x1f3d3],
  [0x1f3e0, 0x1f3f0],
  [0x1f3f4, 0x1f3f4],
  [0x1f3f8, 0x1f43e],
  [0x1f440, 0x1f440],
  [0x1f442, 0x1f4fc],
  [0x1f4ff, 0x1f53d],
  [0x1f54b, 0x1f54e],
  [0x1f550, 0x1f567],
  [0x1f57a, 0x1f57a],
  [0x1f595, 0x1f596],
  [0x1f5a4, 0x1f5a4],
  [0x1f5fb, 0x1f64f],
  [0x1f680, 0x1f6c5],
  [0x1f6cc, 0x1f6cc],
  [0x1f6d0, 0x1f6d2],
  [0x1f6d5, 0x1f6d7],
  [0x1f6eb, 0x1f6ec],
  [0x1f6f4, 0x1f6fc],
  [0x1f7e0, 0x1f7eb],
  [0x1f90c, 0x1f93a],
  [0x1f93c, 0x1f945],
  [0x1f947, 0x1f978],
  [0x1f97a, 0x1f9cb],
  [0x1f9cd, 0x1f9ff],
  [0x1fa70, 0x1fa74],
  [0x1fa78, 0x1fa7a],
  [0x1fa80, 0x1fa86],
  [0x1fa90, 0x1faa8],
  [0x1fab0, 0x1fab6],
  [0x1fac0, 0x1fac2],
  [0x1fad0, 0x1fad6],
  [0x20000, 0x2fffd], // CJK 扩展 B–F
  [0x30000, 0x3fffd], // CJK 扩展 G
]

function inRanges(code, ranges) {
  for (const [start, end] of ranges) {
    if (code >= start && code <= end) return true
    if (code < start) return false // 区间有序，命中不了就是不在后面
  }
  return false
}

/** 单个码点的显示宽度。 */
function charWidth(code) {
  // NUL 不占宽（与旧前端 / wcwidth 口径一致）
  if (code === 0) return 0
  // C0（0x01–0x1F，含 tab / 换行）与 C1（0x7F–0x9F）控制符。
  // ⚠️ 不能按 `code <= 0x9f` 一刀切 —— 0x20–0x7E 是可打印 ASCII，
  //    误判会让所有英文 / `=` / 空格宽度变成 -1 → 排版全部失效。
  if (code <= 0x1f || (code >= 0x7f && code <= 0x9f)) return -1
  if (inRanges(code, ZERO_WIDTH_RANGES)) return 0
  if (inRanges(code, WIDE_RANGES)) return 2
  return 1
}

/**
 * 字符串的显示宽度（格）。
 *
 * ANSI 转义序列先剥掉再量（不占宽）；含控制符 → 返回 -1
 * （沿用旧前端语义，调用方用 Math.max(0, …) 兜底）。
 */
export function displayWidth(text) {
  const str = String(text ?? '').replace(ANSI_RE, '')
  let width = 0
  for (const ch of str) {
    const w = charWidth(ch.codePointAt(0))
    if (w < 0) return -1
    width += w
  }
  return width
}

export default displayWidth
