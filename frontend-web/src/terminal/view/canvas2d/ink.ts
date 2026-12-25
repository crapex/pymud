// 字形 ink 包围盒的测量工具。
//
// 为什么用 ink 而不是 advance（§7.2.4(6.1.2)）：
//   advance 是「排版占多宽」，ink 是「笔画实际画到哪」。两者不是一回事 ——
//   判「会不会压到邻格」要看 ink，看「占几格」才看 advance。
//
// 测量法（沿用历史渲染原型验证过的做法）：
//   ① 在离屏 canvas 上把字符画在已知位置；
//   ② getImageData 取像素，扫 alpha > 阈值的像素求左右边界；
//   ③ ink 中心 = (minX + maxX) / 2。
//
// 本模块在**浏览器里**跑（需要真实的 canvas 与真实字体），属终端内核，
// 不 import Vue。

/** 一个字形的 ink 包围盒。 */
export interface InkBox {
  /** ink 左边界（像素，相对绘制原点）。 */
  minX: number
  /** ink 右边界（像素，相对绘制原点）。 */
  maxX: number
  /** ink 宽度（像素）。 */
  width: number
  /** ink 中心（像素，相对绘制原点）。 */
  centerX: number
  /** ink 宽度折合多少格。 */
  cells: number
  /** 该字符的 advance（像素）。 */
  advance: number
  /** 量这个字形时的格宽（像素）。 */
  cellWidth: number
  /** 没有任何笔画（空字形）时为 true。 */
  empty: boolean
}

/** alpha 阈值：低于它算作背景。 */
const ALPHA_THRESHOLD = 40

/**
 * 量出「一个 ASCII 宽」是多少像素 —— 即格宽。
 *
 * 用 'M' 量：等宽字体的 ASCII 前进宽度一致。
 */
export function measureCellWidth(ctx: CanvasRenderingContext2D): number {
  return ctx.measureText('M').width
}

/**
 * 量出某个字形的 ink 包围盒。
 *
 * @param ctx      已设置好 font 的 2D 上下文
 * @param ch       要测的字符
 * @param cellWidth 格宽（像素），用来把 ink 折合成格
 * @param pad      画布四周留白（像素），避免笔画被裁
 */
export function measureInk(
  ctx: CanvasRenderingContext2D,
  ch: string,
  cellWidth: number,
  pad = 8,
): InkBox {
  const advance = ctx.measureText(ch).width
  const fontSize = parseFloat(ctx.font) || 16
  const width = Math.ceil(advance + pad * 2)
  const height = Math.ceil(fontSize * 2 + pad * 2)

  const canvas = ctx.canvas
  const previousWidth = canvas.width
  const previousHeight = canvas.height
  // ⚠️ **改画布尺寸会重置整个 2D 状态**（font / fillStyle / textBaseline 全部
  // 回到默认值）—— 不把 font 存回来再设回去，量到的就是系统默认字体，
  // ink 会小得离谱（实测 `─` / `█` 的 ink 只有 0.35 格）。
  const previousFont = ctx.font
  canvas.width = width
  canvas.height = height
  ctx.font = previousFont

  ctx.clearRect(0, 0, width, height)
  ctx.textBaseline = 'alphabetic'
  ctx.textAlign = 'start'
  ctx.fillStyle = '#fff'
  const baseline = fontSize + pad
  ctx.fillText(ch, pad, baseline)

  const data = ctx.getImageData(0, 0, width, height).data
  let minX = Infinity
  let maxX = -Infinity
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      if (data[(y * width + x) * 4 + 3] > ALPHA_THRESHOLD) {
        if (x < minX) minX = x
        if (x > maxX) maxX = x
      }
    }
  }

  // 还原画布尺寸同样会重置状态 → font 也要还原
  canvas.width = previousWidth
  canvas.height = previousHeight
  ctx.font = previousFont

  if (maxX < 0) {
    return {
      minX: 0,
      maxX: -1,
      width: 0,
      centerX: 0,
      cells: 0,
      advance,
      cellWidth,
      empty: true,
    }
  }
  const inkWidth = maxX - minX + 1
  return {
    minX: minX - pad,
    maxX: maxX - pad,
    width: inkWidth,
    centerX: (minX + maxX) / 2 - pad,
    cells: inkWidth / cellWidth,
    advance,
    cellWidth,
    empty: false,
  }
}

/**
 * 自建离屏画布量一个字形（不打扰调用方的画布状态）。
 *
 * @param fontFamily 字体族（含 fallback 栈）
 * @param fontSize   字号（像素）
 * @param ch         要测的字符
 */
export function measureGlyph(
  fontFamily: string,
  fontSize: number,
  ch: string,
): InkBox {
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('拿不到 2D 上下文')
  ctx.font = `${fontSize}px ${fontFamily}`
  const cellWidth = measureCellWidth(ctx)
  return measureInk(ctx, ch, cellWidth)
}
