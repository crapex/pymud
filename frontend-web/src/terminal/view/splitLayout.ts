// 分屏的**屏幕布局**（专文 §6.7「分隔线与比例」+ 渲染层规范 D-R12 / D-R13）。
//
// 专文 §6.7 冻结的口径：
//   > 比例配置项：**复用既有 `terminal.split_ratio`**（0–1，默认 0.5），语义为
//   > 「**上半屏（历史窗）占终端区域的比例**」。
//   > 拖动 → 立即生效；持久化写 `terminal.split_ratio`。
//   > 比例变化只改上半屏容器高度，**不重建 DOM**（避免清掉选区）。
//
// 「不重建 DOM」在新架构里更自然：比例变化只改**两个视口的矩形** →
// 渲染器按新矩形重画 → 视图状态（选区、滚动位置）一个都不丢。
//
// ── D-R12 / D-R13 的修订（用户 2026-12-23 裁定）────────────────────────
//   · **按行切分**（不再是按像素比例）：`terminal.split_ratio` 的语义从「像素
//     比例」变为「**分隔线带中心在网格中的位置比例**」（生效行数 =
//     round(ratio × G − 0.5)）→ 拖动天然**吸附到行边界**；
//     ⚠️ **那个 −0.5 不能省**：分隔线自己占一整行 → 带的中心才是「比例 × G」
//     那一行 → 少算半行 → 偏差随行数奇偶跳变（改字号 / 行高就跳）；
//   · **分隔线占网格中的一整行**（1px 线画在**该行的垂直中央**，上下各半行
//     留白 → 两半对称）：上半屏 = 第 `0…d−1` 行，下半屏 = 第 `d+1…G−1` 行；
//   · **行坐标对齐**：上半屏第 i 行的 y = `i × cellHeight`、下半屏第 j 行的
//     y = `(d+1+j) × cellHeight` → **与连续模式逐行相同**（只差整块上下余量
//     偏移）→ 每一行的绘制高度仍在原来的行坐标处 ✓；
//   · 代价：上下两块合计**少 1 行**内容（分隔线吃掉一行）。
//
// ⚠️ **分隔线带的那一行必须有人铺底**（2026-12-23 人工验收）：
//   它既不在上半屏的矩形里、也不在下半屏的矩形里 → 渲染器若只铺「视口矩形」，
//   这一行就没人铺 → 可见画布用 `alpha: false`（不透明）→ 初始内容是**纯黑**
//   → 那一条是**黑带**（不是主题背景色）。见 `canvas2d/renderer.ts` 的
//   `paintCanvasBackground`。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 屏幕矩形（CSS 像素）。 */
export interface Rect {
  x: number
  y: number
  w: number
  h: number
}

/** 缺省比例（terminal.split_ratio 的缺省值）。 */
export const DEFAULT_SPLIT_RATIO = 0.5

/** 前端可配置范围（用户 2026-12-25 裁定：0.2–0.8，配置页步进 0.05）。 */
export const SPLIT_RATIO_MIN = 0.2
export const SPLIT_RATIO_MAX = 0.8

/** 无法按终端行数调整时的回退步进（与配置页提示一致）。 */
export const SPLIT_RATIO_STEP = 0.05

/**
 * 配置项 / 拖动用的比例归一化：非法值回落 0.5，越界夹到 [0.2, 0.8]。
 *
 * ⚠️ 与 {@link clampSplitRatio}（纯布局函数的 0–1 数学口径）分开：布局函数
 *   保持通用；配置面只开放 0.2–0.8，避免把任一半屏拖没。
 */
export function clampSplitRatioSetting(value: number): number {
  if (value === null || value === undefined || (value as unknown) === '') return DEFAULT_SPLIT_RATIO
  const n = Number(value)
  if (!Number.isFinite(n)) return DEFAULT_SPLIT_RATIO
  return Math.min(SPLIT_RATIO_MAX, Math.max(SPLIT_RATIO_MIN, n))
}

/**
 * 比例归一化：夹到 [0, 1]；非法值回落缺省 0.5。
 *
 * 非法值必须回落而不是「夹到边界」—— 0 或 1 会让上半屏或下半屏整个消失，
 * 那不是用户的选择，是配置坏了。
 */
export function clampSplitRatio(value: number): number {
  const n = Number(value)
  if (!Number.isFinite(n)) return DEFAULT_SPLIT_RATIO
  if (n < 0) return 0
  if (n > 1) return 1
  return n
}

/**
 * 分屏比例的**键盘单步调整**（行优先；无法按行时退回 0.05 值步进）。
 *
 * @param rows      当前终端网格总行数（含分隔线占的那一行）
 * @param ratio     当前上半屏比例
 * @param direction `> 0` 增大上半屏占比（多一行）；`< 0` 减小（少一行）
 * @returns 新比例（[0.2, 0.8] 内）；已到边界 / 无可见变化时返回 `null`
 */
