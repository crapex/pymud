// 「关于」面板 · 应用信息的链接化规则。
//
//   官网 / 论坛 —— 是网址 → 外链（新标签页打开）
//   邮箱       —— 是地址 → mailto: 链接
//   其余字段   —— 纯文本，不可点
//
// 安全约定：网址只认 http / https 两种协议，其它（javascript:、data: 等）
// 一律退回纯文本。链接目标当前来自后端常量，但渲染层仍做协议白名单，
// 避免将来数据来源变化时被注入。
//
// 放独立模块而不是组件内，是因为 <script setup> 不能有 ES 导出
// （@vue/compiler-sfc 会直接报错）。

//: 渲染为外链的字段
const URL_FIELDS = ['website', 'forum']

//: 渲染为 mailto: 链接的字段
const MAIL_FIELDS = ['email']

//: 合法网址：http / https 开头且不含空白
const HTTP_URL_RE = /^https?:\/\/[^\s]+$/i

//: 形如 local@domain.tld 的邮箱
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

/**
 * 求某个字段值的链接描述。
 *
 * @param {string} key 字段名（website / forum / email / …）
 * @param {unknown} value 字段值
 * @returns {{ href: string, external: boolean } | null} 不是链接（或值不可信）时返回 null
 */
export function linkFor(key, value) {
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  if (!trimmed) return null

  if (URL_FIELDS.includes(key)) {
    if (!HTTP_URL_RE.test(trimmed)) return null
    return { href: trimmed, external: true }
  }

  if (MAIL_FIELDS.includes(key)) {
    if (!EMAIL_RE.test(trimmed)) return null
    return { href: `mailto:${trimmed}`, external: false }
  }

  return null
}
