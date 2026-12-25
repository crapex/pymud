// 离屏画布上下文（只用来量，不参与显示）。
//
// 为什么要单独一个模块：渲染层有**两处**需要离屏量 ——
//   · `canvas2d/cell.ts` 的四象限裁决（量字形宽度）；
//   · `canvas2d/geometry.ts` 的格宽测量（量 'M' 的 advance）。
// 两处必须用**同一个**上下文（同一个字体环境），否则量出来的数不一致 →
// 「测量的格宽」与「绘制的格宽」脱钩 → 列间距对不上。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

let scratchCanvas: HTMLCanvasElement | null = null
let scratchCtx: CanvasRenderingContext2D | null = null

/** 取离屏 2D 上下文（懒创建，全局复用）。 */
export function getScratchContext(): CanvasRenderingContext2D {
  if (!scratchCtx) {
    scratchCanvas = document.createElement('canvas')
    // ⚠️ **这里必须用缺省选项**（不给 `alpha` / `desynchronized`）——
    //   与可见画布**故意不同**：
    //   ① `alpha: false` → 画布没有 alpha 通道 → `getImageData` 读回的 alpha
    //      **恒为 255** → ink 测量（`measureInk` 按 alpha 阈值找笔画）会把
    //      **整块画布**当成 ink；
    //   ② `desynchronized: true` → 低延迟画布的 `getImageData` **回读不可靠**
    //      （实测 `tests/m2/ink-overflow.test.ts` 的两条用例直接失败）。
    //   实测结论（2026-12-23）：离屏测量画布**只能**用缺省选项。
    //   （离屏画布从不送屏 → 也不需要 `desynchronized` 的低延迟收益。）
    const ctx = scratchCanvas.getContext('2d')
    if (!ctx) throw new Error('拿不到 2D 上下文')
    scratchCtx = ctx
  }
  return scratchCtx
}
