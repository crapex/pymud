#!/usr/bin/env node
// 生成宽度裁决的**跨端测试向量**（专文 §9.4）。
//
// 用途：Web（TS）/ Android（Kotlin）/ 纯终端版（Python）**各跑同一份** →
// 任一端的宽度裁决行为漂移立即暴露。
//
// 三条数据来源（都独立于被测代码）：
//   ① **服务端口径** —— 权威区间表取自共享向量 `tests/vectors/replace-map.json`
//      的 `svc2Ranges`（EAW∈{F,W,A} → 2 列，其余 1 列；控制符 0 列）。
//      本脚本只**套用**这张表，**不重新实现** EAW 判定（另写一份就是第二套口径）。
//   ② **原始样本** —— 真实 MUD 服务器输出（保留 ESC 原始字节），存放在
//      `tests/vectors/samples/`（随向量一同维护）。
//   ③ **期望值** —— 逐行算出「服务端口径总列数」与「竖线所在列」。
//
// ⚠️ 本脚本**不 import** `src/terminal/**` —— 生成器与被测代码完全独立，
// 否则向量就成了「自我实现的断言」（专文 §1.3 同源禁令）。
//
// 用法：node scripts/gen-width-vectors.mjs

import { readFileSync, writeFileSync, existsSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')

const REPLACE_MAP_PATH = join(ROOT, 'tests', 'vectors', 'replace-map.json')
const OUT_DIR = join(ROOT, 'tests', 'vectors')

/** 竖线字符集合（只看 `│`；这里把双线 / 粗线一并记）。 */
const BAR_CHARS = new Set(['│', '┃', '║'])

/** 样本清单：路径相对于 frontend-web/。 */
const SAMPLES = [
  {
    name: 'equip-panel-001',
    desc: '真实装备面板全量 26 行（服务端按 EAW∈{F,W,A} → 2 列排版；含 ESC 原始字节）',
    source: 'tests/vectors/samples/equip-panel-001.txt',
    summary: '26 行全部 80 列；含竖线的 18 行右竖线起点 = 总列 − 2 = 78',
    // 性质断言（**跨端契约数据**）：表格的竖线必须落在**偶数列**
    // → 左右边框之间的内容区宽度恒为偶数 → 2 格宽的 CJK 内容两端齐平。
    properties: { barsOnEvenColumns: true },
  },
  {
    name: 'ambiguous-width-map-001',
    desc: '真实北侠世界地图 48 行（服务端按 EAW∈{F,W,A} → 2 列排版；含 ESC 原始字节）',
    source: 'tests/vectors/samples/ambiguous-width-map-001.txt',
    summary: '含右边框的 46 行，右边框统一落在第 138 列（总列 140）',
  },
  {
    // ⚠️ **重建样本**，不是原始抓包：原始的 13 行 ANSI 表格**从未入仓**
    //   （known-defects.md **D33**；原始抓包不可得 → 用户也没有）。
    //   本样本按**跨端专文 §6.3.5 / 专文 §7.2（v1.2）已冻结的结构**重建**：
    //   13 行 · 中文 MUD 技能 / 任务表 · 含 `│` `┌` `┬` `─` `▎` `◆` 与 emoji `👍`
    //   · **表 1 四行全 80 格 + 接头列严格 [0, 26, 52, 78]**
    //   · 表 2 的编号列**服务端自身宽度不一致**（`│ 8│` vs `││`）→ **表 2 不作断言项**。
    //   价值 = 「各端必须复现同一组数字」；**不是**「复现某台机器的某次输出」。
    name: 'ambiguous-width-table-001',
    desc: '13 行 ANSI 表格（中文 MUD 技能 / 任务表）—— ⚠️ **按已登记的结构重建**，原始抓包未入仓（known-defects D33）',
    source: 'tests/vectors/samples/ambiguous-width-table-001.txt',
    summary: '表 1 四行全 80 格、接头列严格 [0,26,52,78]；表 2 编号列服务端自身宽度不一致（不作断言项）',
    // 性质断言（**跨端契约数据**）：表 1 的四行（表头 + 3 行内容）—— 总列数一致
    // 且接头列严格一致。**判定取引擎的实际输出**，不是向量里的期望值。
    properties: {
      tableJunction: {
        rowIndexes: [2, 3, 4, 5],
        serviceCols: 80,
        barColumns: [0, 26, 52, 78],
      },
    },
  },
]

/** 服务端口径的列数（EAW∈{F,W,A} → 2 列，其余 1 列；控制符 0 列）。 */
function makeServiceWidth(svc2Ranges) {
  return (codepoint) => {
    // 控制符（CR / LF / ESC …）不占列 —— 服务端与引擎都是 0。
    if (codepoint <= 0x1f || (codepoint >= 0x7f && codepoint <= 0x9f)) return 0
    for (const [start, end] of svc2Ranges) {
      if (codepoint >= start && codepoint <= end) return 2
      if (codepoint < start) break
    }
    return 1
  }
}

/** 去掉 ANSI 转义序列（只保留可见文本）。 */
function stripAnsi(text) {
  return text.replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, '').replace(/\x1b\][\s\S]*?(?:\x07|\x1b\\)/g, '')
}

