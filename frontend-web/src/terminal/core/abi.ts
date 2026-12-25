// ABI 校验层 —— 运行时。
//
// 契约（web-frontend-rewrite.md §4.3）：
//   「严格，失败即抛，绝不降级。」
//   「结构体布局、枚举值、位域位置全部从 ghostty_type_json() 的 manifest 读取，不硬编码」
//
// 三条铁律：
//   ① **不硬编码**任何尺寸 / 偏移 / 枚举值 —— 全部从 manifest 读。
//      本文件里出现的数字只可能是「位宽」这类算法参数，绝不是某个结构体的尺寸。
//   ② **失败即抛**：ABI 对不上时抛 AbiMismatchError，绝不降级、绝不断言、
//      绝不「按老布局继续跑」—— 静默错乱比炸掉难查得多（§11 R1）。
//   ③ **可离线自检**：assertManifestLayout 让 manifest 自身可验证，
//      不需要二进制就能发现「manifest 被改坏」。
//
// 本模块**不 import Vue**，且不依赖 DOM —— 它属于终端内核（src/terminal/）。

import manifestJson from './abi-manifest.json'

/** 字段的布局信息。 */
export interface AbiField {
  offset: number
  size: number
  type: string
  [key: string]: unknown
}

/** 位域信息（packed 类型）。 */
export interface AbiBit {
  lsb: number
  width: number
  type?: string
  [key: string]: unknown
}

/** 一个类型的描述。 */
export interface AbiType {
  kind: string
  size?: number
  align?: number
  fields?: Record<string, AbiField>
  values?: Record<string, number>
  prefix?: string
  bits?: Record<string, AbiBit>
  underlying?: string
  [key: string]: unknown
}

/** ABI 清单（提交入库的版本锁）。 */
export interface AbiManifest {
  library: string
  version: string
  source: {
    url: string
    sha256: string
    bytes: number
    headersTag: string
  }
  abi: {
    target: string
    pointer_size: number
    endian: string
    [key: string]: unknown
  }
  types: Record<string, AbiType>
}

/** 二进制自述的 ABI（ghostty_type_json() 的原始形状）。 */
export interface LiveTypeJson {
  schema?: number
  library_version?: string
  abi?: Record<string, unknown>
  types?: Record<string, AbiType>
}

/** ABI 不一致时抛出。 */
export class AbiMismatchError extends Error {
  readonly problems: string[]

  constructor(problems: string[]) {
    super(
      `ABI 校验失败（${problems.length} 项）：\n` + problems.map((p) => `  · ${p}`).join('\n'),
    )
    this.name = 'AbiMismatchError'
    this.problems = problems
  }
}

/** 提交入库的 ABI 清单（版本锁）。 */
export const manifest = manifestJson as unknown as AbiManifest

/**
 * 取 size_t / usize 在本目标上的字节数（清单里的 `abi.usize_size`）。
 *
 * wasm32 上是 4 字节、wasm64 上是 8 字节 —— **不硬编码**：清单里没有就抛，
 * 不能按 4 字节猜（猜错就是静默的内存错乱）。
 */
export function getUsizeSize(from: AbiManifest = manifest): number {
  const size = from.abi.usize_size
  if (typeof size !== 'number' || !Number.isInteger(size) || size <= 0) {
    throw new AbiMismatchError(['ABI 清单缺少合法的 abi.usize_size'])
  }
  return size
}

/**
 * 取 size_t 的最大值（SIZE_MAX）—— 官方语义里「不限字节上限」就传它。
 */
export function getSizeMax(from: AbiManifest = manifest): number {
  const bits = getUsizeSize(from) * 8
  // 2^32 - 1 / 2^64 - 1 都在 JS 的安全整数范围内
  return bits >= 53 ? Number.MAX_SAFE_INTEGER : 2 ** bits - 1
}

/** 取一个类型的描述；不存在即抛（静默 undefined 会让调用方写出更糟的代码）。 */
export function getType(name: string, from: AbiManifest = manifest): AbiType {
  const type = from.types[name]
  if (!type) {
    throw new AbiMismatchError([`类型 ${name} 不在 ABI 清单里`])
  }
  return type
}

