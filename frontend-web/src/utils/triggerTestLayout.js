// 触发器测试报告排版（session_view 的 kind=trigger_test）。
// 后端只推语义数据（type / lines / enabled / blocked / disabled），
// 框线宽度、标题居中、分段全在前端按本地终端列数算 —— 口径与 helpLayout 的房屋风格一致：
// 顶部标题线 = '='*left + caption + '='*right（按显示宽度居中），底部线 = '='*width。
import { displayWidth } from './textWidthCorrection.js'
import { helpWidth } from './helpLayout.js'

// 模式名：后端 type 字段 → 中文标签
const MODE_LABELS = { show: '测试模式', test: '响应模式', echo: '回显模式' }

const GREEN = '\x1b[32m'
const YELLOW = '\x1b[33m'
const GRAY = '\x1b[90m'
const CYAN = '\x1b[36m'
const RESET = '\x1b[0m'

// 三个分段：标记 / 颜色 / 条目前缀符号 / 标题
// disabled 段的标题随模式变化：show 下未使能触发器只匹配不响应，
// test 下未使能触发器也会真正执行回调（见 Session.trigger_test 的 docallback 语义）。
//
// 标记与符号都选「显示宽度 = 实际宽度」的字符：▪ ▵ ▫ ◦ 不在 East Asian Ambiguous 区，
// 而 ● ▲ ○ · 在 —— 终端的自动美化（widthCorrection）会在它们后面补一个空格，
// 把 [●] 撑成 [● ]，圆圈和右括号之间就多出一格。
// （用项目自己的 utils/textWidthCorrection.js 实测：●▲○· 各多 1 格，▪▵▫◦ 不多。）
const SECTIONS = [
  { key: 'enabled', mark: '[▪]', color: GREEN, symbol: '✓', title: '正常触发' },
  { key: 'blocked', mark: '[▵]', color: YELLOW, symbol: '✗', title: '匹配但未触发' },
  { key: 'disabled', mark: '[▫]', color: GRAY, symbol: '◦', title: '未使能但可匹配' },
]

/** disabled 段的标题：test 模式下未使能触发器也会真的响应。 */
function disabledTitle(mode) {
  return mode === 'test' ? '未使能但仍会响应' : '未使能但可匹配'
}

// 每个着色片段独立闭合：不跨行、可见文本长度不变。
function paint(color, text) {
  return text ? `${color}${text}${RESET}` : ''
}

// 粗体 + 颜色的组合码：SGR 1（粗体）与颜色码合并成一个序列。
// 颜色码常量本身是 \x1b[3Xm 形式，把 1 插到末尾的 m 之前即可。
// 注意：计数 0 是有效值，不能用 !text 判断（0 是 falsy，会被整段丢掉）。
function paintBold(color, text) {
  if (text === '' || text === null || text === undefined) return ''
  const bold = color.replace(/m$/, ';1m')
  return `${bold}${text}${RESET}`
}

/** 取某个分段的记录列表：非数组当空数组；缺 id 的记录跳过（不渲染 undefined）。 */
function itemsOf(view, key) {
  const raw = Array.isArray(view?.[key]) ? view[key] : []
  return raw.filter((it) => it && typeof it === 'object' && String(it.id ?? '') !== '')
}

/** 通配符展示：数组元素用 、 连接，null（可选组没匹配上）显示（未匹配）。 */
function wildcardsText(item) {
  const list = Array.isArray(item?.wildcards) ? item.wildcards : []
  return list.map((w) => (w === null || w === undefined ? '（未匹配）' : String(w))).join('、')
}

/**
 * 匹配模式展示：单行是 str；多行触发器（patterns 是 list/tuple）逐行列出，
 * 用 ⏎ 分隔，让用户看清是「连续多行」而不是「多个备选」。
 */
function patternsText(item) {
  const p = item?.patterns
  if (Array.isArray(p)) return p.map((x) => String(x ?? '')).join(' ⏎ ')
  return String(p ?? '')
}

