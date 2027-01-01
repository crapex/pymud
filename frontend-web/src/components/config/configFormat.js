// 配置文件格式转换的纯函数工具。
//
// 目标文件名固定只有两个：yaml → pymud.yaml，json → pymud.cfg
// （后端 schema.meta.formats 为准；缺省时用同一份兜底常量）。
// 源文件可以是 pymud.yaml / pymud.yml / pymud.cfg / pymud.json，但转换产物
// 永远落到规范目标文件名。

export const DEFAULT_FORMAT_FILENAMES = { yaml: 'pymud.yaml', json: 'pymud.cfg' }

const FORMAT_LABELS = { yaml: 'YAML', json: 'JSON' }

/** 可转换的目标格式列表：`[{ format, filename, label }]`。 */
export function formatTargets(meta) {
  const formats =
    meta && meta.formats && typeof meta.formats === 'object' && !Array.isArray(meta.formats)
      ? meta.formats
      : DEFAULT_FORMAT_FILENAMES
  return Object.entries(formats).map(([format, filename]) => ({
    format,
    filename: String(filename),
    label: FORMAT_LABELS[format] || String(format).toUpperCase(),
  }))
}

/** 默认目标格式 = 当前格式的另一种（yaml ↔ json）。 */
export function defaultTargetFormat(meta) {
  const current = meta && meta.write_format === 'json' ? 'json' : 'yaml'
  return current === 'yaml' ? 'json' : 'yaml'
}

/**
 * 当前配置文件是否已经是某个目标的**规范文件名**。
 *
 * 同格式但仍是旧别名（如 pymud.yml / pymud.json）时返回 false——
 * 仍允许转换到规范文件名，把旧别名收敛掉。
 */
export function isCurrentTarget(meta, format) {
  const target = formatTargets(meta).find((item) => item.format === format)
  const writePath = meta && meta.write_path ? String(meta.write_path).replace(/\\/g, '/') : ''
  if (!target || !writePath) return false
  return writePath === target.filename || writePath.endsWith(`/${target.filename}`)
}
