// 剪贴板写入：优先 async clipboard，HTTP 非安全上下文回退 execCommand。
//
// 与 v1 同源（web-frontend-rewrite.md §8.2「`utils/clipboard.js` 原样复制」）——
// 复制内容本身由终端侧的 formatter / 消息缓存给出，这里只管「写进剪贴板」。
export async function writeClipboard(text) {
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // 权限被拒 / 用户手势不合规 → 继续走兜底
    }
  }
  if (typeof document === 'undefined') return false
  const area = document.createElement('textarea')
  area.value = text
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  area.select()
  let ok = false
  try {
    ok = document.execCommand('copy') !== false
  } catch {
    ok = false
  }
  area.remove()
  return ok
}
