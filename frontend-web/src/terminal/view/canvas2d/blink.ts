// 闪烁（SGR 5/6）的**相位**与**视觉形态**（M5 S5.1）。
//
// **为什么要有这个模块**（而不是把逻辑塞进 renderer.ts）：
//   渲染器负责「画」，本模块负责「**闪什么颜色 / 亮不亮 / 多长时间切一次**」
//   —— 这三条是**纯逻辑**，可独立单测（渲染器那一侧要 canvas，happy-dom 没有）。
//
// **周期 530ms 的出处**：Ghostty 官方 Web 参考实现 `coder/ghostty-web` 的
// `lib/renderer.ts` —— `const BLINK_MS = 530`（跨端专文 §6.6 引用的就是这个出处）。
// **这是跨端常量** → 各端必须一致 → 写死在这里并由钉子测试守住。
//
// **三种视觉形态**（用户 2026-12-23 裁定：做成配置项，缺省 A）：
//   · `inverse`    —— **前景/背景互换**（缺省；纯终端版可用 `reverse` 精确复刻，
//     是唯一能让各端表现完全一致的形态）；
//   · `hidden`     —— 文字消失 / 出现（标准 ANSI 观感）；
//   · `background` —— 只闪底色（字不变，底色变主题背景色）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 闪烁的视觉形态（与后端配置项 `terminal.blink_mode` 的取值一一对应）。 */
export type BlinkMode = 'inverse' | 'hidden' | 'background'

/** 闪烁周期（毫秒）—— 跨端常量。 */
export const BLINK_PERIOD_MS = 530

/** 相位：`on` = 亮相位，`off` = 暗相位。 */
export type BlinkPhase = 'on' | 'off'

/** 一个相位下的呈现。 */
export interface BlinkAppearance {
  /** 文字颜色（`hidden` 形态的暗相位下不画字，这个值无意义）。 */
  fg: string
  /** 背景颜色。 */
  bg: string
  /** 是否画字。 */
  visible: boolean
}

/**
 * 算某个相位下的呈现。
 *
 * @param mode             视觉形态
 * @param phase            当前相位
 * @param normal           **亮相位**的 fg / bg（由调色板按 cell 样式解析而来）
 * @param themeBackground  主题背景色（`background` 形态的暗相位用它）
 */
export function blinkAppearance(
  mode: BlinkMode,
  phase: BlinkPhase,
  normal: { fg: string; bg: string },
  themeBackground: string,
): BlinkAppearance {
  if (phase === 'on') return { fg: normal.fg, bg: normal.bg, visible: true }
  switch (mode) {
    case 'hidden':
      // 文字消失 → 只剩背景（背景**不变**）
      return { fg: normal.fg, bg: normal.bg, visible: false }
    case 'background':
      // 字不变 → 底色变主题背景色（「明暗交替」= 灭掉一次底色）
      return { fg: normal.fg, bg: themeBackground, visible: true }
    case 'inverse':
    default:
      // 前景/背景互换（⚠️ 与 ANSI 的 `inverse` 属性位语义一致）
      return { fg: normal.bg, bg: normal.fg, visible: true }
  }
}

/** 相位计时器。 */
export interface BlinkClock {
  /** 启动（已在跑则空转）。 */
  start(): void
  /** 停掉。 */
  stop(): void
  /** 是否在跑。 */
  readonly running: boolean
}

/**
 * 造一个相位计时器（固定周期）。
 *
 * ⚠️ **只推进相位，不负责重画** —— 重画由渲染器做（它才知道要重画哪些 cell）。
 *   画布上「有闪烁 cell」时启动，「没有」时停掉 → 没有闪烁的画面不做无谓重画。
 *
 * @param periodMs 周期（毫秒）
 * @param onTick   每个周期触发一次
 */
export function createBlinkClock(periodMs: number, onTick: () => void): BlinkClock {
  let timer: ReturnType<typeof setInterval> | null = null
  return {
    start(): void {
      if (timer !== null) return
      timer = setInterval(onTick, periodMs)
    },
    stop(): void {
      if (timer === null) return
      clearInterval(timer)
      timer = null
    },
    get running(): boolean {
      return timer !== null
    },
  }
}
