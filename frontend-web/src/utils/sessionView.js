// session_view 的 kind → 渲染函数 注册表（协议 docs/design/architecture.md §4.5.1 前端分派链）。
// 后端只推语义数据，排版一律在前端按本地终端列数做。
// 新增 kind：在 sessionViewRenderers 加一条注册项即可，classifyEvent 不用改。
import { renderHelpTopicSegments, renderHelpTopicDetail } from './helpLayout.js'
import { renderObjList, renderVarList } from './varLayout.js'
import { renderTriggerTest } from './triggerTestLayout.js'
import { renderMemoryReport } from './memoryLayout.js'

/**
 * kind → 渲染函数。签名 ``(view, opts) => { text, segments }``：
 * - text：待上屏的完整文本（可含 \n 与 ANSI）
 * - segments：段列表；非空时 classifyEvent 走段感知矫正并按段上屏（链接语义），
 *   null 时走 lineCorrection 纯文本路径
 */
export const sessionViewRenderers = {
  // #help 无参数：主题列表（带命令型链接时交出 segments）
  help: (view, opts) => {
    const { segments, hasLink } = renderHelpTopicSegments(view.topics, opts.cols)
    return {
      text: segments.map((s) => s.text).join(''),
      // 只有含链接才交 segments：保持 toLineRecords 返回形状与改造前一致
      segments: hasLink ? segments : null,
    }
  },
  // #help <topic>：主题详情。本轮 docstring 没有链接语义 → 纯文本。
  help_topic: (view, opts) => ({
    text: renderHelpTopicDetail(view.title, view.docstring, opts.cols),
    segments: null,
  }),
  // #ali / #tri 等对象列表：空行 + 居中标题 + repr 逐行 + 底线。
  obj_list: (view, opts) => ({
    text: renderObjList(view, opts.cols),
    segments: null,
  }),
  // #var / #global 变量列表：列槽 / 展开排版全在前端按本地列数算。
  var_list: (view, opts) => ({
    text: renderVarList(view, opts.cols),
    segments: null,
  }),
  // 触发器测试报告：后端推命中明细，前端按本地列数排版（无链接语义 → 纯文本）。
  trigger_test: (view, opts) => ({
    text: renderTriggerTest(view, opts.cols),
    segments: null,
  }),
  // #mem 内存监控报告：后端推语义数据（subcommand + 统计项），前端按本地列数排版。
  memory_report: (view, opts) => ({
    text: renderMemoryReport(view, opts.cols),
    segments: null,
  }),
}

/** 查表渲染；未知 kind / 畸形载荷返回 null（静默忽略，不抛、不打进终端）。 */
export function renderSessionView(view, opts = {}) {
  const kind = view && typeof view === 'object' ? view.kind : null
  // 用 hasOwn 而不是直接取值：避免 kind 撞上 Object.prototype 上的方法名。
  if (typeof kind !== 'string' || !Object.prototype.hasOwnProperty.call(sessionViewRenderers, kind)) {
    return null
  }
  return sessionViewRenderers[kind](view, opts)
}
