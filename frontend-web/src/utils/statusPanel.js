// 状态面板协议（docs/design/status-panel.md §5–§12）的纯逻辑层。
//
// 只做协议语义，不碰 DOM / Vue：
// - §5.5 绑定解析（{"$bind": "key"}）；
// - §8 progress 渲染算法（档位 / 填充量 / 阈值 / 三值形态）；
// - §6 + §12 八类 widget 的视图模型（颜色一律给 CSS 变量，组件不写死色值）。
//
// 组件（LinkedSessionStatus.vue）只负责把这里的模型画出来 ——
// 算法单独可测，别的平台也能照同一套算法实现。
import { normalizeCol } from './statusColumns.js'
import { parseAnsiRuns } from './statusAnsi.js'

/** 协议版本（§5.4）：客户端支持的最低版本。 */
export const STATUS_PROTOCOL_VERSION = 2

// ── 主题变量（§12.2）────────────────────────────────────────────
// 规范常量是 #AARRGGBB，CSS 是 #RRGGBBAA；全不透明时两者等价（§12.2 末尾）。
export const TONE_COLORS = {
  default: 'var(--pymud-tone-default)',
  muted: 'var(--pymud-tone-muted)',
  success: 'var(--pymud-tone-success)',
  warning: 'var(--pymud-tone-warning)',
  danger: 'var(--pymud-tone-danger)',
  accent: 'var(--pymud-tone-accent)',
}
export const TEXT_PRIMARY = 'var(--pymud-text-primary)'
export const TEXT_MUTED = 'var(--pymud-text-muted)'
/**
 * 面板的缺省前景色（宿主继承色）：按钮文字、list 分隔符等没有语义色的场合用它。
 *
 * link 的缺省色是 accent 而不是它 —— 链接不能看着像普通文本（§12.5）。
 */
export const UI_FG = 'var(--pymud-ui-fg)'

/**
 * 协议 v2 背景色 token → CSS 变量（不含任意色值）。
 *
 * - transparent：不铺背景（显式透明，区别于「未设置」继承父容器）；
 * - window / panel：主窗体 / 面板主题背景；
 * - term-*：16 色终端调色板（与 ANSI 旁路同一套变量）。
 */
export const BACKGROUND_COLORS = {
  transparent: null,
  window: 'var(--pymud-window-bg)',
  panel: 'var(--pymud-panel-bg)',
  'term-black': 'var(--pymud-term-black)',
  'term-red': 'var(--pymud-term-red)',
  'term-green': 'var(--pymud-term-green)',
  'term-yellow': 'var(--pymud-term-yellow)',
  'term-blue': 'var(--pymud-term-blue)',
  'term-magenta': 'var(--pymud-term-magenta)',
  'term-cyan': 'var(--pymud-term-cyan)',
  'term-white': 'var(--pymud-term-white)',
  'term-bright-black': 'var(--pymud-term-bright-black)',
  'term-bright-red': 'var(--pymud-term-bright-red)',
  'term-bright-green': 'var(--pymud-term-bright-green)',
  'term-bright-yellow': 'var(--pymud-term-bright-yellow)',
  'term-bright-blue': 'var(--pymud-term-bright-blue)',
  'term-bright-magenta': 'var(--pymud-term-bright-magenta)',
  'term-bright-cyan': 'var(--pymud-term-bright-cyan)',
  'term-bright-white': 'var(--pymud-term-bright-white)',
}
export const BACKGROUND_TOKENS = Object.keys(BACKGROUND_COLORS)

/** panel 容器最大嵌套深度（与后端 §6.13 校验口径一致）。 */
export const MAX_PANEL_DEPTH = 4

/** 背景 token → CSS 变量；非法/缺省 → null（透明）。 */
export function backgroundTokenColor(token) {
  if (typeof token !== 'string') return null
  if (!Object.prototype.hasOwnProperty.call(BACKGROUND_COLORS, token)) return null
  return BACKGROUND_COLORS[token]
}

/**
 * 求值一个背景字段（BackgroundToken | Bind）→ CSS 颜色变量或 null。
 *
 * 绑定缺失/求值非法、token 未知 → 透明（null）。
 */
