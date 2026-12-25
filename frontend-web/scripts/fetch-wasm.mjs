#!/usr/bin/env node
// 下载官方 libghostty-vt 的 WASM 产物，并做 sha256 校验后**原子落盘**。
//
// 为什么要单独一个脚本（而不是把 URL 写死在代码里）：
//   ① 产物**不入库**（每个平台一份、几十 MB），只能构建期拉；
//   ② sha256 必须**锁死** —— 上游产物被替换过 / 下载到半截文件 / CDN 返回了
//      一个错误页，这些都要在构建期就炸掉，而不是在 ABI 校验时炸出一个没人
//      看懂的错（仓库根 AGENTS.md：错误输入绝不静默降级）；
//   ③ 原子落盘（先写临时文件再 rename）—— 构建中途失败不会留下半个文件，
//      下次构建会把半个文件当成「已下载」而跳过下载。
//
// 用法：
//   node scripts/fetch-wasm.mjs --url <下载地址> --sha256 <64 位十六进制> --out <落盘路径>
//
// 退出码：
//   0  成功落盘
//   1  下载失败 / sha256 不匹配
//   2  参数用法错误

import { createHash } from 'node:crypto'
import { mkdirSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'

/** 解析 --key value 形式的命令行参数。 */
function parseArgs(argv) {
  const args = {}
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i]
    if (!token.startsWith('--')) continue
    const key = token.slice(2)
    const value = argv[i + 1]
    if (value === undefined || value.startsWith('--')) {
      args[key] = ''
      continue
    }
    args[key] = value
    i += 1
  }
  return args
}

function fail(message, code = 1) {
  process.stderr.write(`${message}\n`)
  process.exit(code)
}

const args = parseArgs(process.argv.slice(2))
const url = args.url
const expectedSha = (args.sha256 || '').toLowerCase()
const out = args.out

if (!url || !expectedSha || !out) {
  fail(
    '用法错误：需要 --url <下载地址> --sha256 <64 位十六进制> --out <落盘路径>\n' +
      `  实际收到：url=${url || '(缺)'} sha256=${expectedSha || '(缺)'} out=${out || '(缺)'}`,
    2,
  )
}

if (!/^[0-9a-f]{64}$/.test(expectedSha)) {
  fail(`sha256 格式错误：期望 64 位十六进制，实际「${args.sha256}」`, 2)
}

// ── 下载 ────────────────────────────────────────────────────────────────────
// 任何失败都归到「下载失败」：网络错误、非 2xx、响应体读不出来，一律非零退出。

let response
try {
  response = await fetch(url, { redirect: 'follow' })
} catch (error) {
  fail(`下载失败：${url}\n  原因：${error?.message ?? String(error)}`)
}

if (!response.ok) {
  fail(`下载失败：${url}\n  原因：HTTP ${response.status} ${response.statusText}`)
}

let bytes
try {
  bytes = Buffer.from(await response.arrayBuffer())
} catch (error) {
  fail(`下载失败：${url}\n  原因：读取响应体失败 —— ${error?.message ?? String(error)}`)
}

// ── 校验 ────────────────────────────────────────────────────────────────────
// 校验必须在落盘**之前**：坏产物一个都不许留在磁盘上。

const actualSha = createHash('sha256').update(bytes).digest('hex')
if (actualSha !== expectedSha) {
  fail(
    `sha256 不匹配：${url}\n` +
      `  期望：${expectedSha}\n` +
      `  实际：${actualSha}\n` +
      '  （产物已丢弃，未落盘 —— 构建应当失败而不是继续用坏文件）',
  )
}

// ── 原子落盘 ────────────────────────────────────────────────────────────────
// 先写同目录下的临时文件，再 rename —— rename 在同一文件系统内是原子的，
// 不会留下「写了一半的产物」。

const finalPath = out
const tempPath = `${finalPath}.tmp-${process.pid}`
try {
  mkdirSync(dirname(finalPath), { recursive: true })
  writeFileSync(tempPath, bytes)
  renameSync(tempPath, finalPath)
} catch (error) {
  rmSync(tempPath, { force: true })
  fail(`写入失败：${finalPath}\n  原因：${error?.message ?? String(error)}`)
}

process.stdout.write(
  `已写入 ${finalPath}（${bytes.length} 字节，sha256 ${actualSha}）\n`,
)
