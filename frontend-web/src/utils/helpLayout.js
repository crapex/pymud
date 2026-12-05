// #help 主题列表 / 主题详情排版：后端只传数据，前端按本地终端列数排。
// 列表布局（标题 / 每行 20 格 / 别名绿色 / 填充符）由前端统一决定，
// 后端不再硬编码宽度（原先 _print_all_help 的 120 列排版已迁到 SessionView）。
import { displayWidth } from './textWidthCorrection.js'

export const HELP_CELL_WIDTH = 20

function pushText(parts, text) {
  if (!text) return
  const last = parts[parts.length - 1]
  if (last && !last.link) last.text += text
  else parts.push({ text, link: null })
}

function pushLink(parts, text, link) {
  if (!text) return
  parts.push({ text, link: link || null })
}

// 宽度减 2：给行首可能出现的引导符号 ">" 让余量，分隔线顶满终端列数会自动折行。
// 导出给其它 session_view 排版复用（obj_list / var_list 同口径）。
export function helpWidth(cols) {
  return Math.max(HELP_CELL_WIDTH + 2, (Number(cols) > 0 ? Number(cols) : 80) - 2)
}

export function renderHelpTopicSegments(topics, cols) {
  const list = Array.isArray(topics) ? topics : []
  const width = helpWidth(cols)
  const title = '  HELP  ' // 8 个字符
  const left = Math.floor((width - title.length) / 2)
  const right = width - title.length - left
  const parts = [{ text: '='.repeat(left) + title + '='.repeat(right) + '\n', link: null }]
  const perLine = Math.max(1, Math.floor((width - 2) / HELP_CELL_WIDTH))
  const leftSpace = Math.max(0, Math.floor((width - perLine * HELP_CELL_WIDTH) / 2))
  let hasLink = false
  for (let i = 0; i < list.length; i += perLine) {
    pushText(parts, ' '.repeat(leftSpace))
    for (const item of list.slice(i, i + perLine)) {
      const name = String(item?.name ?? '')
      // 命令名本体与补齐空格必须分开：link 段只盖名字（D9 下划线不该盖到空白，
      // 且 link 段内不得有 \x1b[0m）。两者拼回 cell 后可见文本逐字符不变。
      const label = name.toUpperCase()
      const cell = label.padEnd(HELP_CELL_WIDTH, ' ')
      const pad = cell.slice(label.length)
      const link = item && typeof item.link === 'object' && item.link ? item.link : null
      if (link && (link.kind === 'command' || link.kind === 'url')) {
        hasLink = true
        if (item?.alias) {
          pushText(parts, '\x1b[32m')
          pushLink(parts, label, link)
          pushText(parts, `${pad}\x1b[0m`)
        } else {
          pushLink(parts, label, link)
          pushText(parts, pad)
        }
      } else {
        pushText(parts, item?.alias ? `\x1b[32m${cell}\x1b[0m` : cell)
      }
    }
    pushText(parts, '\n')
  }
  pushText(parts, '='.repeat(width) + '\n')
  return { segments: parts, hasLink }
}

export function renderHelpTopics(topics, cols) {
  return renderHelpTopicSegments(topics, cols).segments.map((s) => s.text).join('')
}

/**
 * 单个 help 主题的详情视图（session_view 的 kind=help_topic）：
 * 顶部标题线 + docstring 原样 + 底部线，宽度按本地列数（后端不再硬编码 120）。
 * 标题按显示宽度居中（中文/全角算 2 列），填充用 "=" 与后端原观感一致。
 */
export function renderHelpTopicDetail(title, docstring, cols) {
  const width = helpWidth(cols)
  const caption = `  HELP: #${String(title ?? '').toUpperCase()}  `
  // displayWidth 对含控制符的串返回 -1，这里兜到 0，避免 repeat 负数抛错。
  const captionWidth = Math.max(0, displayWidth(caption))
  const left = Math.max(0, Math.floor((width - captionWidth) / 2))
  const right = Math.max(0, width - captionWidth - left)
  const doc = String(docstring ?? '')
  // docstring 原样保留换行；只在缺末尾换行时补一个，免得底线粘在正文最后一行上。
  const body = doc && !doc.endsWith('\n') ? `${doc}\n` : doc
  return `${'='.repeat(left)}${caption}${'='.repeat(right)}\n${body}${'='.repeat(width)}\n`
}