export function resolveBackground(field, data, scope) {
  if (field === undefined || field === null) return null
  let value = field
  if (isBindObject(field)) {
    const resolved = resolveSlot(field, data, scope)
    if (!resolved.ok) return null
    value = resolved.value
  }
  return backgroundTokenColor(value)
}
/** 正向 4 档色环：绿 / 天青 / 蓝 / 紫，循环不回绕到负向灰（§8.5 / §12.2）。 */
export const POSITIVE_RING = [
  'var(--pymud-progress-ring-positive-0)',
  'var(--pymud-progress-ring-positive-1)',
  'var(--pymud-progress-ring-positive-2)',
  'var(--pymud-progress-ring-positive-3)',
]
/** 负向 3 档灰环：近黑 / 灰 / 亮灰，循环（§8.5 / §12.2）。 */
export const NEGATIVE_RING = [
  'var(--pymud-progress-ring-negative-0)',
  'var(--pymud-progress-ring-negative-1)',
  'var(--pymud-progress-ring-negative-2)',
]
/** 三值形态的受损段（红）—— 专供，正向环不占用红（§8.7）。 */
export const DAMAGED_COLOR = 'var(--pymud-progress-damaged)'
/** 空管底色：轨道本身透明（§12.5「只有边框没有颜色」）。 */
export const TRACK_COLOR = 'transparent'
export const TRACK_BORDER = 'var(--pymud-progress-track-border)'
export const FOCUS_RING = 'var(--pymud-focus-ring)'
/**
 * 内嵌数值的反色前景（§8.9）：白色字 + difference 混合 = 背后背景色的反色。
 *
 * 必须是**不透明的白**：difference 混合的结果是 |前景 − 背景|，白字才等于纯反色。
 * 写成变量是为了让主题层能统一管理（组件里不写死色值）。
 */
export const INNER_VALUE_FG = 'var(--pymud-progress-inner-value-fg)'
/** 内嵌数值与条边缘的最小留白（px）：文字压边会显得挤，也难读。 */
export const INNER_VALUE_PADDING = 8

/**
 * 高度档位 → **字高倍数**（§12.3）。
 *
 * 为什么是倍数而不是像素：面板字号是用户可调的（6–20px），
 * 固定像素的条高在 20px 字号下只有字高的 60% —— 条比字矮，
 * 「数值写进条里」就没法做（§8.9）。倍数表达的是**比例**，
 * 比例跨平台一致（与 spacer 用字符宽、col 用字符列位同一思路），
 * 各平台按自己的字号换算即可。
 *
 * - compact 0.35：密集场景，一行塞很多条
 * - normal 0.65：默认
 * - large 1.2：**高于一字高** —— 内嵌数值的可读前提（§8.9）
 */
export const HEIGHT_FACTOR = { compact: 0.35, normal: 0.65, large: 1.2 }
/**
 * 客户端缺省字号（px）：面板跟随终端字号（termFont.js 的 TERM_FONT_SIZE_DEFAULT）。
 *
 * 协议层不知道当前字号，px 换算交给客户端；这里只是「拿不到字号」时的兜底。
 */
export const DEFAULT_PANEL_FONT_SIZE = 13

/**
 * 字高倍数 + 当前字号 → 实际像素高。
 *
 * @param {number} factor 字高倍数（> 0）
 * @param {number} fontSize 当前字号（px）；拿不到（0 / 非法）→ 按默认字号算
 */
export function heightToPx(factor, fontSize) {
  const size = typeof fontSize === 'number' && Number.isFinite(fontSize) && fontSize > 0
    ? fontSize
    : DEFAULT_PANEL_FONT_SIZE
  const f = typeof factor === 'number' && Number.isFinite(factor) && factor > 0
    ? factor
    : HEIGHT_FACTOR.normal
  return Math.max(1, Math.round(f * size))
}
/**
 * 未指定 width 时的默认宽度（§8.8 说「用规范默认宽度」，但规范没给具体值）。
 * 取 120px：与 §2.1 举例的「120 像素宽」一致。规范补值后改这里。
 */
export const DEFAULT_PROGRESS_WIDTH = 120

/** URL scheme 白名单（§6.7 / §11.1）：前端要再校验一次。 */
const ALLOWED_SCHEMES = ['http:', 'https:']

/** 合法的 tone 语义名（§6.2）。 */
const TONE_NAMES = Object.keys(TONE_COLORS)