/**
 * 取枚举项的值。
 *
 * @param enumName 枚举类型名，如 'GhosttyCellData'
 * @param suffix   枚举项后缀，如 'CODEPOINT'（完整名 = prefix + suffix）
 */
const defaultEnumCache = new Map<string, number>()

export function getEnumValue(
  enumName: string,
  suffix: string,
  from: AbiManifest = manifest,
): number {
  // ⚠️ 默认清单的查询结果缓存起来（D25）：热路径（每个 cell 多次取枚举）
  //   每次都要做字符串拼键 + 对象查找 → 纯浪费。带自定义清单的查询不缓存
  //   （测试会传入别的清单验证 ABI 校验）。
  const cacheable = from === manifest
  const cacheKey = `${enumName}|${suffix}`
  if (cacheable) {
    const cached = defaultEnumCache.get(cacheKey)
    if (cached !== undefined) return cached
  }
  const type = getType(enumName, from)
  const values = type.values ?? {}
  const full = `${type.prefix ?? ''}${suffix}`
  const value = values[full] ?? values[suffix]
  if (value === undefined) {
    throw new AbiMismatchError([`枚举 ${enumName} 没有项 ${full}`])
  }
  if (cacheable) defaultEnumCache.set(cacheKey, value)
  return value
}

/** 取结构体某个字段的布局（偏移 + 尺寸）。 */
export function getFieldLayout(
  structName: string,
  fieldName: string,
  from: AbiManifest = manifest,
): { offset: number; size: number } {
  const type = getType(structName, from)
  const field = type.fields?.[fieldName]
  if (!field) {
    throw new AbiMismatchError([`结构体 ${structName} 没有字段 ${fieldName}`])
  }
  return { offset: field.offset, size: field.size }
}

/**
 * 取 packed 类型的位域布局（packed cell 的位位置）。
 *
 * 头文件明确写着「manifest 是权威，禁止硬编码位位置」—— 所以位解析必须走这里。
 */
export function getPackedBits(
  typeName: string,
  from: AbiManifest = manifest,
): Record<string, AbiBit> {
  const type = getType(typeName, from)
  if (!type.bits) {
    throw new AbiMismatchError([`类型 ${typeName} 不是 packed 类型，没有位域布局`])
  }
  return type.bits
}

/**
 * 校验 manifest 自身的布局自洽性（不需要二进制）。
 *
 * 三条：
 *   ① 每个字段的 offset + size 不超过结构体大小；
 *   ② 结构体大小是对齐值的整数倍；
 *   ③ 按字段布局算出的总大小（含尾部对齐填充）等于声明的大小。
 *
 * 第 ③ 条是「改坏 size 就会被抓住」的关键 —— size 一变，算出来的总大小就对不上。
 */
export function assertManifestLayout(from: AbiManifest = manifest): void {
  const problems: string[] = []
  for (const [name, type] of Object.entries(from.types)) {
    if (type.kind !== 'struct' && type.kind !== 'union') continue
    const { size, align } = type
    if (!Number.isInteger(size) || (size as number) <= 0) {
      problems.push(`${name}: 尺寸非法（${size}）`)
      continue
    }
    const alignment = (align as number) ?? 1
    if (alignment > 0 && (size as number) % alignment !== 0) {
      problems.push(`${name}: 尺寸 ${size} 不是对齐值 ${alignment} 的整数倍`)
    }
    let maxEnd = 0
    for (const [fieldName, field] of Object.entries(type.fields ?? {})) {
      if (field.offset + field.size > (size as number)) {
        problems.push(
          `${name}.${fieldName}: 字段越界（offset ${field.offset} + size ${field.size} > ${size}）`,
        )
      }
      maxEnd = Math.max(maxEnd, field.offset + field.size)
    }
    const padded = alignment > 0 ? Math.ceil(maxEnd / alignment) * alignment : maxEnd
    if (padded !== size) {
      problems.push(
        `${name}: 布局算出的总大小 ${padded} 与声明的 ${size} 不符（字段最大末端 ${maxEnd}）`,
      )
    }
  }
  if (problems.length) throw new AbiMismatchError(problems)
}

