// 行结束符规范化（D-R3 / P5）。
//
// **为什么需要这一层**：终端引擎（libghostty-vt 1.1.0）按标准 VT 语义处理换行 ——
// 裸 `\n`（LF）**只下移一行，不把列归零**；而 xterm.js 有一个 `convertEol` 选项，
// 打开后 LF 等价于 CRLF（回车 + 换行）。v1 前端就是开了 `convertEol: true`，
// 所以 v2 必须复刻这个行为，否则：
//   · 客户端自排版的内容（info / client_input / GMCP…）行与行之间会**叠字**；
//   · 服务端下发的裸 `\n` 文本会续写在上行尾部（不换行）。
//
// **口径依据（权威来源）**：
//   ① xterm.js 5.5 `InputHandler.lineFeed()`：
//        `this._optionsService.rawOptions.convertEol && (this._activeBuffer.x = 0)`
//      → convertEol 打开时换行时把列归零（= 回车）；它挂在 InputHandler 上，
//        作用于 `term.write()` 的**所有**写入。
//   ② xterm.js 把 convertEol 映射到 **DEC mode 20（LNM）**：
//      `setMode(20)` / `resetMode(20)` / `requestMode(20)`。
//   ③ **实测**：libghostty-vt 1.1.0 **不支持 LNM**（写 `ESC[?20h` 后裸 `\n`
//      仍不回车）→ 引擎侧没有等价开关，**只能在客户端规范化**。
//
// **三层口径必须分清**（渲染层规范 v0.2 §4 的 P5）：
//   ① server_text → store：原样入库（不剥不补）；
//   ② 宽度裁决：码位 1:1 替换（字符数不变）；
//   ③ 行结束符规范化（**本模块**）：裸 `\n` → `\r\n`，已有的 `\r\n` **不动**。
//
// 本模块**只动行结束符**：不改字符数（最多多插一个 `\r`）、不碰 ANSI 序列、
// 不动其它控制字符、不做宽度替换（那是 `src/terminal/width/` 的职责）。

/** 回车（CR）。 */
const CR = 0x0d
/** 换行（LF）。 */
const LF = 0x0a

/**
 * 把文本里的**裸** `\n` 规范化为 `\r\n`；已有的 `\r\n` 原样不动。
 *
 * 与 xterm.js `convertEol: true` 等价：LF 之前若无 CR，就补一个 CR。
 *
 * @param text 原始文本
 * @returns 规范化后的文本（不含 `\n` 时**原样返回同一个引用**）
 */
export function normalizeLineEndings(text: string): string {
  // 快路径：没有 LF 就什么都不用做（绝大多数写入是这种情况）。
  if (!text.includes('\n')) return text
  // `\r?\n` → `\r\n`：匹配到的 `\r\n` 被原样换回，裸 `\n` 被补上 `\r`。
  // 注意 `\r\r\n` 这种「CR + CRLF」的组合：正则只吃掉最后一对 CR/LF，
  // 前面的 CR 保留 —— 引擎侧一个多余的 CR 只是再次把列归零，无副作用。
  return text.replace(/\r?\n/g, '\r\n')
}

/**
 * 字节版的行结束符规范化（写入通道有两条：文本 / 字节）。
 *
 * 按字节扫描是安全的：UTF-8 的多字节序列里，首字节 ≥ 0xC0、后续字节 ∈
 * [0x80, 0xBF]，**不会出现** 0x0A / 0x0D。
 *
 * @param bytes 原始字节
 * @returns 规范化后的字节（没有裸 `\n` 时**原样返回同一个引用**）
 */
export function normalizeLineEndingBytes(bytes: Uint8Array): Uint8Array {
  let bare = 0
  for (let i = 0; i < bytes.length; i += 1) {
    if (bytes[i] === LF && (i === 0 || bytes[i - 1] !== CR)) bare += 1
  }
  if (bare === 0) return bytes

  const out = new Uint8Array(bytes.length + bare)
  let w = 0
  for (let i = 0; i < bytes.length; i += 1) {
    const b = bytes[i] as number
    if (b === LF && (i === 0 || bytes[i - 1] !== CR)) {
      out[w] = CR
      w += 1
    }
    out[w] = b
    w += 1
  }
  return out
}
