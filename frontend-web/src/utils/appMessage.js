// APP_MESSAGE 面板消息的渲染（L7）：
//  每条渲染成 `HH:MM:SS [session] 文本`，\n → <br>，连续空格靠 white-space: pre-wrap 保留，
//  ANSI 转义序列直接剥掉（不做颜色渲染，D2 已明确不做）。
//  图片由 AppMessageImages 组件渲染：按首张成功加载图片的高宽比决定横向并排 / 纵向堆叠。
//  不做点击消息切换会话（D1 已明确不做）。

// 防御性剥离：CSI 序列（ESC [ … 最终字节）+ OSC 序列（ESC ] … BEL）。
// 用 fromCharCode 造 ESC，避免源码里出现不可见控制字符。
const ESC = String.fromCharCode(27)
const BEL = String.fromCharCode(7)
const ANSI_REGEXP = new RegExp(
  `${ESC}\\[[0-9;?]*[ -/]*[@-~]|${ESC}\\][^${BEL}]*${BEL}`,
  'g',
)

/** 横向多图之间的间距（px）；与组件里的 gap-1 保持一致。 */
export const IMAGE_GAP_PX = 4

/** 瘦高图判定阈值：高/宽 >= 2:1 时多张图横向并排。 */
export const TALL_IMAGE_RATIO = 2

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

/** `img` 归一化为非空字符串数组（单图字符串 / 数组两种形态）。 */
export function imageList(img) {
  if (Array.isArray(img)) return img.filter((url) => typeof url === 'string' && url)
  return typeof img === 'string' && img ? [img] : []
}

/**
 * 多图布局判定：仅多图且首图高/宽 >= 2:1 时横向；单图或其余情况纵向。
 *
 * @param count         图片数量
 * @param naturalWidth  首张成功加载图片的原始宽度
 * @param naturalHeight 首张成功加载图片的原始高度
 * @returns {'row' | 'column'}
 */
export function resolveImageLayout(count, naturalWidth, naturalHeight) {
  if (!(Number(count) > 1)) return 'column'
  const width = Number(naturalWidth)
  const height = Number(naturalHeight)
  if (!(width > 0) || !(height > 0)) return 'column'
  return height >= width * TALL_IMAGE_RATIO ? 'row' : 'column'
}

/** 横向并排时每张图片的最大宽度（均分可用宽度并扣除固定间距）。 */
export function imageMaxWidthCss(count) {
  const n = Math.max(1, Math.floor(Number(count) || 1))
  if (n <= 1) return '100%'
  const totalGap = (n - 1) * IMAGE_GAP_PX
  return `calc((100% - ${totalGap}px) / ${n})`
}

/** 单条消息文本 → HTML 片段（交给 v-html；文本已转义，只有 <br> 是标记）。 */
export function renderAppMessage(message) {
  const session = escapeHtml(message?.session ?? '')
  const text = escapeHtml(stripAnsi(message?.text ?? ''))
    .replace(/\r\n/g, '\n')
    .replace(/\n/g, '<br>')
  return `<span class="text-[#6a6a6a]">${formatTime(message?.timestamp)}</span> [${session}] ${text}`
}
