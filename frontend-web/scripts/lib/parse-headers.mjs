// 解析 libghostty-vt 的官方 C 头文件，抽出 ABI 事实。
//
// 为什么需要解析头文件：二进制（WASM）里的 `ghostty_type_json()` 给出了
// **结构体尺寸 / 字段偏移 / 枚举值**（尺寸与偏移的权威来源），但头文件给出了
// **另一组独立的事实** —— 字段的声明顺序、类型名、枚举项的拼写、标志位的位号。
// 两边交叉比对，才能发现「头文件与二进制版本错配」「某次升级改了布局」这类
// 问题 —— 单看任何一边都发现不了。
//
// 解析范围刻意收窄：只处理 libghostty-vt 实际使用的三种声明形态
//   ① typedef enum GHOSTTY_ENUM_TYPED { ... } Name;
//   ② typedef struct { ... } Name;   /  typedef union { ... } Name;
//   ③ #define GHOSTTY_*_FLAG_* ((Type)(1u << N))
// 其余（宏、函数、typedef 别名）不参与 ABI 布局校验。
//
// 本模块只跑在 Node（构建期 / 测试期），不进浏览器包。

import { readFileSync, readdirSync } from 'node:fs'
import { join, relative } from 'node:path'

/** 去掉 C 注释（块注释与行注释）。 */
function stripComments(text) {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/[^\n]*/g, '')
}

/**
 * 递归收集目录下的 .h 文件（key/、mouse/ 等子目录里也有公开头文件）。
 * @returns {string[]} 相对路径
 */
function collectHeaders(dir, base = dir) {
  const out = []
  for (const entry of readdirSync(dir).sort()) {
    const abs = join(dir, entry)
    if (entry.endsWith('.h')) out.push(relative(base, abs))
    else if (entry.endsWith('/') || !entry.includes('.')) {
      // 子目录（key/ mouse/）里也有公开头文件
      try {
        out.push(...collectHeaders(abs, base))
      } catch {
        /* 不是目录，跳过 */
      }
    }
  }
  return out
}

/**
 * C 的哨兵常量。头文件里写的是 `GHOSTTY_ENUM_MAX_VALUE = GHOSTTY_ENUM_MAX_VALUE`，
 * 而 GHOSTTY_ENUM_MAX_VALUE 本身是 `INT_MAX` —— 这里按 i32 的最大值解析。
 */
const C_CONSTANTS = {
  INT_MAX: 2147483647,
  INT_MIN: -2147483648,
  UINT32_MAX: 4294967295,
}

