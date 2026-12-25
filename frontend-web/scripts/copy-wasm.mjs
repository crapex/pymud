#!/usr/bin/env node
// 把锁定清单里的 WASM 产物拷进 public/（随 dist 一起走）。
//
// 为什么要有这一步（专文 §4.6 / §11 R7）：
//   · WASM 产物**不入库**（875 KB 二进制，且要跟官方发布版严格一致）；
//   · 构建期按 scripts/ghostty-vt.lock.json 下载 + **sha256 + 体积双校验**；
//   · 运行时要能从站点加载 → 产物必须进 dist → 所以拷进 public/。
//
// 运行时加载路径由 src/terminal/view/mount.ts 从同一份锁清单取（publicPath），
// 两边永远同源 —— 不会出现「拷的是 1.1.0、加载的是 1.1.1」。
//
// 用法：node scripts/copy-wasm.mjs

import { copyFileSync, existsSync, mkdirSync, readFileSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')
const LOCK = JSON.parse(readFileSync(join(ROOT, 'scripts', 'ghostty-vt.lock.json'), 'utf8'))

const SOURCE = join(ROOT, LOCK.wasm.localPath)
const TARGET = join(ROOT, 'public', LOCK.wasm.publicPath)

function main() {
  if (!existsSync(SOURCE)) {
    // 缺产物就按锁清单拉一份（sha256 + 体积双校验在 fetch 脚本里做）。
    console.log(`[copy-wasm] 产物缺失，按锁清单下载：${LOCK.wasm.url}`)
    const result = spawnSync(process.execPath, [join(ROOT, 'scripts', 'fetch-wasm.mjs')], {
      encoding: 'utf8',
    })
    if (result.status !== 0) {
      process.stderr.write(`${result.stdout ?? ''}\n${result.stderr ?? ''}\n`)
      throw new Error('WASM 产物获取失败（构建中止，不允许静默降级）')
    }
  }
  if (!existsSync(SOURCE)) {
    throw new Error(`WASM 产物仍不存在：${SOURCE}`)
  }
  mkdirSync(dirname(TARGET), { recursive: true })
  copyFileSync(SOURCE, TARGET)
  console.log(`[copy-wasm] ${LOCK.wasm.localPath} → public/${LOCK.wasm.publicPath}`)
}

main()
