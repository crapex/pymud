// ANSI 转义序列的解析（消息级排版与搜索**共用同一份**解析）。
//
// 为什么要抽出来：`source/rowsource.ts` 的排版内核与 `view/search.ts` 的
// 搜索都要「跳过转义序列」→ 两处各写一份正则/解析器必然漂移
// （一处认 OSC、一处不认 → 搜索命中的位置对不上原文）。
//
// 识别的形态（与 v1 `utils/statusAnsi.js` 的口径一致）：
//   - **CSI**（ESC [）：参数 + 最终字节（0x40–0x7E），如 ESC[31m / ESC[2J；
//   - **OSC**（ESC ]）：到 BEL 或 ST（ESC \）为止，如 OSC 8 超链接；
//   - **DCS / SOS / PM / APC**：到 ST 为止；
//   - 其它：ESC + 一个字节。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 一次转义序列的匹配结果。 */
export interface EscapeMatch {
  /** 转义序列**结束后**的下标（不含）。 */
  end: number
  /** SGR 参数（非 SGR 则为 `null`）。 */
  sgr: number[] | null
}

/** 解析 SGR 参数串（`ESC [ 1 ; 31 m` 的中间部分）。 */
export function parseSgrParams(body: string): number[] {
  if (body === '') return [0]
  return body.split(';').map((part) => {
    const value = Number(part)
    return Number.isFinite(value) ? value : 0
  })
}

/**
 * 跳过一段转义序列，返回结束位置（不含）与 SGR 参数（非 SGR 则为 null）。
 *
 * @param src   文本
 * @param start ESC 的位置
 */
export function parseEscape(src: string, start: number): EscapeMatch {
  const next = src[start + 1]
  if (next === '[') {
    let i = start + 2
    while (i < src.length) {
      const code = src.charCodeAt(i)
      if (code >= 0x40 && code <= 0x7e) {
        const body = src.slice(start + 2, i)
        return { end: i + 1, sgr: parseSgrParams(body) }
      }
      i += 1
    }
    return { end: src.length, sgr: null }
  }
  if (next === ']') {
    let i = start + 2
    while (i < src.length) {
      if (src[i] === '\u0007') return { end: i + 1, sgr: null }
      if (src[i] === '\u001b' && src[i + 1] === '\\') return { end: i + 2, sgr: null }
      i += 1
    }
    return { end: src.length, sgr: null }
  }
  if (next === 'P' || next === 'X' || next === '^' || next === '_') {
    let i = start + 2
    while (i < src.length) {
      if (src[i] === '\u001b' && src[i + 1] === '\\') return { end: i + 2, sgr: null }
      i += 1
    }
    return { end: src.length, sgr: null }
  }
  return { end: Math.min(start + 2, src.length), sgr: null }
}

/**
 * 剥掉转义序列（**保留控制符与换行**）。
 *
 * 用途：把消息原文变成「用户看得见的文本」——搜索面板的上下文片段要给人看，
 * 不能把 ESC 序列显形出来。
 *
 * ⚠️ **不剥控制符**：`\r\n` 是消息的行尾，剥掉会把两行拼成一行。
 */
export function stripAnsi(text: string): string {
  const src = String(text ?? '')
  let out = ''
  let index = 0
  while (index < src.length) {
    if (src[index] === '\u001b') {
      index = parseEscape(src, index).end
      continue
    }
    out += src[index]
    index += 1
  }
  return out
}
