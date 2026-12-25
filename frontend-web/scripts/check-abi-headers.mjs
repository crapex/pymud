#!/usr/bin/env node
// ABI 交叉校验：官方头文件 × 二进制自述的 manifest。
//
// 三条校验（各自独立取证，任何一条不符即非零退出）：
//
//   ① 枚举值：头文件里的 `GHOSTTY_X = 42` 必须与 manifest 里的 42 相同。
//      —— 头文件与二进制是**两个独立来源**，值不一致说明版本错配或上游改了枚举。
//   ② 结构体字段：头文件声明的字段名与顺序，必须与 manifest 一致
//      （manifest 允许多出以 `_` 开头的合成字段，如 `_padding`）。
//   ③ 布局自洽：manifest 内部必须自洽 —— 每个字段的 offset + size 不超过
//      结构体大小；结构体大小是 align 的整数倍；按字段布局算出的总大小
//      （含对齐填充）与声明的大小一致。
//      —— 这一条能抓住「manifest 里的 size 被改坏」：size 一变，
//      布局算出的总大小就对不上了。
//
// 用法：node scripts/check-abi-headers.mjs [--manifest <路径>] [--headers <目录>]

import { readFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parseHeaders } from './lib/parse-headers.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')

const LOCK = JSON.parse(readFileSync(join(HERE, 'ghostty-vt.lock.json'), 'utf8'))
const MANIFEST_PATH = join(ROOT, 'src', 'terminal', 'core', 'abi-manifest.json')
const HEADER_DIR = join(ROOT, LOCK.headers.localDir)

/** 头文件里可能出现的「未解析字段」（函数指针等）—— 不参与字段名比对。 */
function isRealField(field) {
  return field && field.name && !field.unparsed
}

/**
 * 校验 manifest 的布局自洽性。
 * @returns {string[]} 问题列表（空 = 通过）
 */
export function checkLayout(manifest) {
  const problems = []
  for (const [name, type] of Object.entries(manifest.types)) {
    if (type.kind !== 'struct' && type.kind !== 'union') continue
    const { size, align } = type
    if (!Number.isInteger(size) || size <= 0) {
      problems.push(`${name}: 尺寸非法（${size}）`)
      continue
    }
    if (align > 0 && size % align !== 0) {
      problems.push(`${name}: 尺寸 ${size} 不是对齐值 ${align} 的整数倍`)
    }
    let maxEnd = 0
    for (const [fieldName, field] of Object.entries(type.fields ?? {})) {
      if (field.offset + field.size > size) {
        problems.push(
          `${name}.${fieldName}: 字段越界（offset ${field.offset} + size ${field.size} > ${size}）`,
        )
      }
      maxEnd = Math.max(maxEnd, field.offset + field.size)
    }
    // 结构体的尾部填充：maxEnd 向上对齐到 align 后应等于 size
    const padded = align > 0 ? Math.ceil(maxEnd / align) * align : maxEnd
    if (padded !== size) {
      problems.push(
        `${name}: 布局算出的总大小 ${padded} 与声明的 ${size} 不符（字段最大末端 ${maxEnd}，对齐 ${align}）`,
      )
    }
  }
  return problems
}

/**
 * 校验头文件 × manifest。
 * @returns {{errors: string[], notes: string[], stats: {enums: number, enumValues: number, structs: number, fields: number, opaque: number}}}
 */