/** 一行 → { serviceCols, bars }。 */
function analyzeLine(line, serviceWidth) {
  const plain = stripAnsi(line)
  let column = 0
  const bars = []
  for (const ch of plain) {
    const width = serviceWidth(ch.codePointAt(0))
    if (BAR_CHARS.has(ch)) bars.push(column)
    column += width
  }
  return { serviceCols: column, bars }
}

function main() {
  if (!existsSync(REPLACE_MAP_PATH)) {
    throw new Error(`缺少共享向量：${REPLACE_MAP_PATH}`)
  }
  const replaceMap = JSON.parse(readFileSync(REPLACE_MAP_PATH, 'utf8'))
  const serviceWidth = makeServiceWidth(replaceMap.svc2Ranges)

  const written = []
  for (const sample of SAMPLES) {
    const samplePath = join(ROOT, sample.source)
    if (!existsSync(samplePath)) {
      throw new Error(`缺少样本原文：${samplePath}`)
    }
    const raw = readFileSync(samplePath, 'utf8')
    const lines = raw.split('\n')
    // 末行是空串（文件以换行结尾）→ 去掉
    if (lines.length > 0 && lines[lines.length - 1] === '') lines.pop()

    const rows = lines.map((line, index) => {
      const { serviceCols, bars } = analyzeLine(line, serviceWidth)
      return { index: index + 1, serviceCols, bars }
    })

    const rowsWithBar = rows.filter((row) => row.bars.length > 0)
    const rightBarColumns = [...new Set(rowsWithBar.map((row) => row.bars[row.bars.length - 1]))]
    const serviceCols = [...new Set(rows.map((row) => row.serviceCols))]

    const vector = {
      name: sample.name,
      desc: sample.desc,
      summary: sample.summary,
      source: {
        sample: sample.source,
        serviceWidthRule: replaceMap.serviceWidthRule,
        unicodeVersion: replaceMap.unicodeVersion,
        generator: 'scripts/gen-width-vectors.mjs（独立实现路径，不 import 被测代码）',
      },
      expect: {
        rowCount: rows.length,
        serviceCols,
        rowsWithBar: rowsWithBar.length,
        rightBarColumns,
      },
      // 性质断言（**跨端契约数据**）—— 由驱动拿**引擎的实际输出**来判定，
      // 不是拿向量里的期望值自证。
      ...(sample.properties ? { properties: sample.properties } : {}),
      rows,
      input: lines,
    }

    const outPath = join(OUT_DIR, `${sample.name}.json`)
    writeFileSync(outPath, `${JSON.stringify(vector, null, 1)}\n`, 'utf8')
    written.push({
      file: outPath,
      rows: rows.length,
      rowsWithBar: rowsWithBar.length,
      rightBarColumns,
      serviceCols,
    })
  }

  for (const item of written) {
    console.log(
      `[gen-width-vectors] ${item.file.replace(`${ROOT}/`, '')}：${item.rows} 行 / ` +
        `含竖线 ${item.rowsWithBar} 行 / 右竖线列 ${JSON.stringify(item.rightBarColumns)} / ` +
        `服务端口径总列 ${JSON.stringify(item.serviceCols)}`,
    )
  }
}

main()
