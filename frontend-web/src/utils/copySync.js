// 前端复制内容上报 `%copy` 的纯函数工具。
//
// 协议帧与后端 `src/pymud/ws/protocol.py` 的 `ClipboardCopyFrame` 对齐：
//   - type 固定 `mud.session.clipboard.copy`；
//   - kind 只允许 text / ansi / vt（其它一律归一为 text）；
//   - text 是已经写入剪贴板的原始字符串，不做裁剪或转义；
//   - 传输上限 64 KiB 按 UTF-8 **字节**计算（与后端 `COPY_TEXT_MAX_BYTES` 一致）。

export const COPY_FRAME_TYPE = 'mud.session.clipboard.copy'
export const COPY_MAX_BYTES = 64 * 1024

const encoder = new TextEncoder()

/** 字符串按 UTF-8 编码后的字节数。 */
export function utf8ByteLength(text) {
  return encoder.encode(String(text ?? '')).length
}

/**
 * 是否可以上报 `%copy`：非空且不超过传输上限。
 * 超限时保留本地剪贴板内容，只是不向后端传输（不截断原文）。
 */
export function canSyncCopy(text) {
  const content = String(text ?? '')
  if (!content) return false
  return utf8ByteLength(content) <= COPY_MAX_BYTES
}

/** 构造 `mud.session.clipboard.copy` 上行帧。 */
export function buildCopyFrame(sessionId, kind, text) {
  return {
    type: COPY_FRAME_TYPE,
    session_id: String(sessionId ?? ''),
    kind: kind === 'ansi' || kind === 'vt' ? kind : 'text',
    text: String(text ?? ''),
  }
}
