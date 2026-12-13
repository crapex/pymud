// 配置页的纯函数工具：树遍历 / 搜索 / 来源徽标 / 分组。
//
// 这些是页面的「大脑」，与渲染解耦——渲染组件只负责把节点画出来，
// 过滤、定位、计数都在这里做，便于单测覆盖。
//
// 页面**不硬编码任何具体配置项**：字段的类型、默认值、来源、可写性全部
// 来自后端 schema（GET /config/schema），新增配置项不需要改前端。

/**
 * 来源分档 → 中文标签（与后端 config_store 的来源判定一一对应）。
 */
export const SOURCE_LABELS = {
  user: '用户配置',
  baseline: '默认（基线）',
  model: '默认值',
  env: '环境变量',
}

/**
 * 「关于」的保留分类键。
 *
 * 「关于」不是配置项——它没有可写路径、没有来源语义，因此**不进 schema**，
 * 由左栏作为静态末位项单独渲染。这个键不会与 schema 里的中文分类名相撞。
 */
export const ABOUT_CATEGORY = '__about__'

/** 容器型字段：不能整体填进「新增一项」的表单（值本身是嵌套结构）。 */
const CONTAINER_TYPES = ['dict', 'list', 'model', 'tuple']

/**
 * 按点号路径找节点。
 * @param {Array} sections schema 的 sections 数组
 * @param {string} path 点号路径
 * @returns {object|null}
 */
export function findNode(sections, path) {
  if (!Array.isArray(sections) || !path) return null
  const queue = [...sections]
  while (queue.length) {
    const node = queue.shift()
    if (node.path === path) return node
    if (Array.isArray(node.children)) queue.push(...node.children)
  }
  return null
}

/**
 * 摊平出全部**叶子**节点（可编辑的字段）。
 * 段节点、容器项节点本身不是叶子——它们只是分组。
 * @param {Array} sections
 * @returns {Array}
 */
export function flattenNodes(sections) {
  const result = []
  const walk = (nodes) => {
    for (const node of nodes || []) {
      const children = node.children
      if (Array.isArray(children) && children.length) {
        walk(children)
      } else if (node.kind !== 'model' || node.path) {
        // model 且无子节点 = 空模型段，也算一个叶子（避免整段消失）
        result.push(node)
      }
    }
  }
  walk(sections)
  return result
}

/**
 * 数一棵子树里的叶子节点数（左栏徽标用）。
 * @param {Array} sections
 * @returns {number}
 */
export function nodeCount(sections) {
  return flattenNodes(sections).length
}

/**
 * 节点是否命中搜索词：label / 字段名 / 描述 / 路径 任一包含即命中。
 * @param {object} node
 * @param {string} keyword
 * @returns {boolean}
 */
export function matchNode(node, keyword) {
  if (!node) return false
  const word = String(keyword || '').trim().toLowerCase()
  if (!word) return true
  const candidates = [node.label, node.name, node.description, node.path]
  return candidates.some((c) => typeof c === 'string' && c.toLowerCase().includes(word))
}

/**
 * 按 category 归组，保持首次出现的顺序（分类栏顺序稳定）。
 * @param {Array} sections
 * @returns {Object<string, Array>}
 */
export function groupByCategory(sections) {
  const groups = {}
  for (const section of sections || []) {
    const category = section.category || '其它'
    if (!groups[category]) groups[category] = []
    groups[category].push(section)
  }
  return groups
}

/**
 * 是不是密钥字段（只写不读）。
 * @param {object|null} node
 * @returns {boolean}
 */
export function isSecretNode(node) {
  return !!(node && node.secret)
}

/**
 * 按搜索词过滤一棵子树：命中节点的**祖先链**要保留，否则命中的子项会凭空消失。
 * @param {object} node
 * @param {string} keyword
 * @returns {object|null} 过滤后的节点副本（无命中返回 null）
 */
export function filterNode(node, keyword) {
  if (!node) return null
  const word = String(keyword || '').trim()
  if (!word) return node
  const selfMatched = matchNode(node, word)
  const matchedChildren = (node.children || []).map((c) => filterNode(c, word)).filter(Boolean)
  if (!selfMatched && matchedChildren.length === 0) return null
  return { ...node, children: matchedChildren.length ? matchedChildren : node.children }
}

/**
 * 过滤整棵 sections 树。
 * @param {Array} sections
 * @param {string} keyword
 * @returns {Array}
 */
export function filterSections(sections, keyword) {
  const word = String(keyword || '').trim()
  if (!word) return sections || []
  return (sections || []).map((s) => filterNode(s, word)).filter(Boolean)
}

/**
 * 字段是不是容器型（值本身是嵌套结构）。
 * @param {object} field
 * @returns {boolean}
 */
export function isContainerField(field) {
  return CONTAINER_TYPES.includes(field?.type)
}

/**
 * 取「新增一项」时某字段的初始值。
 *
 * 优先用后端给的 ``item_defaults``（如 sessions 新增一项取 default 段的
 * 新建会话初始值），没有才回落到字段自身的默认值。
 * @param {object} node 容器节点
 * @param {object} field 字段描述
 * @returns {any}
 */
export function pickItemDefault(node, field) {
  const defaults = node?.item_defaults || {}
  if (Object.prototype.hasOwnProperty.call(defaults, field.name)) return defaults[field.name]
  return field?.default ?? null
}

/**
 * 「字符串或字符串列表」这类联合类型的值 → 文本框内容（每行一项）。
 * @param {any} value
 * @returns {string}
 */
export function unionToText(value) {
  if (value === null || value === undefined) return ''
  if (Array.isArray(value)) return value.join('\n')
  return String(value)
}

/**
 * 文本框内容 → 「字符串或字符串列表」的值：空 → null；多行 → 列表；单行 → 字符串。
 * @param {string} text
 * @returns {string|Array<string>|null}
 */
export function textToUnion(text) {
  const raw = String(text ?? '')
  if (!raw.trim()) return null
  if (raw.includes('\n')) {
    const items = raw.split('\n').map((line) => line.trim()).filter(Boolean)
    return items.length ? items : null
  }
  return raw.trim()
}