/**
 * 允许声明 col 的顶层 widget 类型（§6.1 / §6.11）：break 与 spacer 不用 col。
 */
const COL_TYPES = new Set(['text', 'progress', 'link', 'button', 'list'])

// ── 基础工具 ───────────────────────────────────────────────────

/** 取模（结果恒为非负）：JS 的 % 对负数会返回负值。 */
function posMod(value, mod) {
  return ((value % mod) + mod) % mod
}

/** Python divmod 语义：q 向下取整，r 落在 [0, max)。 */
function divmod(current, max) {
  const q = Math.floor(current / max)
  return [q, current - q * max]
}

/** 数值化：非有限数 / 非数字 → null（调用方按缺失处理）。 */
function toNumber(value) {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) return Number(value)
  return null
}

/** 对象且不是数组。 */
function isPlainObject(value) {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

/** 是否是绑定对象（§5.5）：{"$bind": "key"}。 */
function isBindObject(value) {
  return isPlainObject(value) && typeof value.$bind === 'string' && value.$bind.length > 0
}

/** tone → 主题变量；未知 tone 降级 muted（§5.4 / §6.2）。 */
export function toneColor(tone) {
  if (typeof tone !== 'string') return TONE_COLORS.muted
  return TONE_COLORS[tone] || TONE_COLORS.muted
}

// ── 绑定解析（§5.5）────────────────────────────────────────────

/**
 * 解析一个「可运行时取值」的字段。
 *
 * - 恰好是 {"$bind": "key"} → 取值；key 缺失 → 缺失态（占位态）；
 * - 绑定对象带额外键 → 非法绑定 → 缺失态；
 * - 其余按字面量返回。
 *
 * scope（§5.5 的 Item Scope）：List Widget 的子项模板内，绑定**先查当前元素的属性**，
 * 再回落顶层 data。scope 为 null / undefined 时只查顶层 data。
 */
export function resolveSlot(field, data, scope) {
  if (isPlainObject(field)) {
    if (typeof field.$bind === 'string' && field.$bind.length > 0) {
      const extra = Object.keys(field).filter((k) => k !== '$bind')
      if (extra.length) return { ok: false, value: undefined }
      const key = field.$bind
      // 第一级：当前元素属性（list 子项作用域）。
      if (isPlainObject(scope) && Object.prototype.hasOwnProperty.call(scope, key)) {
        return { ok: true, value: scope[key] }
      }
      // 第二级：顶层 data。
      if (!isPlainObject(data) || !Object.prototype.hasOwnProperty.call(data, key)) {
        return { ok: false, value: undefined }
      }
      return { ok: true, value: data[key] }
    }
  }
  return { ok: true, value: field }
}

/**
 * 是否是 Text 对象（可复用的文本内容）：{"type": "text", "spans": [...]}。
 *
 * 与 text widget 同形，但作为**内容值**使用（link.text / button.label /
 * list 元素属性值）。作为内容值时只认 spans —— id / col / label 是 widget 层的
 * 概念（对齐锚点、诊断标识），放进内容里没有意义。
 */
export function isTextObject(value) {
  return isPlainObject(value) && value.type === 'text' && Array.isArray(value.spans)
}

/** runs → 纯文本（拼接各段）。 */
function plainText(runs) {
  return (Array.isArray(runs) ? runs : []).map((r) => r.text).join('')
}

/** 若干 span 的 runs 拍平成一条（Text 对象内嵌展开时用）。 */
function flattenRuns(spans) {
  const out = []
  for (const span of spans) out.push(...span.runs)
  return out
}

/**
 * 一个文本值 → span 模型 { text, color, missing, runs }。
 *
 * runs 是渲染单元：一段同色文本。文本里若带 ANSI 颜色码（§6.3 的 ANSI 旁路），
 * 会被切成多段，每段一个颜色；没有 ANSI 时就是单段。
 *
 * @param {*} value 字面文本 / 绑定求值结果
 * @param {string} color 基础色：ANSI 之前、reset 之后都回到它
 */
function spanOf(value, color, data, scope, baseBackground = null) {
  if (isTextObject(value)) {
    // 绑定的值本身是 Text 对象 → 就地展开（片段各自的 tone / background 生效）
    const runs = flattenRuns(computeText(value, data, scope, color, baseBackground))
    return { text: plainText(runs), color, background: baseBackground, missing: false, runs }
  }
  const raw = value == null ? '' : String(value)
  const runs = parseAnsiRuns(raw, color, baseBackground)
  return { text: plainText(runs), color, background: baseBackground, missing: false, runs }
}

/**
 * 求值一个可绑定的 tone（§6.2 / §6.3）。
 *
 * 返回语义名：
 * - 未设置 tone（undefined / null）→ null —— 调用方据此决定缺省色
 *   （文本片段用普通文本色）；
 * - 字面量非法 / 绑定缺失 / 绑定结果不是合法语义名 → 'muted'（§5.4 降级）。
 *
 * 'default' 是合法语义名（§6.2），原样保留 —— 它表示"刻意不着色"，
 * 与"未设置 tone"（由所在 widget 决定缺省色）不是一回事。
 *
 * 绑定求值遵守 Item Scope（§5.5）：当前元素属性 → 顶层 Data。
 */
export function resolveTone(tone, data, scope) {
  if (tone === undefined || tone === null) return null
  if (isBindObject(tone)) {
    const resolved = resolveSlot(tone, data, scope)
    if (!resolved.ok) return 'muted'
    return TONE_NAMES.includes(resolved.value) ? resolved.value : 'muted'
  }
  return TONE_NAMES.includes(tone) ? tone : 'muted'
}

// ── progress 算法（§8）─────────────────────────────────────────

/**
 * 阈值归一（前端防御 §11.1）：丢掉非法条目，按 value 升序、严格递增。
 */
function normalizeThresholds(list) {
  if (!Array.isArray(list)) return []
  const items = []
  for (const entry of list) {
    if (!isPlainObject(entry)) continue
    const value = entry.value
    if (typeof value !== 'number' || !Number.isFinite(value)) continue
    if (value < 0 || value >= 1) continue // 取值范围 [0, 1)
    if (typeof entry.tone !== 'string' || !entry.tone) continue
    items.push({ value, tone: entry.tone })
  }
  items.sort((a, b) => a.value - b.value)
  const strict = []
  for (const item of items) {
    if (strict.length && item.value <= strict[strict.length - 1].value) continue
    strict.push(item)
  }
  return strict
}

/**
 * 阈值选色（§8.4）：count = 满足 threshold.value ≤ ratio 的条目数；
 * count < len → thresholds[count].tone；否则第 0 档默认色。
 */
function thresholdColor(ratio, thresholds) {
  const list = normalizeThresholds(thresholds)
  let count = 0
  for (const t of list) {
    if (t.value <= ratio) count++
    else break
  }
  if (count < list.length) return toneColor(list[count].tone)
  return POSITIVE_RING[0]
}

/** progress 的宽度样式（§8.8）。 */
function widthStyleOf(width) {
  if (typeof width === 'number' && Number.isFinite(width) && width > 0) return { width: `${width}px` }
  if (isPlainObject(width) && typeof width.flex === 'number' && Number.isFinite(width.flex) && width.flex > 0) {
    return { flex: `${width.flex} 1 0%` }
  }
  return { width: `${DEFAULT_PROGRESS_WIDTH}px` }
}

/**
 * progress 的高度档（§12.3）→ 字高倍数。
 *
 * height 可以是三档枚举名，也可以直接写**字高倍数**（正数）：
 * "large" = 1.2（高于一字高），1.5 = 1.5 倍字号。
 * 未知档位 / 非正数 / 非数字 → 降级 normal（§5.4 前端防御）。
 */
function heightFactorOf(height) {
  if (typeof height === 'number') {
    return Number.isFinite(height) && height > 0 ? height : HEIGHT_FACTOR.normal
  }
  return HEIGHT_FACTOR[height] || HEIGHT_FACTOR.normal
}

/**
 * progress 渲染模型（§8）。
 *
 * 返回 { state, band, segments, valueText, showValue, valuePosition, widthStyle, heightFactor }：
 * - segments：[{ role: 'fill' | 'underlay' | 'damaged', percent, color }]，percent 是条宽占比；
 * - state：'ok' | 'placeholder'（绑定缺失 / max ≤ 0 / 三值不变式被违反）。
 * - valuePosition：'outside'（默认，数值在条右侧）/ 'inside'（数值写在条中间，§8.9）。
 * - heightFactor：条高的**字高倍数**（§12.3）—— 像素高由客户端按当前字号换算。
 */
export function computeProgress(widget, data, scope) {
  const item = isPlainObject(widget) ? widget : {}
  const heightFactor = heightFactorOf(item.height)
  const widthStyle = widthStyleOf(item.width)
  // 数值位置：只认 'inside'，其余（含未知值）→ outside（§5.4 前端防御）。
  const valuePosition = item.valuePosition === 'inside' ? 'inside' : 'outside'
  const placeholder = {
    state: 'placeholder',
    band: 0,
    segments: [],
    valueText: '—',
    showValue: item.showValue !== false,
    valuePosition,
    widthStyle,
    heightFactor,
  }

  const currentRaw = resolveSlot(item.slot, data, scope)
  const maxRaw = resolveSlot(item.max, data, scope)
  if (!currentRaw.ok || !maxRaw.ok) return placeholder
  const current = toNumber(currentRaw.value)
  const max = toNumber(maxRaw.value)
  if (current === null || max === null || max <= 0) return placeholder

  // 三值形态的判据：effSlot 存在（§8.2）。
  const three = Object.prototype.hasOwnProperty.call(item, 'effSlot') && item.effSlot !== null && item.effSlot !== undefined
  const thresholds = item.thresholds
  const showValue = item.showValue !== false
  const format = item.displayFormat === 'percent' ? 'percent' : 'value'

  let segments = []
  let band = 0
  let eff = null

  if (three) {
    const effRaw = resolveSlot(item.effSlot, data, scope)
    if (!effRaw.ok) return placeholder
    eff = toNumber(effRaw.value)
    // 不变式 0 ≤ current ≤ eff ≤ max，违反 → 占位态（§11.1 客户端防御）。
    if (eff === null || current < 0 || eff < current || max < eff) return placeholder
    const ratio = current / max
    segments = [
      { role: 'fill', percent: ratio * 100, color: thresholdColor(ratio, thresholds) },
      { role: 'underlay', percent: ((eff - current) / max) * 100, color: TRACK_COLOR },
      { role: 'damaged', percent: ((max - eff) / max) * 100, color: DAMAGED_COLOR },
    ]
  } else {
    const ratio = current / max
    const [q, r] = divmod(current, max)
    // 显式规则（§8.6）：r == 0 且 current > 0 → 档位 q − 1、填充取 max。
    // 负向不适用（保持 divmod 原生语义）。
    const exact = r === 0 && current > 0
    let fillColor
    let underlayColor
    if (ratio < 0) {
      band = Math.floor(ratio)
      fillColor = NEGATIVE_RING[posMod(-band - 1, 3)]
      underlayColor = NEGATIVE_RING[posMod(-band, 3)]
    } else if (exact) {
      band = q - 1
      fillColor = POSITIVE_RING[posMod(band, 4)]
      underlayColor = POSITIVE_RING[posMod(band - 1, 4)]
    } else if (ratio > 1) {
      band = Math.ceil(ratio) - 1
      fillColor = POSITIVE_RING[posMod(band, 4)]
      underlayColor = POSITIVE_RING[posMod(band - 1, 4)]
    } else {
      band = 0
      fillColor = thresholdColor(ratio, thresholds)
      underlayColor = TRACK_COLOR
    }
    const fill = exact ? max : r
    const fillPercent = (fill / max) * 100
    segments = [{ role: 'fill', percent: fillPercent, color: fillColor }]
    if (fillPercent < 100) {
      segments.push({ role: 'underlay', percent: 100 - fillPercent, color: underlayColor })
    }
  }

  let valueText = ''
  if (showValue) {
    if (format === 'percent') {
      const head = `${Math.round((current / max) * 100)}%`
      valueText = three ? `${head}/${Math.round((eff / max) * 100)}%` : head
    } else {
      valueText = three ? `${current}/${eff}/${max}` : `${current}/${max}`
    }
  }

  return { state: 'ok', band, segments, valueText, showValue, valuePosition, widthStyle, heightFactor }
}

// ── text widget（§6.3）─────────────────────────────────────────

/**
 * text 片段数组 → 渲染模型 [{ text, color, missing, runs }]。
 *
 * text 与 $bind 二选一，同时给出时 $bind 优先；绑定的 key 缺失 → 该片段显示 —（§12.6）。
 *
 * runs 是真正的渲染单元：一段同色文本。文本里带 ANSI 颜色码时会被切成多段
 * （§6.3 的 ANSI 旁路），没有时是单段。
 *
 * @param {string} baseColor 没有 tone 时的基础色（宿主决定：正文 / 链接 accent / 按钮前景）
 */
export function computeText(widget, data, scope, baseColor = TEXT_PRIMARY, baseBackground = null) {
  const spans = isPlainObject(widget) && Array.isArray(widget.spans) ? widget.spans : []
  return spans.map((span) => {
    // tone 可绑定（§6.3）；未设置 → 宿主缺省色，非法 → muted（§5.4）。
    const tone = resolveTone(isPlainObject(span) ? span.tone : undefined, data, scope)
    const color = tone === null ? baseColor : toneColor(tone)
    // background 可绑定（§6.3 / §12）；未设置 → 继承基础背景，非法/缺失 → 透明。
    const background = isPlainObject(span) && Object.prototype.hasOwnProperty.call(span, 'background')
      ? resolveBackground(span.background, data, scope)
      : baseBackground
    if (isPlainObject(span) && typeof span.$bind === 'string' && span.$bind.length > 0) {
      const resolved = resolveSlot({ $bind: span.$bind }, data, scope)
      if (!resolved.ok) {
        return {
          text: '—',
          color,
          background,
          missing: true,
          runs: [{ text: '—', color, background }],
        }
      }
      return spanOf(resolved.value, color, data, scope, background)
    }
    return spanOf(
      isPlainObject(span) && typeof span.text === 'string' ? span.text : '',
      color,
      data,
      scope,
      background,
    )
  })
}

/**
 * 求值一个「内容字段」（link.text / button.label / list 元素属性值）。
 *
 * 内容字段可以是：字面量文本 / 绑定 / Text 对象（§6.5 / §6.6）。
 * 绑定的值本身是 Text 对象时同样展开（list 的 data 侧靠这条生效，§6.9）。
 *
 * 返回 { ok, runs }：绑定缺失 → ok=false（调用方按占位态渲染 —）。
 *
 * @param {string} baseColor 宿主的缺省色（Text 对象里没写 tone 的片段用它）
 */
export function resolveContent(field, data, scope, baseColor = TEXT_PRIMARY, baseBackground = null) {
  const resolved = resolveSlot(field, data, scope)
  if (!resolved.ok) return { ok: false, runs: [] }
  return { ok: true, runs: spanOf(resolved.value, baseColor, data, scope, baseBackground).runs }
}

// ── link / button 的动作（§6.7 / §9）───────────────────────────

/** URL scheme 白名单（前端再校验一次，§11.1）。 */
export function isAllowedUrl(url) {
  if (typeof url !== 'string' || !url.trim()) return false
  let parsed
  try {
    parsed = new URL(url.trim())
  } catch {
    return false
  }
  return ALLOWED_SCHEMES.includes(parsed.protocol.toLowerCase())
}

/**
 * Link Object → 动作；未知 kind / 缺字段 / 非法 URL → null（渲染为不可点击，保留外观）。
 *
 * `command` 支持绑定（§6.7）：绑定按 §5.5 求值（子项模板内先查当前元素属性）。
 * `url` **只接受字面量**：绑定对象不是字面量 → null。
 */
export function computeLinkAction(link, data, scope) {
  if (!isPlainObject(link)) return null
  if (link.kind === 'command') {
    const resolved = resolveSlot(link.command, data, scope)
    if (!resolved.ok) return null
    const command = typeof resolved.value === 'string' ? resolved.value : ''
    if (!command) return null
    return { kind: 'command', command }
  }
  if (link.kind === 'url') {
    const url = typeof link.url === 'string' ? link.url : ''
    if (!isAllowedUrl(url)) return null
    return { kind: 'url', url }
  }
  return null
}

// ── widget 列表（§6 / §12.7）───────────────────────────────────

/**
 * spacer 的宽度（§6.10）：单位是标准字符宽，允许小数。
 *
 * 字面量或绑定都必须是非负有限数；缺失 / 非法 → 缺省 1；0 保留为 0（不占宽度）。
 */
function spacerWidth(width, data, scope) {
  const fallback = 1
  if (width === undefined || width === null) return fallback
  let value = width
  if (isBindObject(width)) {
    const resolved = resolveSlot(width, data, scope)
    if (!resolved.ok) return fallback
    value = resolved.value
  }
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : fallback
}

/**
 * 单个 widget → 视图模型（不含 list；list 由 buildStatusWidgets 展开）。
 *
 * scope：list 子项模板的元素属性（§5.5 的 Item Scope），顶层为 null。
 */
function buildWidget(widget, key, data, scope) {
  const type = widget.type
  if (type === 'text') {
    return {
      type,
      key,
      label: typeof widget.label === 'string' ? widget.label : '',
      spans: computeText(widget, data, scope),
    }
  }
  if (type === 'progress') {
    const label = typeof widget.label === 'string' ? widget.label : ''
    return {
      type,
      key,
      label,
      // 标签也是面板文本：同样过 ANSI 解析（§6.3 的 ANSI 旁路对所有文本生效）。
      labelRuns: parseAnsiRuns(label, UI_FG),
      ...computeProgress(widget, data, scope),
    }
  }
  if (type === 'link') {
    // link.text 可以是字面量 / 绑定 / Text 对象（§6.5）；缺省色是 accent（链接不像普通文本）。
    const content = resolveContent(widget.text, data, scope, TONE_COLORS.accent)
    // 绑定缺失 → 占位符（§12.6）；不可点击但保留外观。
    const runs = content.ok ? content.runs : [{ text: '—', color: TONE_COLORS.accent }]
    return {
      type,
      key,
      text: plainText(runs),
      runs,
      action: computeLinkAction(widget.link, data, scope),
    }
  }
  if (type === 'button') {
    // button.label 同 link.text（§6.6）；缺省色是按钮前景色。
    const content = resolveContent(widget.label, data, scope, UI_FG)
    const runs = content.ok ? content.runs : [{ text: '—', color: UI_FG }]
    return {
      type,
      key,
      text: plainText(runs),
      runs,
      action: computeLinkAction(widget.link, data, scope),
    }
  }
  if (type === 'spacer') {
    // 纯间隔：不着色、无交互（§6.10）。
    return { type, key, width: spacerWidth(widget.width, data, scope) }
  }
  // 未知 widget：占位标记，不能静默丢弃（§12.7）。
  const unknownType = typeof type === 'string' && type ? type : '未知'
  return { type: 'unknown', key, unknownType, title: `无法解析的组件：${unknownType}` }
}

/**
 * panel 容器 → 分栏视图模型（§6.13）。
 *
 * 每栏保留原始 layout（递归渲染由组件挂载新的子布局实例完成）；
 * width/minWidth 的单位都是标准字符列（ch），gap 也是标准字符宽。
 */
function buildPanel(widget, key, data, depth) {
  const direction = widget.direction === 'column' ? 'column' : 'row'
  const wrap = widget.wrap !== false
  const divider = widget.divider === true
  const gapRaw = Number(widget.gap)
  const gap = Number.isFinite(gapRaw) && gapRaw >= 0 ? gapRaw : 0
  const background = backgroundTokenColor(widget.background)
  const rawChildren = Array.isArray(widget.children) ? widget.children : []
  const panes = rawChildren.map((child, index) => {
    const raw = isPlainObject(child) ? child : {}
    const childKey = typeof raw.id === 'string' && raw.id ? raw.id : `${key}#p${index}`
    const width = raw.width
    let style
    if (typeof width === 'number' && Number.isFinite(width) && width > 0) {
      style = { flex: `0 0 ${width}ch`, width: `${width}ch` }
    } else {
      const flex = isPlainObject(width) && typeof width.flex === 'number' && Number.isFinite(width.flex) && width.flex > 0
        ? width.flex
        : 1
      style = { flex: `${flex} 1 0%` }
    }
    const minWidthRaw = Number(raw.minWidth)
    if (Number.isFinite(minWidthRaw) && minWidthRaw > 0) {
      style.minWidth = `${minWidthRaw}ch`
    }
    return {
      key: childKey,
      layout: Array.isArray(raw.layout) ? raw.layout : [],
      style,
    }
  })
  return {
    type: 'panel',
    key,
    direction,
    wrap,
    divider,
    gap,
    background,
    panes,
  }
}

/**
 * list widget → 展开后的视图模型数组（§6.9）。
 *
 * items 绑定的值不是数组 / 绑定缺失 → 占位态（渲染 —，不展开子项，§12.6）。
 * 空数组 → 零项（不占空间）。
 */
function buildList(widget, key, data) {
  const resolved = resolveSlot(widget.items, data)
  if (!resolved.ok || !Array.isArray(resolved.value)) {
    return [{ type: 'placeholder', key, text: '—' }]
  }
  const template = Array.isArray(widget.item) ? widget.item : []
  const separator = typeof widget.separator === 'string' ? widget.separator : ''
  const out = []
  resolved.value.forEach((element, index) => {
    if (index > 0 && separator) {
      // 分隔符也是面板文本：同样过一遍 ANSI 解析（§6.3 的 ANSI 旁路对所有文本生效）。
      const runs = parseAnsiRuns(separator, UI_FG)
      out.push({ type: 'separator', key: `${key}#sep${index}`, text: plainText(runs), runs })
    }
    template.forEach((entry, tIndex) => {
      if (!isPlainObject(entry)) return
      const entryKey = typeof entry.id === 'string' && entry.id
        ? `${key}#${index}#${entry.id}`
        : `${key}#${index}#t${tIndex}`
      // 模板内禁止声明 col（§6.11）—— 子项模板不传 col。
      const model = buildWidget(entry, entryKey, data, element)
      if (model) out.push(model)
    })
  })
  return out
}

/**
 * layout → 视图模型数组（渲染顺序 = layout 顺序）。
 *
 * - break 产出零元素标记（§6.8），由 splitStatusRows 切成多行；
 * - list 在此就地展开成逐项的 widget（§6.9）——协议层仍是一维序列；
 * - panel 产出分栏容器模型（§6.13），子栏 layout 交给递归渲染；
 * - col 透传到视图模型（§6.11）：只有可见 widget 的当前布局作用域能声明，非法值当作没有。
 *
 * 未知 type 不静默丢弃：给出 unknown 模型，组件渲染 12px 虚线占位标记（§12.7）。
 *
 * @param {any[]} [layout]
 * @param {any} [data]
 * @param {number} [depth] 当前 panel 嵌套深度（根为 0）
 * @returns {any[]}
 */
export function buildStatusWidgets(layout, data, depth = 0) {
  const list = Array.isArray(layout) ? layout : []
  const out = []
  list.forEach((widget, index) => {
    if (!isPlainObject(widget)) return
    const key = typeof widget.id === 'string' && widget.id ? widget.id : `w${index}`
    const type = widget.type
    if (type === 'break') {
      out.push({ type: 'break', key })
      return
    }
    if (type === 'panel') {
      if (depth >= MAX_PANEL_DEPTH) {
        out.push({ type: 'unknown', key, unknownType: 'panel', title: '状态面板分栏嵌套过深' })
        return
      }
      out.push(buildPanel(widget, key, data, depth))
      return
    }
    if (type === 'list') {
      const models = buildList(widget, key, data)
      // list 自身的 col 落在它的第一个展开项上（§6.11）。
      if (models.length) models[0].col = normalizeCol(widget.col) ?? undefined
      out.push(...models)
      return
    }
    const model = buildWidget(widget, key, data, null)
    if (model) {
      model.col = COL_TYPES.has(type) ? normalizeCol(widget.col) ?? undefined : undefined
      out.push(model)
    }
  })
  return out
}

/**
 * 视图模型数组 → 行数组（§6.8 / §6.13）：break 之后的 widget 另起一行；
 * panel 是块级容器，前后相邻 widget 各起一行。
 *
 * 协议层不引入二维行对象，这里只是客户端的视图切分。
 *
 * @param {any[]} [widgets]
 * @returns {any[][]}
 */
export function splitStatusRows(widgets) {
  const list = Array.isArray(widgets) ? widgets : []
  const rows = [[]]
  let afterPanel = false
  for (const widget of list) {
    if (widget && widget.type === 'break') {
      rows.push([])
      afterPanel = false
      continue
    }
    if (widget && widget.type === 'panel') {
      if (rows[rows.length - 1].length) rows.push([])
      rows[rows.length - 1].push(widget)
      afterPanel = true
      continue
    }
    if (afterPanel) {
      rows.push([])
      afterPanel = false
    }
    rows[rows.length - 1].push(widget)
  }
  return rows
}
