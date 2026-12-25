// 回放源（Replay）—— 回放行 → **引擎输入** + **客户端行映射**。
//
// **为什么要有这一层**（M6 / 专文 §7.6）：
//
//   回放页的内容全部来自 REST（`/events` 的 item），不走实时会话那条路 ——
//   但**渲染口径必须与实时终端完全一致**，否则「同一段日志，回放里对不齐、
//   实时里对得齐」→ 跨端观感断裂。三条口径的分工：
//
//   | 环节 | 谁负责 | 说明 |
//   |---|---|---|
//   | 宽度 | **替换层**（`width/replace.ts`） | 写入引擎前 1:1 码位替换；本模块不碰 |
//   | 折行 / 物理行 | **行来源层**（`source/rowsource.ts`） | 按引擎口径量宽、折行；本模块复用 |
//   | 行号 ↔ 记录的对应 | **本模块** | 每条记录占的**客户端行区间** |
//
// **本模块不引 xterm、不自建宽度表、不推进行号** —— 行号一律由行来源层算
// （`createMessageListSource`），与实时终端的分屏上半屏**同一条路径**。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import { createMessageListSource, type MessageListSource } from './messageList.ts'
import type { LayoutOptions } from './rowsource.ts'

/** 回放源。 */
export interface ReplaySource {
  /**
   * 写进引擎的文本（**逐字节原样** = 全部记录原样拼接）。
   *
   * ⚠️ **不要在这里做宽度替换** —— 替换由调用方在写入前完成（1:1 码位替换，
   *   专文 §7.2.4(3)）；这里只负责「拼起来」。
   */
  text: string
  /**
   * 消息级行来源：**物理行** + **每条记录占的行区间**（客户端行号）。
   *
   * ⚠️ 与引擎的行号空间**逐行相等**（同一条折行口径）→ 记录 ↔ 引擎行可直接换算。
   */
  source: MessageListSource
  /** 记录条数（= 写入引擎的「消息」条数）。 */
  recordCount: number
}

/**
 * 造一个回放源。
 *
 * @param lines 回放记录（每条 = 一行文本；末尾的行结束符按引擎口径处理）
 * @param options 排版参数（列数 / 宽度裁决 / 制表位）—— 宽度裁决由调用方
 *                注入**引擎口径**（`host.widthOf`）
 */
export function createReplaySource(lines: string[], options: LayoutOptions): ReplaySource {
  const list = Array.isArray(lines) ? lines : []
  return {
    text: list.join(''),
    source: createMessageListSource(list, options),
    recordCount: list.length,
  }
}
