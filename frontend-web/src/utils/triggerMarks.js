/** 归一化服务端下发的触发器快照，避免畸形事件影响终端渲染。 */
export function normalizeTriggered(raw) {
  if (!Array.isArray(raw)) return []
  return raw.flatMap((item) => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return []
    const id = typeof item.id === 'string' ? item.id : String(item.id)
    if (!id) return []
    return [{
      id,
      wildcards: Array.isArray(item.wildcards) ? item.wildcards.map((value) => value === null ? null : String(value)) : [],
      group: String(item.group ?? ''),
      patterns: String(item.patterns ?? ''),
    }]
  })
}

/** 把绝对缓冲区行号映射为视口内的标记坐标。 */
export function computeMarkLayout({ marks, term: _term, metrics }) {
  return marks.map((mark) => {
    const row = mark.line - metrics.viewportY
    return {
      ...mark,
      row,
      left: metrics.originX + (metrics.cols - 1) * metrics.cellW,
      top: metrics.originY + row * metrics.cellH,
      visible: row >= 0 && row < metrics.rows,
    }
  })
}

/**
 * 收起提示框的延时（毫秒）—— 与 v1 一致：指针扫过标记时不至于闪。
 *
 * **两个页面共用一份**（实时终端 / 回放页，D31）—— 同一份常量 → 同一份手感。
 */
export const TRIGGER_TIP_HIDE_DELAY_MS = 120

/** 实时触发器状态覆盖快照；没有实时记录时保留触发时的快照。 */
export function buildTooltipRows(triggered, liveInfo) {
  return triggered.map((item, index) => {
    const live = liveInfo?.[item.id]
    return {
      index,
      id: item.id,
      group: live && Object.prototype.hasOwnProperty.call(live, 'group') ? String(live.group ?? '') : item.group,
      patterns: live && Object.prototype.hasOwnProperty.call(live, 'patterns') ? String(live.patterns ?? '') : item.patterns,
      wildcards: item.wildcards.length ? item.wildcards.map((value) => value === null ? '（未匹配）' : value) : ['（无）'],
    }
  })
}