/** 解析头文件目录，返回 ABI 事实。 */
export function parseHeaders(headerDir) {
  const files = collectHeaders(headerDir)

  const enums = {}
  const structs = {}
  const unions = {}
  const flags = {}
  const defines = {}

  // ── 第 1 遍：先收集全部宏（枚举项可能引用后面文件里定义的哨兵）──────
  const texts = new Map()
  for (const file of files) {
    const text = stripComments(readFileSync(join(headerDir, file), 'utf8'))
    texts.set(file, text)
    for (const m of text.matchAll(/#define[ \t]+(GHOSTTY_[A-Za-z0-9_]+)[ \t]+([^\n]+)/g)) {
      defines[m[1]] = m[2].trim()
    }
  }

  for (const file of files) {
    const text = texts.get(file)

    // ── ① 枚举 ────────────────────────────────────────────────────────────
    const enumRe = /typedef\s+enum\s+GHOSTTY_ENUM_TYPED\s*\{([\s\S]*?)\}\s*([A-Za-z0-9_]+)\s*;/g
    for (const m of text.matchAll(enumRe)) {
      const [, body, name] = m
      const values = {}
      for (const em of body.matchAll(/([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([^,\n]+)/g)) {
        const key = em[1]
        const rawValue = em[2].trim()
        const value = resolveEnumValue(rawValue, defines)
        if (value !== undefined) values[key] = value
      }
      enums[name] = { file, values }
    }

    // ── ② 结构体 / 联合体 ────────────────────────────────────────────────
    // 具名与匿名两种形态都要认：
    //   typedef struct { ... } Name;         （匿名）
    //   typedef struct Tag { ... } Name;      （具名，C 里 tag 与 typedef 名可以不同）
    const structRe = /typedef\s+struct\s+(?:[A-Za-z0-9_]+\s+)?\{([\s\S]*?)\}\s*([A-Za-z0-9_]+)\s*;/g
    for (const m of text.matchAll(structRe)) {
      structs[m[2]] = { file, fields: parseFields(m[1]) }
    }
    const unionRe = /typedef\s+union\s+(?:[A-Za-z0-9_]+\s+)?\{([\s\S]*?)\}\s*([A-Za-z0-9_]+)\s*;/g
    for (const m of text.matchAll(unionRe)) {
      unions[m[2]] = { file, fields: parseFields(m[1]) }
    }

    // ── ③ 标志位（位域位置）────────────────────────────────────────────────
    //   #define GHOSTTY_STYLE_FLAG_BOLD ((GhosttyStyleFlags)(1u << 0))
    const flagRe = /#define[ \t]+(GHOSTTY_[A-Za-z0-9_]*_FLAG_[A-Za-z0-9_]*)[ \t]*\(\(([A-Za-z0-9_]+)\)\(1u[ \t]*<<[ \t]*(\d+)\)\)/g
    for (const m of text.matchAll(flagRe)) {
      flags[m[1]] = { file, type: m[2], bit: Number(m[3]) }
    }
  }

  // 版本号：GHOSTTY_VT_VERSION_MAJOR / MINOR / PATCH
  const major = Number(defines.GHOSTTY_VT_VERSION_MAJOR)
  const minor = Number(defines.GHOSTTY_VT_VERSION_MINOR)
  const patch = Number(defines.GHOSTTY_VT_VERSION_PATCH)
  let version = null
  if (Number.isFinite(major) && Number.isFinite(minor) && Number.isFinite(patch)) {
    version = { major, minor, patch, string: `${major}.${minor}.${patch}` }
  }

  return { version, enums, structs, unions, flags, defines }
}

/** 解析枚举项的取值：数字字面量，或引用已知的宏。 */
function resolveEnumValue(raw, defines) {
  if (/^-?(?:0[xX][0-9a-fA-F]+|\d+)$/.test(raw)) return Number(raw)
  // 位移表达式：1 << 0 / 1u << 3 —— libghostty-vt 的边界标志就是这么写的
  const shift = raw.match(/^1u?\s*<<\s*(\d+)$/)
  if (shift) return 2 ** Number(shift[1])
  // 哨兵宏：GHOSTTY_ENUM_MAX_VALUE → INT_MAX → 2147483647
  if (raw in defines) {
    const resolved = defines[raw]
    if (/^-?\d+$/.test(resolved)) return Number(resolved)
    if (resolved in C_CONSTANTS) return C_CONSTANTS[resolved]
  }
  if (raw in C_CONSTANTS) return C_CONSTANTS[raw]
  return undefined
}

/**
 * 解析结构体 / 联合体的字段列表（按声明顺序）。
 *
 * libghostty-vt 的公开头文件里没有嵌套的匿名 union/struct，也没有位域
 * （位域只出现在「标志位宏」与 packed cell 里），所以这里只需处理
 * 「类型 + 名字」这一种形态。
 */
function parseFields(body) {
  const fields = []
  // 去掉预处理指令与空行，按分号切分声明
  for (const rawLine of body.split('\n')) {
    const line = rawLine.replace(/#.*$/, '').trim()
    if (!line) continue
    if (line.startsWith('*') || line.startsWith('//')) continue
    // 一行可能有多字段：uint8_t a, b;
    const decl = line.replace(/;$/, '')
    if (!decl) continue
    const m = decl.match(/^(.*?[\s\*&])([A-Za-z_][A-Za-z0-9_]*)\s*(\[[^\]]*\])?$/)
    if (!m) {
      // 解析不了的形态（例如函数指针成员）→ 记下来，由调用方决定是否忽略
      fields.push({ name: null, type: decl, unparsed: true })
      continue
    }
    const [, type, name, array] = m
    fields.push({ name, type: type.trim(), array: Boolean(array) })
  }
  return fields
}
