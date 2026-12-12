// 配置页的纯函数工具：树遍历 / 搜索 / 来源徽标 / 分组。
//
// 这些是页面的「大脑」，与渲染解耦——渲染组件只负责把节点画出来，
// 过滤、定位、计数都在这里做，便于单测覆盖。

/** 来源分档 → 中文标签（与后端 config_store 的来源判定一一对应）。 */
export const SOURCE_LABELS = {
  user: '用户配置',
  baseline: '默认（基线）',
  model: '默认值',
  env: '环境变量',
}

/**
 * 按点号路径找节点。
 * @param {Array} sections schema 的 sections 数组
 * @param {string} path 点号路径
 * @returns {object|null}
 */
export function findNode(sections, path) {
  if (!Array.isArray(sections) || !path) return null
  const 栈 = [...sections]
  while (栈.length) {
    const 节点 = 栈.shift()
    if (节点.path === path) return 节点
    if (Array.isArray(节点.children)) 栈.push(...节点.children)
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
  const 结果 = []
  const 走 = (nodes) => {
    for (const 节点 of nodes || []) {
      const 子 = 节点.children
      if (Array.isArray(子) && 子.length) {
        走(子)
      } else if (节点.kind !== 'model' || 节点.path) {
        // model 且无子节点 = 空模型段，也算一个叶子（避免整段消失）
        结果.push(节点)
      }
    }
  }
  走(sections)
  return 结果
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
  const 词 = String(keyword || '').trim().toLowerCase()
  if (!词) return true
  const 候选 = [node.label, node.name, node.description, node.path]
  return 候选.some((c) => typeof c === 'string' && c.toLowerCase().includes(词))
}

/**
 * 按 category 归组，保持首次出现的顺序（分类栏顺序稳定）。
 * @param {Array} sections
 * @returns {Object<string, Array>}
 */
export function groupByCategory(sections) {
  const 分组 = {}
  for (const 段 of sections || []) {
    const 分类 = 段.category || '其它'
    if (!分组[分类]) 分组[分类] = []
    分组[分类].push(段)
  }
  return 分组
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
  const 词 = String(keyword || '').trim()
  if (!词) return node
  const 自己命中 = matchNode(node, 词)
  const 命中子 = (node.children || []).map((c) => filterNode(c, 词)).filter(Boolean)
  if (!自己命中 && 命中子.length === 0) return null
  return { ...node, children: 命中子.length ? 命中子 : node.children }
}

/**
 * 过滤整棵 sections 树。
 * @param {Array} sections
 * @param {string} keyword
 * @returns {Array}
 */
export function filterSections(sections, keyword) {
  const 词 = String(keyword || '').trim()
  if (!词) return sections || []
  return (sections || []).map((s) => filterNode(s, 词)).filter(Boolean)
}
