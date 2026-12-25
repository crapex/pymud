// 2D 上下文的创建选项（S-A4）。
//
// **口径**（计划 §4 S-A4 / 规范 §9.1 R15）：
//   `getContext('2d', { alpha: false, desynchronized: true })`
//
//   · `alpha: false` —— 画布**不透明** → 浏览器省掉「画布 ↔ 页面背景」的合成
//     这一层。终端是一块实心板 → 这层合成是纯开销。
//   · `desynchronized: true` —— 允许低延迟路径**跳过合成器**直接送屏
//     （与 ghostty-webgpu 的 `presentation: 'immediate'` 同思路）。
//
// **期望值来源**：官方权威产物 —— Canvas 2D 上下文属性字典
// （`CanvasRenderingContext2DSettings`：`alpha` / `colorSpace` /
// `desynchronized` / `willReadFrequently`）。
//
// ⚠️ `desynchronized` 是**提示**不是保证（浏览器可以忽略）；计划 §9 的风险条目
//   已登记「若某些平台出现撕裂 → 回退为仅 `alpha:false`」。
//
// ⚠️ **本选项只给「可见画布」用** —— **离屏测量画布必须用缺省选项**
//   （见 `scratch.ts` 的注释：ink 测量要读 alpha 通道，且 desynchronized 画布的
//   `getImageData` 回读不可靠 → 实测 `tests/m2/ink-overflow.test.ts` 直接失败）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 可见画布的 2D 上下文创建选项。 */
export const CANVAS_2D_CONTEXT_OPTIONS: CanvasRenderingContext2DSettings = {
  alpha: false,
  desynchronized: true,
}

/**
 * 取一个 2D 上下文（带 {@link CANVAS_2D_CONTEXT_OPTIONS}）。
 *
 * ⚠️ **只给可见画布用** —— 离屏测量画布见 `scratch.ts`。
 *
 * @param canvas 目标画布
 * @throws 拿不到 2D 上下文时抛错（不静默降级 —— 终端没有 2D 上下文就没法画）
 */
export function get2dContext(canvas: HTMLCanvasElement): CanvasRenderingContext2D {
  const ctx = canvas.getContext('2d', CANVAS_2D_CONTEXT_OPTIONS)
  if (!ctx) throw new Error('拿不到 2D 上下文')
  return ctx
}
