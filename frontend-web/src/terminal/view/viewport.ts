// 视口控制器 —— **native viewport** 的客户端侧（专文 §5.4 / §5.5 / §6.1）。
//
// 新口径只有一条：**客户端不干预**。
//
// 旧前端（0.22.x / xterm.js 时代）每次写完都强制贴底 + 一堆 hold / 重建补丁 ——
// 用户上翻看历史时，新数据一来就被强行拽回底部。
// 换 libghostty-vt 后，引擎自带 **native viewport**：贴底时新数据把视口顶下去
// （跟随），上翻后新数据进来视口不动 —— 这正是我们要的行为，而且是引擎干的，
// 客户端**什么都不用做**。
//
// 所以本控制器的 `notifyData()` **刻意是空的**：它存在的意义是把「收到新数据」
// 这个事件显式化，让「客户端不干预」这条约定有地方可断言（而不是靠「没写那段
// 代码」这种口头保证）。
//
// 方法名刻意**不叫**旧补丁层那些名字（专文 §2.3 的清单）：新内核里的方法名要是
// 跟旧补丁函数重名，M3/S3.3 的「源码里一个都不剩」结构断言就分不清是补丁层还在
// 还是新 API 在用同一个词 —— 名字错开，断言才立得住。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { TerminalEngine } from '../core/engine.ts'

/** 视口控制器。 */
export interface ViewportController {
  /**
   * 相对滚动（delta < 0 上翻，> 0 下翻；单位是**显示行**）。
   *
   * 只在**用户主动滚动**时调用。
   */
  scrollBy(delta: number): void
  /**
   * 跳到可滚动区的**绝对行**（M5 S5.6 的搜索跳转用）。
   *
   * ⚠️ 与滚动条的 `offset` 同一行号空间（官方 terminal.h 的语义）。
   */
  scrollToRow(row: number): void
  /** 跳到顶部（scrollback 的第一行）。 */
  jumpToTop(): void
  /** 跳到底部（最新内容）。 */
  jumpToBottom(): void
  /**
   * 收到新数据。
   *
   * **刻意什么都不做** —— 跟随与否由引擎的 native viewport 决定。
   * 旧补丁层在这里强制贴底，那会把用户上翻的位置拽回底部。
   */
  notifyData(): void
}

/**
 * 造一个视口控制器。
 *
 * @param engine 引擎（只有原生视口的滚动能力被用到）
 */
export function createViewportController(engine: TerminalEngine): ViewportController {
  return {
    scrollBy(delta: number): void {
      engine.scrollViewport({ tag: 'DELTA', delta })
    },
    scrollToRow(row: number): void {
      engine.scrollViewport({ tag: 'ROW', row })
    },
    jumpToTop(): void {
      engine.scrollViewport({ tag: 'TOP' })
    },
    jumpToBottom(): void {
      engine.scrollViewport({ tag: 'BOTTOM' })
    },
    notifyData(): void {
      // 刻意留空：客户端不干预原生视口（专文 §5.4 / §5.5 / §6.1）。
    },
  }
}