export function nextSplitRatio(rows: number, ratio: number, direction: number): number | null {
  const dir = Number(direction) > 0 ? 1 : Number(direction) < 0 ? -1 : 0
  if (!dir) return null
  const current = clampSplitRatioSetting(ratio)
  const total = Number(rows)
  // 行数不足（上下各至少 1 行 + 分隔线 1 行）或几何未知 → 退回值步进
  if (!Number.isFinite(total) || total <= 3) {
    const stepped = clampSplitRatioSetting(
      Math.round((current + dir * SPLIT_RATIO_STEP) * 100) / 100,
    )
    return stepped === current ? null : stepped
  }
  const rowCount = Math.floor(total)
  const currentCapacity = splitRows(rowCount, current).capacity
  const target = currentCapacity + dir
  const minCapacity = splitRows(rowCount, SPLIT_RATIO_MIN).capacity
  const maxCapacity = splitRows(rowCount, SPLIT_RATIO_MAX).capacity
  if (target < minCapacity || target > maxCapacity) return null

  const clampRatio = (value: number) =>
    Math.min(SPLIT_RATIO_MAX, Math.max(SPLIT_RATIO_MIN, value))
  const cleanRatio = (value: number) => Math.round(value * 1e6) / 1e6
  const fits = (candidate: number) => splitRows(rowCount, candidate).capacity === target

  // splitRows：capacity = round(ratio × rows − 0.5) → 目标容量对应区间
  // [target / rows, (target + 1) / rows)。取区间中点通常一次命中；
  // 边界夹紧时再试区间端点（0.2 / 0.8）。
  const candidates = [
    (target + 0.5) / rowCount,
    target / rowCount,
    (target + 1) / rowCount - 1e-6,
  ]
  for (const raw of candidates) {
    const candidate = cleanRatio(clampRatio(raw))
    if (fits(candidate)) return candidate
  }

  // 兜底：容量对比例单调不减 → 二分找达到目标容量的最小比例
  let lo = SPLIT_RATIO_MIN
  let hi = SPLIT_RATIO_MAX
  if (splitRows(rowCount, lo).capacity > target || splitRows(rowCount, hi).capacity < target) {
    return null
  }
  for (let i = 0; i < 50; i += 1) {
    const mid = (lo + hi) / 2
    if (splitRows(rowCount, mid).capacity >= target) hi = mid
    else lo = mid
  }
  const found = cleanRatio(hi)
  if (fits(found)) return found
  const nudged = cleanRatio(Math.min(SPLIT_RATIO_MAX, hi + 1e-6))
  return fits(nudged) ? nudged : null
}

/**
 * 分屏上半屏的 **PageUp / PageDown 翻页步长**：可见行数 − 1。
 *
 * 少走 1 行是一行**重叠**：新窗口会保留原屏的最后/最前一行，便于连续阅读
 * （容量极小 / 非法时至少 1 行）。
 *
 * @param capacity 上半屏可见行数（`splitLayout().capacity`）
 * @returns 翻页行数（≥ 1）
 */
export function splitPageRows(capacity: number): number {
  const raw = Number(capacity)
  const rows = Number.isFinite(raw) ? Math.floor(raw) : 0
  return Math.max(1, rows - 1)
}

/** 分屏的**按行**切分结果（D-R12 / D-R13）。 */
export interface SplitRows {
  /** 上半屏的行数（= 第 `0…capacity−1` 行）。 */
  capacity: number
  /** 下半屏的行数（= 第 `capacity+1…rows−1` 行）。 */
  bottomCapacity: number
  /** 分隔线占的行号（0 起）—— 它**吃掉一整行**。 */
  dividerRow: number
}

/**
 * 按**行**切分上下两块（D-R12）。
 *
 * · 上半屏行数 = `round(ratio × rows − 0.5)`（**行数比例**，不再是像素比例）；
 * · **分隔线占一整行** → `capacity + bottomCapacity === rows − 1`；
 * · 两边至少各留 1 行（否则一块整个消失）。
 *
 * ⚠️ **为什么是 `ratio × rows − 0.5`**（2026-12-23 人工验收后修订）：
 *   分隔线**自己占一整行** → 分隔线**带的中心**落在第 `capacity + 0.5` 行。
 *   要让带的中心对齐到「比例 × 行数」那一行，就必须 `capacity + 0.5 = ratio × rows`
 *   → `capacity = ratio × rows − 0.5`。
 *
 *   写成 `round(ratio × rows)`（**旧口径**）会**多算半行** → 偏差 = 0.5 行
 *   （行数为偶）/ **1.0 行**（行数为奇）→ 而且**偏差随行数的奇偶跳变**
 *   → 改字号 / 改行高（会改行数）→ **分隔线跳半行** → 用户看到的
 *   「调整过参数之后分隔线又不在中间」。
 *
 *   修订后：行数为**奇** → 上下**完全对称**（如 21 → 上 10 / 下 10，
 *   带中心 = 10.5 = 21/2）；行数为**偶** → 偏差 ≤ 0.5 行
 *   （整行的带在偶数行里**不可能**精确居中 —— 这是下限，不是缺陷）。
 *
 * @param rows  网格的行数（G）
 * @param ratio 上半屏占的比例（0–1；非法值先过 {@link clampSplitRatio}）
 */