export function checkHeadersVsManifest(headers, manifest) {
  const errors = []
  const notes = []
  const stats = { enums: 0, enumValues: 0, structs: 0, fields: 0, opaque: 0, flags: 0, flagsWithoutBits: 0 }

  // ── ① 枚举值 ──────────────────────────────────────────────────────────
  for (const [name, type] of Object.entries(manifest.types)) {
    if (type.kind !== 'enum') continue
    const header = headers.enums[name]
    if (!header) {
      errors.push(`枚举 ${name}：头文件里没有对应定义`)
      continue
    }
    stats.enums += 1
    const prefix = type.prefix ?? ''
    for (const [suffix, value] of Object.entries(type.values ?? {})) {
      const full = `${prefix}${suffix}`
      stats.enumValues += 1
      if (!(full in header.values)) {
        errors.push(`枚举 ${name}.${full}：头文件里没有这个枚举项（manifest 值 ${value}）`)
        continue
      }
      if (header.values[full] !== value) {
        errors.push(
          `枚举 ${name}.${full}：头文件值 ${header.values[full]} ≠ manifest 值 ${value}`,
        )
      }
    }
    // 反向：头文件里多出来的枚举项也要报（说明头文件比二进制新）
    for (const [full, value] of Object.entries(header.values)) {
      const suffix = full.startsWith(prefix) ? full.slice(prefix.length) : full
      if (!(suffix in (type.values ?? {}))) {
        errors.push(`枚举 ${name}.${full}：头文件有、manifest 没有（值 ${value}）`)
      }
    }
  }

  // ── ② 结构体字段 ──────────────────────────────────────────────────────
  for (const [name, type] of Object.entries(manifest.types)) {
    if (type.kind !== 'struct' && type.kind !== 'union') continue
    const header = headers.structs[name] ?? headers.unions[name]
    if (!header) {
      // 头文件里没有公开这个类型的布局（例如只给了前置声明）→ 不参与比对。
      // 这不是不一致：manifest 是二进制的完整自述，必然包含公开 API 之外的内部类型。
      stats.opaque += 1
      continue
    }
    stats.structs += 1
    // 只比对「真实字段」：下划线开头的是 ABI 填充位（头文件里声明为 _padding，
    // manifest 里作为合成字段出现），两侧都跳过。
    const headerFields = header.fields
      .filter(isRealField)
      .map((f) => f.name)
      .filter((n) => !n.startsWith('_'))
    const manifestFields = Object.keys(type.fields ?? {}).filter((n) => !n.startsWith('_'))
    stats.fields += headerFields.length
    if (headerFields.length !== manifestFields.length) {
      errors.push(
        `${name}: 字段个数不一致 —— 头文件 ${headerFields.length} 个（${headerFields.join(',')}）` +
          `，manifest ${manifestFields.length} 个（${manifestFields.join(',')}）`,
      )
      continue
    }
    for (let i = 0; i < headerFields.length; i += 1) {
      if (headerFields[i] !== manifestFields[i]) {
        errors.push(
          `${name}: 第 ${i + 1} 个字段不一致 —— 头文件 ${headerFields[i]}，manifest ${manifestFields[i]}`,
        )
      }
    }
  }

  // ── ③ 标志位的位号：头文件 vs 清单的 packed 布局 ──────────────────────
  //   头文件：#define GHOSTTY_STYLE_FLAG_BOLD ((GhosttyStyleFlags)(1u << 0))
  //   清单：  GhosttyStyleFlags 是 packed 类型，bits.bold.lsb = 0
  //   两边独立给出同一个位号 —— 位号对不上，渲染层解出来的标志位就会错。
  for (const [name, flag] of Object.entries(headers.flags)) {
    const type = manifest.types[flag.type]
    if (!type) {
      errors.push(`标志位 ${name}：清单里没有类型 ${flag.type}`)
      continue
    }
    if (!type.bits) {
      stats.flagsWithoutBits += 1
      continue
    }
    const suffix = name.includes('_FLAG_') ? name.split('_FLAG_')[1].toLowerCase() : name.toLowerCase()
    const bit = type.bits[suffix]
    if (!bit) {
      errors.push(`标志位 ${name}：清单里没有对应位 ${flag.type}.${suffix}`)
      continue
    }
    stats.flags += 1
    if (bit.lsb !== flag.bit) {
      errors.push(
        `标志位 ${name}：位号不一致（头文件 ${flag.bit} ≠ 清单 ${bit.lsb}）`,
      )
    }
  }

  // ── ④ 版本三方一致 ────────────────────────────────────────────────────
  const headerVersion = headers.version?.string
  if (headerVersion && headerVersion !== manifest.version) {
    errors.push(
      `版本错配：头文件 ${headerVersion} ≠ 二进制 manifest ${manifest.version}` +
        '（头文件与二进制必须来自同一个上游 tag）',
    )
  }
  if (manifest.version !== LOCK.version) {
    errors.push(`版本错配：manifest ${manifest.version} ≠ 锁定清单 ${LOCK.version}`)
  }

  return { errors, notes, stats }
}

// ── 命令行入口 ────────────────────────────────────────────────────────────
if (process.argv[1] && resolve(process.argv[1]) === resolve(fileURLToPath(import.meta.url))) {
  const manifest = JSON.parse(readFileSync(MANIFEST_PATH, 'utf8'))
  const headers = parseHeaders(HEADER_DIR)
  const { errors, stats } = checkHeadersVsManifest(headers, manifest)
  const layoutProblems = checkLayout(manifest)

  console.log(
    `[check-abi-headers] 头文件 v${headers.version?.string} · manifest v${manifest.version}\n` +
      `  比对：枚举 ${stats.enums} 个 / 枚举项 ${stats.enumValues} 条 / ` +
      `结构体 ${stats.structs} 个 / 字段 ${stats.fields} 个 / ` +
      `标志位 ${stats.flags} 个 / 头文件未公开布局 ${stats.opaque} 个`,
  )

  const all = [...errors, ...layoutProblems]
  if (all.length) {
    console.error(`\n[check-abi-headers] ABI 不一致（${all.length} 项）：`)
    for (const problem of all.slice(0, 60)) console.error(`  ✗ ${problem}`)
    if (all.length > 60) console.error(`  … 还有 ${all.length - 60} 项`)
    process.exit(1)
  }
  console.log('[check-abi-headers] ✓ 头文件 × 二进制 manifest 完全一致')
}