/**
 * 校验「正在跑的二进制」与「提交入库的清单」是否一致。
 *
 * 这是引擎升级的守门人：换了引擎却没重跑生成脚本 → 立刻炸，而不是静默错乱。
 */
export function assertAbiMatches(
  live: LiveTypeJson,
  from: AbiManifest = manifest,
): void {
  const problems: string[] = []

  if (live.library_version && live.library_version !== from.version) {
    problems.push(
      `库版本不一致：二进制 ${live.library_version} ≠ 清单 ${from.version}`,
    )
  }
  if (live.abi && from.abi) {
    for (const key of ['target', 'pointer_size', 'endian'] as const) {
      const a = live.abi[key]
      const b = from.abi[key]
      if (a !== undefined && b !== undefined && a !== b) {
        problems.push(`ABI 参数 ${key} 不一致：二进制 ${a} ≠ 清单 ${b}`)
      }
    }
  }

  const liveTypes = live.types ?? {}

  // 反向：二进制里有、清单里没有的类型 —— 说明清单过期（引擎被换过），
  // 必须报出来。少了这一步，比对就是单向的，升级引擎后可能静默错乱。
  for (const name of Object.keys(liveTypes)) {
    if (!(name in from.types)) {
      problems.push(`类型 ${name}：清单里不存在（二进制比清单新 —— 清单需要重新生成）`)
    }
  }

  for (const [name, expected] of Object.entries(from.types)) {
    const actual = liveTypes[name]
    if (!actual) {
      problems.push(`类型 ${name}：二进制里不存在`)
      continue
    }
    if (actual.kind !== expected.kind) {
      problems.push(`类型 ${name}：类别不一致（二进制 ${actual.kind} ≠ 清单 ${expected.kind}）`)
      continue
    }
    if (actual.size !== undefined && expected.size !== undefined && actual.size !== expected.size) {
      problems.push(`类型 ${name}：尺寸不一致（二进制 ${actual.size} ≠ 清单 ${expected.size}）`)
    }
    for (const [fieldName, expectedField] of Object.entries(expected.fields ?? {})) {
      const actualField = actual.fields?.[fieldName]
      if (!actualField) {
        problems.push(`类型 ${name}.${fieldName}：二进制里不存在`)
        continue
      }
      if (actualField.offset !== expectedField.offset) {
        problems.push(
          `类型 ${name}.${fieldName}：偏移不一致（二进制 ${actualField.offset} ≠ 清单 ${expectedField.offset}）`,
        )
      }
      if (actualField.size !== expectedField.size) {
        problems.push(
          `类型 ${name}.${fieldName}：尺寸不一致（二进制 ${actualField.size} ≠ 清单 ${expectedField.size}）`,
        )
      }
    }
    for (const [valueName, expectedValue] of Object.entries(expected.values ?? {})) {
      const actualValue = actual.values?.[valueName]
      if (actualValue === undefined) {
        problems.push(`枚举 ${name}.${valueName}：二进制里不存在`)
        continue
      }
      if (actualValue !== expectedValue) {
        problems.push(
          `枚举 ${name}.${valueName}：值不一致（二进制 ${actualValue} ≠ 清单 ${expectedValue}）`,
        )
      }
    }
    for (const [bitName, expectedBit] of Object.entries(expected.bits ?? {})) {
      const actualBit = actual.bits?.[bitName]
      if (!actualBit) {
        problems.push(`位域 ${name}.${bitName}：二进制里不存在`)
        continue
      }
      if (actualBit.lsb !== expectedBit.lsb || actualBit.width !== expectedBit.width) {
        problems.push(
          `位域 ${name}.${bitName}：位置不一致（二进制 lsb=${actualBit.lsb} width=${actualBit.width} ` +
            `≠ 清单 lsb=${expectedBit.lsb} width=${expectedBit.width}）`,
        )
      }
    }
  }

  if (problems.length) throw new AbiMismatchError(problems)
}