export function splitRows(rows: number, ratio: number): SplitRows {
  const total = Math.max(0, Math.floor(Number(rows) || 0))
  if (total < 3) {
    // 行数不够分（没有余量可切）→ 上半屏 1 行、下半屏剩下（分隔线仍占 1 行）
    const capacity = Math.max(0, Math.min(1, total - 1))
    return {
      capacity,
      bottomCapacity: Math.max(0, total - capacity - 1),
      dividerRow: capacity,
    }
  }
  const r = clampSplitRatio(ratio)
  // ⚠️ `− 0.5`：分隔线自己占一整行 → 它的**中心**才是「比例 × 行数」那一行
  const capacity = Math.min(total - 2, Math.max(1, Math.round(r * total - 0.5)))
  return {
    capacity,
    bottomCapacity: total - capacity - 1,
    dividerRow: capacity,
  }
}

/** 分屏的**按行**布局（画布坐标）。 */
export interface SplitLayout {
  /** 上半屏矩形（画布坐标）。 */
  top: Rect
  /** 下半屏矩形（画布坐标）。 */
  bottom: Rect
  /** 分隔线**带**的上沿（画布坐标；带高 = 一格）。 */
  dividerTop: number
  /** 分隔线 1px 线的 y（带的垂直中央）。 */
  dividerLineY: number
  /** 上半屏行数。 */
  capacity: number
  /** 下半屏行数。 */
  bottomCapacity: number
}

/** {@link splitLayout} 的入参。 */
export interface SplitLayoutOptions {
  /** 网格宽（CSS 像素）—— 两个视口同宽。 */
  width: number
  /** 格高（CSS 像素）。 */
  cellHeight: number
  /** 网格的行数（G）。 */
  rows: number
  /** 上半屏占的比例（0–1）。 */
  ratio: number
  /** 整块网格的纵向偏移（余量分摊的 topOffset，CSS 像素）。 */
  topOffset?: number
  /** 整块网格的横向原点（左右 padding 后的左边距，CSS 像素；缺省 0）。 */
  originX?: number
}

/**
 * 分屏的**按行**布局（D-R12 / D-R13）。
 *
 * **行坐标对齐**（关键）：
 *   · 上半屏第 i 行 → y = `topOffset + i × cellHeight`；
 *   · 分隔线带 → 第 `capacity` 行（高 = 一格），线在带的中央；
 *   · 下半屏第 j 行 → y = `topOffset + (capacity + 1 + j) × cellHeight`。
 *
 * ⇒ 每一行的绘制高度仍在原来的行坐标处（与连续模式逐行相同）✓
 */
export function splitLayout(options: SplitLayoutOptions): SplitLayout {
  const width = Math.max(0, Math.floor(Number(options.width) || 0))
  const cellHeight = Math.max(1, Number(options.cellHeight) || 1)
  const originX = Math.max(0, Number(options.originX) || 0)
  const topOffset = Math.max(0, Number(options.topOffset) || 0)
  const { capacity, bottomCapacity, dividerRow } = splitRows(options.rows, options.ratio)
  const dividerTop = topOffset + dividerRow * cellHeight
  return {
    top: { x: originX, y: topOffset, w: width, h: capacity * cellHeight },
    bottom: {
      x: originX,
      y: topOffset + (dividerRow + 1) * cellHeight,
      w: width,
      h: bottomCapacity * cellHeight,
    },
    dividerTop,
    dividerLineY: dividerTop + cellHeight / 2,
    capacity,
    bottomCapacity,
  }
}

/**
 * 指针位置 → 新的比例（拖动分隔线用）。
 *
 * 分隔线落在 `比例 × 高度` 处 → 拖到 `pointerY` 就是新比例。
 *
 * ⚠️ D-R12：比例的语义已是「**行数比例**」→ 拖动**吸附到行边界**
 *   （生效行数 = round(ratio × G)）✓。
 *
 * @param pointerY 指针的纵坐标（相对终端区域顶边）
 * @param height   终端区域高（像素）
 */
export function ratioFromPointer(pointerY: number, height: number): number {
  const h = Number(height)
  if (!Number.isFinite(h) || h <= 0) return DEFAULT_SPLIT_RATIO
  const y = Number(pointerY)
  if (!Number.isFinite(y)) return DEFAULT_SPLIT_RATIO
  return clampSplitRatio(y / h)
}
