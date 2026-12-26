// 输入文本的 C 风格转义解析（触发器测试窗口的 ANSI 输入）。
//
// 用户在输入框里写 `\x1b[31m红\x1b[0m` 这样的可读转义写法，
// 在预览 / 命中测试 / 匹配测试前解码成真实控制字符（ESC / CR / LF / TAB …）。
// 只做一次解码：`\\x1b` 代表字面量反斜杠 + `x1b`，不会二次转义。
//
// 口径（与 C 字符串常见写法一致）：
//   \xHH（2 位十六进制）  \uHHHH（4 位十六进制）  \0..\377（最多 3 位八进制）
//   \e → ESC   \a \b \f \n \r \t \v   \\ → 字面反斜杠
// 不认识的转义（\q）与不完整写法（\x4 / \u12 / 末尾孤立 \）原样保留；
// 粘贴进来的真实 ESC 控制字节不变。

const SIMPLE_ESCAPES = {
  e: '\x1b',
  a: '\x07',
  b: '\x08',
  f: '\x0c',
  n: '\n',
  r: '\r',
  t: '\t',
  v: '\x0b',
  '\\': '\\',
}

const HEX2 = /^[0-9a-fA-F]{2}$/
const HEX4 = /^[0-9a-fA-F]{4}$/

/**
 * 解码文本中的 C 风格转义序列。
 *
 * @param {string} text 原始输入（可能含 `\x1b` 等转义写法或真实控制字符）
 * @returns {string} 解码后的文本
 */
export function decodeEscapeSequences(text) {
  const src = String(text ?? '')
  if (!src.includes('\\')) return src

  let out = ''
  let i = 0
  while (i < src.length) {
    const ch = src[i]
    if (ch !== '\\') {
      out += ch
      i += 1
      continue
    }
    if (i + 1 >= src.length) {
      // 末尾孤立反斜杠：原样保留
      out += '\\'
      break
    }

    const next = src[i + 1]

    if (next === 'x') {
      const hex = src.slice(i + 2, i + 4)
      if (HEX2.test(hex)) {
        out += String.fromCharCode(parseInt(hex, 16))
        i += 4
        continue
      }
      out += '\\x'
      i += 2
      continue
    }

    if (next === 'u') {
      const hex = src.slice(i + 2, i + 6)
      if (HEX4.test(hex)) {
        out += String.fromCharCode(parseInt(hex, 16))
        i += 6
        continue
      }
      out += '\\u'
      i += 2
      continue
    }

    if (next >= '0' && next <= '7') {
      let digits = next
      let j = i + 2
      while (digits.length < 3 && j < src.length && src[j] >= '0' && src[j] <= '7') {
        digits += src[j]
        j += 1
      }
      out += String.fromCharCode(parseInt(digits, 8))
      i = j
      continue
    }

    if (Object.prototype.hasOwnProperty.call(SIMPLE_ESCAPES, next)) {
      out += SIMPLE_ESCAPES[next]
      i += 2
      continue
    }

    // 未知转义原样保留（连同反斜杠）
    out += `\\${next}`
    i += 2
  }

  return out
}
