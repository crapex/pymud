// 宽度裁决 · **第一层：替换层**（web-frontend-rewrite.md §7.2.4）。
//
// 职责：把「服务端按 2 列排、引擎按 1 格判」的码位，换成「引擎判 2 格」的替身码位；
// 反过来，把「服务端按 1 列排、引擎按 2 格判」的码位，换成「引擎判 1 格」的替身码位。
//
// **必须是 1:1**（一个字符换一个字符）：
//   - 补字符路线（往字符后面插空格/横线）是 1:2 → 字符数变了 → 选区、复制、
//     搜索命中的原文全被污染 → 所以这条路被否掉；
//   - 1:1 替换不改变字符数 → 「选区内容 ↔ 原文」的对应关系不破。
//
// 生产路径始终执行替换（原 `client.beautify` 配置已移除）。
// `ReplaceOptions.beautify` 仅保留为**内部调试开关**（测试 / 排障用），不暴露配置。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 替换表的数据形状（= tests/vectors/replace-map.json）。 */
export interface ReplaceMap {
  version: number
  serviceWidthRule: string
  unicodeVersion: string
  /** 服务端判 2 列的码位区间。 */
  svc2Ranges: [number, number][]
  /** 需要替换成「2 格替身」的码位区间。 */
  replaceRanges2: [number, number][]
  /** 需要替换成「1 格替身」的码位区间。 */
  replaceRanges1: [number, number][]
  /** [原码位, 替身码位]，2 格替身。 */
  standInMap2: [number, number][]
  /** [原码位, 替身码位]，1 格替身。 */
  standInMap1: [number, number][]
}

/** 替换选项。 */
export interface ReplaceOptions {
  /** 内部调试开关：传 false 时不替换（默认 true；不暴露为配置项）。 */
  beautify?: boolean
}

/** 替换器。 */
export interface Replacer {
  /** 把原文换成「引擎看得懂」的文本（1:1）。 */
  replaceText(text: string, options?: ReplaceOptions): string
  /** 把替身码位还原成原文（导出层用）。 */
  restoreText(text: string): string
  /** 某个码位是否有替身。 */
  hasStandIn(codepoint: number): boolean
  /** 替身码位对应的原文（没有则返回 undefined）。 */
  originalOf(standIn: number): number | undefined
}

/**
 * 用替换表创建一个替换器。
 *
 * @param map 替换表（构建期生成并入库的那份）
 */
export function createReplacer(map: ReplaceMap): Replacer {
  // 原码位 → 替身码位
  const forward = new Map<number, number>()
  // 替身码位 → 原码位（导出层还原用；与替换表同一份数据，不另存一份）
  const backward = new Map<number, number>()

  for (const [original, standIn] of map.standInMap2) {
    forward.set(original, standIn)
    backward.set(standIn, original)
  }
  for (const [original, standIn] of map.standInMap1) {
    forward.set(original, standIn)
    backward.set(standIn, original)
  }

  const replaceText = (text: string, options: ReplaceOptions = {}): string => {
    if (options.beautify === false) return text
    if (forward.size === 0) return text
    let out = ''
    // 按**码点**遍历（for...of），不能按 UTF-16 码元遍历 ——
    // 码位在代理对里时会被拆成两半，拆出来的码元不是合法码位。
    for (const ch of text) {
      const cp = ch.codePointAt(0)!
      const standIn = forward.get(cp)
      out += standIn === undefined ? ch : String.fromCodePoint(standIn)
    }
    return out
  }

  const restoreText = (text: string): string => {
    if (backward.size === 0) return text
    let out = ''
    for (const ch of text) {
      const cp = ch.codePointAt(0)!
      const original = backward.get(cp)
      out += original === undefined ? ch : String.fromCodePoint(original)
    }
    return out
  }

  return {
    replaceText,
    restoreText,
    hasStandIn: (codepoint: number): boolean => forward.has(codepoint),
    originalOf: (standIn: number): number | undefined => backward.get(standIn),
  }
}

/** 运行时用的替换器（加载随包分发的替换表）。 */
import replaceMapJson from './replace-map.json'

/** 随包分发的替换表。 */
export const defaultReplaceMap = replaceMapJson as unknown as ReplaceMap

/** 运行时默认替换器。 */
export const defaultReplacer: Replacer = createReplacer(defaultReplaceMap)