/**
 * 一条记录的主行：
 *   `{id} group = {group} wildcards = {wildcards/None} patterns = {patterns}`
 *
 * - id 用青色，和段标题的标记同色系但更醒目；
 * - wildcards 无捕获时显示 None（而不是留空让人猜）；
 * - patterns 为多行触发器时逐行列出，用 ⏎ 分隔（⏎ 不在 ambiguous 区，不会被撑宽）；
 * - group / patterns 为空串时整段省略，不留空的 `group = `。
 */
function entryLine(item, section) {
  const group = String(item?.group ?? '')
  const patterns = patternsText(item)
  const wildcards = wildcardsText(item)
  const parts = []
  if (group) parts.push(`group = ${group}`)
  parts.push(`wildcards = ${wildcards || 'None'}`)
  if (patterns) parts.push(`patterns = ${patterns}`)
  return `  ${paint(section.color, section.symbol)} ${paint(CYAN, String(item.id))} ${parts.join(' ')}`
}

/**
 * 触发器测试报告（session_view 的 kind=trigger_test）。
 * 任何畸形输入都返回一段可渲染的文本，不抛异常。
 */
export function renderTriggerTest(view, cols) {
  const width = helpWidth(cols)
  const mode = String(view?.type ?? view?.mode ?? '')
  // 标题两侧留一格空格：否则「测试模式」会紧贴右边的 = 填充，看起来像挤在一起。
  const caption = ` 触发器测试 · ${MODE_LABELS[mode] || '未知模式'} `
  // displayWidth 对含控制符的串返回 -1，这里兜到 0，避免 repeat 负数抛错。
  const captionWidth = Math.max(0, displayWidth(caption))
  const left = Math.max(0, Math.floor((width - captionWidth) / 2))
  const right = Math.max(0, width - captionWidth - left)

  const lines = [`${'='.repeat(left)}${caption}${'='.repeat(right)}`, '='.repeat(width)]

  // 测试内容：首行用【】把内容括起来，与后面的分段标记区分开；
  // 其余行按固定缩进（2 空格）对齐。
  const content = Array.isArray(view?.lines) ? view.lines.map((l) => String(l ?? '')) : []
  if (!content.length) {
    lines.push('【测试内容】（空）')
  } else {
    lines.push(`【测试内容】${content[0]}`)
    for (const extra of content.slice(1)) lines.push(`  ${extra}`)
  }

  const lists = {
    enabled: itemsOf(view, 'enabled'),
    blocked: itemsOf(view, 'blocked'),
    disabled: itemsOf(view, 'disabled'),
  }
  const sections = SECTIONS.filter((s) => lists[s.key].length)

  if (!sections.length) {
    lines.push('没有任何触发器匹配这段内容。')
  } else {
    for (const section of sections) {
      const title = section.key === 'disabled' ? disabledTitle(mode) : section.title
      lines.push('-'.repeat(width))
      lines.push(`${paint(section.color, section.mark)} ${title} (${lists[section.key].length})`)
      for (const item of lists[section.key]) {
        lines.push(entryLine(item, section))
        if (section.key === 'blocked') {
          lines.push('    原因 被更高优先级触发器阻止（keepEval 未开启）')
        }
      }
    }
    lines.push('-'.repeat(width))
  }

  // 汇总行始终输出（空结果时四个计数都是 0）：
  // 「没有匹配」和「没有统计」是两回事，用户要一眼看出是哪种。
  const total = lists.enabled.length + lists.blocked.length + lists.disabled.length
  // 数字用颜色 + 粗体：粗体用 SGR 1，与颜色码合并成一个序列（\x1b[1;32m）。
  // 可见文本长度不变 —— 断言与宽度计算都不受影响。
  lines.push(
    `共 ${paintBold(GREEN, total)} 个满足匹配要求，` +
      `${paintBold(GREEN, lists.enabled.length)} 个可实际触发，` +
      `${paintBold(YELLOW, lists.blocked.length)} 个被阻止，` +
      `${paintBold(GRAY, lists.disabled.length)} 个未使能。`,
  )

  lines.push('='.repeat(width))
  return `${lines.join('\n')}\n`
}
