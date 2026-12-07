// APP_MESSAGE 面板消息的渲染（L7）：
//  每条渲染成 `HH:MM:SS [session] 文本`，\n → <br>，连续空格靠 white-space: pre-wrap 保留，
//  ANSI 转义序列直接剥掉（不做颜色渲染，D2 已明确不做）；图片 data URL 渲染成按面板宽度自适应的 <img>。
//  不做点击消息切换会话（D1 已明确不做）。

// 防御性剥离：CSI 序列（ESC [ … 最终字节）+ OSC 序列（ESC ] … BEL）。
// 用 fromCharCode 造 ESC，避免源码里出现不可见控制字符。
const ESC = String.fromCharCode(27)
const BEL = String.fromCharCode(7)
const ANSI_REGEXP = new RegExp(
  `${ESC}\\[[0-9;?]*[ -/]*[@-~]|${ESC}\\][^${BEL}]*${BEL}`,
  'g',
)

export function stripAnsi(text) {
  return String(text ?? '').replace(ANSI_REGEXP, '')
}

export function escapeHtml(text) {
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/** ISO 时间串 → 本地 HH:MM:SS；解析失败原样返回（不让一条坏时间毁掉整条消息）。 */
export function formatTime(timestamp) {
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) return String(timestamp ?? '')
  const pad = (value) => String(value).padStart(2, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

function imageList(img) {
  if (Array.isArray(img)) return img.filter((url) => typeof url === 'string' && url)
  return typeof img === 'string' && img ? [img] : []
}

/** 单条消息 → HTML 片段（交给 v-html；文本已转义，只有 <br> 与 <img> 是标记）。 */
export function renderAppMessage(message) {
  const session = escapeHtml(message?.session ?? '')
  const text = escapeHtml(stripAnsi(message?.text ?? ''))
    .replace(/\r\n/g, '\n')
    .replace(/\n/g, '<br>')
  const images = imageList(message?.img)
    // 图片按面板可用宽度自适应：宽度小于面板内宽 → 显示图片自身宽度；
    // 超出 → 等比缩小到面板内宽（max-w-full 即 100%），高度随之等比变化（h-auto）。
    // 用 block 让图片独占一行——行内元素即使限宽也会因同行正文而横向溢出面板。
    .map((url) => `<img src="${escapeHtml(url)}" alt="" class="block max-w-full h-auto cursor-pointer">`)
    .join('')
  return `<span class="text-[#6a6a6a]">${formatTime(message?.timestamp)}</span> [${session}] ${text}${images}`
}
